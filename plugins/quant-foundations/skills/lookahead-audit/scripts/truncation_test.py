#!/usr/bin/env python3
"""Truncation test: a feature computed on data cut at t must equal its full-sample value at t.

Runs your feature function on the full data, then on the data truncated at random cut points, and
compares every value at or before each cut. Any difference means the value at t used data from
after t. It names each leaking column, the first timestamp where it leaked, and the shape of the
leak (whole history changed: a full-sample statistic; only the last rows before the cut: a centred
window, a negative shift, a backward fill).

    python3 truncation_test.py --feature my_features.py:make_features --input bars.parquet
    python3 truncation_test.py --feature pkg.features:build --source aperiodic --sample btc-5m --dataset flow

The function takes the input DataFrame (sorted by time) and returns a DataFrame or Series with one
row per input row (same index). Exit code 1 when any column leaks. Label functions leak by design;
test features, not targets.
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import qsio


def load_function(spec: str):
    """'path/to/file.py:func' or 'package.module:func'."""
    if ":" not in spec:
        raise SystemExit("--feature must look like my_features.py:make_features or pkg.mod:func")
    mod_name, func = spec.rsplit(":", 1)
    if mod_name.endswith(".py") or Path(mod_name).exists():
        path = Path(mod_name).resolve()
        if not path.exists():
            raise SystemExit(f"{path} does not exist")
        sys.path.insert(0, str(path.parent))
        s = importlib.util.spec_from_file_location(path.stem, path)
        mod = importlib.util.module_from_spec(s)
        s.loader.exec_module(mod)
    else:
        mod = importlib.import_module(mod_name)
    if not hasattr(mod, func):
        raise SystemExit(f"{mod_name} has no function '{func}'")
    return getattr(mod, func)


def _as_frame(out, index, times=None) -> pd.DataFrame:
    if isinstance(out, pd.Series):
        out = out.to_frame(out.name if out.name is not None else "feature")
    if not isinstance(out, pd.DataFrame):
        raise SystemExit("the feature function must return a pandas DataFrame or Series")
    if times is not None and len(out) == len(index) and not out.index.equals(index) \
            and out.index.equals(pd.Index(times)):
        out = out.set_axis(index)  # the function did set_index("time"): same rows, same order
    if len(out) != len(index) or not out.index.equals(index):
        raise SystemExit(f"the feature function returned {len(out)} rows for {len(index)} input rows; "
                         "return one row per input row with the input's index (do not dropna inside)")
    return out.select_dtypes(include=[np.number, "bool"]).astype(float)


def _mismatch(a: np.ndarray, b: np.ndarray, tol: float) -> np.ndarray:
    both_nan = np.isnan(a) & np.isnan(b)
    diff = np.abs(a - b)
    return ~both_nan & (np.isnan(a) ^ np.isnan(b) | (diff > tol * np.maximum(1.0, np.abs(b))))


def truncation_test(func, df: pd.DataFrame, *, time_col: str = "time", cuts: int = 20,
                    min_history: int | None = None, tol: float = 1e-12, seed: int = 0) -> dict:
    df = df.reset_index(drop=True)
    n = len(df)
    times = df[time_col] if time_col in df.columns else None
    if times is not None and not pd.Index(times).is_monotonic_increasing:
        raise SystemExit(f"'{time_col}' is not sorted ascending: sort the data by time first, or a cut at "
                         "row k is not a cut at a time")
    full = _as_frame(func(df.copy()), df.index, times)
    again = _as_frame(func(df.copy()), df.index, times)
    if not all((~_mismatch(full[c].to_numpy(), again[c].to_numpy(), tol)).all() for c in full.columns):
        raise SystemExit("the feature function is not deterministic (two runs on the same data differ); "
                         "fix its seed first")
    lo = min_history if min_history is not None else max(10, n // 5)
    if n - 2 <= lo:
        raise SystemExit(f"need more than {lo + 2} rows (have {n}); lower --min-history")
    rng = np.random.default_rng(seed)
    ks = np.unique(np.r_[rng.choice(np.arange(lo, n - 1), size=min(cuts, n - 1 - lo), replace=False), n - 2])
    res = {c: {"cuts_failed": 0, "first_leak_row": None, "max_abs_diff": 0.0, "rows_back": [],
              "share_back": []} for c in full.columns}
    for k in ks:
        part = _as_frame(func(df.iloc[: k + 1].copy()), df.index[: k + 1],
                         None if times is None else times.iloc[: k + 1])
        for c in full.columns:
            if c not in part.columns:
                continue
            a, b = part[c].to_numpy(), full[c].to_numpy()[: k + 1]
            bad = np.flatnonzero(_mismatch(a, b, tol))
            if len(bad):
                r = res[c]
                r["cuts_failed"] += 1
                r["first_leak_row"] = int(bad[0]) if r["first_leak_row"] is None else min(r["first_leak_row"], int(bad[0]))
                d = np.abs(np.nan_to_num(a[bad], nan=0.0) - np.nan_to_num(b[bad], nan=0.0))
                r["max_abs_diff"] = max(r["max_abs_diff"], float(d.max()))
                r["rows_back"].append(int(k - bad[0]))
                r["share_back"].append((k - bad[0]) / max(k, 1))
    times = df[time_col] if time_col in df.columns else pd.Series(df.index)
    out = {"rows": n, "cuts": [int(k) for k in ks], "columns": {}}
    for c, r in res.items():
        leak = r["cuts_failed"] > 0
        if not leak:
            shape = "clean"
        elif np.median(r["share_back"]) > 0.5:
            shape = "the whole history changes: a full-sample statistic (mean/std, scaler, quantile bins, max)"
        else:
            m = max(r["rows_back"]) + 1
            shape = (f"only the last {'row' if m == 1 else f'{m} rows'} before the cut changes: a centred "
                     "window or filter, a negative shift, a backward fill or an interpolation")
        out["columns"][c] = {"leaks": leak, "cuts_failed": r["cuts_failed"], "of_cuts": len(ks),
                             "first_leak_time": None if not leak else str(times.iloc[r["first_leak_row"]]),
                             "max_abs_diff": r["max_abs_diff"], "shape": shape}
    return out


def report(res: dict) -> str:
    lines = ["| column | result | cuts failed | first leaking time | max abs diff | what it looks like |",
             "|---|---|---|---|---|---|"]
    for c, r in res["columns"].items():
        lines.append(f"| {c} | {'LEAK' if r['leaks'] else 'ok'} | {r['cuts_failed']}/{r['of_cuts']} | "
                     f"{r['first_leak_time'] or '-'} | {r['max_abs_diff']:.3g} | {r['shape']} |")
    leaks = [c for c, r in res["columns"].items() if r["leaks"]]
    lines.append("")
    lines.append(f"{len(leaks)} of {len(res['columns'])} columns leak: {leaks}" if leaks else
                 f"No column changed when the data was cut at {len(res['cuts'])} points: no look-ahead found "
                 "by truncation (a pass does not clear joins or execution timing; see SKILL.md).")
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Truncation test for look-ahead in feature functions.")
    qsio.add_source_args(p)
    p.add_argument("--feature", required=True, help="file.py:function or package.module:function")
    p.add_argument("--cuts", type=int, default=20, help="random cut points (default 20)")
    p.add_argument("--min-history", type=int, help="earliest cut row (default: a fifth of the rows)")
    p.add_argument("--tol", type=float, default=1e-12, help="relative tolerance (default 1e-12)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--json", help="write the result as JSON here")
    a = p.parse_args(argv)
    df, prov = qsio.load_from_args(a)
    func = load_function(a.feature)
    res = truncation_test(func, df, time_col=a.time_col, cuts=a.cuts, min_history=a.min_history,
                          tol=a.tol, seed=a.seed)
    print(f"## Truncation test: {a.feature} on {prov}\n\n{report(res)}")
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2))
    return 1 if any(r["leaks"] for r in res["columns"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())
