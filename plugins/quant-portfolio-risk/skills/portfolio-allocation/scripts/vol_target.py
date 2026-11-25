#!/usr/bin/env python3
"""Volatility targeting with past-only estimates.

  sigma_t   = sqrt(EWMA of r^2 over bars up to t-1)          (zero-mean, RiskMetrics style)
  w_t       = min(target_per_bar / sigma_t, max_leverage)     target_per_bar = target / sqrt(periods a year)
  r_scaled  = w_t * r_t - cost * |w_t - w_t-1|                 w_t is set at the close of bar t-1

Bar t's return never enters its own weight. Periods a year come from the bar size on a 365-day
calendar (qsio.periods_per_year); --calendar equity for session-traded assets.

Examples
  python3 vol_target.py --input bars.parquet --interval 1h --target 0.20
  python3 vol_target.py --input returns.csv --ret-col ret --interval 1d --target 0.15 --halflife 30d
  python3 vol_target.py --source aperiodic --sample btc-5m --target 0.20      # free sample, no key

Research only: prints a report, writes JSON with --json. Places no orders.
"""
from __future__ import annotations

import argparse
import json
import sys

import numpy as np
import pandas as pd

import qsio


def halflife_bars(halflife: str, interval: str) -> float:
    return pd.Timedelta(halflife) / qsio.interval_timedelta(interval)


def ewma_sigma(r: pd.Series, hl_bars: float, same_bar: bool = False) -> pd.Series:
    """Per-bar volatility from r^2 with an exponential half-life. same_bar=True includes r_t in
    sigma_t (look-ahead; only for showing what that mistake does)."""
    var = (r ** 2).ewm(halflife=hl_bars, adjust=True, min_periods=1).mean()
    return np.sqrt(var if same_bar else var.shift(1))


def target_weights(r: pd.Series, target: float, ppy: float, hl_bars: float, cap: float,
                   band: float = 0.0, warmup: int | None = None, same_bar: bool = False) -> pd.Series:
    sig = ewma_sigma(r, hl_bars, same_bar)
    w = (target / np.sqrt(ppy)) / sig
    w = w.clip(upper=cap)
    warm = int(np.ceil(hl_bars)) if warmup is None else warmup
    w.iloc[:warm] = np.nan
    if band > 0:
        vals, prev = w.to_numpy().copy(), np.nan
        for i, v in enumerate(vals):
            if np.isnan(v):
                continue
            if not np.isnan(prev) and abs(v - prev) / prev < band:
                vals[i] = prev
            prev = vals[i]
        w = pd.Series(vals, index=w.index)
    return w


def run(r: pd.Series, target: float, ppy: float, hl_bars: float, cap: float, band: float,
        cost_bps: float, warmup: int | None = None, same_bar: bool = False) -> dict:
    w = target_weights(r, target, ppy, hl_bars, cap, band, warmup, same_bar)
    turn = w.diff().abs().fillna(0.0)
    scaled = (w * r - turn * cost_bps / 1e4).dropna()
    rr = r.loc[scaled.index]
    ww = w.loc[scaled.index]
    ann_vol = float(scaled.std(ddof=1) * np.sqrt(ppy))
    mu = float(scaled.mean() * ppy)
    return {
        "bars": int(len(scaled)),
        "realised_vol": ann_vol, "target": target, "ratio": ann_vol / target,
        "underlying_vol": float(rr.std(ddof=1) * np.sqrt(ppy)),
        "ann_return": mu, "sharpe": mu / ann_vol if ann_vol else float("nan"),
        "mean_leverage": float(ww.mean()), "max_leverage": float(ww.max()),
        "share_at_cap": float((ww >= cap - 1e-12).mean()),
        "turnover_per_year": float(turn.loc[scaled.index].sum() / len(scaled) * ppy),
        "cost_drag_per_year": float(turn.loc[scaled.index].sum() * cost_bps / 1e4 / len(scaled) * ppy),
        "worst_bar_scaled": float(scaled.min()),
        "worst_bar_underlying_at_cap": float(rr.min() * cap),
        "weights": w,
        "scaled": scaled,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    qsio.add_source_args(ap, default_dataset="ohlcv")
    ap.add_argument("--interval", choices=sorted(qsio.INTERVAL_SECONDS), default=None,
                    help="bar size (default: the sample's)")
    ap.add_argument("--calendar", choices=["24/7", "equity"], default="24/7")
    ap.add_argument("--price-col", default="close")
    ap.add_argument("--ret-col", default=None, help="use this column of simple returns instead of prices")
    ap.add_argument("--target", type=float, required=True, help="annualised volatility target, decimal (0.20)")
    ap.add_argument("--halflife", default="7d", help="EWMA half-life as a duration (default 7d)")
    ap.add_argument("--max-leverage", type=float, default=2.0, help="cap on the weight (default 2)")
    ap.add_argument("--band", type=float, default=0.0, help="skip rebalances smaller than this relative change")
    ap.add_argument("--cost-bps", type=float, default=0.0, help="cost per unit of turnover, bps")
    ap.add_argument("--show-lookahead", action="store_true",
                    help="also print what a same-bar estimator (look-ahead) would have reported")
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)

    df, prov = qsio.load_from_args(args, dataset="ohlcv")
    interval = args.interval or (qsio.FREE_SAMPLES[args.sample]["interval"] if args.source == "aperiodic" else None)
    if interval is None:
        raise SystemExit("pass --interval (e.g. 1h): needed to annualise")
    if args.ret_col:
        r = df.set_index(args.time_col)[args.ret_col].astype("float64")
    else:
        if args.price_col not in df.columns:
            raise SystemExit(f"no '{args.price_col}' column; pass --price-col or --ret-col")
        r = df.set_index(args.time_col)[args.price_col].astype("float64").pct_change(fill_method=None).iloc[1:]
    if r.isna().any():
        raise SystemExit(f"{int(r.isna().sum())} missing returns: fill gaps deliberately (or drop) first")
    ppy = qsio.periods_per_year(interval, args.calendar)
    hl = halflife_bars(args.halflife, interval)
    res = run(r, args.target, ppy, hl, args.max_leverage, args.band, args.cost_bps)
    lines = [f"# Volatility targeting ({interval} bars, target {args.target:.1%})", "",
             f"Data: {prov}. {len(r)} returns; {res['bars']} after a warm-up of one half-life.",
             f"Estimator: EWMA of squared returns, half-life {args.halflife} ({hl:,.0f} bars), from bars up "
             f"to t-1 only. Annualised with {ppy:,.0f} periods a year ({args.calendar}).", "",
             "| | value |", "|---|---|",
             f"| realised vol of the targeted series | {res['realised_vol']:.2%} ({res['ratio']:.2f}x target) |",
             f"| realised vol of the underlying | {res['underlying_vol']:.2%} |",
             f"| mean / max leverage | {res['mean_leverage']:.2f} / {res['max_leverage']:.2f} (cap {args.max_leverage:g}) |",
             f"| share of bars at the cap | {res['share_at_cap']:.1%} |",
             f"| turnover a year | {res['turnover_per_year']:.1f}x |",
             f"| cost drag a year | {res['cost_drag_per_year']:.2%} at {args.cost_bps:g} bps |",
             f"| worst bar, targeted | {res['worst_bar_scaled']:.2%} |",
             f"| worst underlying bar x cap | {res['worst_bar_underlying_at_cap']:.2%} |"]
    if res["worst_bar_underlying_at_cap"] < -0.5:
        lines.append("\nWARNING: held at the cap, the worst bar in the sample would have lost more than half "
                     "of the equity. A perp at that leverage is liquidated before that: check the "
                     "liquidation price and lower the cap.")
    if args.show_lookahead:
        la = run(r, args.target, ppy, hl, args.max_leverage, args.band, args.cost_bps, same_bar=True)
        lines += ["", f"Look-ahead (sigma_t includes r_t; never use): realised vol {la['realised_vol']:.2%}, "
                  f"Sharpe {la['sharpe']:.2f}, worst bar {la['worst_bar_scaled']:.2%}; past-only: Sharpe "
                  f"{res['sharpe']:.2f}, worst bar {res['worst_bar_scaled']:.2%}."]
        res["lookahead"] = {k: v for k, v in la.items() if k not in ("weights", "scaled")}
    lines.append("\nHand the targeted return series to performance-metrics for Sharpe and drawdowns.")
    print("\n".join(lines))
    if args.json:
        out = {k: v for k, v in res.items() if k not in ("weights", "scaled")}
        out.update({"data": prov, "interval": interval, "periods_per_year": ppy, "halflife": args.halflife})
        with open(args.json, "w") as fh:
            json.dump(out, fh, indent=2, default=float)
    return 0


if __name__ == "__main__":
    sys.exit(main())
