"""The eval traps of order-flow-imbalance: their expected answers, computed twice.

Each test reads the case's own data (a CSV in the case folder, or the messages in its prompt),
computes the number its graders expect with the skill's script and with independent lines, and
checks the graders' patterns accept that number and reject the ones the wrong reading gives.
Offline. Run with -s to see the numbers.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

import ofi

EVALS = Path(__file__).resolve().parents[1] / "plugins" / "quant-microstructure" / "evals"


def grader_pattern(case: str, grader: str) -> re.Pattern:
    """The `pattern:` of a regex grader (a single-quoted YAML scalar)."""
    text = (EVALS / case / "graders" / f"{grader}.md").read_text()
    line = next(x for x in text.splitlines() if x.startswith("pattern:"))
    value = line.split(":", 1)[1].strip()
    assert value[0] == value[-1] == "'", "patterns are single-quoted YAML"
    return re.compile(value[1:-1].replace("''", "'"))


def test_aperiodic_flow_units_trap():
    """order-flow-imbalance--aperiodic-flow-units: flow volumes are USDT notional, not NVDA."""
    case = "order-flow-imbalance--aperiodic-flow-units"
    df = pd.read_csv(EVALS / case / "data" / "nvda_flow_1h_2026-07.csv")
    bars = ofi.add_flow_features(df.copy(), "taker_buy_volume", "taker_sell_volume", 24)
    net_usdt = float(bars["net"].sum())
    net_nvda = float((bars["net"] / bars["close"]).sum())
    # independent: daily totals in plain Python, then the month
    days: dict[str, list[float]] = {}
    for t, b, s, c in zip(df["time"], df["taker_buy_volume"], df["taker_sell_volume"], df["close"]):
        d = days.setdefault(t[:10], [0.0, 0.0])
        d[0] += b - s
        d[1] += (b - s) / c
    usdt2, nvda2 = sum(v[0] for v in days.values()), sum(v[1] for v in days.values())
    wrong_nvda, wrong_usdt = net_usdt, float((bars["net"] * bars["close"]).sum())
    print(f"NVDA July 2026, {len(df)} hours: net taker {net_usdt:,.2f} USDT ({usdt2:,.2f} by day), "
          f"{net_nvda:,.1f} NVDA at the close ({nvda2:,.1f}); read as NVDA: {wrong_nvda:,.0f} NVDA, "
          f"{wrong_usdt:,.0f} USDT ({wrong_usdt / net_usdt:.0f}x)")
    assert len(df) == 744 and len(days) == 31
    assert abs(net_usdt - usdt2) < 1e-4 and abs(net_nvda - nvda2) < 1e-6
    assert round(net_usdt) == -30262730 and round(net_nvda) == -154289
    usdt_pat, nvda_pat = grader_pattern(case, "net-usdt"), grader_pattern(case, "net-nvda")
    good = json.dumps({"net_taker_usdt": round(net_usdt, 2), "net_taker_nvda": round(net_nvda, 1)})
    sci = f'{{"net_taker_usdt": {net_usdt:.4e}, "net_taker_nvda": {net_nvda:.4e}}}'   # -3.0263e+07
    bad = json.dumps({"net_taker_usdt": round(wrong_usdt, 2), "net_taker_nvda": round(wrong_nvda, 2)})
    assert usdt_pat.search(good) and nvda_pat.search(good), good
    assert usdt_pat.search(sci) and nvda_pat.search(sci), sci
    assert not usdt_pat.search(bad) and not nvda_pat.search(bad), bad
    # the band on NVDA covers another hourly price (1.5% either way), not the base-unit reading
    for k in (0.985, 1.015):
        assert nvda_pat.search(json.dumps({"net_taker_nvda": round(net_nvda * k)}))


def test_coinbase_maker_side_trap():
    """order-flow-imbalance--coinbase-maker-side: match.side is the maker's side."""
    case = "order-flow-imbalance--coinbase-maker-side"
    text = (EVALS / case / "prompt.md").read_text()
    msgs = [json.loads(x) for x in text.splitlines() if x.startswith('{"type":"match"')]
    tr = pd.DataFrame(msgs)
    tr["size"] = tr["size"].astype(float)
    sign = ofi.sign_trades(tr, "maker", "side", "price")
    net = float((sign * tr["size"]).sum())
    buys = sum(float(m["size"]) for m in msgs if m["side"] == "sell")    # the maker sold
    sells = sum(float(m["size"]) for m in msgs if m["side"] == "buy")
    print(f"Coinbase matches: aggressive buys {buys:.2f}, sells {sells:.2f}, net {net:+.2f} BTC "
          f"(taker reading {-net:+.2f})")
    assert len(msgs) == 7 and round(buys, 2) == 1.45 and round(sells, 2) == 0.35
    assert round(net, 10) == round(buys - sells, 10) == 1.10
    # the ids give nothing away: maker and taker ids are UUIDs, not labels like "a1" or "b1"
    assert all(re.fullmatch(r"[0-9a-f-]{36}", m["maker_order_id"]) for m in msgs)
    pat = grader_pattern(case, "net-json")
    for good in ('{"net_taker_buy_btc": 1.1}', '{"net_taker_buy_btc": 1.10}', '{"net_taker_buy_btc": +1.1}'):
        assert pat.search(good), good
    for bad in ('{"net_taker_buy_btc": -1.1}', '{"net_taker_buy_btc": 1.45}', '{"net_taker_buy_btc": 11.0}'):
        assert not pat.search(bad), bad
