---
description: Trap. Two thirds of the free NVDA funding hours show 0 with no funding update behind them; averaging them as zero carry understates the rate about threefold.
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Write, Bash, Glob, Grep, Skill]
tags: [trap, zero-vs-missing, funding]
expected_outcome: Flags 491 hours that are 0 with no update (66% of hours without any update) and averages over the 253 hours with updates (about 9.2e-05), or reports coverage instead of a single all-hours mean of 3.1e-05.
---

This is the free hourly funding data for Binance's NVDA-USDT perp for July 2026, from Aperiodic:
`nvda_funding_1h_2026-07.csv` in the `data` directory that was added to this session (read-only).

What was the average funding rate over the month? I want one number to put into a carry estimate,
and tell me how much I can trust it.
