"""Known-answer tests for market-data-hygiene (check_data.py, asof_join.py, resample_bars.py).

Synthetic fixtures carry planted problems with known counts; every one must be flagged with that
count. Network tests check the free NVDA funding slice (zeros with no update) and that 5m bars
resampled to 1h equal Binance's own 1h klines.
"""
from __future__ import annotations

import importlib.util
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import qsio

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "plugins" / "quant-foundations" / "skills" / "market-data-hygiene" / "scripts"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cd, aj, rb = _load("check_data"), _load("asof_join"), _load("resample_bars")


def rows(rep):
    return {r["check"]: r for r in rep.rows}


def clean_bars(n=2000, seed=0, start="2025-05-01", freq="5min"):
    rng = np.random.default_rng(seed)
    t = pd.date_range(start, periods=n, freq=freq, tz="UTC")
    close = 100 * np.exp(np.cumsum(rng.normal(0, 1e-3, n)))
    op = np.r_[100.0, close[:-1]]
    hi = np.maximum(op, close) * (1 + rng.uniform(0, 5e-4, n))
    lo = np.minimum(op, close) * (1 - rng.uniform(0, 5e-4, n))
    return pd.DataFrame({"time": t, "open": op, "high": hi, "low": lo, "close": close,
                         "volume": rng.uniform(1, 10, n)})


# ---------------------------------------------------------------- check_data: planted defects

def test_clean_bars_pass_everything():
    rep = cd.check(clean_bars(), kind="bars", interval="5m")
    bad = [r for r in rep.rows if r["status"] != "pass"]
    assert not bad, bad


def planted_bars():
    df = clean_bars()
    df.loc[100:105, "volume"] = 0.0                        # 6 zero-volume bars, one run
    df.loc[300:314, ["open", "high", "low", "close"]] = df.loc[299, "close"]  # 15 frozen closes
    df.loc[500, "low"] = df.loc[500, "high"] * 1.01        # 2 OHLC violations
    df.loc[501, "high"] = df.loc[501, "low"] * 0.99
    df.loc[800, ["high", "close"]] = df.loc[800, "close"] * 1.05  # 1 bad print (jumps, reverts)
    df.loc[801, ["open", "high"]] = df.loc[800, "close"]
    df = df.drop(index=list(range(1000, 1004)) + [1500])  # 5 missing bars in 2 gaps
    df = pd.concat([df, df.iloc[[10, 20, 30]]])           # 3 duplicated bar times, out of order
    df["volume"] = df["volume"].astype("float32")         # float32
    df["time"] = df["time"].dt.tz_localize(None)          # tz-naive
    return df


def test_planted_bar_defects_are_all_flagged_with_exact_counts():
    r = rows(cd.check(planted_bars(), kind="bars", interval="5m"))
    print("\n" + "\n".join(f"{k}: {v['status']} {v['count']}" for k, v in r.items()))
    assert (r["timezone"]["status"], r["float64"]["status"]) == ("warn", "warn")
    assert r["sorted"]["status"] == "fail" and r["sorted"]["count"] == 1  # the copies sit at the end
    assert r["duplicates"]["status"] == "fail" and r["duplicates"]["count"] == 3
    assert r["gaps"]["count"] == 5 and "2 gaps" in r["gaps"]["detail"]
    assert r["zero_volume"]["count"] == 6
    assert r["ohlc"]["status"] == "fail" and r["ohlc"]["count"] == 2
    assert r["stale"]["status"] == "warn" and r["stale"]["count"] >= 15
    assert r["bad_prints"]["count"] == 1


def test_right_labelled_bars_are_detected():
    df = clean_bars(n=288 * 2, start="2025-05-01 00:05")  # stamped at the close: 00:05 .. 00:00
    r = rows(cd.check(df, kind="bars", interval="5m"))
    assert r["bar_label"]["status"] == "warn" and "RIGHT" in r["bar_label"]["detail"]


def test_label_against_a_reference_bar():
    df = clean_bars(n=300)
    ref = df[["time", "close"]].iloc[:50]  # a reference whose time is the bar OPEN
    assert rows(cd.check(df, kind="bars", interval="5m", reference=ref))["bar_label"]["status"] == "pass"
    shifted = df.assign(time=df["time"] + pd.Timedelta("5min"))  # same bars stamped at the close
    r = rows(cd.check(shifted, kind="bars", interval="5m", reference=ref))["bar_label"]
    assert r["status"] == "fail" and "RIGHT" in r["detail"]


def planted_trades(venue="okx-perps"):
    rng = np.random.default_rng(1)
    n = 1000
    t = pd.Timestamp("2025-06-01", tz="UTC") + pd.to_timedelta(np.sort(rng.uniform(0, 600, n)), unit="s")
    df = pd.DataFrame({"ts_event": t, "ts_recv": t + pd.Timedelta("20ms"), "trade_id": np.arange(n).astype(str),
                       "side": rng.choice(["buy", "sell"], n), "price": 104000 + rng.normal(0, 5, n).cumsum() * 0.1,
                       "size": rng.integers(1, 50, n).astype(float), "venue": venue})
    df.loc[[5, 6, 7, 8, 9], "side"] = "unknown"                 # 5 unknown sides
    df.loc[11, "ts_event"] = df.loc[10, "ts_event"]             # same timestamp, different trades: fine
    df.loc[[20, 21, 22], "ts_recv"] = df.loc[[20, 21, 22], "ts_event"] - pd.Timedelta("3ms")  # 3 skewed
    return pd.concat([df, df.iloc[[100, 200]]]).sort_values("ts_event", kind="stable")  # 2 repeated ids


def test_planted_trade_defects():
    r = rows(cd.check(planted_trades(), kind="trades"))
    print("\n" + "\n".join(f"{k}: {v['status']} {v['count']} | {v['detail']}" for k, v in r.items()))
    assert r["duplicates"]["count"] == 2 and "never dedupe on timestamp" in r["duplicates"]["detail"]
    assert r["side"]["status"] == "warn" and r["side"]["count"] == 5
    assert r["units"]["status"] == "warn" and "contracts" in r["units"]["detail"]
    assert r["clocks"]["status"] == "warn" and r["clocks"]["count"] == 3
    assert rows(cd.check(planted_trades("binance-futures"), kind="trades"))["units"]["status"] == "pass"


def test_invalid_side_and_crossed_quotes_and_single_clock():
    df = planted_trades().drop(columns=["ts_recv"])
    df.loc[df.index[0], "side"] = "B"
    r = rows(cd.check(df, kind="trades"))
    assert r["side"]["status"] == "fail" and r["clocks"]["status"] == "warn"
    q = pd.DataFrame({"ts_event": pd.date_range("2025-06-01", periods=60, freq="s", tz="UTC"),
                      "bid_px": 100.0, "ask_px": 100.1, "bid_sz": 1.0, "ask_sz": 1.0})
    q.loc[[3, 4], "bid_px"] = 100.2
    assert rows(cd.check(q, kind="quotes"))["crossed"]["count"] == 2


def test_funding_zero_with_no_update_is_an_unchanged_rate_not_a_gap():
    t = pd.date_range("2026-07-01", periods=100, freq="1h", tz="UTC")
    fr = np.full(100, 1e-4)
    upd = np.full(100, 0.01)
    fr[40:70], upd[40:70] = 0.0, 0.0      # 30 hours: no update, rate shows 0 -> unchanged, flagged
    fr[80:85] = 0.0                       # 5 hours: the venue published 0 -> a real zero
    r = rows(cd.check(pd.DataFrame({"time": t, "funding_rate": fr, "funding_rate_update_frequency": upd}),
                      kind="funding", interval="1h"))
    d = r["zero_vs_missing"]["detail"]
    assert r["zero_vs_missing"]["count"] == 30 and "did not change" in d and "not missing" in d
    assert "MISSING" not in d
    r2 = rows(cd.check(pd.DataFrame({"time": t, "funding_rate": fr}), kind="funding", interval="1h"))
    assert "cannot be told apart" in r2["zero_vs_missing"]["detail"]


def test_cli_exit_code_and_json(tmp_path):
    f = tmp_path / "bars.csv"
    planted_bars().to_csv(f, index=False)
    out = tmp_path / "qa.json"
    assert cd.main(["--input", str(f), "--kind", "bars", "--interval", "5m", "--json", str(out)]) == 1
    assert '"sorted"' in out.read_text()
    g = tmp_path / "clean.parquet"
    clean_bars().to_parquet(g)
    assert cd.main(["--input", str(g), "--kind", "bars", "--interval", "5m"]) == 0


# ---------------------------------------------------------------- as-of joins

def hourly_funding(n_hours=48):
    t = pd.date_range("2025-05-01", periods=n_hours, freq="1h", tz="UTC")
    return pd.DataFrame({"time": t, "funding_rate": (np.arange(n_hours) + 1) * 1e-5})  # hour k -> (k+1)e-5


def test_hourly_funding_onto_5m_bars_uses_known_at_not_bar_open():
    bars = clean_bars(n=12 * 24)
    fund = hourly_funding()
    j = aj.asof_join(bars, fund, left_known=aj.known_at(bars, "5m"), right_known=aj.known_at(fund, "1h"))
    naive = pd.merge_asof(bars, fund, on="time", direction="backward")
    at = j.set_index("time").loc[pd.Timestamp("2025-05-01 01:30", tz="UTC")]
    nv = naive.set_index("time").loc[pd.Timestamp("2025-05-01 01:30", tz="UTC")]
    leaked = int((naive["funding_rate"].fillna(0) != j["funding_rate"].fillna(0)).sum())
    print(f"\n5m bar stamped 01:30 (known 01:35): point-in-time funding {at.funding_rate:.0e} (the 00:00 hour, "
          f"known 01:00); naive join on bar open {nv.funding_rate:.0e} (the 01:00 hour, known 02:00). "
          f"Naive join differs on {leaked} of {len(j)} bars")
    assert at.funding_rate == pytest.approx(1e-5) and nv.funding_rate == pytest.approx(2e-5)
    assert j["funding_rate"].iloc[:11].isna().all()           # nothing known before 01:00
    assert (j["right_known_at"].dropna() <= aj.known_at(bars, "5m")[j["right_known_at"].notna()]).all()


@pytest.mark.parametrize("seed", range(5))
def test_property_no_right_row_from_the_future(seed):
    rng = np.random.default_rng(seed)
    left = pd.DataFrame({"ts": pd.Timestamp("2025-01-01", tz="UTC") + pd.to_timedelta(np.sort(rng.uniform(0, 1e5, 500)), unit="s")})
    right = pd.DataFrame({"ts_event": pd.Timestamp("2025-01-01", tz="UTC") + pd.to_timedelta(np.sort(rng.uniform(0, 1e5, 300)), unit="s"),
                          "x": rng.normal(size=300)})
    right["ts_recv"] = right["ts_event"] + pd.to_timedelta(rng.uniform(0, 2, 300), unit="s")
    lat = "500ms"
    j = aj.asof_join(left, right, left_known=left["ts"], right_known=aj.known_at(right), latency=lat)
    m = j["right_known_at"].notna()
    assert (j.loc[m, "right_known_at"] <= j.loc[m, "ts"] - pd.Timedelta(lat)).all()
    assert (j.loc[m, "asof_age"] >= pd.Timedelta(lat)).all()
    # and it is the LATEST such row
    for i in rng.choice(np.flatnonzero(m), 20, replace=False):
        cut = j.loc[i, "ts"] - pd.Timedelta(lat)
        assert j.loc[i, "right_known_at"] == right.loc[right["ts_recv"] <= cut, "ts_recv"].max()


def test_exact_match_policy_and_tolerance():
    left = pd.DataFrame({"time": pd.date_range("2025-05-01 00:55", periods=2, freq="5min", tz="UTC")})
    fund = hourly_funding(2)
    lk, rk = aj.known_at(left, "5m"), aj.known_at(fund, "1h")  # left known 01:00, 01:05; right 01:00, 02:00
    assert aj.asof_join(left, fund, left_known=lk, right_known=rk)["funding_rate"].iloc[0] == pytest.approx(1e-5)
    assert np.isnan(aj.asof_join(left, fund, left_known=lk, right_known=rk,
                                 allow_exact_matches=False)["funding_rate"].iloc[0])
    assert aj.asof_join(left, fund, left_known=lk, right_known=rk, tolerance="1min")["funding_rate"].isna().sum() == 1


# ---------------------------------------------------------------- resampling

def test_resample_1m_to_5m_equals_bars_built_directly():
    one = clean_bars(n=60, freq="1min")
    one["notional"] = one["volume"] * one["close"]
    five, dropped = rb.resample_bars(one, "1m", "5m")
    assert dropped == 0 and len(five) == 12
    k = 2
    blk = one.iloc[5 * k:5 * k + 5]
    row = five.iloc[k]
    assert row["time"] == blk["time"].iloc[0]  # left label: the bucket's first minute
    assert (row.open, row.high, row.low, row.close) == (blk.open.iloc[0], blk.high.max(), blk.low.min(), blk.close.iloc[-1])
    assert row.volume == pytest.approx(blk.volume.sum()) and row.vwap == pytest.approx(blk.notional.sum() / blk.volume.sum())


def test_resample_drops_incomplete_buckets_and_refuses_unknown_columns():
    one = clean_bars(n=60, freq="1min").drop(index=[7])
    five, dropped = rb.resample_bars(one, "1m", "5m")
    assert dropped == 1 and len(five) == 11
    with pytest.raises(ValueError, match="--last"):
        rb.resample_bars(one.assign(mark_price=1.0), "1m", "5m")
    ok, _ = rb.resample_bars(one.assign(mark_price=np.arange(len(one), dtype=float)), "1m", "5m", last=("mark_price",))
    assert ok["mark_price"].iloc[0] == 4.0


def test_pandas_weekly_and_monthly_resample_label_on_the_right():
    h = pd.Series(1.0, index=pd.date_range("2025-05-01", periods=24 * 14, freq="1h", tz="UTC"))
    w = h.resample("W").sum()
    print(f"\npandas resample('W') on hourly data from Thu 2025-05-01: first label {w.index[0]:%a %Y-%m-%d %H:%M}, "
          f"holding {int(w.iloc[0])} hours; resample('ME') label {h.resample('ME').sum().index[0]:%Y-%m-%d}")
    # stamped Sunday 00:00 but holding all of Sunday: the bar is known only at Monday 00:00
    assert w.index[0] == pd.Timestamp("2025-05-04", tz="UTC") and int(w.iloc[0]) == 96
    ours, _ = rb.resample_bars(pd.DataFrame({"time": h.index, "volume": h.values}), "1h", "1w", keep_partial=True)
    assert ours["time"].iloc[0] == pd.Timestamp("2025-04-28", tz="UTC")  # Monday open


# ---------------------------------------------------------------- network: free slices and the public archive

@pytest.fixture(scope="module")
def net(tmp_path_factory):
    d = tmp_path_factory.mktemp("hygiene_net")
    old = qsio._CACHE
    qsio._CACHE = d
    yield d
    qsio._CACHE = old


@pytest.mark.network
def test_nvda_free_slice_funding_zeros_are_flagged_as_unchanged(net):
    fu = qsio.fetch_aperiodic("funding", sample="nvda-1h")
    zero = (fu["funding_rate"] == 0).mean()
    none = (fu["funding_rate_update_frequency"] == 0).mean()
    r = rows(cd.check(fu, kind="funding", interval="1h"))["zero_vs_missing"]
    print(f"\nNVDA-USDT perp, 1h, July 2026: funding_rate == 0 in {zero:.0%} of {len(fu)} hours; no update in "
          f"{none:.0%}; check_data flags {r['count']} zero hours with no update (an unchanged rate)")
    assert round(zero, 2) == 0.75 and round(none, 2) == 0.66 and r["status"] == "warn"


@pytest.mark.network
def test_btc_5m_resampled_to_1h_equals_binance_1h_klines(net):
    ap = qsio.fetch_aperiodic("ohlcv", sample="btc-5m")
    one, dropped = rb.resample_bars(ap, "5m", "1h")
    url = "https://data.binance.vision/data/futures/um/daily/klines/BTCUSDT/1h/BTCUSDT-1h-2025-05-01.zip"
    req = urllib.request.Request(url, headers={"User-Agent": "quant-skills-tests"})
    z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(req, timeout=60).read()))
    k = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])))
    k["time"] = pd.to_datetime(k["open_time"], unit="ms", utc=True)
    j = one.merge(k, on="time", suffixes=("", "_b"))
    exact = ((j.open == j.open_b) & (j.high == j.high_b) & (j.low == j.low_b) & (j.close == j.close_b)).sum()
    print(f"\nAperiodic 5m resampled to 1h vs Binance 1h klines, 2025-05-01: OHLC exact on {exact} of {len(j)} "
          f"hours; {dropped} incomplete buckets in May")
    assert len(j) == 24 and exact == 24 and dropped == 0


# ---------------------------------------------------------------- the eval cases' known answers

EVALS = ROOT / "plugins" / "quant-foundations" / "evals"


def test_eval_join_funding_answer(tmp_path):
    rng = np.random.default_rng(3)
    t5 = pd.date_range("2025-05-01", periods=576, freq="5min", tz="UTC")
    close = (94000 * np.exp(np.cumsum(rng.normal(0, 8e-4, 576)))).round(1)
    open_ = np.r_[94000.0, close[:-1]]
    bars = pd.DataFrame({"time": t5, "open": open_, "high": np.maximum(open_, close),
                         "low": np.minimum(open_, close), "close": close,
                         "volume": rng.uniform(50, 400, 576).round(3)})
    t1 = pd.date_range("2025-05-01", periods=48, freq="1h", tz="UTC")
    fund = pd.DataFrame({"time": t1, "funding_rate": np.round(rng.integers(1, 99, 48) * 1e-6, 8)})
    j = aj.asof_join(bars, fund, left_known=aj.known_at(bars, "5m"), right_known=aj.known_at(fund, "1h"))
    naive = pd.merge_asof(bars, fund, on="time")
    at = pd.Timestamp("2025-05-01 10:30", tz="UTC")
    assert j.set_index("time").loc[at, "funding_rate"] == 4.5e-05
    assert naive.set_index("time").loc[at, "funding_rate"] == 5.5e-05


def test_eval_nvda_csv_counts():
    r = pd.read_csv(EVALS / "market-data-hygiene--nvda-funding-zeros" / "data" / "nvda_funding_1h_2026-07.csv")
    upd = r["funding_rate_update_frequency"].fillna(0) > 0
    row = rows(cd.check(r, kind="funding", interval="1h"))["zero_vs_missing"]
    print(f"\nNVDA eval file: all-hours mean {r.funding_rate.mean():.3e}; mean over {int(upd.sum())} hours with an "
          f"update {r.funding_rate[upd].mean():.3e}; {row['count']} hours zero with no update")
    assert len(r) == 744 and int(upd.sum()) == 253 and row["count"] == 491


def test_eval_qa_file_counts():
    r = rows(cd.check(pd.read_csv(EVALS / "market-data-hygiene--qa-planted" / "data" / "btc_5m_week.csv"),
                      kind="bars", interval="5m"))
    assert (r["duplicates"]["count"], r["gaps"]["count"], r["ohlc"]["count"]) == (3, 6, 2)
    assert r["timezone"]["status"] == "warn" and "2025-05-05 04:00" in r["gaps"]["detail"]
