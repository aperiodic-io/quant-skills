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
    "load_table", "to_utc", "fetch_aperiodic", "add_known_at", "add_source_args", "load_from_args",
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


def periods_per_year(interval: str | float, calendar: str = "24/7") -> float:
    """Bars per year. Crypto and perps trade 24/7: 365 days, not 252.

    calendar="24/7" (default): 365 * 86400 / interval seconds.
    calendar="equity": 252 trading days; intraday bars assume a 6.5-hour session.
    Weekly ("1w") and monthly ("1mo") bars are 52 and 12 a year on either calendar.
    """
    if calendar not in ("24/7", "equity"):
        raise ValueError("calendar must be '24/7' or 'equity'")
    if isinstance(interval, str) and interval in _FIXED_PER_YEAR:
        return _FIXED_PER_YEAR[interval]
    sec = interval_timedelta(interval).total_seconds() if isinstance(interval, str) else float(interval)
    if not sec > 0:
        raise ValueError(f"the bar interval must be positive, got {interval!r} seconds")
    if calendar == "24/7":
        return 365 * 86400 / sec
    if sec >= 86400:
        return 252 * 86400 / sec  # n-day bars on a 252-day year
    return 252 * 6.5 * 3600 / sec


def _to_float64(df: pd.DataFrame) -> pd.DataFrame:
    f32 = [c for c in df.columns if str(df[c].dtype) in ("float16", "float32", "Float32")]
    if f32:
        df = df.astype({c: "float64" for c in f32})
    return df


# Epoch integers by magnitude, for timestamps after 1973: seconds ~1.7e9, ms ~1.7e12, us ~1.7e15.
_EPOCH_UNITS = ((1e11, "s"), (1e14, "ms"), (1e17, "us"))


def to_utc(values: pd.Series, name: str = "time") -> pd.Series:
    """Parse a time column to UTC. Strings without an offset are read as UTC.

    Integer or float epochs get their unit from their magnitude (s, ms, us or ns), because
    `pd.to_datetime` reads every number as nanoseconds: Binance's millisecond `T` would land in
    January 1970. A row that does not parse is an error, not a silent NaT."""
    if pd.api.types.is_bool_dtype(values):
        raise ValueError(f"'{name}' is boolean, not a time")
    if pd.api.types.is_numeric_dtype(values):
        mag = float(values.abs().max()) if values.notna().any() else 0.0
        unit = next((u for lim, u in _EPOCH_UNITS if mag < lim), "ns")
        t = pd.to_datetime(values, unit=unit, utc=True)
        print(f"Note: '{name}' holds epoch numbers; read them as {unit} since 1970-01-01 UTC "
              f"(first {t.iloc[0] if len(t) else 'n/a'}).", file=sys.stderr)
    else:
        try:
            t = pd.to_datetime(values, utc=True)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"'{name}' does not parse as a time: {exc}") from exc
    bad = int(t.isna().sum())
    if bad:
        first = int(t.isna().to_numpy().argmax())
        raise ValueError(f"'{name}': {bad} empty or unparseable value(s), the first at row {first}; "
                         "drop or fix them before analysis")
    return t


_PARQUET = {".parquet", ".pq"}
_CSV = {".csv", ".txt"}
_COMPRESSED = {".gz", ".bz2", ".zip", ".xz", ".zst"}


def load_table(path: str | Path, time_col: str = "time",
               keys: tuple[str, ...] | list[str] = ()) -> pd.DataFrame:
    """Read your own Parquet or CSV (also .csv.gz and .tsv). Parses `time_col` to UTC (epoch
    numbers too, see `to_utc`), sorts nothing silently: an unsorted or duplicated time column is
    an error you should see. A time index saved with the Parquet file is turned back into a column.

    keys: for a long table (one row per time and asset), the columns that with `time_col` name a
    row, e.g. ("asset",). Those present in the file make time sorted and unique per key instead
    of over the whole table."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"{path} does not exist")
    suffixes = [x.lower() for x in path.suffixes]
    inner = suffixes[-2] if len(suffixes) > 1 and suffixes[-1] in _COMPRESSED else (suffixes or [""])[-1]
    if inner in _PARQUET:
        df = pd.read_parquet(path)
    elif inner in _CSV:
        df = pd.read_csv(path)
    elif inner == ".tsv":
        df = pd.read_csv(path, sep="\t")
    else:
        raise ValueError(f"{path}: expected .parquet or .csv (or .csv.gz, .tsv)")
    if time_col not in df.columns and time_col in (df.index.names or []):
        df = df.reset_index()
    if time_col in df.columns:
        try:
            t = to_utc(df[time_col], time_col)
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from None
        df[time_col] = t
        by = [k for k in keys if k in df.columns]
        if by:
            dups = int(df.duplicated([time_col, *by]).sum())
            what = f"({time_col}, {', '.join(by)}) rows"
            ok = df.groupby(by, sort=False)[time_col].apply(lambda x: x.is_monotonic_increasing).all()
            where = f" within each {'/'.join(by)}"
        else:
            dups = int(t.duplicated().sum())
            what = f"'{time_col}' values"
            ok, where = t.is_monotonic_increasing, ""
        if dups:  # first: a duplicate is the more specific problem, and it also breaks the order
            raise ValueError(f"{path}: {dups} duplicated {what}; "
                             "de-duplicate deliberately (last update wins?) before analysis")
        if not ok:
            raise ValueError(f"{path}: '{time_col}' is not sorted ascending{where}; "
                             "sort it and check why")
    return _to_float64(df)


def add_known_at(df: pd.DataFrame, interval: str, time_col: str = "time",
                 label: str = "left") -> pd.DataFrame:
    """Add `known_at`: the first moment a bar's values could have been seen.

    label="left" (Aperiodic, Binance klines, most vendors): time is the bar's open, so
    known_at = time + interval. label="right": time is already the close.
    """
    if label not in ("left", "right"):
        raise ValueError("label must be 'left' (time is the bar's open) or 'right' (its close)")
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
        if cache:  # write then rename, so an interrupted fetch never leaves a truncated cache file
            cached.parent.mkdir(parents=True, exist_ok=True)
            tmp = cached.with_name(f".{cached.name}.{os.getpid()}.tmp")
            df.to_parquet(tmp)
            os.replace(tmp, cached)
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
        if getattr(args, "input", None):
            raise SystemExit("pass either --input your_file (your own data) or --source aperiodic "
                             "(the free sample), not both")
        ds = dataset or args.dataset
        if not ds:
            raise SystemExit("--source aperiodic needs --dataset (e.g. ohlcv, flow, funding)")
        df = fetch_aperiodic(ds, sample=args.sample)
        s = FREE_SAMPLES[args.sample]
        return df, (f"Aperiodic {ds}, {s['symbol']} on {s['exchange']}, {s['interval']}, "
                    f"{s['start']} to {s['end']} (free sample)")
    if not args.input:
        raise SystemExit("pass --input your_file.parquet (or --source aperiodic for the free sample)")
    try:
        df = load_table(args.input, time_col=args.time_col)
    except (FileNotFoundError, ValueError) as exc:  # a message to act on, not a traceback
        raise SystemExit(f"error: {exc}") from None
    return df, f"your file {args.input}"
