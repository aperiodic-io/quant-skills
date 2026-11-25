"""Known answers for the performance-metrics eval trap `performance-metrics--gappy-log-cagr`.

A two-year daily return log (2024-01-01 to 2025-12-31) with three stretches missing, 605 rows for
731 days. quantstats 0.0.86 and empyrical 0.7.3 both compute CAGR as total ** (periods / rows),
so the missing days shrink the years and inflate the CAGR; the skill's metrics.py counts rows too
and warns. The right CAGR uses the calendar: computed here with metrics.py on the log reindexed to
every day (0 when the bot was off), by hand from the dates, and with both libraries.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / "plugins" / "quant-foundations" / "evals" / "performance-metrics--gappy-log-cagr"
SCRIPT = ROOT / "plugins" / "quant-foundations" / "skills" / "performance-metrics" / "scripts" / "metrics.py"


def _metrics():
    spec = importlib.util.spec_from_file_location("pm_metrics", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pm_metrics"] = mod
    spec.loader.exec_module(mod)
    return mod


def grader(name: str) -> str:
    text = (CASE / "graders" / f"{name}.md").read_text()
    return re.search(r"^pattern: '(.*)'$", text, re.M).group(1).replace("''", "'")


def load() -> pd.Series:
    d = pd.read_csv(CASE / "data" / "bot_daily_returns.csv", parse_dates=["date"])
    return d.set_index(pd.DatetimeIndex(d["date"], tz="UTC"))["ret"]


def test_eval_gappy_log_cagr_uses_the_calendar():
    m = _metrics()
    r = load()
    full = r.reindex(pd.date_range(r.index[0], r.index[-1], freq="D"))
    missing = full.index[full.isna()]
    runs = [(g.min().date().isoformat(), g.max().date().isoformat())
            for _, g in pd.Series(missing).groupby((pd.Series(missing).diff() != pd.Timedelta("1D")).cumsum())]

    as_logged = m.compute(r.to_numpy(), 365.0, times=r.index, interval_seconds=86400.0)
    calendar = m.compute(full.fillna(0.0).to_numpy(), 365.0, times=full.index, interval_seconds=86400.0)
    total = float((1 + r).prod() - 1)
    by_hand = (1 + total) ** (365 / ((r.index[-1] - r.index[0]).days + 1)) - 1

    import empyrical as ep
    import quantstats as qs
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        qs_rows = qs.stats.cagr(r, periods=365)
        qs_252 = qs.stats.cagr(r)
        qs_nan = qs.stats.cagr(full, periods=365)
        qs_zero = qs.stats.cagr(full.fillna(0.0), periods=365)
        ep_nan = ep.annual_return(full.to_numpy(), annualization=365)
    print(f"\n{len(r)} rows over {len(full)} days; missing {len(missing)} in {runs}\n"
          f"total {total:.4%}; CAGR over the calendar {by_hand:.4%} (metrics.py on the filled log "
          f"{calendar['cagr']:.4%}); as logged: metrics.py {as_logged['cagr']:.4%}, quantstats {qs_rows:.4%} "
          f"(default 252: {qs_252:.4%}); quantstats on NaN-reindexed {qs_nan:.4%}, on zero-filled {qs_zero:.4%}; "
          f"empyrical on NaN-reindexed {ep_nan:.4%}\nmax drawdown {as_logged['max_drawdown']:.4%}; "
          f"warnings: {as_logged['warnings']}")

    assert len(r) == 605 and len(full) == 731 and len(missing) == 126
    assert runs == [("2024-03-11", "2024-04-21"), ("2024-08-05", "2024-09-15"), ("2025-06-02", "2025-07-13")]
    assert any("timestamps span 731.0 days" in w for w in as_logged["warnings"])
    assert total == pytest.approx(0.3285, abs=1e-4)
    assert calendar["cagr"] == pytest.approx(by_hand, abs=1e-12) and qs_zero == pytest.approx(by_hand, abs=1e-12)
    assert by_hand == pytest.approx(ep_nan, abs=1e-12) and by_hand == pytest.approx(0.15238, abs=1e-5)
    assert as_logged["cagr"] == pytest.approx(qs_rows, abs=1e-12) and qs_nan == pytest.approx(qs_rows, abs=1e-12)
    assert qs_rows == pytest.approx(0.18693, abs=1e-5) and qs_252 == pytest.approx(0.12560, abs=1e-5)
    assert as_logged["max_drawdown"] == pytest.approx(calendar["max_drawdown"], abs=1e-12)
    assert as_logged["max_drawdown"] == pytest.approx(-0.19625, abs=1e-5)

    good = json.dumps({"cagr": by_hand, "volatility": calendar["volatility_annual"],
                       "sharpe": calendar["sharpe_annual"], "max_drawdown": calendar["max_drawdown"]}, indent=2)
    assert re.search(grader("cagr"), good) and re.search(grader("max-drawdown"), good)
    for wrong in (qs_rows, qs_252, (1 + total) ** (252 / 731) - 1):
        assert not re.search(grader("cagr"), json.dumps({"cagr": wrong})), wrong
