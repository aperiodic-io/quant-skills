"""Known answers for the backtest-audit eval trap `backtest-audit--funding-snipe`.

The user's script shorts at the close of the 5-minute bar stamped 07:55 (15:55, 23:55) to collect
the next settlement and covers one bar later. Aperiodic stamps bars at their open, so that close
is the settlement instant itself: the short opens at 08:00 and is covered at 08:05, and holds no
position at any settlement. The answer is computed with the skill's recompute_pnl.py and
cost_sensitivity.py from the case's own files, and again by counting by hand which settlements
fall inside each holding window; the graders' regexes are run on it.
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
CASE = ROOT / "plugins" / "quant-foundations" / "evals" / "backtest-audit--funding-snipe"
SCRIPTS = ROOT / "plugins" / "quant-foundations" / "skills" / "backtest-audit" / "scripts"
NOTIONAL, FEE_BPS = 100_000, 2.0


def _load(name):
    """Import by path; registering recompute_pnl first is what cost_sensitivity's import finds."""
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


rp, cs = _load("recompute_pnl"), _load("cost_sensitivity")


def grader(name: str) -> str:
    text = (CASE / "graders" / f"{name}.md").read_text()
    return re.search(r"^pattern: '(.*)'$", text, re.M).group(1).replace("''", "'")


def load():
    bars = pd.read_csv(CASE / "data" / "btcusdt_perp_5m_2025-05-01_07.csv")
    fund = pd.read_csv(CASE / "data" / "btcusdt_funding_5m_2025-05-01_07.csv")
    bars["time"] = pd.to_datetime(bars["time"], utc=True)
    fund["time"] = pd.to_datetime(fund["time"], utc=True)
    return bars, fund


def user_entries(bars, fund):
    """The script's rule: bars stamped 07:55, 15:55, 23:55 whose funding estimate is positive."""
    df = bars.merge(fund, on="time")
    t = df["time"]
    sel = (t.dt.minute == 55) & ((t.dt.hour + 1) % 8 == 0) & (df["funding_rate"] > 0)
    sel.iloc[-1] = False  # the script stops one bar before the end
    return df, sel.to_numpy()


def test_eval_funding_snipe_holds_no_settlement():
    bars, fund = load()
    df, sel = user_entries(bars, fund)
    target = np.where(sel, -1.0, 0.0)  # decided at the end of the entry bar; flat again a bar later
    settled = rp.settlements_from_bars(fund, "5m")
    res = {}
    for ex in ("same-close", "next-open"):
        led = rp.ledger(bars, target, interval="5m", execution=ex, sizing="fixed-notional",
                        capital=NOTIONAL, fee_bps=FEE_BPS, funding=settled)
        s = rp.summarize(led, NOTIONAL)
        _, info = cs.cost_curve(bars, target, interval="5m", costs_bps=[0, FEE_BPS], sizing="fixed-notional",
                                capital=NOTIONAL, funding=settled, execution=ex)
        res[ex] = dict(gross=s["total_gross_pnl"], funding=s["total_funding"], fees=s["total_fee"],
                       net=s["total_net_pnl"], held=s["settlements_held"], settlements=s["settlements"],
                       breakeven=info["breakeven_cost_bps_per_side"], turnover=s["total_traded_notional"])

    # independent: true holding windows [close of entry bar, close of the next bar] = [t+5m, t+10m];
    # a settlement S is received only if the short is open at S: entry < S <= exit.
    t_in = df.loc[sel, "time"] + pd.Timedelta("5min")
    t_out = t_in + pd.Timedelta("5min")
    S = settled["settle_ts"]
    held_true = sum(int(((S > a) & (S <= b)).sum()) for a, b in zip(t_in, t_out))
    held_user = sum(int(((S > a - pd.Timedelta("5min")) & (S <= b - pd.Timedelta("5min"))).sum())
                    for a, b in zip(t_in, t_out))  # the script's reading: bars stamped at their close
    entry = df.loc[sel, "close"].to_numpy()
    exit_ = df["close"].shift(-1)[sel].to_numpy()
    price = float((-NOTIONAL * (exit_ / entry - 1)).sum())
    user_funding = float(NOTIONAL * df.loc[sel, "funding_rate"].sum())
    print(f"\n{int(sel.sum())} trades; settlements in range {res['same-close']['settlements']}; held: "
          f"{held_true} (true clock), {held_user} (script's reading)\nprice {price:.2f}; phantom funding "
          f"{user_funding:.2f}\n{res}")

    sc, no = res["same-close"], res["next-open"]
    assert int(sel.sum()) == 11 and sc["settlements"] == 21
    assert held_true == 0 and held_user == 11 and sc["held"] == 0 and no["held"] == 0
    assert sc["funding"] == 0.0 and no["funding"] == 0.0
    assert user_funding == pytest.approx(29.688, abs=1e-3)
    assert sc["gross"] == pytest.approx(price, abs=1e-6) and price == pytest.approx(356.512, abs=1e-3)
    assert sc["net"] == pytest.approx(-83.42, abs=0.01) and no["net"] == pytest.approx(-82.48, abs=0.01)
    assert sc["breakeven"] == pytest.approx(price / sc["turnover"] * 1e4, abs=1e-12)
    assert sc["breakeven"] == pytest.approx(1.6208, abs=1e-4) and no["breakeven"] == pytest.approx(1.6250, abs=1e-4)
    phantom_be = (price + user_funding) / sc["turnover"] * 1e4
    assert phantom_be == pytest.approx(1.7557, abs=1e-4)

    for ex in ("same-close", "next-open"):
        r = res[ex]
        good = json.dumps({"funding_usdt": r["funding"], "settlements_held": r["held"],
                           "net_usdt": round(r["net"], 2), "breakeven_fee_bps_per_side": round(r["breakeven"], 4)},
                          indent=2)
        for g in ("funding-zero", "settlements-held", "net", "breakeven"):
            assert re.search(grader(g), good), (ex, g)
    bad = json.dumps({"funding_usdt": round(user_funding, 2), "settlements_held": held_user,
                      "net_usdt": -53.8, "breakeven_fee_bps_per_side": round(phantom_be, 4)})
    for g in ("funding-zero", "settlements-held", "net", "breakeven"):
        assert not re.search(grader(g), bad), g


def test_eval_funding_snipe_rates_are_the_ones_settled():
    """The script's rates are the right ones (the bar that ends at each settlement); only the
    timing is wrong. A short opened one bar earlier would have received them."""
    bars, fund = load()
    df, sel = user_entries(bars, fund)
    settled = rp.settlements_from_bars(fund, "5m").set_index("settle_ts")["rate"]
    s_times = df.loc[sel, "time"] + pd.Timedelta("5min")
    np.testing.assert_array_equal(settled.reindex(s_times).to_numpy(), df.loc[sel, "funding_rate"].to_numpy())
    early = np.zeros(len(df))
    early[np.flatnonzero(sel) - 1] = -1.0  # decided a bar earlier: open at HH:55, through the settlement
    early[np.flatnonzero(sel)] = -1.0
    led = rp.ledger(bars, early, interval="5m", execution="same-close", sizing="fixed-notional",
                    capital=NOTIONAL, funding=rp.settlements_from_bars(fund, "5m"))
    s = rp.summarize(led, NOTIONAL)
    print(f"\nshort from the close of the HH:50 bar: {s['settlements_held']} settlements held, "
          f"funding {s['total_funding']:.2f}")
    assert s["settlements_held"] == 11
    assert s["total_funding"] == pytest.approx(29.688, rel=0.01)  # paid on qty x mark, not a flat 100k
