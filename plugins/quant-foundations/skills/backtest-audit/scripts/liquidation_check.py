#!/usr/bin/env python3
"""Would the account have been liquidated inside a bar? Tests every bar's LOW (longs) or HIGH
(shorts) against the liquidation price, not just the close.

Model (linear contracts, cross margin on the strategy's capital):
    equity at the start of bar k, after its fill:  E = capital + PnL so far (fill costs included)
    a position q filled at F is liquidated when    E + q (P - F) <= mmr * |q| * P
    long  (q > 0):  P_liq = (q F - E) / (q (1 - mmr))
    short (q < 0):  P_liq = (E + |q| F) / (|q| (1 + mmr))
With mmr = 0 (the default) this finds only bars where the account is wiped out, a lower bound
on liquidations; pass your venue's maintenance margin rate for the tier you trade with --mmr.
Isolated margin: pass the margin allocated to the position as --capital.

Example:
    python liquidation_check.py --input bars.parquet --pos-col target --interval 5m \
        --sizing fixed-notional --capital 10000 --mmr 0.005
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import recompute_pnl as rp


def check(bars: pd.DataFrame, led: pd.DataFrame, capital: float, mmr: float = 0.0) -> dict:
    """First liquidation (if any), whether a close-only check sees it, leverage and distance."""
    if not capital or capital <= 0:
        raise ValueError("liquidation needs --capital (the margin behind the position)")
    if led.attrs.get("inverse"):
        raise ValueError("liquidation_check handles linear contracts only")
    q = led["position"].to_numpy(float)
    F = led["fill_price"].to_numpy(float)
    c = bars["close"].to_numpy(float)
    hi, lo = bars["high"].to_numpy(float), bars["low"].to_numpy(float)
    eq_end = capital + led["net_pnl"].cumsum().to_numpy()
    E = eq_end - q * (c - F) - led["funding"].to_numpy(float)
    held = q != 0
    with np.errstate(divide="ignore", invalid="ignore"):
        p_liq = np.where(q > 0, (q * F - E) / (q * (1 - mmr)),
                         np.where(q < 0, (E - q * F) / (-q * (1 + mmr)), np.nan))
        worst = np.where(q > 0, lo, hi)
        hit = held & np.where(q > 0, worst <= p_liq, worst >= p_liq)
        hit_close = held & np.where(q > 0, c <= p_liq, c >= p_liq)
        lev = np.where(held, np.abs(q) * F / E, 0.0)
        dist = np.where(held, np.abs(worst - p_liq) / F, np.nan)
    hit |= held & (E <= 0)
    out = dict(capital=capital, mmr=mmr, bars_held=int(held.sum()),
               max_leverage=float(np.nanmax(lev)) if held.any() else 0.0,
               min_distance_to_liquidation=float(np.nanmin(dist)) if held.any() else float("nan"),
               liquidated=bool(hit.any()), liquidations=int(hit.sum()),
               close_only_check_sees_it=bool(hit_close.any()))
    if hit.any():
        k = int(np.argmax(hit))
        out.update(first_bar=str(led["time"].iloc[k]), position=float(q[k]),
                   equity_exhausted=bool(E[k] <= 0),
                   liquidation_price=float(p_liq[k]), extreme=float(worst[k]),
                   close=float(c[k]), close_crossed=bool(hit_close[k]),
                   equity_at_bar_start=float(E[k]),
                   pnl_after_reported=float(led["net_pnl"].iloc[k + 1:].sum()))
    return out


def markdown(r: dict) -> str:
    lines = ["# Liquidation check (bar high/low, not just the close)", "",
             f"- Capital {rp.fmt(r['capital'])}, maintenance margin rate {r['mmr']:g}; "
             f"max leverage {rp.fmt(r['max_leverage'])}x over {r['bars_held']} bars held"]
    if r["liquidated"] and r["equity_exhausted"]:
        lines += [f"- **ACCOUNT GONE** by bar {r['first_bar']}: equity {rp.fmt(r['equity_at_bar_start'])} "
                  "at the bar's start (losses and costs used up the capital).",
                  f"- {rp.fmt(r['pnl_after_reported'])} of PnL accrues after that and is fiction."]
    elif r["liquidated"]:
        side = "long" if r["position"] > 0 else "short"
        lines += [f"- **LIQUIDATED** at bar {r['first_bar']}: {side} {r['position']:g}, "
                  f"liquidation price {rp.fmt(r['liquidation_price'])}, bar extreme "
                  f"{rp.fmt(r['extreme'])}, close {rp.fmt(r['close'])}.",
                  "- A close-only check " + ("also sees it." if r["close_crossed"] else
                                             "does NOT see it: the close never crossed, the "
                                             f"{'low' if side == 'long' else 'high'} did."),
                  f"- Every bar after that is fiction: {rp.fmt(r['pnl_after_reported'])} of PnL "
                  "accrues after the account was gone."]
    else:
        lines.append(f"- No liquidation; closest approach {r['min_distance_to_liquidation']:.2%} "
                     "of price from the liquidation price.")
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    rp.add_backtest_args(p)
    p.add_argument("--mmr", type=float, default=0.0,
                   help="maintenance margin rate (decimal) for your venue tier; default 0")
    p.add_argument("--json", help="write the result as JSON here")
    args = p.parse_args(argv)
    bars, target, funding, hs, prov = rp.load_inputs(args)
    if not args.capital:
        raise SystemExit("pass --capital: liquidation depends on the margin behind the position")
    led = rp.ledger_from_args(args, bars, target, funding, hs)
    r = check(bars, led, args.capital, args.mmr)
    print(f"Data: {prov}\n")
    print(markdown(r))
    if args.json:
        Path(args.json).write_text(json.dumps(r, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
