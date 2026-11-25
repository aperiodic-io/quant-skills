#!/usr/bin/env python3
"""Recompute a backtest's PnL from its target positions, independently of the code that made it.

    positions -> fills -> fees, half spread, slippage -> funding at each settlement -> PnL

Conventions (say them in the report):
- Bars are left-labelled: `time` is the bar's open; the bar is known at time + interval.
- `position[t]` is the TARGET decided with data up to the end of bar t (before any shift).
- Default execution `next-open`: the target decided at the end of bar t fills at the open of
  bar t+1. `--same-bar` fills it at the close of bar t (zero latency; only on request).
  `signal-open` (fills at the open of bar t, before the signal existed) is the look-ahead bug;
  it exists only so the audit can recognise a backtest that did it.
- Costs are charged on traded notional at each fill: fee + half spread + slippage, in bp.
  A per-bar spread column is read from the last completed bar before the fill.
- Funding (perps): at each settlement time s the position held in the bar that ends at s pays
  qty * mark(s) * rate(s); positive rate means longs pay shorts. Fills at the same instant
  come after the settlement.
- Linear contracts: PnL in quote currency. `--inverse`: qty in contracts of `--contract-value`
  quote units, PnL, fees and funding in the base coin.

Example:
    python recompute_pnl.py --input bars.parquet --positions pos.csv --pos-col target \
        --interval 5m --sizing fixed-notional --capital 100000 --fee-bps 5 \
        --spread-col spread_bps --funding settled.csv --json out.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import qsio

EXECUTIONS = ("next-open", "same-close", "signal-open")
SIZINGS = ("units", "fixed-notional", "compound")


# ----------------------------------------------------------------------------- funding helpers
def settlements_from_bars(funding_bars: pd.DataFrame, interval: str, every_hours: int = 8,
                          rate_col: str = "funding_rate", time_col: str = "time",
                          mark: pd.Series | None = None) -> pd.DataFrame:
    """Settled funding rebuilt from a bar series of running estimates.

    The settled rate is the value in the bar that ENDS at the settlement time (bar labelled
    settle - interval), not the bar labelled at it. Settlements every `every_hours` from 00:00 UTC.
    `mark`, if given, is a series aligned with `funding_bars` (end-of-bar snapshot).
    """
    t = pd.to_datetime(funding_bars[time_col], utc=True)
    end = t + qsio.interval_timedelta(interval)
    on = (end.dt.minute == 0) & (end.dt.second == 0) & (end.dt.hour % every_hours == 0)
    out = pd.DataFrame({"settle_ts": end[on].reset_index(drop=True),
                        "rate": funding_bars.loc[on, rate_col].astype(float).to_numpy()})
    if mark is not None:
        out["mark"] = np.asarray(mark, float)[on.to_numpy()]
    out["settle_ts"] = pd.to_datetime(out["settle_ts"], utc=True)
    return out.reset_index(drop=True)


def _match_settlements(known_at: pd.Series, funding: pd.DataFrame, interval: str):
    """Index of the bar that holds the position at each settlement: time < s <= known_at."""
    s = pd.to_datetime(funding["settle_ts"], utc=True).dt.round("1s")
    step = pd.Timedelta(qsio.interval_timedelta(interval))
    ka = pd.to_datetime(known_at, utc=True)
    first, last = ka.iloc[0] - step, ka.iloc[-1]
    inside = (s > first) & (s <= last)
    end = s[inside].dt.ceil(step)
    pos = pd.Index(ka).get_indexer(end)
    return inside, pos


# ----------------------------------------------------------------------------- the ledger
def ledger(bars: pd.DataFrame, target, *, interval: str, execution: str = "next-open",
           sizing: str = "units", capital: float | None = None, fee_bps: float = 0.0,
           half_spread_bps=0.0, slippage_bps: float = 0.0, funding: pd.DataFrame | None = None,
           inverse: bool = False, contract_value: float = 1.0, time_col: str = "time") -> pd.DataFrame:
    """One row per bar: position held in the bar, the fill at its start, costs, funding, PnL.

    target: array-like aligned with `bars`, the position decided at the end of each bar
    (units or contracts for sizing="units"; a weight of capital otherwise). NaN means flat.
    half_spread_bps: a number, or an array aligned with bars (read from the bar before a fill).
    """
    if execution not in EXECUTIONS:
        raise ValueError(f"execution must be one of {EXECUTIONS}")
    if sizing not in SIZINGS:
        raise ValueError(f"sizing must be one of {SIZINGS}")
    if sizing != "units" and not capital:
        raise ValueError(f"sizing '{sizing}' needs --capital (the account size the weights refer to)")
    for col in ("open", "high", "low", "close"):
        if col not in bars.columns:
            raise ValueError(f"bars need a '{col}' column (have {list(bars.columns)})")
    n = len(bars)
    o = bars["open"].to_numpy(float)
    c = bars["close"].to_numpy(float)
    tgt = np.nan_to_num(np.asarray(target, float), nan=0.0)
    if len(tgt) != n:
        raise ValueError(f"target has {len(tgt)} rows, bars have {n}; align them on time first")
    hs = np.broadcast_to(np.asarray(half_spread_bps, float), (n,)).copy()
    hs = np.nan_to_num(hs, nan=0.0)
    hs_prev = np.concatenate([[hs[0]], hs[:-1]])  # spread of the last completed bar before a fill

    # effective target at the START of each bar, and the price it fills at
    eff = np.zeros(n)
    fill_px = o.copy()
    if execution == "signal-open":
        eff[:] = tgt
    else:
        eff[1:] = tgt[:-1]
        if execution == "same-close":
            fill_px[1:] = c[:-1]

    t = pd.to_datetime(bars[time_col], utc=True).reset_index(drop=True)
    known_at = t + qsio.interval_timedelta(interval)
    fund_rate = np.zeros(n)
    is_settle = np.zeros(n, bool)
    fund_px = c.copy()
    n_settle = 0
    if funding is not None and len(funding):
        inside, pos = _match_settlements(known_at, funding, interval)
        if (pos < 0).any():
            missing = int((pos < 0).sum())
            raise ValueError(f"{missing} funding settlement(s) fall in a gap in the bars; fill the gap "
                             "or drop those settlements deliberately")
        rates = funding.loc[inside, "rate"].to_numpy(float)
        np.add.at(fund_rate, pos, rates)
        is_settle[pos] = True
        if "mark" in funding.columns:
            fund_px[pos] = funding.loc[inside, "mark"].to_numpy(float)
        n_settle = int(inside.sum())

    cv = float(contract_value)

    def value_change(q, p0, p1):
        return q * cv * (1.0 / p0 - 1.0 / p1) if inverse else q * (p1 - p0)

    def notional(q, p):
        return abs(q) * cv / p if inverse else abs(q) * p

    rows = np.zeros((n, 9))
    q_prev, w_prev, equity = 0.0, 0.0, float(capital or 0.0)
    for k in range(n):
        F = fill_px[k]
        gap = value_change(q_prev, c[k - 1], F) if k > 0 else 0.0
        if sizing == "units":
            q = eff[k]
        elif eff[k] != w_prev or (k == 0 and eff[k] != 0):
            base = capital if sizing == "fixed-notional" else equity + gap
            q = eff[k] * base * F / cv if inverse else eff[k] * base / F
        else:
            q = q_prev
        traded = notional(q - q_prev, F) if q != q_prev else 0.0
        fee = traded * fee_bps / 1e4
        spr = traded * hs_prev[k] / 1e4
        slip = traded * slippage_bps / 1e4
        gross = gap + value_change(q, F, c[k])
        fund = 0.0
        if is_settle[k] and q != 0.0:
            fund = -(q * cv / fund_px[k] if inverse else q * fund_px[k]) * fund_rate[k]
        net = gross - fee - spr - slip + fund
        equity += net
        rows[k] = (q, q - q_prev, F, traded, gross, fee, spr, slip, fund)
        q_prev, w_prev = q, eff[k]
    out = pd.DataFrame(rows, columns=["position", "fill_qty", "fill_price", "traded_notional",
                                      "gross_pnl", "fee", "spread_cost", "slippage_cost", "funding"])
    out.insert(0, "time", t)
    out["net_pnl"] = out["gross_pnl"] - out["fee"] - out["spread_cost"] - out["slippage_cost"] + out["funding"]
    out["settlement"] = is_settle
    out["funding_rate"] = fund_rate
    out.attrs.update(dict(execution=execution, sizing=sizing, capital=capital, interval=interval,
                          inverse=inverse, n_settlements=n_settle, fee_bps=fee_bps,
                          slippage_bps=slippage_bps))
    return out


def returns(led: pd.DataFrame, col: str = "net_pnl", capital: float | None = None) -> pd.Series:
    """Per-bar returns: PnL over capital (units, fixed notional) or over equity (compound)."""
    cap = capital or led.attrs.get("capital") or _peak_notional(led)
    if led.attrs.get("sizing") == "compound":
        eq = cap + led[col].cumsum()
        prev = eq.shift(1).fillna(cap)
        return led[col] / prev
    return led[col] / cap


def _peak_notional(led: pd.DataFrame) -> float:
    pk = float((led["position"].abs() * led["fill_price"]).max())
    return pk if pk > 0 else 1.0


def sharpe(r: pd.Series, interval: str) -> float:
    sd = float(r.std(ddof=1))
    return float(r.mean() / sd * math.sqrt(qsio.periods_per_year(interval))) if sd > 0 else float("nan")


def summarize(led: pd.DataFrame, capital: float | None = None) -> dict:
    iv = led.attrs["interval"]
    cap = capital or led.attrs.get("capital") or _peak_notional(led)
    tot = {k: float(led[k].sum()) for k in ("gross_pnl", "fee", "spread_cost", "slippage_cost",
                                            "funding", "net_pnl", "traded_notional")}
    r_net, r_gross = returns(led, "net_pnl", cap), returns(led, "gross_pnl", cap)
    eq = cap + led["net_pnl"].cumsum()
    dd = float((eq / eq.cummax() - 1).min()) if len(eq) else 0.0
    turnover = tot["traded_notional"]
    be = (tot["gross_pnl"] + tot["funding"]) / turnover * 1e4 if turnover > 0 else float("nan")
    be_gross = tot["gross_pnl"] / turnover * 1e4 if turnover > 0 else float("nan")
    return dict(
        bars=int(len(led)), fills=int((led["fill_qty"] != 0).sum()),
        settlements=int(led.attrs.get("n_settlements", 0)),
        settlements_held=int((led["settlement"] & (led["position"] != 0)).sum()),
        capital=cap, capital_assumed=not (capital or led.attrs.get("capital")),
        execution=led.attrs["execution"], sizing=led.attrs["sizing"],
        periods_per_year=qsio.periods_per_year(iv),
        **{f"total_{k}": v for k, v in tot.items()},
        total_return_net=float(eq.iloc[-1] / cap - 1) if len(eq) else 0.0,
        sharpe_gross=sharpe(r_gross, iv), sharpe_net=sharpe(r_net, iv),
        max_drawdown_net=dd,
        breakeven_cost_bps_per_side=be, breakeven_cost_bps_per_side_before_funding=be_gross,
    )


# ----------------------------------------------------------------------------- shared CLI
def add_backtest_args(p: argparse.ArgumentParser) -> None:
    qsio.add_source_args(p, default_dataset="ohlcv")
    g = p.add_argument_group("backtest")
    g.add_argument("--interval", required=False, help="bar interval, e.g. 5m, 1h (needed)")
    g.add_argument("--positions", help="file with time + target position column "
                                       "(default: the column is in --input)")
    g.add_argument("--pos-col", default="position",
                   help="target position decided at the END of each bar (default: position)")
    g.add_argument("--positions-are", choices=["targets", "held"], default="targets",
                   help="'targets' (default): decided at the end of bar t. 'held': already the "
                        "position held during bar t (then timing cannot be checked from data)")
    g.add_argument("--sizing", choices=SIZINGS, default="units",
                   help="units (qty or contracts), fixed-notional (weight x capital), compound "
                        "(weight x current equity)")
    g.add_argument("--capital", type=float, help="account size in quote currency (coin if --inverse)")
    g.add_argument("--fee-bps", type=float, default=0.0, help="fee per fill on traded notional, bp")
    g.add_argument("--half-spread-bps", type=float, default=0.0, help="constant half spread, bp")
    g.add_argument("--spread-col", help="per-bar FULL spread in bp (half is charged per fill)")
    g.add_argument("--slippage-bps", type=float, default=0.0, help="slippage per fill, bp")
    g.add_argument("--funding", help="settled funding file: settle_ts, rate [, mark]")
    g.add_argument("--funding-bars", help="bar file of running funding estimates (time, "
                                          "funding_rate); settled = the bar ending at settlement")
    g.add_argument("--settle-every", type=int, default=8,
                   help="hours between settlements for --funding-bars (default 8; check the venue)")
    g.add_argument("--same-bar", action="store_true",
                   help="fill at the signal bar's close (zero latency). Only if asked for")
    g.add_argument("--symbol", help="instrument to recompute when the files hold several symbols")
    g.add_argument("--symbol-col", default="symbol", help="symbol column (default: symbol)")
    g.add_argument("--inverse", action="store_true", help="inverse (coin-margined) contract")
    g.add_argument("--contract-value", type=float, default=1.0, help="quote units per contract")


def _read_any(path: str) -> pd.DataFrame:
    return pd.read_parquet(path) if str(path).endswith(".parquet") else pd.read_csv(path)


def _one_symbol(df: pd.DataFrame, args, what: str) -> pd.DataFrame:
    col = args.symbol_col
    if col not in df.columns or df[col].nunique() <= 1:
        return df
    if not args.symbol:
        raise SystemExit(f"{what} holds {df[col].nunique()} symbols; pass --symbol to recompute one "
                         "(the PnL recomputation is per instrument)")
    return df[df[col] == args.symbol].reset_index(drop=True)


def traded_symbols(args) -> list[str]:
    """Symbols the backtest ever holds (for the survivorship check), from the raw positions file."""
    if args.positions:
        pf = _read_any(args.positions)
        if args.symbol_col in pf.columns:
            return sorted(pf.loc[pf[args.pos_col].fillna(0) != 0, args.symbol_col].astype(str).unique())
    return [args.symbol] if args.symbol else []


def load_inputs(args) -> tuple[pd.DataFrame, np.ndarray, pd.DataFrame | None, np.ndarray, str]:
    """bars, target array, settled funding (or None), half-spread array, provenance."""
    if not args.interval:
        if args.source == "aperiodic":
            args.interval = qsio.FREE_SAMPLES[args.sample]["interval"]
        else:
            raise SystemExit("pass --interval (e.g. 5m); annualisation and funding depend on it")
    tc = args.time_col
    if args.source == "file" and args.input:
        raw = _one_symbol(_read_any(args.input), args, args.input)
        bars = qsio._to_float64(raw.assign(**{tc: pd.to_datetime(raw[tc], utc=True)}))
        if not bars[tc].is_monotonic_increasing or bars[tc].duplicated().any():
            raise SystemExit(f"{args.input}: '{tc}' must be sorted and unique per symbol")
        prov = f"your file {args.input}" + (f", {args.symbol}" if args.symbol else "")
    else:
        bars, prov = qsio.load_from_args(args)
    bars = bars.rename(columns={tc: "time"}) if tc != "time" else bars
    if args.positions:
        pos = _one_symbol(_read_any(args.positions), args, args.positions)
        pos[tc] = pd.to_datetime(pos[tc], utc=True)
        pos = pos.rename(columns={tc: "time"}) if tc != "time" else pos
        if args.pos_col not in pos.columns:
            raise SystemExit(f"{args.positions} has no column '{args.pos_col}'; pass --pos-col")
        bars = bars.drop(columns=[args.pos_col], errors="ignore").merge(
            pos[["time", args.pos_col]], on="time", how="left")
    if args.pos_col not in bars.columns:
        raise SystemExit(f"no position column '{args.pos_col}'; pass --positions FILE or --pos-col")
    target = bars[args.pos_col].to_numpy(float)
    if args.positions_are == "held":
        target = np.concatenate([target[1:], [np.nan]])  # held in t+1 = decided at end of t
    hs = bars[args.spread_col].to_numpy(float) / 2 if args.spread_col else args.half_spread_bps
    funding = None
    if args.funding:
        funding = _one_symbol(_read_any(args.funding), args, args.funding)
        funding["settle_ts"] = pd.to_datetime(funding["settle_ts"], utc=True)
        if "rate" not in funding.columns:
            raise SystemExit(f"{args.funding} needs columns settle_ts, rate [, mark]")
    elif args.funding_bars:
        fb = qsio.load_table(args.funding_bars, time_col=tc).rename(columns={tc: "time"})
        funding = settlements_from_bars(fb, args.interval, args.settle_every)
    return bars.reset_index(drop=True), target, funding, hs, prov


def ledger_from_args(args, bars, target, funding, hs, execution=None) -> pd.DataFrame:
    ex = execution or ("same-close" if args.same_bar else "next-open")
    return ledger(bars, target, interval=args.interval, execution=ex, sizing=args.sizing,
                  capital=args.capital, fee_bps=args.fee_bps, half_spread_bps=hs,
                  slippage_bps=args.slippage_bps, funding=funding, inverse=args.inverse,
                  contract_value=args.contract_value)


def fmt(x, nd=2) -> str:
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return "n/a"
    return f"{x:,.{nd}f}" if isinstance(x, float) else str(x)


def markdown(s: dict, prov: str) -> str:
    ccy = "coin" if s.get("inverse") else "quote"
    lines = [
        f"# PnL recomputation ({s['execution']} fills, {s['sizing']} sizing)", "",
        f"Data: {prov}. Bars left-labelled; targets decided at bar end.", "",
        f"| gross | fees | spread | slippage | funding | net ({ccy}) |", "|---|---|---|---|---|---|",
        f"| {fmt(s['total_gross_pnl'])} | {fmt(-s['total_fee'])} | {fmt(-s['total_spread_cost'])} | "
        f"{fmt(-s['total_slippage_cost'])} | {fmt(s['total_funding'])} | {fmt(s['total_net_pnl'])} |", "",
        f"- Fills: {s['fills']}; traded notional {fmt(s['total_traded_notional'])}; "
        f"settlements held: {s['settlements_held']} of {s['settlements']} in range",
        f"- Sharpe gross {fmt(s['sharpe_gross'])}, net {fmt(s['sharpe_net'])} "
        f"(annualised with {s['periods_per_year']:,.0f} bars a year, 365-day year)",
        f"- Break-even cost: {fmt(s['breakeven_cost_bps_per_side'])} bp per side of traded notional "
        f"(gross PnL plus funding over turnover); {fmt(2 * s['breakeven_cost_bps_per_side'])} bp a round trip",
        f"- Capital {fmt(s['capital'])}" + (" (assumed: peak notional; pass --capital)" if s["capital_assumed"] else ""),
    ]
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    add_backtest_args(p)
    p.add_argument("--json", help="write the summary as JSON here")
    p.add_argument("--ledger", help="write the per-bar ledger (CSV) here")
    args = p.parse_args(argv)
    bars, target, funding, hs, prov = load_inputs(args)
    led = ledger_from_args(args, bars, target, funding, hs)
    s = summarize(led, args.capital)
    s["inverse"] = args.inverse
    print(markdown(s, prov))
    if args.json:
        Path(args.json).write_text(json.dumps(s, indent=2, default=str))
    if args.ledger:
        led.to_csv(args.ledger, index=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
