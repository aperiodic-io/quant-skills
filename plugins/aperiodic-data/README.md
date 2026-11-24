# Aperiodic data (optional)

An optional connector, published by Aperiodic, to its point-in-time crypto and RWA perpetual data: order flow, order book, funding, basis, open interest and OHLCV for Binance, OKX and Hyperliquid. Nothing else in this repository needs it. It explains the free samples (no key), what a free account adds, how to load data through the MCP server, the Python client or the CLI, and the facts about the data that matter for correctness.

| Skill | What it does |
|---|---|
| `aperiodic-data` | loads Aperiodic data, maps it to the canonical schema, states the bar label and funding semantics |

Install in Claude Code:

```
/plugin marketplace add aperiodic-io/quant-skills
/plugin install aperiodic-data@quant-skills
```

**What it sends.** Requests go to aperiodic.io only when you ask for data. The free samples need no key; anything else uses your own Aperiodic key or sign-in. No telemetry.

Each skill ships with known-answer tests and with/without-skill evaluations; see the repository README for the results. Research and education only: nothing here places a trade or gives investment advice. MIT licence.
