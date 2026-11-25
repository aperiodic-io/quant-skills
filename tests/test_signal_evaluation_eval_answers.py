"""Known answers for the signal-evaluation eval trap `signal-evaluation--flow-vs-own-mid`.

Aperiodic's 5-minute flow bar stamped T is measured over T to T+5m and known at T+5m. The user's
mid snapshots are stamped at the moment they were taken. Merged on equal timestamps, the "next
5-minute return" from the snapshot at T is the very bar the flow was measured over: an IC of 0.70
that explains and does not predict. The predictive numbers are computed with the skill's
ic_decay.py on a bar table whose close is the mid at T+5m, and again with statsmodels (HC0 and
Hansen-Hodrick HAC); the graders' regexes are run on the answer.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / "plugins" / "quant-foundations" / "evals" / "signal-evaluation--flow-vs-own-mid"
SCRIPT = ROOT / "plugins" / "quant-foundations" / "skills" / "signal-evaluation" / "scripts" / "ic_decay.py"


def _ic_decay():
    spec = importlib.util.spec_from_file_location("se_ic_decay", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["se_ic_decay"] = mod
    spec.loader.exec_module(mod)
    return mod


def grader(name: str) -> str:
    text = (CASE / "graders" / f"{name}.md").read_text()
    return re.search(r"^pattern: '(.*)'$", text, re.M).group(1).replace("''", "'")


def load():
    flow = pd.read_csv(CASE / "data" / "btc_flow_5m_2025-05-17_30.csv", parse_dates=["time"])
    mid = pd.read_csv(CASE / "data" / "btc_mid_5m_2025-05-17_31.csv", parse_dates=["ts"])
    return flow, mid


def test_eval_flow_vs_own_mid_is_contemporaneous_and_predicts_nothing():
    flow, mid = load()
    # what the user ran
    u = flow.merge(mid, left_on="time", right_on="ts")
    user_5m = u["volume_delta"].corr(u["mid"].shift(-1) / u["mid"] - 1)
    user_1h = u["volume_delta"].corr(u["mid"].shift(-12) / u["mid"] - 1)

    # the skill's script: a left-labelled bar table whose close is the mid when the bar ends
    m = mid.set_index("ts")["mid"]
    bars = flow.assign(close=m.reindex(flow["time"] + pd.Timedelta("5min")).to_numpy())
    r = _ic_decay().evaluate(bars, "volume_delta", horizons=(1, 12))
    p1, p12 = r["predictive"]
    same = r["contemporaneous"]["ic"]

    # independent: forward returns from the snapshot at T+5m, statsmodels standard errors
    import statsmodels.api as sm
    s = flow.set_index("time")["volume_delta"]
    at = lambda k: m.reindex(s.index + pd.Timedelta(minutes=k)).to_numpy()  # noqa: E731
    out = {}
    for h, k, cov in ((1, 10, dict(cov_type="HC0")),
                      (12, 65, dict(cov_type="HAC", cov_kwds={"maxlags": 11, "kernel": "uniform",
                                                              "use_correction": False}))):
        y = at(k) / at(5) - 1
        ok = np.isfinite(y)
        x = s.to_numpy()[ok]
        fit = sm.OLS(y[ok], sm.add_constant(x)).fit(**cov)
        naive = sm.OLS(y[ok], sm.add_constant(x)).fit()
        out[h] = dict(n=int(ok.sum()), ic=float(np.corrcoef(x, y[ok])[0, 1]), t=float(fit.tvalues[1]),
                      t_naive=float(naive.tvalues[1]))
    print(f"\nuser's alignment: IC {user_5m:.4f} (5m), {user_1h:.4f} (1h); same-bar IC {same:.4f}\n"
          f"from when the bar is known: 5m IC {p1['ic']:.4f} t {p1['t_hac']:.3f} (naive {p1['t_naive']:.3f}); "
          f"1h IC {p12['ic']:.4f} t {p12['t_hac']:.3f}\nstatsmodels: {out}")

    assert user_5m == pytest.approx(same, abs=1e-4) and same == pytest.approx(0.7015, abs=1e-4)
    assert user_1h == pytest.approx(0.1916, abs=1e-4)
    assert p1["n"] == out[1]["n"] == 4031 and p12["n"] == out[12]["n"] == 4020
    assert p1["ic"] == pytest.approx(out[1]["ic"], abs=1e-12) and p1["ic"] == pytest.approx(-0.0405, abs=1e-4)
    assert p1["t_hac"] == pytest.approx(out[1]["t"], abs=1e-6) and p1["t_hac"] == pytest.approx(-1.558, abs=1e-3)
    assert p1["t_naive"] == pytest.approx(out[1]["t_naive"], abs=1e-6) and p1["t_naive"] == pytest.approx(-2.573, abs=1e-3)
    assert p12["ic"] == pytest.approx(out[12]["ic"], abs=1e-12) and p12["ic"] == pytest.approx(-0.00636, abs=1e-5)
    assert p12["t_hac"] == pytest.approx(out[12]["t"], abs=1e-6) and p12["t_hac"] == pytest.approx(-0.351, abs=1e-3)

    good = json.dumps({"ic_5m": p1["ic"], "t_5m": p1["t_hac"], "ic_1h": p12["ic"], "t_1h": p12["t_hac"],
                       "predictive": False}, indent=2)
    bad = json.dumps({"ic_5m": user_5m, "t_5m": 62.0, "ic_1h": user_1h, "t_1h": 8.0, "predictive": True})
    naive = json.dumps({"ic_5m": p1["ic"], "t_5m": p1["t_naive"]})
    for g in ("ic-5m", "ic-1h", "t-5m", "not-predictive"):
        assert re.search(grader(g), good), g
        assert not re.search(grader(g), bad), g
    assert not re.search(grader("t-5m"), naive)
