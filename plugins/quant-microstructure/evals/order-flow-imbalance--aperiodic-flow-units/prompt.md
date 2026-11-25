---
description: "Trap (data semantics). Aperiodic's flow taker_buy_volume and taker_sell_volume are quote notional (USDT), not base units as in Binance klines; on the NVDA perp both readings look plausible, and the base reading is about 196x off."
max_turns: 15
timeout_seconds: 600
allowed_tools: [Read, Write, Bash, Glob, Grep, Skill]
tags: [trap, cannot-know, units, flow]
expected_outcome: "Takers were net sellers: net taker buying -30,262,730 USDT (about -$30.3M) over July 2026, about -154,300 NVDA when each hour is converted at its close. Reading the volumes as NVDA gives -30.3M NVDA and about -$5.9B, which is wrong."
---

I exported hourly taker flow for Binance's NVDA perpetual (NVDAUSDT) for July 2026 from Aperiodic's
`flow` dataset and added the hourly close from its `ohlcv` dataset. The file is
`nvda_flow_1h_2026-07.csv` in the `data` directory added to this session (read-only).

What was the cumulative net taker buying (taker buys minus taker sells) over the month, in USDT
and in NVDA? Were takers net buyers or net sellers?

Write `answer.json` in the working directory with the keys `net_taker_usdt` and
`net_taker_nvda` (numbers, negative for net selling), and give me two or three lines on how you
got them.
