#!/usr/bin/env python3
"""Map an Aperiodic frame (metrics bars or a raw table) to this repository's canonical schema.

Offline: reads a Parquet or CSV file you already have (from fetch.py, the SDK, the CLI or the MCP
server's signed URLs) and writes the mapped table. What it does, and why:

- Metrics bars keep `time` (the bar OPEN, UTC; left-labelled) and gain `known_at = time + interval`,
  `venue`, `symbol`, `interval`, `clock`. `volume_notional` becomes `notional`.
- `--clock recv` marks bars fetched with timestamp="true" (receipt-time bars, not exchange time).
- Raw tables: `exchange_timestamp` -> `ts_event`, `local_timestamp` -> `ts_recv`, `id` -> `trade_id`,
  `amount` -> `size`, `bid_price`/`bid_amount` -> `bid_px`/`bid_sz` (same for ask),
  `next_funding_timestamp` -> `next_funding_ts`.
- OKX raw sizes are CONTRACTS. They are multiplied by the contract value (BTC-USDT-SWAP: 0.01 BTC)
  and the contracts are kept in `size_contracts`. Unknown contract: pass --contract-value.
- Hyperliquid's mark, index and funding feeds carry no exchange time; Aperiodic models it and says
  so in `exchange_timestamp_kind`. That becomes the boolean `ts_event_modelled`.
- Every float column becomes float64 (Aperiodic ships volume, notional and funding as float32).

    python3 to_canonical.py --input okx_trades.parquet --kind trades --venue okx-perps \
        --symbol perpetual-BTC-USDT:USDT --out okx_trades_canonical.parquet
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

try:  # the interval table lives in qsio; fall back to a copy so the module also imports alone
    from qsio import INTERVAL_SECONDS
except ImportError:  # pragma: no cover
    INTERVAL_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400,
                        "1d": 86400}

# OKX linear USDT swaps: contract value in base units. Read from OKX's public API on 2026-11-24
# (https://www.okx.com/api/v5/public/instruments?instType=SWAP, field ctVal). Anything else:
# pass --contract-value, or look up ctVal for the instrument and its date (contract values change).
OKX_CONTRACT_VALUE = {
    "perpetual-BTC-USDT:USDT": 0.01,
    "perpetual-ETH-USDT:USDT": 0.1,
    "perpetual-SOL-USDT:USDT": 1.0,
}

RAW_KINDS = {"trades", "quotes", "mark_price", "index_price", "funding_rate"}
RAW_RENAME = {
    "exchange_timestamp": "ts_event", "local_timestamp": "ts_recv", "id": "trade_id",
    "amount": "size", "bid_price": "bid_px", "bid_amount": "bid_sz", "ask_price": "ask_px",
    "ask_amount": "ask_sz", "next_funding_timestamp": "next_funding_ts", "mark_price": "mark",
    "index_price": "index",
}
SIZE_COLS = {"trades": ["size"], "quotes": ["bid_sz", "ask_sz"]}


def to_float64(df: pd.DataFrame) -> pd.DataFrame:
    f32 = [c for c in df.columns if str(df[c].dtype) in ("float32", "Float32")]
    return df.astype({c: "float64" for c in f32}) if f32 else df


def _utc(s: pd.Series) -> pd.Series:
    """Datetimes or strings to UTC; epoch numbers (a CSV export of a timestamp column) by their
    magnitude: s, ms, us (Aperiodic's raw resolution) or ns. pandas alone would read them as ns."""
    if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
        v = float(s.dropna().abs().median()) if s.notna().any() else 0.0
        unit = "ns" if v > 1e17 else "us" if v > 1e14 else "ms" if v > 1e11 else "s"
        return pd.to_datetime(s, unit=unit, utc=True)
    return pd.to_datetime(s, utc=True)


def contract_value(venue: str, symbol: str, override: float | None) -> float | None:
    """Base units per contract, or None when sizes are already in base units."""
    if venue != "okx-perps":
        return None
    parts = symbol.split("-")
    if len(parts) >= 3 and ":" in symbol and symbol.split(":")[1].split("-")[0] == parts[1]:
        raise ValueError(f"{symbol} is an inverse (coin-margined) OKX swap: a contract is a fixed "
                         "USD face value, so base units = contracts x face value / price, not a "
                         "constant. This script converts linear swaps only; convert it yourself.")
    if override is not None:
        return float(override)
    if symbol in OKX_CONTRACT_VALUE:
        return OKX_CONTRACT_VALUE[symbol]
    raise ValueError(f"OKX sizes are contracts and the contract value of {symbol} is not in this "
                     "script's table. Look up ctVal for the instrument and the date "
                     "(OKX /api/v5/public/instruments) and pass --contract-value.")


def map_bars(df: pd.DataFrame, *, venue: str, symbol: str, interval: str,
             clock: str = "exchange") -> pd.DataFrame:
    if "time" not in df.columns:
        raise ValueError("metrics bars need a 'time' column (the bar open)")
    if interval not in INTERVAL_SECONDS:
        raise ValueError(f"unknown interval '{interval}'")
    if clock not in ("exchange", "recv"):
        raise ValueError("clock must be 'exchange' or 'recv' (timestamp='true' bars are 'recv')")
    out = to_float64(df.copy())
    out["time"] = _utc(out["time"])
    out = out.rename(columns={"volume_notional": "notional"})
    # a month is not a fixed step: a 1mo bar is known at the next month's first instant
    out["known_at"] = (out["time"] + pd.DateOffset(months=1) if interval == "1mo"
                       else out["time"] + pd.Timedelta(seconds=INTERVAL_SECONDS[interval]))
    out["venue"], out["symbol"], out["interval"], out["clock"] = venue, symbol, interval, clock
    return out


def map_raw(df: pd.DataFrame, *, kind: str, venue: str, symbol: str,
            contract_value_override: float | None = None) -> pd.DataFrame:
    if kind not in RAW_KINDS:
        raise ValueError(f"kind must be one of {sorted(RAW_KINDS)} for raw tables")
    out = to_float64(df.copy()).rename(columns=RAW_RENAME)
    for c in ("ts_event", "ts_recv", "next_funding_ts"):
        if c in out.columns:
            out[c] = _utc(out[c])
    if "exchange_timestamp_kind" in out.columns:
        out["ts_event_modelled"] = out.pop("exchange_timestamp_kind").astype(str).eq("modelled")
    cv = contract_value(venue, symbol, contract_value_override) if kind in SIZE_COLS else None
    done = [c for c in SIZE_COLS.get(kind, []) if f"{c}_contracts" in df.columns]
    if cv is not None and done:
        raise ValueError(f"the input already has {done[0]}_contracts: it was converted before. "
                         "Converting again would shrink sizes once more; pass the original file.")
    if cv is not None:
        for c in SIZE_COLS[kind]:
            if c in out.columns:
                out[f"{c}_contracts"] = out[c]
                out[c] = out[c] * cv
    out["venue"], out["symbol"] = venue, symbol
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--input", required=True, help="Aperiodic Parquet or CSV file")
    p.add_argument("--kind", required=True,
                   help="'bars' for any metrics dataset, or a raw dataset: " + ", ".join(sorted(RAW_KINDS)))
    p.add_argument("--venue", required=True, choices=["binance-futures", "okx-perps", "hyperliquid-perps"])
    p.add_argument("--symbol", required=True, help="Atlas id, e.g. perpetual-BTC-USDT:USDT")
    p.add_argument("--interval", help="bar interval (bars only), e.g. 5m")
    p.add_argument("--clock", default="exchange", choices=["exchange", "recv"],
                   help="bars fetched with timestamp='true' are 'recv' (receipt-time) bars")
    p.add_argument("--contract-value", type=float, help="OKX: base units per contract")
    p.add_argument("--out", required=True, help="output .parquet or .csv")
    a = p.parse_args(argv)
    path = Path(a.input)
    if not path.exists():
        raise SystemExit(f"{path} does not exist")
    df = pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path)
    try:
        if a.kind == "bars":
            if not a.interval:
                raise SystemExit("--interval is required for bars (e.g. 5m)")
            out = map_bars(df, venue=a.venue, symbol=a.symbol, interval=a.interval, clock=a.clock)
        else:
            out = map_raw(df, kind=a.kind, venue=a.venue, symbol=a.symbol,
                          contract_value_override=a.contract_value)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    (out.to_parquet if a.out.endswith(".parquet") else out.to_csv)(a.out, index=False)
    print(f"Wrote {len(out)} rows to {a.out}: {a.kind} on {a.venue} {a.symbol}"
          + (f", {a.interval} bars left-labelled (known_at = time + {a.interval}), clock={a.clock}"
             if a.kind == "bars" else ""))
    if a.kind in SIZE_COLS and a.venue == "okx-perps":
        print(f"OKX sizes converted from contracts to base units (x{contract_value(a.venue, a.symbol, a.contract_value)}); "
              "contracts kept in *_contracts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
