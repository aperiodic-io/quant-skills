"""Known answers for order-flow-imbalance (scripts/ofi.py).

Offline: hand-computed CKS OFI; side-convention vectors; Binance's m flag rebuilds the venue's own
kline taker-buy volume (real fixture, 2025-05-01 00:00-00:30 UTC); a side flip is caught by the
sign of the impact regression (real fixture and a planted simulation); contemporaneous R^2 is high
while predictive R^2 is nil on a planted pure-impact market; latency moves the predictive window.
Network: the BTC 5m free-sample worked example; a full Binance day for m, tick rule and BVC.
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import ofi
import qsio

FIX = Path(__file__).parent / "fixtures" / "order-flow-imbalance"
AGG = FIX / "binance_btcusdt_aggtrades_2025-05-01_0000-0030.parquet"
KL = FIX / "binance_btcusdt_klines5m_2025-05-01_0000-0030.csv"


# ---------------------------------------------------------------- CKS OFI, by hand
QUOTES = pd.DataFrame({
    # n: bid_px, bid_sz, ask_px, ask_sz   e_n by hand (CKS 2014 eq. 2)
    "bid_px": [100, 100, 100, 100, 101, 100, 100],
    "bid_sz": [5, 7, 7, 7, 2, 9, 9],
    "ask_px": [101, 101, 101, 102, 102, 102, 101],
    "ask_sz": [4, 4, 1, 6, 6, 6, 3],
})
# 0: first event, no predecessor                                   ->  0
# 1: bid size 5 -> 7 at the same price: +7 - 5                     -> +2
# 2: ask size 4 -> 1 at the same price: -1 + 4                     -> +3
# 3: ask price up 101 -> 102: only + qa_{n-1} = +1                 -> +1
# 4: bid price up 100 -> 101: only + qb_n = +2                     -> +2
# 5: bid price down 101 -> 100: only - qb_{n-1} = -2               -> -2
# 6: ask price down 102 -> 101: only - qa_n = -3                   -> -3
HAND = [0, 2, 3, 1, 2, -2, -3]


def test_cks_ofi_matches_hand_computation_exactly():
    e = ofi.cks_events(QUOTES.bid_px, QUOTES.bid_sz, QUOTES.ask_px, QUOTES.ask_sz)
    assert e.tolist() == HAND
    print("CKS e_n:", e.tolist(), "sum", e.sum())


def test_cks_ofi_per_bar_carries_state_across_bars():
    q = QUOTES.copy()
    t0 = pd.Timestamp("2025-05-01 00:00:00", tz="UTC")
    q["_ts"] = [t0 + pd.Timedelta(seconds=s) for s in (1, 10, 20, 50, 61, 70, 80)]
    e = ofi.cks_events(q.bid_px, q.bid_sz, q.ask_px, q.ask_sz)
    mid = (q.bid_px + q.ask_px) / 2
    bars = ofi.event_bars(q, {"ofi": e}, q["_ts"], mid, "1m", pd.Timedelta(0), [1])
    # bar 00:00 holds events 0-3 (0+2+3+1); bar 00:01 holds 4-6 (2-2-3): event 4 is measured
    # against event 3, which sits in the previous bar.
    assert bars["ofi"].tolist() == [6.0, -3.0]
    assert bars["n"].tolist() == [4, 3]
    # prices: mid strictly before each boundary
    assert bars["p_end"].iloc[0] == pytest.approx(101.0)   # (100 + 102) / 2 after event 3
    print("per-bar OFI:", bars["ofi"].tolist())


def test_quotes_mode_end_to_end_positive_impact(tmp_path):
    rng = np.random.default_rng(7)
    n, tick = 20000, 0.1
    bid = 100.0
    rows, t = [], pd.Timestamp("2025-05-01", tz="UTC")
    qb, qa = 10.0, 10.0
    for i in range(n):
        flow = rng.normal()
        if flow > 0:          # buying eats the ask queue; refill one tick higher when it empties
            qa -= abs(flow) * 3
            if qa <= 0:
                bid += tick
                qb, qa = 10.0, 10.0
        else:
            qb -= abs(flow) * 3
            if qb <= 0:
                bid -= tick
                qb, qa = 10.0, 10.0
        rows.append((t + pd.Timedelta(milliseconds=250 * i), bid, qb, bid + tick, qa))
    df = pd.DataFrame(rows, columns=["ts_recv", "bid_px", "bid_sz", "ask_px", "ask_sz"])
    p = tmp_path / "q.parquet"
    df.to_parquet(p)
    out = tmp_path / "r.json"
    ofi.main(["quotes", "--input", str(p), "--time-col", "ts_recv", "--interval", "15s",
              "--depth-window", "20", "--json", str(out)])
    res = json.loads(out.read_text())
    assert res["contemporaneous"]["slope"] > 0 and res["side_check"] == "ok"
    print("quotes mode: contemporaneous R2", round(res["contemporaneous"]["r2"], 3))


# ---------------------------------------------------------------- side conventions
def test_side_convention_vectors():
    df = pd.DataFrame({"m": [True, False], "price": [1.0, 1.0]})
    assert ofi.sign_trades(df, "binance-m", "m", "price").tolist() == [-1.0, 1.0]
    okx = pd.DataFrame({"side": ["buy", "sell"], "price": [1.0, 1.0]})
    assert ofi.sign_trades(okx, "okx", "side", "price").tolist() == [1.0, -1.0]
    hl = pd.DataFrame({"side": ["B", "A"], "price": [1.0, 1.0]})
    assert ofi.sign_trades(hl, "hyperliquid", "side", "price").tolist() == [1.0, -1.0]
    ap = pd.DataFrame({"side": ["buy", "sell", "unknown"], "price": [1.0, 1.0, 1.0]})
    assert ofi.sign_trades(ap, "taker", "side", "price").tolist() == [1.0, -1.0, 0.0]
    cb = pd.DataFrame({"side": ["sell", "buy"], "price": [1.0, 1.0]})  # maker side: sell = uptick
    assert ofi.sign_trades(cb, "maker", "side", "price").tolist() == [1.0, -1.0]
    with pytest.raises(SystemExit, match="taker SOLD"):
        ofi.sign_trades(df, "taker", "m", "price")


def test_tick_rule_and_lee_ready_by_hand():
    px = [100.0, 100.1, 100.1, 100.0, 100.0, 100.2]
    assert ofi.tick_rule(px).tolist() == [0.0, 1.0, 1.0, -1.0, -1.0, 1.0]
    t0 = pd.Timestamp("2025-01-01", tz="UTC")
    qts = pd.Series([t0, t0 + pd.Timedelta(seconds=10)])
    mid = pd.Series([100.05, 100.15])
    tts = pd.Series([t0 + pd.Timedelta(seconds=s) for s in (1, 2, 3, 11, 12)])
    tp = [100.1, 100.0, 100.05, 100.15, 100.2]
    # above mid buy, below sell, at mid -> tick rule (100.05 < 100.0? no: uptick from 100.0 -> +1)
    assert ofi.lee_ready(tts, tp, qts, mid).tolist() == [1.0, -1.0, 1.0, 1.0, 1.0]


def test_binance_m_flag_rebuilds_kline_taker_buy_volume():
    """Two sources: Binance's own 5m klines report taker_buy_volume. Summing aggTrades with
    m = false reproduces it exactly; reading m = true as a buy gives the sell volume instead."""
    a = pd.read_parquet(AGG)
    k = pd.read_csv(KL)
    a["bar"] = pd.to_datetime(a.transact_time, unit="ms", utc=True).dt.floor("5min")
    k["bar"] = pd.to_datetime(k.open_time, unit="ms", utc=True)
    s = ofi.sign_trades(a, "binance-m", "is_buyer_maker", "price")
    right = a.quantity.where(s > 0, 0.0).groupby(a.bar).sum()
    wrong = a.quantity.where(a.is_buyer_maker, 0.0).groupby(a.bar).sum()
    kb = k.set_index("bar").taker_buy_volume
    rel_right = ((right - kb).abs() / kb).max()
    rel_wrong = ((wrong - kb).abs() / kb).median()
    assert rel_right < 1e-9
    assert rel_wrong > 0.05
    print(f"m=false as taker buy: max rel error {rel_right:.1e} over {len(kb)} bars; "
          f"m=true as buy: median rel error {rel_wrong:.1%}")


def test_side_flip_detected_on_real_trades(tmp_path, capsys):
    a = pd.read_parquet(AGG)
    out = tmp_path / "r.json"
    ofi.main(["trades", "--input", str(AGG), "--time-col", "transact_time", "--side-col",
              "is_buyer_maker", "--side-convention", "binance-m", "--interval", "15s",
              "--horizons", "1", "--json", str(out)])
    right = json.loads(out.read_text())
    flipped = a.assign(side=np.where(a.is_buyer_maker, "buy", "sell"))  # the classic misreading
    p = tmp_path / "flipped.csv"
    flipped.to_csv(p, index=False)
    ofi.main(["trades", "--input", str(p), "--time-col", "transact_time", "--side-col", "side",
              "--side-convention", "taker", "--interval", "15s", "--horizons", "1", "--json", str(out)])
    wrong = json.loads(out.read_text())
    assert right["side_check"] == "ok" and wrong["side_check"] == "inverted?"
    assert "WARNING" in capsys.readouterr().out
    c = right["contemporaneous"]
    print(f"real 15s bars: correct m slope t = {c['t']:.2f}, flipped t = "
          f"{wrong['contemporaneous']['t']:.2f}, R2 {c['r2']:.4f} both ways")


def _impact_market(seed=3, n_bars=3000, per_bar=40, impact=2e-5, noise=1e-4):
    """Pure impact: each bar's return is its own signed taker flow times lambda, plus noise.
    Nothing predicts the next bar by construction."""
    rng = np.random.default_rng(seed)
    t0 = pd.Timestamp("2025-05-01", tz="UTC")
    rows, logp = [], np.log(50000.0)
    for b in range(n_bars):
        sides = rng.choice([1, -1], size=per_bar)
        sizes = rng.exponential(1.0, size=per_bar)
        for j in range(per_bar):
            logp += impact * sides[j] * sizes[j] + noise / np.sqrt(per_bar) * rng.normal()
            ts = t0 + pd.Timedelta(minutes=b) + pd.Timedelta(milliseconds=int(60000 * (j + 0.5) / per_bar))
            rows.append((ts, np.exp(logp), sizes[j], sides[j] < 0))
    return pd.DataFrame(rows, columns=["ts_event", "price", "size", "m"])


def test_planted_market_contemporaneous_high_predictive_nil_and_flip(tmp_path):
    df = _impact_market()
    p = tmp_path / "t.parquet"
    df.to_parquet(p)
    out = tmp_path / "r.json"
    ofi.main(["trades", "--input", str(p), "--time-col", "ts_event", "--side-col", "m",
              "--side-convention", "binance-m", "--interval", "1m", "--horizons", "1,5",
              "--json", str(out)])
    r = json.loads(out.read_text())
    assert r["contemporaneous"]["r2"] > 0.3 and r["side_check"] == "ok"
    assert r["predictive"]["1"]["r2"] < 0.01 and abs(r["predictive"]["1"]["t"]) < 3
    df2 = df.assign(side=np.where(df.m, "buy", "sell"))
    df2.to_parquet(p)
    ofi.main(["trades", "--input", str(p), "--time-col", "ts_event", "--side-col", "side",
              "--side-convention", "taker", "--interval", "1m", "--json", str(out)])
    assert json.loads(out.read_text())["side_check"] == "inverted?"
    print(f"planted impact: contemporaneous R2 {r['contemporaneous']['r2']:.3f}, "
          f"next-bar R2 {r['predictive']['1']['r2']:.4f}")


def test_latency_shifts_the_predictive_window():
    t0 = pd.Timestamp("2025-05-01", tz="UTC")
    ev = pd.DataFrame({"_ts": [t0 + pd.Timedelta(seconds=s) for s in (1, 30, 59)]})
    # price 100 until bar close + 100ms, then 101 (a jump right after the bar is known)
    pts = pd.Series([t0, t0 + pd.Timedelta(seconds=60, milliseconds=100), t0 + pd.Timedelta(minutes=5)])
    px = pd.Series([100.0, 101.0, 101.0])
    fast = ofi.event_bars(ev, {"x": [1, 1, 1]}, pts, px, "1m", pd.Timedelta(0), [1])
    slow = ofi.event_bars(ev, {"x": [1, 1, 1]}, pts, px, "1m", pd.Timedelta("200ms"), [1])
    assert fast["fwd_1"].iloc[0] == pytest.approx(np.log(1.01))
    assert slow["fwd_1"].iloc[0] == pytest.approx(0.0)
    bars = pd.DataFrame({"close": np.arange(1.0, 11.0)})
    assert ofi.bar_bars(bars, "close", "5m", pd.Timedelta("2m"), [1]).attrs["latency_bars"] == 1


# ---------------------------------------------------------------- network: worked examples
@pytest.mark.network
def test_btc_5m_flow_worked_example(tmp_path):
    out = tmp_path / "r.json"
    ofi.main(["bars", "--source", "aperiodic", "--sample", "btc-5m", "--horizons", "1",
              "--json", str(out)])
    r = json.loads(out.read_text())
    c, p = r["contemporaneous"], r["predictive"]["1"]
    assert c["r2"] > 0.25 and p["r2"] < 0.01
    flow = qsio.fetch_aperiodic("flow", sample="btc-5m")
    ohlcv = qsio.fetch_aperiodic("ohlcv", sample="btc-5m")
    d = flow.merge(ohlcv, on="time")
    ratio = (d.taker_buy_volume + d.taker_sell_volume) / d.volume_notional
    assert (ratio - 1).abs().max() < 1e-6  # taker volumes are quote notional (USDT), not BTC
    print(f"BTC 5m May 2025 imbalance: contemporaneous R2 {c['r2']:.4f} (t {c['t']:.1f}), "
          f"next-bar R2 {p['r2']:.4f} (t {p['t']:.2f}), bars {c['n']}; "
          f"taker_buy+taker_sell = volume_notional to {(ratio - 1).abs().max():.1e}")


BINANCE_DAY = "https://data.binance.vision/data/futures/um/daily/aggTrades/BTCUSDT/BTCUSDT-aggTrades-2025-05-01.zip"
BINANCE_KL = "https://data.binance.vision/data/futures/um/daily/klines/BTCUSDT/5m/BTCUSDT-5m-2025-05-01.zip"


def _get(url: str) -> pd.DataFrame:
    import urllib.request
    cache = qsio._CACHE / Path(url).name
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(urllib.request.urlopen(url, timeout=300).read())
    with zipfile.ZipFile(cache) as z:
        return pd.read_csv(io.BytesIO(z.read(z.namelist()[0])))


@pytest.mark.network
def test_binance_full_day_m_flag_tick_rule_and_bvc():
    a = _get(BINANCE_DAY)
    k = _get(BINANCE_KL)
    a["ts"] = pd.to_datetime(a.transact_time, unit="ms", utc=True)
    true = ofi.sign_trades(a, "binance-m", "is_buyer_maker", "price")
    bar = a.ts.dt.floor("5min")
    buy = a.quantity.where(true > 0, 0.0).groupby(bar).sum()
    kb = k.set_index(pd.to_datetime(k.open_time, unit="ms", utc=True)).taker_buy_volume
    rel = ((buy - kb).abs() / kb)
    exact = int((rel < 1e-9).sum())
    # the misses come in boundary pairs: the 2-bar sums agree
    total_rel = abs(buy.sum() - kb.sum()) / kb.sum()
    assert exact / len(kb) > 0.85 and total_rel < 1e-9
    tick = ofi.tick_rule(a.price)
    ok = tick != 0
    acc = float((tick[ok] == true[ok]).mean())
    acc_v = float((a.quantity[ok] * (tick[ok] == true[ok])).sum() / a.quantity[ok].sum())
    m1 = a.ts.dt.floor("1min")
    vol = a.quantity.groupby(m1).sum()
    share = a.quantity.where(true > 0, 0.0).groupby(m1).sum() / vol
    dp = np.log(a.price.groupby(m1).last()).diff()
    bvc = ofi.bvc_buy_fraction(dp, 60)
    v = bvc.notna()
    bvc_sign = float((np.sign(bvc[v] - 0.5) == np.sign(share[v] - 0.5)).mean())
    bvc_mae = float((bvc[v] - share[v]).abs().mean())
    print(f"Binance BTCUSDT perp 2025-05-01: {len(a)} aggTrades; m=false rebuilds kline taker_buy_volume "
          f"exactly on {exact} of {len(kb)} 5m bars (day total to {total_rel:.1e}); tick rule agrees "
          f"with m on {acc:.1%} of trades ({acc_v:.1%} of volume); BVC on 1m bars gets the sign of "
          f"the imbalance right on {bvc_sign:.1%} of {int(v.sum())} bars, mean abs error in buy share "
          f"{bvc_mae:.3f}")


# ---------------------------------------------------------------- input checks (regressions)
def test_negative_latency_and_zero_horizon_rejected(tmp_path):
    p = tmp_path / "t.parquet"
    _impact_market(n_bars=40).to_parquet(p)
    base = ["trades", "--input", str(p), "--time-col", "ts_event", "--side-col", "m", "--side-convention", "binance-m"]
    with pytest.raises(SystemExit, match="look-ahead"):
        ofi.main(base + ["--latency=-30s"])
    with pytest.raises(SystemExit, match="horizons"):
        ofi.main(base + ["--horizons", "0,1"])


def _kline_bars(n=400, seed=1):
    """Binance-kline-shaped bars: open_time in ms, volume and taker_buy_volume only (no sell column)."""
    rng = np.random.default_rng(seed)
    vol = rng.uniform(50, 150, n)
    buy = vol * rng.uniform(0.2, 0.8, n)
    close = 50000 * np.exp(np.cumsum(4e-4 * (2 * buy - vol) / vol + rng.normal(0, 1e-4, n)))
    return pd.DataFrame({"open_time": 1746057600000 + 300000 * np.arange(n), "close": close,
                         "volume": vol, "taker_buy_volume": buy})


def test_bars_mode_kline_columns_interval_and_gaps(tmp_path, capsys):
    """Bars with a missing stretch: no return may span the gap (it is not a one-bar return), the
    interval comes from the data, and taker sell is volume - taker buy when no sell column exists."""
    k = _kline_bars()
    k.loc[200, "close"] = k.loc[200, "close"] * 1.05            # a jump inside a stretch we delete
    gap = k.drop(index=range(195, 205)).reset_index(drop=True)
    p = tmp_path / "k.csv"
    gap.to_csv(p, index=False)
    out = tmp_path / "r.json"
    ofi.main(["bars", "--input", str(p), "--time-col", "open_time", "--horizons", "1",
              "--json", str(out), "--bars-out", str(tmp_path / "b.csv")])
    r = json.loads(out.read_text())
    err = capsys.readouterr().err
    assert r["interval"] == "5m" and r["missing_bars"] == 10 and "volume - taker_buy_volume" in err
    b = pd.read_csv(tmp_path / "b.csv")
    assert len(b) == 400 and b["ret"].iloc[205] != b["ret"].iloc[205]          # NaN after the gap
    assert b["fwd_1"].iloc[194] != b["fwd_1"].iloc[194]                         # NaN before it
    assert r["contemporaneous"]["n"] == 400 - 1 - 10 - 1 and r["side_check"] == "ok"
    with pytest.raises(SystemExit, match="grid"):
        ofi.main(["bars", "--input", str(p), "--time-col", "open_time", "--interval", "1m"])


def test_side_check_needs_significance_and_inputs_are_read_carefully(tmp_path, capsys):
    rng = np.random.default_rng(0)
    t0 = pd.Timestamp("2025-05-01", tz="UTC")
    n = 4000
    noise = pd.DataFrame({"ts": [(t0 + pd.Timedelta(seconds=3 * i)).timestamp() + 0.5 for i in range(n)],
                          "price": 100 * np.exp(np.cumsum(rng.normal(0, 1e-4, n))),
                          "size": rng.uniform(0.1, 1, n), "side": rng.choice(["buy", "sell", "unknown"], n,
                                                                             p=[0.45, 0.45, 0.1])})
    p = tmp_path / "noise.csv"
    noise.to_csv(p, index=False)
    out = tmp_path / "r.json"
    ofi.main(["trades", "--input", str(p), "--time-col", "ts", "--side-convention", "taker",
              "--interval", "1m", "--horizons", "1", "--json", str(out)])
    r = json.loads(out.read_text())
    cap = capsys.readouterr()
    assert abs(r["contemporaneous"]["t"]) < 3 and r["side_check"] == "inconclusive"
    assert "inconclusive" in cap.out and "have side ['unknown']" in cap.err
    ts = ofi.parse_time(pd.Series([1746057600.5], name="ts"))                 # float epoch keeps .5 s
    assert ts.iloc[0] == pd.Timestamp("2025-05-01 00:00:00.5", tz="UTC")
    df = pd.DataFrame({"m": [1.0, 0.0], "price": [1.0, 1.0]})                # m read back as floats
    assert ofi.sign_trades(df, "binance-m", "m", "price").tolist() == [-1.0, 1.0]


def test_overlapping_horizons_use_hansen_hodrick_and_hold_their_size():
    """Bartlett at max(h, 4(n/100)^(2/9)) lags over-rejected for a persistent feature at h = 20."""
    from scipy.signal import lfilter
    rng = np.random.default_rng(0)
    n, h, rho, sims = 2000, 20, 0.95, 200
    rej = {"uniform": 0, "bartlett": 0}
    for _ in range(sims):
        x = lfilter([1.0], [1.0, -rho], rng.standard_normal(n + h + 500))[500:n + 500]
        c = np.r_[0.0, np.cumsum(rng.standard_normal(n + h))]
        fwd = c[np.arange(n) + 1 + h] - c[np.arange(n) + 1]      # overlapping h-bar returns, no signal
        rej["uniform"] += abs(ofi.regress(x, fwd, h - 1, kernel="uniform")["t"]) > 1.96
        rej["bartlett"] += abs(ofi.regress(x, fwd, ofi.newey_west_lags(n, h))["t"]) > 1.96
    u, b = rej["uniform"] / sims, rej["bartlett"] / sims
    print(f"null, h={h}, AR(1) {rho} feature, n {n}, {sims} sims: rejection at 5%: Hansen-Hodrick {u:.1%}, "
          f"Newey-West {ofi.newey_west_lags(n, h)} lags {b:.1%}")
    assert u <= 0.09 and b > u
    bars = pd.DataFrame({"x": rng.standard_normal(500), "ret": rng.standard_normal(500),
                         "fwd_1": rng.standard_normal(500), "fwd_5": rng.standard_normal(500)})
    res = ofi.analyse(bars, "x", [1, 5], drop_empty=False)
    assert res["predictive"]["5"]["hac"] == "uniform, 4 lags" and res["predictive"]["1"]["hac"].startswith("bartlett")


def test_trades_mixing_ms_and_us_epochs_are_refused(tmp_path):
    """Binance spot aggTrades are ms until 2024 and us from 2025: the max decided the unit and the
    2024 rows landed in January 1970."""
    a = pd.read_parquet(AGG).iloc[:200].copy()
    a.loc[100:, "transact_time"] = a.loc[100:, "transact_time"] * 1000
    p = tmp_path / "mixed.csv"
    a.to_csv(p, index=False)
    with pytest.raises(SystemExit, match="2025-01-01"):
        ofi.main(["trades", "--input", str(p), "--time-col", "transact_time", "--side-col",
                  "is_buyer_maker", "--side-convention", "binance-m"])
