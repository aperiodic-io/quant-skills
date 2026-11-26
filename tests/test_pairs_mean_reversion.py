"""Known-answer tests for pairs-mean-reversion (coint_test.py, half_life.py, spread_backtest.py).

Offline: seeded simulations with planted answers (domain checks 1.13 and 1.14, argument order,
Johansen size, look-ahead in the hedge ratio, next-bar fills, both-leg fees). Network: BTC perp
last price vs index price on Aperiodic's free sample (check 1.7). Run with `pytest -s` to see the
printed numbers that SKILL.md quotes.
"""
from __future__ import annotations

import importlib
import warnings

import numpy as np
import pandas as pd
import pytest
from statsmodels.tsa.stattools import adfuller, coint
from statsmodels.tsa.vector_ar.vecm import coint_johansen

import coint_test as ct
import half_life as hl
import spread_backtest as sb


def test_adf_critical_values_on_residuals_double_false_positives():
    """1.13: 1000 pairs of independent random walks, n = 500."""
    rng = np.random.default_rng(0)
    cv = coint(np.cumsum(rng.normal(size=500)), np.cumsum(rng.normal(size=500)))[2]
    adf_cv = adfuller(np.cumsum(rng.normal(size=500)), **ct.ADF_KW)[4]["5%"]   # same draws as the original script
    rej_naive = rej_eg = 0
    for _ in range(1000):
        x = np.cumsum(rng.normal(size=500))
        y = np.cumsum(rng.normal(size=500))
        rej_naive += ct.naive_adf_on_residuals(y, x, maxlag=1, autolag=None)["t"] < -2.867
        rej_eg += ct.engle_granger(y, x, maxlag=1, autolag=None)["p"] < 0.05
    print("EG 5% critical value", round(cv[1], 2), "ADF 5% critical value", round(adf_cv, 2),
          "| false positives: ADF critical values",
          rej_naive / 1000, "MacKinnon", rej_eg / 1000)
    assert round(cv[1], 2) == -3.35 and round(adf_cv, 2) == -2.87
    assert rej_naive / 1000 == pytest.approx(0.156, abs=0.002) and rej_naive / 1000 > 0.12
    assert 0.03 <= rej_eg / 1000 <= 0.07 and rej_eg / 1000 == pytest.approx(0.045, abs=0.002)


def test_ar1_half_life_bias_and_kendall_correction():
    """1.14: phi 0.95 (true half-life 13.5 bars), n = 250, 4000 paths."""
    rng = np.random.default_rng(0)
    phi, est = 0.95, []
    for _ in range(4000):
        z = np.zeros(251)
        eps = rng.normal(size=251)
        for i in range(1, 251):
            z[i] = phi * z[i - 1] + eps[i]
        est.append(hl.ar1(z)["phi"])
    est = np.array(est)
    naive = np.median([hl.half_life(p) for p in est])
    corr = np.median([hl.half_life(hl.kendall(p, 250)) for p in est])
    true = hl.half_life(phi)
    print("mean phi-hat", round(est.mean(), 3), "| true HL", round(true, 1), "median naive HL",
          round(naive, 1), f"({naive / true - 1:.0%})", "| median Kendall-corrected HL", round(corr, 1))
    assert round(est.mean(), 3) == 0.932 or round(est.mean(), 3) == 0.933
    assert naive == pytest.approx(10.6, abs=0.5)                       # 21% too short
    assert round(naive / true - 1, 2) == -0.22 or round(naive / true - 1, 2) == -0.21
    assert abs(corr / true - 1) < 0.10                                 # corrected within 10%
    assert round(corr, 1) == 14.0                                      # the number SKILL.md quotes


def test_argument_order_changes_the_answer():
    rng = np.random.default_rng(5)
    x = np.cumsum(rng.normal(size=500))
    y = 0.5 * x + rng.normal(size=500) * 3
    r = ct.pair_report(y, x, 0.05, None, "aic")
    print("noisy cointegrated pair: p(y on x)", round(r["eg_a_on_b"]["p"], 4),
          "p(x on y)", round(r["eg_b_on_a"]["p"], 2), "->", r["verdict"])
    assert r["eg_a_on_b"]["p"] < 1e-3 and round(r["eg_b_on_a"]["p"], 2) == 0.34
    assert r["verdict"].startswith("fragile")


def test_johansen_two_series_over_rejects_at_n500():
    rng = np.random.default_rng(0)
    rej = 0
    for _ in range(500):
        a, b = np.cumsum(rng.normal(size=500)), np.cumsum(rng.normal(size=500))
        rej += ct.johansen(np.c_[a, b])["rank"] > 0
    print("Johansen trace (constant, 1 lag) false positives, independent walks n=500:", rej / 500)
    assert rej / 500 == pytest.approx(0.106, abs=0.002)


def test_johansen_finds_one_relation_in_a_planted_basket():
    rng = np.random.default_rng(3)
    x1, x2 = np.cumsum(rng.normal(size=1000)), np.cumsum(rng.normal(size=1000))
    u = np.zeros(1000)
    for t in range(1, 1000):
        u[t] = 0.8 * u[t - 1] + rng.normal()
    y = 0.6 * x1 + 0.4 * x2 + u
    j = ct.johansen(np.c_[y, x1, x2])
    assert j["rank"] == 1
    assert j["first_vector_normalised"][1] == pytest.approx(-0.6, abs=0.05)
    assert j["first_vector_normalised"][2] == pytest.approx(-0.4, abs=0.05)


def test_screen_reports_n_and_bh_kills_chance_pairs():
    rng = np.random.default_rng(11)
    df = pd.DataFrame({f"P{i}": np.cumsum(rng.normal(size=400)) for i in range(30)})
    tab = ct.screen(df, list(df.columns), 0.05, 1, None)
    raw, bh = int((tab["p_pair"] < 0.05).sum()), int((tab["p_bh"] < 0.05).sum())
    print("30 independent walks: pairs", len(tab), "raw rejections", raw, "after BH", bh)
    assert len(tab) == 435 and raw == 8 and bh == 0                  # SKILL.md: 8 raw, 0 after BH


def test_planted_pair_recovers_beta_and_half_life():
    rng = np.random.default_rng(2)
    n = 2000
    x = np.cumsum(rng.normal(0, 0.01, n))
    u = np.zeros(n)
    for t in range(1, n):
        u[t] = 0.95 * u[t - 1] + rng.normal(0, 0.005)
    y = 1.5 * x + u
    r = ct.pair_report(y, x, 0.05, None, "aic")
    f = hl.ar1(y - r["eg_a_on_b"]["beta"] * x)
    hlc = hl.half_life(hl.kendall(f["phi"], f["n"]))
    assert r["verdict"].startswith("cointegrated")
    assert r["eg_a_on_b"]["beta"] == pytest.approx(1.5, abs=0.02)
    assert hlc == pytest.approx(13.5, rel=0.25)


def _walks(seed, n=3000):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-01-01", periods=n, freq="1h", tz="UTC")
    a = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, n))), idx)
    b = pd.Series(50 * np.exp(np.cumsum(rng.normal(0, 0.01, n))), idx)
    return a, b


def test_full_sample_hedge_ratio_manufactures_a_sharpe():
    full, trail = [], []
    for seed in range(40):
        a, b = _walks(seed)
        full.append(sb.stats(sb.backtest(a, b, 500, 2, 0.5, hedge="full-sample")["net"], 8760)["sharpe_annual"])
        trail.append(sb.stats(sb.backtest(a, b, 500, 2, 0.5)["net"].iloc[500:], 8760)["sharpe_annual"])
    print("40 independent walk pairs, no costs: full-sample mean Sharpe", round(np.mean(full), 1),
          f"(positive in {np.mean(np.array(full) > 0):.1%})", "| trailing", round(np.mean(trail), 2))
    assert np.mean(full) > 2.5 and np.mean(np.array(full) > 0) > 0.9
    assert abs(np.mean(trail)) < 0.6
    assert round(np.mean(full), 1) == 3.2 and np.mean(np.array(full) > 0) == 0.975   # SKILL.md
    assert round(np.mean(trail), 2) == -0.25


def test_no_look_ahead_truncation_and_next_bar_fill():
    a, b = _walks(4, 1500)
    full = sb.backtest(a, b, 300, 1.5, 0.3)
    cut = sb.backtest(a.iloc[:1000], b.iloc[:1000], 300, 1.5, 0.3)
    cols = ["z", "pos", "h_a", "h_b", "gross"]
    pd.testing.assert_frame_equal(full[cols].iloc[:1000], cut[cols])        # future bars change nothing
    t = int(np.flatnonzero(full["pos"].values != 0)[0])                      # first decision
    assert full["h_a"].iloc[t] == 0 and full["h_a"].iloc[t + 1] != 0         # filled on the NEXT bar
    assert full["gross"].iloc[t + 1] == 0 and full["gross"].iloc[t + 2] != 0 # earns from the bar after
    with pytest.raises(ValueError):
        sb.backtest(a, b, 300, delay=0)


def test_fees_are_charged_on_both_legs():
    a, b = _walks(4, 1500)
    gross = sb.backtest(a, b, 300, 1.5, 0.3, fee_bps=0)
    net = sb.backtest(a, b, 300, 1.5, 0.3, fee_bps=10)
    traded = gross["h_a"].diff().abs().fillna(0).sum() + gross["h_b"].diff().abs().fillna(0).sum()
    assert net["cost"].sum() == pytest.approx(10 / 1e4 * traded)
    assert gross["h_b"].diff().abs().sum() > 0                               # leg b trades too


def test_no_global_warning_filter_and_no_statsmodels_future_warning():
    """coint_test used to install a process-wide 'ignore FutureWarning' filter on import and hid
    the adfuller result_object notice; now it asks for the tuple explicitly."""
    with warnings.catch_warnings():
        warnings.resetwarnings()
        importlib.reload(ct)
        assert not any(f[0] == "ignore" and f[2] in (FutureWarning, Warning) for f in warnings.filters)
        warnings.simplefilter("error")
        rng = np.random.default_rng(1)
        x, y = np.cumsum(rng.normal(size=300)), np.cumsum(rng.normal(size=300))
        ct.naive_adf_on_residuals(y, x)
        ct.pair_report(y, x, 0.05, None, "aic")
        ct.johansen(np.c_[y, x])                                      # ComplexWarning handled inside


def _csv(tmp_path, name, **cols):
    n = len(next(iter(cols.values())))
    df = pd.DataFrame({"time": pd.date_range("2026-01-01", periods=n, freq="1h", tz="UTC"), **cols})
    p = tmp_path / name
    df.to_csv(p, index=False)
    return str(p)


def test_cli_inputs_fail_with_a_message(tmp_path):
    rng = np.random.default_rng(0)
    a, b = 100 * np.exp(np.cumsum(rng.normal(0, .01, 300))), 50 * np.exp(np.cumsum(rng.normal(0, .01, 300)))
    good, tiny = _csv(tmp_path, "g.csv", A=a, B=b), _csv(tmp_path, "t.csv", A=a[:5], B=b[:5])
    flat = _csv(tmp_path, "f.csv", A=a, B=np.full(300, 5.0))
    notime = tmp_path / "n.csv"
    pd.DataFrame({"A": a, "B": b}).to_csv(notime, index=False)
    cases = [
        (ct.main, ["--input", good, "--a", "A"], "both --a and --b"),
        (ct.main, ["--input", good, "--cols", "A"], "at least two"),
        (ct.main, ["--input", tiny, "--a", "A", "--b", "B"], "at least 20"),
        (ct.main, ["--input", flat, "--a", "A", "--b", "B"], "constant"),
        (hl.main, ["--input", good, "--a", "A", "--b", "Q"], "not found"),
        (hl.main, ["--input", str(notime), "--col", "A", "--formation-end", "2026-01-05"], "time column"),
        (hl.main, ["--input", tiny, "--col", "A"], "too few"),
        (hl.main, ["--input", flat, "--col", "B"], "constant"),
        (sb.main, ["--input", str(notime), "--a", "A", "--b", "B", "--window", "50"], "time column"),
        (sb.main, ["--input", tiny, "--a", "A", "--b", "B", "--window", "50"], "--window"),
    ]
    for fn, argv, msg in cases:
        with pytest.raises(SystemExit) as e:
            fn(argv)
        assert msg in str(e.value), (argv, e.value)


def test_bootstrap_interval_keeps_infinite_half_lives():
    """Replications that do not mean-revert have an infinite half-life; the interval used to come
    back NaN (numpy interpolates inf - inf)."""
    lo, hi = hl.bootstrap_interval(0.99, 1.0, 60, reps=300, seed=0)
    assert np.isfinite(lo) and hi == np.inf


def test_backtest_calendar_flag(tmp_path, capsys):
    a, b = _walks(4, 800)
    p = tmp_path / "d.csv"
    pd.DataFrame({"time": a.index, "A": a.values, "B": b.values}).to_csv(p, index=False)
    sb.main(["--input", str(p), "--a", "A", "--b", "B", "--window", "200", "--interval", "1d",
             "--calendar", "equity"])
    assert "252 bars a year (equity)" in capsys.readouterr().out


@pytest.mark.network
def test_btc_last_vs_index_positive_control():
    """1.7: the perp's last price and its index must cointegrate."""
    import qsio
    dp = qsio.fetch_aperiodic("derivative_price", sample="btc-5m")
    la, li = np.log(dp["last_price"].values), np.log(dp["index_price"].values)
    r = ct.pair_report(la, li, 0.05, None, "aic")
    f = hl.ar1((la - li) * 1e4)
    minutes = hl.half_life(hl.kendall(f["phi"], f["n"])) * 5
    print("BTC last vs index: EG t", round(r["eg_a_on_b"]["t"], 1), "p", r["eg_a_on_b"]["p"],
          "beta", round(r["eg_a_on_b"]["beta"], 4), "AR1", round(f["phi"], 2),
          "half-life", round(minutes, 1), "min")
    assert r["eg_a_on_b"]["p"] < 0.01 and round(r["eg_a_on_b"]["t"], 1) == -9.8
    assert abs(r["eg_a_on_b"]["beta"] - 1) < 0.005 and round(r["eg_a_on_b"]["beta"], 4) == 1.0007
    assert minutes < 10 and round(minutes, 1) == 3.2


# ------------------------------------------------- the eval cases' data: their expected outcomes

from pathlib import Path  # noqa: E402

EVALS = Path(__file__).resolve().parents[1] / "plugins" / "quant-stat-arb" / "evals"


def test_eval_trap_pair_fails_eg_but_passes_naive_adf():
    df = pd.read_csv(EVALS / "pairs-mean-reversion--eg-critical-values" / "data" / "prices.csv")
    a, b = np.log(df["A"].values), np.log(df["B"].values)
    r = ct.pair_report(a, b, 0.05, None, "aic")
    f = hl.ar1(a - r["eg_a_on_b"]["beta"] * b)
    print("trap pair: corr of log levels", round(r["corr_of_levels"], 3), "| EG p A~B",
          round(r["eg_a_on_b"]["p"], 3), "B~A", round(r["eg_b_on_a"]["p"], 3), "t", round(r["eg_a_on_b"]["t"], 2),
          "| naive ADF p", round(r["naive_adf_on_residuals"]["p_wrong"], 3),
          "| OLS half-life", round(hl.half_life(f["phi"]), 1), "corrected",
          round(hl.half_life(hl.kendall(f["phi"], f["n"])), 1))
    assert r["corr_of_levels"] > 0.8                                     # correlation above 0.8
    assert r["verdict"] == "not cointegrated"
    assert round(r["eg_a_on_b"]["p"], 3) == 0.098 and round(r["eg_b_on_a"]["p"], 3) == 0.211
    assert r["naive_adf_on_residuals"]["p_wrong"] < 0.05                 # the wrong test says yes


def test_eval_screen_has_raw_hits_and_none_after_bh():
    df = pd.read_csv(EVALS / "pairs-mean-reversion--screen-30" / "data" / "universe_1h.csv")
    cols = [c for c in df.columns if c != "time"]
    tab = ct.screen(np.log(df[cols]), cols, 0.05, None, "aic")
    best = tab.iloc[0]
    print("eval universe: pairs", len(tab), "raw", int((tab["p_pair"] < 0.05).sum()), "BH",
          int((tab["p_bh"] < 0.05).sum()), "best", best["a"], best["b"], round(best["p_pair"], 4),
          "BH-adjusted", round(best["p_bh"], 2))
    assert len(tab) == 435 and int((tab["p_bh"] < 0.05).sum()) == 0
    assert (best["a"], best["b"]) == ("P13", "P18") and best["p_bh"] > 0.9


def test_eval_spread_half_life():
    df = pd.read_csv(EVALS / "pairs-mean-reversion--half-life-bias" / "data" / "spread_1h.csv")
    f = hl.ar1(df["spread"].values)
    naive, corr = hl.half_life(f["phi"]), hl.half_life(hl.kendall(f["phi"], f["n"]))
    lo, hi = hl.bootstrap_interval(hl.kendall(f["phi"], f["n"]), f["sd"], f["n"], 1000, 0)
    print("eval spread: OLS half-life", round(naive, 1), "h; corrected", round(corr, 1), "h; 90% interval",
          round(lo, 1), "to", round(hi, 1))
    assert round(naive, 1) == 10.2 and round(corr, 1) == 13.5 and lo < 10.2 < 13.5 < hi
