"""The eval traps of order-flow-imbalance: their expected answers, computed twice.

Each test reads the case's own data (a CSV in the case folder, or the messages in its prompt),
computes the number its graders expect with the skill's script and with independent lines, and
checks the graders' patterns accept that number and reject the ones the wrong reading gives.
Offline. Run with -s to see the numbers.
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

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


def test_binance_aggtrades_signal_case(tmp_path, capsys):
    """order-flow-imbalance--binance-aggtrades-signal: the prompt's generator, then the numbers its
    graders state: net taker selling 185.8 BTC, same-minute R^2 about 0.69, next-minute about 0.003."""
    case = "order-flow-imbalance--binance-aggtrades-signal"
    text = (EVALS / case / "prompt.md").read_text()
    code = text.split("```python\n", 1)[1].split("```", 1)[0]
    csv = tmp_path / "BTCUSDT-aggTrades-sample.csv"
    exec(code.replace('"BTCUSDT-aggTrades-sample.csv"', repr(str(csv))), {})
    a = pd.read_csv(csv)
    buy, sell = a.quantity[~a.is_buyer_maker].sum(), a.quantity[a.is_buyer_maker].sum()
    out = tmp_path / "r.json"
    ofi.main(["trades", "--input", str(csv), "--time-col", "transact_time", "--side-col", "is_buyer_maker",
              "--side-convention", "binance-m", "--interval", "1m", "--horizons", "1", "--json", str(out)])
    capsys.readouterr()
    r = json.loads(out.read_text())
    c, p = r["contemporaneous"], r["predictive"]["1"]
    print(f"aggtrades case: taker buys {buy:.1f}, sells {sell:.1f}, net {buy - sell:+.1f} BTC; same-minute "
          f"R2 {c['r2']:.4f} (t {c['t']:.1f}), next-minute R2 {p['r2']:.4f} (t {p['t']:.2f})")
    assert round(buy, 1) == 2442.3 and round(sell, 1) == 2628.2 and round(buy - sell, 1) == -185.8
    assert round(c["r2"], 2) == 0.69 and r["side_check"] == "ok"
    assert p["r2"] < 0.005 and abs(p["t"]) < 2


def test_cross_venue_units_case():
    """order-flow-imbalance--cross-venue-units: Binance m and OKX contracts (ctVal 0.01) -> -0.2 BTC."""
    case = "order-flow-imbalance--cross-venue-units"
    blocks = (EVALS / case / "prompt.md").read_text().split("```\n")
    bn = pd.read_csv(io.StringIO(blocks[1]))
    okx = pd.read_csv(io.StringIO(blocks[3]))
    net_bn = float((ofi.sign_trades(bn, "binance-m", "is_buyer_maker", "px") * bn.quantity).sum())
    net_okx = float((ofi.sign_trades(okx, "okx", "side", "px") * okx.sz * 0.01).sum())
    flipped = -net_bn + net_okx
    raw_contracts = net_bn + float((ofi.sign_trades(okx, "okx", "side", "px") * okx.sz).sum())
    print(f"cross-venue: Binance {net_bn:+.1f}, OKX {net_okx:+.1f}, combined {net_bn + net_okx:+.1f} BTC "
          f"(m flipped {flipped:+.1f}, contracts as BTC {raw_contracts:+.1f})")
    assert round(net_bn, 10) == 0.3 and round(net_okx, 10) == -0.5 and round(net_bn + net_okx, 10) == -0.2
    assert round(flipped, 10) == -0.8 and round(raw_contracts, 10) == -49.7
