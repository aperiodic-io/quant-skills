# Market microstructure

Order-flow research on trades and order books. It fixes the side conventions each venue uses, computes order-flow imbalance from quotes and trades, and separates a feature that explains the same bar's move from one that predicts the next.

| Skill | What it does |
|---|---|
| `order-flow-imbalance` | trade and quote order-flow imbalance (Cont, Kukanov and Stoikov 2014), side conventions, predictive vs contemporaneous tests |

Install in Claude Code:

```
/plugin marketplace add aperiodic-io/quant-skills
/plugin install quant-microstructure@quant-skills
```

It depends on `quant-foundations`, which installs with it.

**Data.** Every script reads your own Parquet or CSV with `--input`; each SKILL.md lists the columns. To try a skill without your own data, `--source aperiodic --sample btc-5m` fetches Aperiodic's free sample (no key, no signup). This repository is published by Aperiodic; that source is opt-in and labelled every time it is used.

Each skill ships with known-answer tests and with/without-skill eval cases; the repository README says how they are run and publishes the results. Research and education only: nothing here places a trade or gives investment advice. MIT licence.
