#!/usr/bin/env python3
"""Order-flow imbalance per bar, and whether it explains the bar or predicts the next one.

Three inputs, one report:

  quotes  L1 quotes (bid_px, bid_sz, ask_px, ask_sz), event level
          -> Cont, Kukanov and Stoikov (2014) OFI summed per bar, and OFI / trailing depth
  trades  trades with a side column, event level (you must name the side convention)
          -> signed taker volume, imbalance = net / total, net / trailing volume
  bars    bars with taker buy and taker sell volume (e.g. Aperiodic `flow` + `ohlcv`)

Then two regressions with HAC errors (Newey-West; Hansen-Hodrick for overlapping h > 1):
  contemporaneous  return over the SAME bar on the bar's flow: explains impact, cannot be traded
  predictive       return from (bar close + latency) over the next h bars: the tradable question

Examples
  python3 ofi.py trades --input BTCUSDT-aggTrades.csv --time-col transact_time \
      --side-col is_buyer_maker --side-convention binance-m --interval 1m
  python3 ofi.py quotes --input quotes.parquet --time-col ts_recv --interval 1m --latency 250ms
  python3 ofi.py bars --source aperiodic --sample btc-5m          # free sample, no key

Research only: reads files, prints a report, writes JSON with --json. Places no orders.
"""
from __future__ import annotations

import argparse
import json
import math
import sys

import numpy as np
import pandas as pd

import qsio

CONVENTIONS = ("taker", "binance-m", "okx", "hyperliquid", "maker", "tick", "lee-ready")
_BUY = {"buy", "b", "bid", "+1", "1", "1.0", "long"}
_SELL = {"sell", "s", "ask", "a", "-1", "-1.0", "short"}


# ----------------------------------------------------------------------------- loading
def parse_time(s: pd.Series) -> pd.Series:
    """UTC timestamps from datetimes, ISO strings or epochs (qsio.to_utc: the unit from the
    magnitude, float epochs to the microsecond; mixed units and zero placeholders are refused)."""
    try:
        return qsio.to_utc(s, str(s.name))
    except ValueError as exc:
        raise SystemExit(f"error: {exc}") from None


TIME_COLS = ["ts_recv", "ts_event", "time", "transact_time", "exchange_timestamp", "timestamp", "T"]


def load_events(path: str, time_col: str | None) -> pd.DataFrame:
    """Event data (trades, quotes) may share timestamps, so qsio's unique-time check is skipped;
    the time column must still be non-decreasing. time_col None or 'time' (the default) falls back
    to the first of TIME_COLS present."""
    df = qsio.load_table(path, time_col=None)
    if time_col is None or (time_col == "time" and "time" not in df.columns):
        time_col = pick(df, TIME_COLS, "time")
    if time_col not in df.columns:
        raise SystemExit(f"{path}: no time column '{time_col}' (columns: {list(df.columns)}); "
                         "pass --time-col")
    df["_ts"] = parse_time(df[time_col])
    if not df["_ts"].is_monotonic_increasing:
        raise SystemExit(f"{path}: '{time_col}' is not sorted; sort by it (and by trade id) first")
    return df


def pick(df: pd.DataFrame, names: list[str], what: str) -> str:
    for n in names:
        if n in df.columns:
            return n
    raise SystemExit(f"no {what} column; expected one of {names} (columns: {list(df.columns)})")


# ----------------------------------------------------------------------------- the math
def cks_events(bid_px, bid_sz, ask_px, ask_sz) -> np.ndarray:
    """Cont, Kukanov and Stoikov (2014) eq. (2): the order-flow contribution of each L1 update.

    e_n = 1{Pb_n >= Pb_n-1} qb_n - 1{Pb_n <= Pb_n-1} qb_n-1
          - 1{Pa_n <= Pa_n-1} qa_n + 1{Pa_n >= Pa_n-1} qa_n-1
    The first event has no predecessor and contributes 0.
    """
    pb, qb, pa, qa = (np.asarray(v, dtype="float64") for v in (bid_px, bid_sz, ask_px, ask_sz))
    e = np.zeros(len(pb))
    if len(pb) < 2:
        return e
    e[1:] = ((pb[1:] >= pb[:-1]) * qb[1:] - (pb[1:] <= pb[:-1]) * qb[:-1]
             - (pa[1:] <= pa[:-1]) * qa[1:] + (pa[1:] >= pa[:-1]) * qa[:-1])
    return e


def tick_rule(price) -> np.ndarray:
    """+1 on an uptick, -1 on a downtick, zero ticks take the last non-zero tick; 0 if unknown."""
    p = np.asarray(price, dtype="float64")
    d = np.sign(np.diff(p, prepend=np.nan))
    s = pd.Series(d).replace(0.0, np.nan).ffill().fillna(0.0).to_numpy()
    return s


def lee_ready(trade_ts, price, quote_ts, mid) -> np.ndarray:
    """Lee and Ready (1991): above the prevailing mid is a buy, below a sell, at the mid the tick
    rule. Prevailing = last quote strictly before the trade (no 5-second lag: that corrected NYSE
    quotes recorded ahead of the trades that triggered them, not exchange-stamped crypto data)."""
    p = np.asarray(price, dtype="float64")
    m = asof_before(quote_ts, mid, trade_ts)
    s = np.sign(p - m)
    tr = tick_rule(p)
    s = np.where((s == 0) | np.isnan(s), tr, s)
    return s


def sign_trades(df: pd.DataFrame, convention: str, side_col: str | None, price_col: str,
                quotes: pd.DataFrame | None = None) -> np.ndarray:
    """Taker sign (+1 taker bought, -1 taker sold, 0 unknown) under a named convention."""
    if convention == "tick":
        return tick_rule(df[price_col])
    if convention == "lee-ready":
        if quotes is None:
            raise SystemExit("--side-convention lee-ready needs --quotes (L1 quotes for the mid)")
        return lee_ready(df["_ts"], df[price_col], quotes["_ts"], quotes["_mid"])
    if side_col is None or side_col not in df.columns:
        raise SystemExit(f"--side-convention {convention} needs --side-col (columns: {list(df.columns)})")
    col = df[side_col]
    if convention == "binance-m":
        if not (pd.api.types.is_bool_dtype(col) or set(col.astype(str).str.lower().unique())
                <= {"true", "false", "1", "0", "1.0", "0.0"}):
            raise SystemExit(f"binance-m expects a boolean m / is_buyer_maker column; '{side_col}' "
                             f"has values {col.unique()[:5]}")
        m = col.astype(str).str.lower().isin(["true", "1", "1.0"]).to_numpy()
        return np.where(m, -1.0, 1.0)  # m = true: the buyer was the maker, so the TAKER SOLD
    if pd.api.types.is_bool_dtype(col):
        raise SystemExit(f"'{side_col}' is boolean. If it is Binance's m / isBuyerMaker it is true "
                         "when the taker SOLD: use --side-convention binance-m")
    v = col.astype(str).str.strip().str.lower()
    s = np.where(v.isin(_BUY), 1.0, np.where(v.isin(_SELL), -1.0, 0.0))
    unknown = ~v.isin(_BUY | _SELL)
    if unknown.mean() > 0.5:
        raise SystemExit(f"'{side_col}' values {v.unique()[:6]} are not buy/sell; name the convention")
    if unknown.any():
        print(f"note: {int(unknown.sum())} trades ({unknown.mean():.2%}) have side "
              f"{sorted(v[unknown].unique())[:5]}: counted as neither buy nor sell", file=sys.stderr)
    if convention == "maker":  # the side of the resting order (e.g. Coinbase Exchange matches)
        s = -s
    return s


def bvc_buy_fraction(dp: pd.Series, window: int) -> pd.Series:
    """Bulk volume classification (Easley, Lopez de Prado and O'Hara 2012): buy share of a bar's
    volume = Phi(dP / sigma_dP). Here sigma comes from the trailing `window` bars only (the paper
    uses the whole sample, which looks ahead)."""
    from scipy.stats import norm
    sig = dp.rolling(window, min_periods=max(10, window // 4)).std().shift(1)
    return pd.Series(norm.cdf(dp / sig), index=dp.index)


def _ns(t) -> np.ndarray:
    """Epoch nanoseconds. pandas 3 defaults to microsecond resolution, so never compare raw
    int64 views of two datetime columns without fixing the unit first."""
    return pd.DatetimeIndex(pd.to_datetime(t, utc=True)).as_unit("ns").asi8


def asof_before(ev_ts, ev_val, query_ts) -> np.ndarray:
    """Value of the last event strictly before each query time (NaN if none)."""
    ev, q = _ns(ev_ts), _ns(query_ts)
    i = np.searchsorted(ev, q, side="left") - 1
    vals = np.asarray(ev_val, dtype="float64")
    out = np.where(i >= 0, vals[np.clip(i, 0, None)], np.nan)
    return out


def regress(x, y, maxlags: int, kernel: str = "bartlett") -> dict:
    """OLS y = a + b x with HAC errors: Newey-West (Bartlett) by default; kernel="uniform" is
    Hansen-Hodrick, for h-bar returns that overlap by h-1 bars. Returns slope, t, R2, n, the
    kernel and lags used."""
    import statsmodels.api as sm
    d = pd.DataFrame({"x": np.asarray(x, dtype="float64"), "y": np.asarray(y, dtype="float64")})
    d = d.replace([np.inf, -np.inf], np.nan).dropna()
    if len(d) < 30 or d["x"].std() == 0:
        return {"slope": float("nan"), "t": float("nan"), "r2": float("nan"), "n": int(len(d)),
                "hac": f"{kernel}, {maxlags} lags"}
    ols = sm.OLS(d["y"], sm.add_constant(d["x"]))
    res = ols.fit(cov_type="HAC", cov_kwds={"maxlags": maxlags, "kernel": kernel})
    used = f"{kernel}, {maxlags} lags"
    if not np.isfinite(res.tvalues["x"]) and kernel == "uniform":  # uniform weights can go non-positive
        res = ols.fit(cov_type="HAC", cov_kwds={"maxlags": maxlags})
        used = f"bartlett, {maxlags} lags (uniform was not positive)"
    return {"slope": float(res.params["x"]), "t": float(res.tvalues["x"]),
            "r2": float(res.rsquared), "n": int(len(d)), "hac": used}


def newey_west_lags(n: int, h: int = 1) -> int:
    return max(h, int(math.floor(4 * (n / 100) ** (2 / 9))))


# ----------------------------------------------------------------------------- per-bar frames
def _grid(ts: pd.Series, interval: str) -> pd.DatetimeIndex:
    step = qsio.interval_timedelta(interval)
    return pd.date_range(ts.iloc[0].floor(step), ts.iloc[-1].floor(step), freq=step)


def event_bars(ev: pd.DataFrame, value_cols: dict, price_ts, price, interval: str,
               latency: pd.Timedelta, horizons: list[int]) -> pd.DataFrame:
    """Sum event columns into left-labelled bars; prices at bar start/end and after latency."""
    step = qsio.interval_timedelta(interval)
    grid = _grid(ev["_ts"], interval).as_unit("ns")
    key = ev["_ts"].dt.as_unit("ns").dt.floor(step)
    agg = pd.DataFrame({k: pd.Series(np.asarray(v), index=ev.index).groupby(key).sum()
                        for k, v in value_cols.items()})
    agg["n"] = key.groupby(key).size()
    bars = agg.reindex(grid).fillna({**{k: 0.0 for k in value_cols}, "n": 0})
    bars.index.name = "time"
    known_at = grid + step
    bars["p_start"] = asof_before(price_ts, price, grid)
    bars["p_end"] = asof_before(price_ts, price, known_at)
    bars["ret"] = np.log(bars["p_end"] / bars["p_start"])
    p0 = asof_before(price_ts, price, known_at + latency)
    last = pd.DatetimeIndex(pd.to_datetime(price_ts, utc=True))[-1]
    for h in horizons:
        t1 = known_at + latency + h * step
        p1 = asof_before(price_ts, price, t1)
        r = np.log(p1 / p0)
        bars[f"fwd_{h}"] = np.where(t1 <= last, r, np.nan)
    return bars


def bar_bars(df: pd.DataFrame, price_col: str, interval: str, latency: pd.Timedelta,
             horizons: list[int], time_col: str | None = None) -> pd.DataFrame:
    """Bar inputs: latency is rounded UP to whole bars (a bar's close is the only price we have).
    With time_col, missing bars are put back as empty rows, so no return spans a gap."""
    step = qsio.interval_timedelta(interval)
    lag = int(math.ceil(latency / step)) if latency > pd.Timedelta(0) else 0
    missing = 0
    if time_col is not None and interval != "1mo":       # calendar months are not a fixed step
        t = pd.DatetimeIndex(parse_time(df[time_col]))
        if not (t.is_monotonic_increasing and t.is_unique):
            raise SystemExit(f"bars: '{time_col}' must be sorted and unique; sort and de-duplicate it")
        gaps = pd.Series(t).diff().dropna()
        if ((t - t[0]) % step != pd.Timedelta(0)).any() or (len(gaps) and gaps.mode().iloc[0] != step):
            raise SystemExit(f"bars: '{time_col}' is not on a {interval} grid (most common spacing "
                             f"{gaps.mode().iloc[0] if len(gaps) else 'n/a'}); pass the right --interval")
        grid = pd.date_range(t[0], t[-1], freq=step)
        missing = len(grid) - len(t)
        df = df.set_index(t).reindex(grid).rename_axis(time_col).drop(columns=[time_col]).reset_index()
        if missing:
            print(f"note: {missing} missing {interval} bars put back as empty: returns never span a gap",
                  file=sys.stderr)
    lp = np.log(df[price_col].astype("float64"))
    out = df.copy()
    out["ret"] = lp.diff()
    for h in horizons:
        out[f"fwd_{h}"] = lp.shift(-(lag + h)) - lp.shift(-lag)
    out.attrs["latency_bars"] = lag
    out.attrs["missing_bars"] = missing
    return out


def add_flow_features(bars: pd.DataFrame, buy: str, sell: str, window: int) -> pd.DataFrame:
    b, s = bars[buy].astype("float64"), bars[sell].astype("float64")
    tot = b + s
    bars["net"] = b - s
    bars["imbalance"] = (b - s) / tot.where(tot > 0)
    bars["net_norm"] = (b - s) / tot.rolling(window, min_periods=max(5, window // 4)).mean().shift(1)
    return bars


def infer_interval(t: pd.Series) -> str:
    """The bar size of a bar file: the most common spacing, which must be a known interval."""
    d = parse_time(t).diff().dropna()
    if d.empty:
        raise SystemExit("bars: need at least two bars")
    sec = d.mode().iloc[0].total_seconds()
    for k, v in qsio.INTERVAL_SECONDS.items():
        if v == sec:
            return k
    raise SystemExit(f"bars: spacing {sec:g}s is not a known interval; pass --interval")


# ----------------------------------------------------------------------------- report
def analyse(bars: pd.DataFrame, feature: str, horizons: list[int], drop_empty: bool) -> dict:
    d = bars
    dropped = 0
    if drop_empty and "n" in d.columns:
        dropped = int((d["n"] == 0).sum())
        d = d[d["n"] > 0]
    n = len(d)
    out = {"feature": feature, "bars": int(n), "empty_bars_dropped": dropped}
    out["contemporaneous"] = regress(d[feature], d["ret"], newey_west_lags(n, 1))
    # h = 1: Newey-West. h > 1: the h-bar returns overlap by h-1 bars, and Bartlett weights at h lags
    # under-count that overlap for a persistent feature (too many false rejections, see the tests);
    # Hansen-Hodrick's uniform weights over h-1 lags hold the size, as in signal-evaluation.
    out["predictive"] = {str(h): regress(d[feature], d[f"fwd_{h}"], newey_west_lags(n, 1)) if h == 1 else
                         regress(d[feature], d[f"fwd_{h}"], h - 1, kernel="uniform") for h in horizons}
    c = out["contemporaneous"]
    out["side_check"] = ("inverted?" if (c["slope"] < 0 and c["t"] < -3) else
                         "ok" if (c["slope"] > 0 and c["t"] > 3) else "inconclusive")
    return out


def render(res: dict, provenance: str, mode: str, convention: str | None, latency: str,
           interval: str, latency_bars: int | None) -> str:
    c = res["contemporaneous"]
    lines = [f"# Order-flow imbalance ({mode})", "",
             f"Data: {provenance}. Bars: {interval}, left-labelled; a bar's flow is known at its close."]
    if convention:
        lines.append(f"Side convention: {convention} (+1 = the taker bought).")
    lat = f"{latency}" + (f" (rounded up to {latency_bars} bar(s): bar data)" if latency_bars is not None else "")
    lines += [f"Feature: `{res['feature']}`. Bars used: {res['bars']}"
              + (f" ({res['empty_bars_dropped']} bars with no events dropped)" if res["empty_bars_dropped"] else "")
              + (f" ({res['missing_bars']} missing bars left empty, so no return spans a gap)"
                 if res.get("missing_bars") else "")
              + ".", f"Latency assumed: {lat}.", "",
              "| regression | horizon | slope | t (HAC) | R^2 | n | HAC |", "|---|---|---|---|---|---|---|",
              f"| contemporaneous: same bar's return | 0 | {c['slope']:.4g} | {c['t']:.2f} | {c['r2']:.4f} | "
              f"{c['n']} | {c['hac']} |"]
    for h, r in res["predictive"].items():
        lines.append(f"| predictive: return after close + latency | {h} bar(s) | {r['slope']:.4g} | "
                     f"{r['t']:.2f} | {r['r2']:.4f} | {r['n']} | {r['hac']} |")
    p1 = next(iter(res["predictive"].values()))
    lines += ["", f"Contemporaneous R^2 {c['r2']:.4f} vs predictive R^2 {p1['r2']:.4f} at the first horizon.",
              "The contemporaneous fit measures price impact: the bar's flow and the bar's return are the "
              "same trades, so it is high by construction and cannot be traded. Only the predictive rows "
              "say anything about a signal, and only in sample: test them out of sample before any P&L."]
    if res["side_check"] == "inverted?":
        lines += ["", "WARNING: the price FELL when this convention says takers bought (contemporaneous "
                  "slope negative). The side convention is probably inverted: Binance m / isBuyerMaker = "
                  "true means the taker SOLD; Coinbase match `side` is the maker's side."]
    elif res["side_check"] == "inconclusive":
        lines += ["", "Side check inconclusive: the contemporaneous slope is not significant (|t| <= 3), "
                  "so the impact sign does not verify the side convention here; rebuild a venue aggregate."]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["quotes", "trades", "bars"])
    qsio.add_source_args(ap, default_dataset="flow")
    ap.add_argument("--interval", default=None, choices=sorted(qsio.INTERVAL_SECONDS),
                    help="bar size (default: the sample's, or 1m)")
    ap.add_argument("--side-col", default=None, help="trades: the side column (side, m, is_buyer_maker)")
    ap.add_argument("--side-convention", choices=CONVENTIONS, default=None,
                    help="trades: what the side column means (required; see references/side-conventions.md)")
    ap.add_argument("--price-col", default=None, help="trades: price (default price); bars: close")
    ap.add_argument("--size-col", default=None, help="trades: size in base units (size, quantity, amount, qty)")
    ap.add_argument("--contract-value", type=float, default=1.0,
                    help="trades: multiply size by this (OKX swaps report contracts, not base units)")
    ap.add_argument("--quotes", default=None, help="trades: L1 quotes file for the mid (and for lee-ready)")
    ap.add_argument("--quotes-time-col", default=None, help="time column of --quotes (default: --time-col)")
    ap.add_argument("--buy-col", default="taker_buy_volume", help="bars: taker buy volume column")
    ap.add_argument("--sell-col", default="taker_sell_volume", help="bars: taker sell volume column")
    ap.add_argument("--feature", default=None,
                    help="regressor: quotes ofi|ofi_norm (default ofi_norm); trades/bars imbalance|net|net_norm")
    ap.add_argument("--depth-window", type=int, default=60, help="bars of PAST depth/volume to normalise by")
    ap.add_argument("--latency", default="0s", help="time from bar close to your first possible fill, e.g. 250ms")
    ap.add_argument("--horizons", default="1,2,5", help="predictive horizons in bars")
    ap.add_argument("--keep-empty", action="store_true", help="keep bars with no events in the regressions")
    ap.add_argument("--json", default=None, help="write the result as JSON here")
    ap.add_argument("--bars-out", default=None, help="write the per-bar table (parquet or csv) here")
    args = ap.parse_args(argv)
    horizons = [int(h) for h in args.horizons.split(",") if h.strip()]
    if not horizons or min(horizons) < 1:
        raise SystemExit("--horizons must be whole bars >= 1, e.g. 1,2,5")
    latency = pd.Timedelta(args.latency)
    if latency < pd.Timedelta(0):
        raise SystemExit("--latency must be >= 0: a negative latency starts the 'predictive' return "
                         "before the bar has closed (look-ahead)")
    convention, latency_bars, missing_bars = None, None, 0

    if args.mode == "bars":
        if args.source == "aperiodic":
            flow, prov = qsio.load_from_args(args, dataset="flow")
            ohlcv = qsio.fetch_aperiodic("ohlcv", sample=args.sample)
            df = flow.merge(ohlcv[["time", "close", "volume", "volume_notional"]], on="time", how="inner")
            interval = qsio.FREE_SAMPLES[args.sample]["interval"]
            prov += " + ohlcv close (taker_buy/sell_volume are quote notional, USDT)"
            tcol = "time"
        else:
            df, prov = qsio.load_from_args(args)
            tcol = args.time_col if args.time_col in df.columns else None
            if tcol is None and args.interval is None:
                raise SystemExit(f"bars: no time column '{args.time_col}'; pass --time-col (or --interval)")
            interval = args.interval or infer_interval(df[tcol])
        price_col = args.price_col or "close"
        if (args.sell_col not in df.columns and args.buy_col in df.columns and "volume" in df.columns):
            df[args.sell_col] = df["volume"] - df[args.buy_col]
            print(f"note: no '{args.sell_col}': taker sell = volume - {args.buy_col} (Binance klines). "
                  "Both must be in the same unit", file=sys.stderr)
        for c in (args.buy_col, args.sell_col, price_col):
            pick(df, [c], c)
        bars = bar_bars(df, price_col, interval, latency, horizons, time_col=tcol)
        latency_bars = bars.attrs["latency_bars"]
        missing_bars = bars.attrs["missing_bars"]
        bars = add_flow_features(bars, args.buy_col, args.sell_col, args.depth_window)
        feature = args.feature or "imbalance"
        drop_empty = False
    elif args.mode == "trades":
        if args.source == "aperiodic":
            raise SystemExit("trades mode reads your own file; for Aperiodic raw trades use the "
                             "aperiodic-data skill to download them, then pass --input")
        if not args.input:
            raise SystemExit("pass --input trades.parquet|csv")
        if args.side_convention is None:
            raise SystemExit("name the side convention with --side-convention "
                             f"{'|'.join(CONVENTIONS)} (Binance m/is_buyer_maker: binance-m)")
        convention = args.side_convention
        tr = load_events(args.input, args.time_col)
        price_col = args.price_col or pick(tr, ["price", "p"], "price")
        size_col = args.size_col or pick(tr, ["size", "quantity", "qty", "amount", "q"], "size")
        side_col = args.side_col
        if side_col is None and convention not in ("tick", "lee-ready"):
            side_col = pick(tr, ["side", "m", "is_buyer_maker", "isBuyerMaker", "S"], "side")
        quotes = None
        if args.quotes:
            quotes = load_events(args.quotes, args.quotes_time_col or args.time_col)
            bp = pick(quotes, ["bid_px", "bid_price"], "bid price")
            apx = pick(quotes, ["ask_px", "ask_price"], "ask price")
            qb, qa = quotes[bp].astype("float64"), quotes[apx].astype("float64")
            badq = qb.isna() | qa.isna() | (qb <= 0) | (qb > qa)
            if badq.any():
                print(f"note: dropped {int(badq.sum())} quotes with a missing side or bid > ask", file=sys.stderr)
                quotes = quotes[~badq].reset_index(drop=True)
            quotes["_mid"] = (quotes[bp] + quotes[apx]) / 2
        sign = sign_trades(tr, convention, side_col, price_col, quotes)
        if convention == "okx" and args.contract_value == 1.0:
            print("note: OKX swap sizes are contracts; pass --contract-value (the instrument's ctVal, "
                  "BTC-USDT-SWAP 0.01) or net and net_norm stay in contracts (imbalance is unit-free)",
                  file=sys.stderr)
        size = tr[size_col].astype("float64").to_numpy() * args.contract_value
        interval = args.interval or "1m"
        if quotes is not None:
            pts, pv = quotes["_ts"], quotes["_mid"]
            prov_px = "mid from --quotes"
        else:
            pts, pv = tr["_ts"], tr[price_col]
            prov_px = "last trade price (no quotes given: bid-ask bounce adds noise)"
        bars = event_bars(tr, {"buy": size * (sign > 0), "sell": size * (sign < 0)}, pts, pv,
                          interval, latency, horizons)
        bars = add_flow_features(bars, "buy", "sell", args.depth_window)
        feature = args.feature or "imbalance"
        prov = f"your file {args.input}; returns from {prov_px}"
        drop_empty = not args.keep_empty
    else:  # quotes
        if args.source == "aperiodic" or not args.input:
            raise SystemExit("quotes mode needs event-level L1 quotes: pass --input quotes.parquet "
                             "with bid_px, bid_sz, ask_px, ask_sz (bar-level l1 metrics are not enough)")
        q = load_events(args.input, args.time_col)
        bp = pick(q, ["bid_px", "bid_price"], "bid price")
        bs = pick(q, ["bid_sz", "bid_amount", "bid_size"], "bid size")
        apx = pick(q, ["ask_px", "ask_price"], "ask price")
        az = pick(q, ["ask_sz", "ask_amount", "ask_size"], "ask size")
        bad = q[[bp, bs, apx, az]].isna().any(axis=1) | (q[bp] >= q[apx])
        if bad.any():
            print(f"note: dropped {int(bad.sum())} quotes with a missing side or bid >= ask", file=sys.stderr)
            q = q[~bad].reset_index(drop=True)
        e = cks_events(q[bp], q[bs] * args.contract_value, q[apx], q[az] * args.contract_value)
        depth = (q[bs] + q[az]).to_numpy() * args.contract_value / 2
        mid = (q[bp] + q[apx]) / 2
        interval = args.interval or "1m"
        bars = event_bars(q, {"ofi": e, "_depth_sum": depth}, q["_ts"], mid, interval, latency, horizons)
        avg_depth = (bars["_depth_sum"] / bars["n"].where(bars["n"] > 0))
        past = avg_depth.rolling(args.depth_window, min_periods=max(5, args.depth_window // 4)).mean().shift(1)
        bars["ofi_norm"] = bars["ofi"] / past
        feature = args.feature or "ofi_norm"
        prov = f"your file {args.input}; mid from the same quotes"
        drop_empty = not args.keep_empty

    if feature not in bars.columns:
        raise SystemExit(f"--feature {feature} not available here; choose from "
                         f"{[c for c in ('ofi', 'ofi_norm', 'imbalance', 'net', 'net_norm') if c in bars.columns]}")
    res = analyse(bars, feature, horizons, drop_empty)
    res.update({"mode": args.mode, "interval": interval, "latency": args.latency,
                "latency_bars": latency_bars, "missing_bars": missing_bars, "side_convention": convention,
                "data": prov})
    print(render(res, prov, args.mode, convention, args.latency, interval, latency_bars))
    if args.json:
        with open(args.json, "w") as fh:
            json.dump(res, fh, indent=2, default=float)
    if args.bars_out:
        (bars.to_parquet if args.bars_out.endswith(".parquet") else bars.to_csv)(args.bars_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
