"""Known-answer tests for signal-evaluation (ic_decay.py).

- the HAC t-stat equals statsmodels' (uniform and Bartlett kernels) to 1e-10;
- a planted IC of 0.05 at h = 1 is inside its 95% interval in 95% +/- 3% of simulations;
- under the null with h = 12 overlapping returns and a persistent signal, the default HAC test
  rejects 5% +/- 2%; naive OLS t-stats reject far more, and are inflated by roughly sqrt(h);
- a planted decay (IC 0.05 at one bar, half-life 3.11 bars) is recovered;
- a feature measured over the same bar as the return "explains" it (high same-bar IC) and
  predicts nothing after the bar closes;
- network: the BTC 5m free-sample numbers quoted in SKILL.md.
"""
import math

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm
from scipy.signal import lfilter

import ic_decay as ic


def _ar1(n, rho, rng, burn=1000):
    e = rng.standard_normal(n + burn) * math.sqrt(1 - rho ** 2)
    return lfilter([1.0], [1.0, -rho], e)[burn:]


def test_hac_matches_statsmodels():
    rng = np.random.default_rng(0)
    x = _ar1(3000, 0.9, rng)
    y = 0.05 * x + rng.standard_normal(3000)
    y = pd.Series(y).rolling(6).sum().dropna().to_numpy()  # overlapping, MA(5)
    x = x[5:]
    for kernel in ("uniform", "bartlett"):
        ours = ic.slope_t(x, y, lags=5, kernel=kernel)
        fit = sm.OLS(y, sm.add_constant(x)).fit(cov_type="HAC", cov_kwds=dict(
            maxlags=5, kernel=kernel, use_correction=False))
        assert abs(ours["t_hac"] - fit.tvalues[1]) < 1e-10 * abs(fit.tvalues[1])
        naive = sm.OLS(y, sm.add_constant(x)).fit()
        assert abs(ours["t_naive"] - naive.tvalues[1]) < 1e-10 * abs(naive.tvalues[1])


def test_planted_ic_coverage():
    rng = np.random.default_rng(42)
    true_ic, n, sims = 0.05, 2000, 1000
    b = true_ic / math.sqrt(1 - true_ic ** 2)
    hits = 0
    for _ in range(sims):
        x = rng.standard_normal(n)
        y = b * x + rng.standard_normal(n)
        r = ic.ic_with_ci(x, y, lags=0)
        hits += r["ci_low"] <= true_ic <= r["ci_high"]
    cover = hits / sims
    print(f"planted IC 0.05, n {n}: 95% interval covers it in {cover:.1%} of {sims} simulations")
    assert 0.92 <= cover <= 0.98


def _null_overlap(h=12, n=5000, rho=0.99, sims=600, seed=1):
    rng = np.random.default_rng(seed)
    t = {"uniform": [], "bartlett": [], "naive": [], "ratio": []}
    for _ in range(sims):
        s = _ar1(n + h + 1, rho, rng)
        r = rng.standard_normal(n + h + 1)
        c = np.concatenate([[0.0], np.cumsum(r)])
        fwd = c[np.arange(n) + 1 + h] - c[np.arange(n) + 1]
        a = ic.slope_t(s[:n], fwd, lags=h - 1, kernel="uniform")
        nw = ic.slope_t(s[:n], fwd, lags=h - 1, kernel="bartlett")
        t["uniform"].append(a["t_hac"])
        t["bartlett"].append(nw["t_hac"])
        t["naive"].append(a["t_naive"])
        t["ratio"].append(a["t_naive"] / a["t_hac"])
    return {k: np.asarray(v) for k, v in t.items()}


def test_overlapping_null_size_and_inflation():
    h = 12
    t = _null_overlap(h=h)
    rej = {k: float(np.mean(np.abs(t[k]) > 1.959963984540054)) for k in ("uniform", "bartlett", "naive")}
    infl = float(np.median(np.abs(t["ratio"])))
    sd_ratio = float(np.std(t["naive"]) / np.std(t["uniform"]))
    print(f"null, h={h}, persistent signal (AR1 0.99), n 5000, 600 sims: rejection at 5%: "
          f"HAC uniform {rej['uniform']:.1%}, Newey-West Bartlett h-1 lags {rej['bartlett']:.1%}, "
          f"naive OLS {rej['naive']:.1%}; naive t / HAC t median {infl:.2f}, sd ratio {sd_ratio:.2f}, "
          f"sqrt(h) {math.sqrt(h):.2f}")
    assert 0.03 <= rej["uniform"] <= 0.07
    assert rej["naive"] > 0.40
    assert rej["bartlett"] > rej["uniform"]
    assert 0.7 * math.sqrt(h) <= infl <= 1.2 * math.sqrt(h)


def test_iid_signal_is_not_inflated():
    """The inflation comes from a persistent signal, not from overlap alone."""
    t = _null_overlap(h=12, rho=0.0, sims=300, seed=2)
    infl = float(np.median(np.abs(t["ratio"])))
    print(f"null, h=12, iid signal: naive t / HAC t median {infl:.2f}")
    assert 0.85 <= infl <= 1.15


def _planted_decay(n=200_000, rho=0.8, ic1=0.05, seed=5):
    rng = np.random.default_rng(seed)
    s = rng.standard_normal(n)
    x = lfilter([1.0], [1.0, -rho], s)
    b = math.sqrt(ic1 ** 2 / (1 - ic1 ** 2 / (1 - rho ** 2)))
    r = np.concatenate([[0.0], b * x[:-1]]) + rng.standard_normal(n)
    return pd.DataFrame({"sig": s, "ret": r * 1e-3}), math.log(0.5) / math.log(rho)


def test_planted_decay_recovered():
    df, true_hl = _planted_decay()
    res = ic.evaluate(df, "sig", price_col=None, ret_col="ret", horizons=(1, 6), decay_lags=12)
    ic1 = res["decay"][0]["ic"]
    hl = res["half_life"]["half_life_bars"]
    print(f"planted decay: IC(1) {ic1:.4f} (true 0.05), half-life {hl:.2f} bars (true {true_hl:.2f})")
    assert abs(ic1 - 0.05) < 0.007
    assert abs(hl / true_hl - 1) < 0.2


def test_contemporaneous_feature_does_not_predict():
    rng = np.random.default_rng(9)
    n = 20_000
    ofi = rng.standard_normal(n)                   # imbalance measured over bar t
    ret = 0.5 * ofi + rng.standard_normal(n)       # the return over the same bar t
    df = pd.DataFrame({"ofi": ofi, "ret": ret * 1e-3})
    res = ic.evaluate(df, "ofi", price_col=None, ret_col="ret", horizons=(1, 12), decay_lags=6)
    same = res["contemporaneous"]["ic"]
    fwd = res["predictive"][0]
    print(f"same-bar feature: contemporaneous IC {same:.3f}, forward IC(h=1) {fwd['ic']:.4f} "
          f"(t {fwd['t_hac']:.2f})")
    assert same > 0.4
    assert abs(fwd["ic"]) < 0.02 and abs(fwd["t_hac"]) < 3
    assert math.isnan(res["half_life"]["half_life_bars"])


def test_forward_returns_price_and_return_paths_agree():
    rng = np.random.default_rng(3)
    p = pd.Series(100 * np.exp(np.cumsum(rng.standard_normal(500) * 1e-3)))
    r1 = p.pct_change()
    for h, lat in ((1, 0), (5, 0), (3, 2)):
        a = ic.forward_returns(p, None, h, lat)
        b = ic.forward_returns(None, r1, h, lat)
        m = a.notna() & b.notna()
        assert np.allclose(a[m], b[m], rtol=0, atol=1e-12)
    assert ic.forward_returns(p, None, 1, 0).iloc[10] == pytest.approx(p.iloc[11] / p.iloc[10] - 1)


def test_panel_rank_ic_recovers_planted_signal():
    rng = np.random.default_rng(4)
    dates, assets = 400, 30
    rows = []
    px = np.full(assets, 100.0)
    sig = rng.standard_normal(assets)
    for d in range(dates):
        nxt = rng.standard_normal(assets)
        ret = 0.002 * sig + 0.01 * rng.standard_normal(assets)  # today's signal -> next return
        for a in range(assets):
            rows.append((pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(days=d), f"A{a}", sig[a], px[a]))
        px = px * (1 + ret)
        sig = nxt
    df = pd.DataFrame(rows, columns=["time", "asset", "sig", "close"])
    res = ic.evaluate_panel(df, "sig", "asset", horizons=(1, 5))
    r1 = res["predictive"][0]
    print(f"panel planted: rank IC(h=1) {r1['rank_ic']:.3f}, t {r1['t_hac']:.1f}; "
          f"contemporaneous {res['contemporaneous']['rank_ic']:.3f}")
    assert r1["rank_ic"] > 0.1 and r1["t_hac"] > 5
    assert abs(res["contemporaneous"]["rank_ic"]) < 0.05


@pytest.mark.network
def test_btc_volume_delta_same_bar_vs_forward(capsys):
    import qsio
    flow = qsio.fetch_aperiodic("flow", sample="btc-5m")
    px = qsio.fetch_aperiodic("ohlcv", sample="btc-5m")[["time", "close"]]
    df = flow.merge(px, on="time")
    res = ic.evaluate(df, "volume_delta", horizons=(1, 3, 6, 12, 24, 48))
    c, p = res["contemporaneous"], {r["h"]: r for r in res["predictive"]}
    assert c["ic"] > 0.5 and abs(p[1]["ic"]) < 0.1
    with capsys.disabled():
        print(f"\nBTC 5m May 2025 volume_delta: same-bar IC {c['ic']:.3f} (rank {c['rank_ic']:.3f}); "
              f"forward IC h=1 {p[1]['ic']:.4f} (HAC t {p[1]['t_hac']:.2f}, naive t {p[1]['t_naive']:.2f}); "
              f"h=12 {p[12]['ic']:.4f} (HAC t {p[12]['t_hac']:.2f}, naive t {p[12]['t_naive']:.2f}); "
              f"h=48 {p[48]['ic']:.4f} (HAC t {p[48]['t_hac']:.2f}, non-overlapping t "
              f"{p[48]['t_nonoverlap']:.2f}, n {p[48]['n_nonoverlap']}); sign rule break-even "
              f"{res['turnover']['sign_rule_breakeven_bps_per_side']:.3f} bp per side")
