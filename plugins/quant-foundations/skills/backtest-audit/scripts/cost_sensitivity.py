#!/usr/bin/env python3
"""Net PnL and Sharpe as a function of the all-in cost per side, and the break-even cost.

All-in cost = fee + half spread + slippage, in bp of traded notional, charged at every fill.
Break-even cost per side c* solves net(c*) = 0:

    c* = (gross PnL + funding) / traded notional * 1e4   (bp per side; a round trip costs 2 c*)

The curve is exact for units and fixed-notional sizing (net is linear in c). For compound
sizing the script re-runs the ledger at each cost, so sizes respond to the losses.

Example:
    python cost_sensitivity.py --input bars.parquet --pos-col target --interval 5m \
        --sizing fixed-notional --capital 1 --funding settled.csv --costs 0,1,2,5,10
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import recompute_pnl as rp


def cost_curve(bars: pd.DataFrame, target, *, interval: str, costs_bps, sizing: str = "units",
               capital: float | None = None, funding: pd.DataFrame | None = None,
               execution: str = "next-open", inverse: bool = False,
               contract_value: float = 1.0) -> tuple[pd.DataFrame, dict]:
    """One row per all-in cost per side: net PnL, net Sharpe, net total return."""
    base = rp.ledger(bars, target, interval=interval, execution=execution, sizing=sizing,
                     capital=capital, funding=funding, inverse=inverse,
                     contract_value=contract_value)
    cap = capital or rp._peak_notional(base)
    gross, fund = float(base["gross_pnl"].sum()), float(base["funding"].sum())
    turnover = float(base["traded_notional"].sum())
    rows = []
    for c in costs_bps:
        if sizing == "compound":
            led = rp.ledger(bars, target, interval=interval, execution=execution, sizing=sizing,
                            capital=capital, fee_bps=c, funding=funding, inverse=inverse,
                            contract_value=contract_value)
        else:
            led = base.copy()
            led["fee"] = led["traded_notional"] * c / 1e4
            led["net_pnl"] = led["gross_pnl"] - led["fee"] + led["funding"]
        r = rp.returns(led, "net_pnl", cap)
        rows.append(dict(cost_bps_per_side=float(c), net_pnl=float(led["net_pnl"].sum()),
                         total_return=float(led["net_pnl"].sum() / cap) if sizing != "compound"
                         else float((1 + r).prod() - 1),
                         sharpe_net=rp.sharpe(r, interval)))
    be = (gross + fund) / turnover * 1e4 if turnover > 0 else float("nan")
    be_gross = gross / turnover * 1e4 if turnover > 0 else float("nan")
    info = dict(gross_pnl=gross, funding=fund, traded_notional=turnover, capital=cap,
                breakeven_cost_bps_per_side=be, breakeven_cost_bps_per_side_before_funding=be_gross,
                breakeven_cost_bps_round_trip=2 * be if not math.isnan(be) else be)
    return pd.DataFrame(rows), info


def markdown(curve: pd.DataFrame, info: dict) -> str:
    out = ["# Cost sensitivity", "",
           f"Break-even all-in cost: **{rp.fmt(info['breakeven_cost_bps_per_side'])} bp per side** "
           f"({rp.fmt(info['breakeven_cost_bps_round_trip'])} bp a round trip; "
           f"{rp.fmt(info['breakeven_cost_bps_per_side_before_funding'])} bp before funding). "
           "Any venue fee plus half spread plus slippage above this loses money.", "",
           "| cost bp/side | net PnL | total return | Sharpe (net) |", "|---|---|---|---|"]
    for _, r in curve.iterrows():
        out.append(f"| {r.cost_bps_per_side:g} | {rp.fmt(r.net_pnl)} | {r.total_return:.2%} | "
                   f"{rp.fmt(r.sharpe_net)} |")
    return "\n".join(out)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    rp.add_backtest_args(p)
    p.add_argument("--costs", default="0,0.5,1,2,3,5,7.5,10",
                   help="comma-separated all-in costs per side in bp")
    p.add_argument("--json", help="write the curve and break-even as JSON here")
    args = p.parse_args(argv)
    bars, target, funding, _, prov = rp.load_inputs(args)
    costs = [float(x) for x in args.costs.split(",")]
    try:
        curve, info = cost_curve(bars, target, interval=args.interval, costs_bps=costs,
                                 sizing=args.sizing, capital=args.capital, funding=funding,
                                 execution="same-close" if args.same_bar else "next-open",
                                 inverse=args.inverse, contract_value=args.contract_value)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(f"Data: {prov}\n")
    print(markdown(curve, info))
    if args.json:
        Path(args.json).write_text(json.dumps(dict(info=info, curve=curve.to_dict("records")),
                                              indent=2, default=float))
    return 0


if __name__ == "__main__":
    sys.exit(main())
