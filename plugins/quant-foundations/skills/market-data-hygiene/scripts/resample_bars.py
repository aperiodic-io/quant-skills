#!/usr/bin/env python3
"""Resample left-labelled bars to a coarser interval, the way the venue would have built them.

open = first, high = max, low = min, close = last; volume, notional and counts are summed; VWAP is
sum(notional) / sum(volume); snapshot columns (mark, index, funding, open interest) take the last
value. Output stays left-labelled (time = bucket open; known at time + new interval). Buckets
missing any source bar are dropped and counted, never filled. Weeks start Monday 00:00 UTC.

    python3 resample_bars.py --input bars_5m.parquet --from 5m --to 1h --out bars_1h.parquet
    python3 resample_bars.py --input dp_5m.parquet --from 5m --to 1h --last mark_price index_price --out dp_1h.parquet
    python3 resample_bars.py --source aperiodic --sample btc-5m --dataset ohlcv --from 5m --to 1h --out btc_1h.parquet
"""
from __future__ import annotations

import argparse
import sys

import pandas as pd

import qsio

SUM = {"volume", "notional", "volume_notional", "n_trades", "taker_buy_volume", "taker_sell_volume",
       "taker_buy_count", "taker_sell_count", "volume_delta", "volume_delta_notional"}
FIRST, MAX, MIN, LAST = {"open"}, {"high"}, {"low"}, {"close"}
SKIP = {"vwap", "known_at", "interval"}  # rebuilt, not aggregated
KEYS = {"venue", "symbol", "clock"}


def resample_bars(df: pd.DataFrame, src: str, dst: str, *, time_col: str = "time",
                  last: tuple[str, ...] = (), sums: tuple[str, ...] = (), means: tuple[str, ...] = (),
                  keep_partial: bool = False) -> tuple[pd.DataFrame, int]:
    """Return (resampled bars, number of incomplete buckets dropped)."""
    s, d = qsio.INTERVAL_SECONDS[src], qsio.INTERVAL_SECONDS[dst]
    if d <= s or d % s:
        raise ValueError(f"--to {dst} must be a whole multiple of --from {src}")
    rules = {}
    for c in df.columns:
        if c == time_col or c in SKIP:
            continue
        if c in last or c in LAST:
            rules[c] = "last"
        elif c in sums or c in SUM:
            rules[c] = "sum"
        elif c in means:
            rules[c] = "mean"
        elif c in FIRST | MAX | MIN | KEYS:
            rules[c] = "first" if c in FIRST | KEYS else "max" if c in MAX else "min"
        else:
            raise ValueError(f"no rule for column '{c}': say how to aggregate it with --last (snapshots: "
                             f"mark, index, funding, open interest), --sum (flows, counts) or --mean")
    t = pd.to_datetime(df[time_col], utc=True)
    if dst == "1w":
        bucket = (t - pd.to_timedelta(t.dt.day_of_week, unit="D")).dt.floor("D")  # Monday 00:00 UTC
    else:
        bucket = t.dt.floor(qsio.interval_timedelta(dst))
    g = df.assign(**{time_col: bucket}).groupby(time_col, sort=True)
    out = g.agg(rules)
    n = g.size()
    full = n == d // s
    dropped = int((~full).sum())
    if not keep_partial:
        out = out[full]
    if {"notional", "volume"} <= set(out.columns):
        out["vwap"] = out["notional"] / out["volume"]
    elif {"volume_notional", "volume"} <= set(out.columns):
        out["vwap"] = out["volume_notional"] / out["volume"]
    return out.reset_index(), dropped


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Resample left-labelled bars.")
    qsio.add_source_args(p, default_dataset="ohlcv")
    p.add_argument("--from", dest="src", required=True, help="source interval, e.g. 5m")
    p.add_argument("--to", dest="dst", required=True, help="target interval, e.g. 1h")
    p.add_argument("--last", nargs="*", default=[], help="snapshot columns: take the last value")
    p.add_argument("--sum", nargs="*", default=[], help="extra columns to sum")
    p.add_argument("--mean", nargs="*", default=[], help="columns to average")
    p.add_argument("--keep-partial", action="store_true", help="keep buckets missing source bars")
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    df, prov = qsio.load_from_args(a)
    try:
        out, dropped = resample_bars(df, a.src, a.dst, time_col=a.time_col, last=tuple(a.last),
                                     sums=tuple(a.sum), means=tuple(a.mean), keep_partial=a.keep_partial)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    (out.to_parquet if a.out.endswith(".parquet") else out.to_csv)(a.out, index=False)
    print(f"Resampled {prov}: {len(df)} {a.src} bars to {len(out)} {a.dst} bars, left-labelled "
          f"(known at time + {a.dst}). {dropped} incomplete buckets "
          f"{'kept' if a.keep_partial else 'dropped'}. Wrote {a.out}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
