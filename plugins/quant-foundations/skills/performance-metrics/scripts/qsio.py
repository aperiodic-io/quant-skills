"""qsio: the one data layer every script in this repository uses.

Canonical copy: tools/shared/qsio.py. `python3 tools/sync_shared.py` copies it into each skill's
scripts/ folder so every plugin folder stays self-contained; tools/check.py fails if a copy drifts.

Two sources, and your own data comes first:

- **Your own data**: `load_table("my_bars.parquet")` reads Parquet or CSV, parses the time column
  to UTC and checks it is sorted and unique. Each skill's SKILL.md lists the columns it needs.
- **Aperiodic** (opt-in, labelled): `fetch_aperiodic(...)` pulls a dataset with the `aperiodic`
  Python client. This repository is published by Aperiodic. Two samples are free with no key and
  no signup (FREE_SAMPLES); anything else uses your own Aperiodic key. Every fetch prints one line
  to stderr saying what came from where. Nothing else in this module touches the network.

Two facts about bar data that the skills depend on:

- **Bars are left-labelled.** A bar stamped 00:00 at 5m holds trades from 00:00 to 00:05, so its
  values are known at 00:05. `add_known_at` adds that column; join and trade on it, never on `time`.
- **Some columns arrive as float32** (volume, notional, funding). Sums and differences of float32
  lose cents on large notionals, so `fetch_aperiodic` and `load_table` cast floats to float64.
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

__all__ = [
    "FREE_SAMPLES", "INTERVAL_SECONDS", "periods_per_year", "interval_timedelta",
    "load_table", "fetch_aperiodic", "add_known_at", "add_source_args", "load_from_args",
]

# The free, no-key slices, as Aperiodic publishes them (aperiodic.io/llms.txt). Every metrics
# dataset is available on each.
FREE_SAMPLES = {
    "btc-5m": {"exchange": "binance-futures", "symbol": "perpetual-BTC-USDT:USDT",
               "interval": "5m", "start": "2025-05-01", "end": "2025-05-31"},
    "nvda-1h": {"exchange": "binance-futures", "symbol": "perpetual-NVDA-USDT:USDT",
                "interval": "1h", "start": "2026-07-01", "end": "2026-07-31"},
}

INTERVAL_SECONDS = {
    "1s": 1, "15s": 15, "30s": 30, "1m": 60, "5m": 300, "15m": 900, "30m": 1800,
    "1h": 3600, "4h": 14400, "8h": 28800, "1d": 86400, "1w": 604800, "1mo": 2629746,
}
# Calendar periods whose count per year does not depend on the market's hours.
_FIXED_PER_YEAR = {"1w": 52.0, "1mo": 12.0}

_DERIVATIVE = {"basis", "funding", "open_interest", "derivative_price"}
_CACHE = Path(os.environ.get("QUANT_SKILLS_CACHE", Path.home() / ".cache" / "quant-skills"))


def interval_timedelta(interval: str) -> timedelta:
    if interval not in INTERVAL_SECONDS:
        raise ValueError(f"unknown interval '{interval}'; one of {sorted(INTERVAL_SECONDS)}")
    return timedelta(seconds=INTERVAL_SECONDS[interval])


def periods_per_year(interval: str, calendar: str = "24/7") -> float:
    """Bars per year. Crypto and perps trade 24/7: 365 days, not 252.

    calendar="24/7" (default): 365 * 86400 / interval seconds.
    calendar="equity": 252 trading days; intraday bars assume a 6.5-hour session.
    Weekly ("1w") and monthly ("1mo") bars are 52 and 12 a year on either calendar.
    """
    if calendar not in ("24/7", "equity"):
        raise ValueError("calendar must be '24/7' or 'equity'")
    if isinstance(interval, str) and interval in _FIXED_PER_YEAR:
        return _FIXED_PER_YEAR[interval]
    sec = INTERVAL_SECONDS[interval] if isinstance(interval, str) else float(interval)
    if calendar == "24/7":
        return 365 * 86400 / sec
    if sec >= 86400:
        return 252 * 86400 / sec  # n-day bars on a 252-day year
    return 252 * 6.5 * 3600 / sec


def _to_float64(df: pd.DataFrame) -> pd.DataFrame:
    f32 = [c for c in df.columns if str(df[c].dtype) in ("float32", "Float32")]
    if f32:
        df = df.astype({c: "float64" for c in f32})
    return df


def load_table(path: str | Path, time_col: str = "time") -> pd.DataFrame:
    """Read your own Parquet or CSV. Parses `time_col` to UTC, sorts nothing silently:
    an unsorted or duplicated time column is an error you should see."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"{path} does not exist")
    if path.suffix == ".parquet":
        df = pd.read_parquet(path)
    elif path.suffix in (".csv", ".txt"):
        df = pd.read_csv(path)
    else:
        raise ValueError(f"{path}: expected .parquet or .csv")
    if time_col in df.columns:
        t = pd.to_datetime(df[time_col], utc=True)
        df[time_col] = t
        if not t.is_monotonic_increasing:
            raise ValueError(f"{path}: '{time_col}' is not sorted ascending; sort it and check why")
        dups = int(t.duplicated().sum())
        if dups:
            raise ValueError(f"{path}: {dups} duplicated '{time_col}' values; "
                             "de-duplicate deliberately (last update wins?) before analysis")
    return _to_float64(df)


def add_known_at(df: pd.DataFrame, interval: str, time_col: str = "time",
                 label: str = "left") -> pd.DataFrame:
    """Add `known_at`: the first moment a bar's values could have been seen.

    label="left" (Aperiodic, Binance klines, most vendors): time is the bar's open, so
    known_at = time + interval. label="right": time is already the close.
    """
    out = df.copy()
    t = pd.to_datetime(out[time_col], utc=True)
    out["known_at"] = t + interval_timedelta(interval) if label == "left" else t
    return out


def _as_date(x: str | date) -> date:
    return x if isinstance(x, date) else datetime.strptime(str(x), "%Y-%m-%d").date()


def _matching_sample(exchange: str, symbol: str, interval: str, start: date, end: date) -> str | None:
    for name, s in FREE_SAMPLES.items():
        if (s["exchange"], s["symbol"], s["interval"]) == (exchange, symbol, interval) \
                and _as_date(s["start"]) <= start and end <= _as_date(s["end"]):
            return name
    return None


def fetch_aperiodic(dataset: str, *, sample: str | None = None, exchange: str | None = None,
                    symbol: str | None = None, interval: str | None = None,
                    start: str | date | None = None, end: str | date | None = None,
                    timestamp: str = "exchange", cache: bool = True) -> pd.DataFrame:
    """Fetch one Aperiodic dataset (opt-in). `sample="btc-5m"` or `"nvda-1h"` needs no key.

    dataset: ohlcv, vwap, twap, flow, trade_size, impact, range, updownticks, run_structure,
    returns, slippage, l1_price, l1_imbalance, l1_liquidity, l2_imbalance, l2_liquidity,
    basis, funding, open_interest, derivative_price (catalog: aperiodic.io/catalog).
    """
    if sample:
        if sample not in FREE_SAMPLES:
            raise ValueError(f"sample must be one of {sorted(FREE_SAMPLES)}")
        s = FREE_SAMPLES[sample]
        exchange, symbol, interval = s["exchange"], s["symbol"], s["interval"]
        start, end = start or s["start"], end or s["end"]
    if not all([exchange, symbol, interval, start, end]):
        raise ValueError("give sample=..., or exchange, symbol, interval, start and end")
    start_d, end_d = _as_date(start), _as_date(end)
    free = _matching_sample(exchange, symbol, interval, start_d, end_d)

    key = f"{dataset}_{exchange}_{symbol.replace(':', '_')}_{interval}_{timestamp}_{start_d}_{end_d}"
    cached = _CACHE / f"{key}.parquet"
    if cache and cached.exists():
        df = pd.read_parquet(cached)
    else:
        try:
            import aperiodic as ap
        except ImportError as exc:  # pragma: no cover - message only
            raise SystemExit('Fetching from Aperiodic needs its client: pip install "aperiodic[pandas]". '
                             "Or pass your own file with --input.") from exc
        kw = dict(timestamp=timestamp, interval=interval, exchange=exchange, symbol=symbol,
                  start_date=start_d, end_date=end_d, show_progress=False, output="pandas")
        if free:
            kw["preview"] = True
        if dataset == "ohlcv":
            df = ap.get_ohlcv(**kw)
        elif dataset == "vwap":
            df = ap.get_vwap(**kw)
        elif dataset == "twap":
            df = ap.get_twap(**kw)
        elif dataset in _DERIVATIVE:
            df = ap.get_derivative_metrics(metric=dataset, **kw)
        else:
            df = ap.get_metrics(metric=dataset, **kw)
        df = pd.DataFrame(df)
        if cache:
            cached.parent.mkdir(parents=True, exist_ok=True)
            df.to_parquet(cached)
    if "time" in df.columns:
        df["time"] = pd.to_datetime(df["time"], utc=True)
        df = df.sort_values("time").reset_index(drop=True)
    df = _to_float64(df)
    note = "free sample, no key" if free else "your Aperiodic key"
    print(f"Data: Aperiodic {dataset}, {exchange} {symbol}, {interval} bars, {start_d} to {end_d} "
          f"({note}). Bars are left-labelled: values are known at time + {interval}. "
          "Source: aperiodic.io", file=sys.stderr)
    return df


def add_source_args(parser, default_dataset: str | None = None) -> None:
    """The standard flags: --input FILE (your own data), or --source aperiodic with a sample."""
    g = parser.add_argument_group("data (your own file, or Aperiodic's free sample)")
    g.add_argument("--input", help="your own Parquet or CSV file")
    g.add_argument("--time-col", default="time", help="name of the time column (default: time)")
    g.add_argument("--source", choices=["file", "aperiodic"], default="file",
                   help="'file' reads --input; 'aperiodic' fetches from Aperiodic (opt-in)")
    g.add_argument("--sample", choices=sorted(FREE_SAMPLES), default="btc-5m",
                   help="free Aperiodic sample, no key (with --source aperiodic)")
    g.add_argument("--dataset", default=default_dataset, help="Aperiodic dataset to fetch")


def load_from_args(args, dataset: str | None = None) -> tuple[pd.DataFrame, str]:
    """Load per the standard flags. Returns (frame, provenance line)."""
    if args.source == "aperiodic":
        ds = dataset or args.dataset
        df = fetch_aperiodic(ds, sample=args.sample)
        s = FREE_SAMPLES[args.sample]
        return df, (f"Aperiodic {ds}, {s['symbol']} on {s['exchange']}, {s['interval']}, "
                    f"{s['start']} to {s['end']} (free sample)")
    if not args.input:
        raise SystemExit("pass --input your_file.parquet (or --source aperiodic for the free sample)")
    return load_table(args.input, time_col=args.time_col), f"your file {args.input}"
