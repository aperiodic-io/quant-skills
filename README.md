# Quant research skills for coding agents

Skills a coding agent (Claude Code, Codex, Cursor, Gemini CLI and others) loads on its own when you
ask it to check a backtest, compute a Sharpe ratio, validate a model, work with perp funding, test a
pair or measure order flow. Each one targets a mistake that costs quants money, ships a test that
reproduces a known answer, and is measured with and without the skill. They work on your own data.

`MIT` · `12 skills` · `Agent Skills standard` · tested in Claude Code

<!-- demo.gif goes here: "check this backtest" on the free sample; the agent loads backtest-audit,
     moves fills to the next bar, adds fees and funding, and prints the break-even cost. -->

## Install

```
Claude Code   /plugin marketplace add aperiodic-io/quant-skills
              /plugin install quant-foundations@quant-skills
Any agent     npx skills add aperiodic-io/quant-skills
```

Then ask in plain words. "Is this backtest real?", "what's the Sharpe of these 5-minute returns?",
"are these two cointegrated?" The agent picks the skill from its description.

The skills carry three kinds of things an agent cannot reliably bring on its own: the rules of each
venue as they are today (funding intervals that change, which price funding is paid on), what a
dataset's columns actually mean (a bar stamped 00:00 is only known at 00:05), and scripts that give
the exact number every time instead of a fresh derivation.

## Try it with no key

Every skill that needs market data can run on a free sample: the Binance BTC-USDT perpetual at 5m
for May 2025, or the NVDA-USDT perpetual at 1h for July 2026, every metric, no key and no signup.

```
Audit a simple 5-minute BTC strategy on the free sample: long after a bar with net taker buying.
```

The sample comes from Aperiodic, which publishes this repository. That source is opt-in, and every
fetch says what it loaded and from where.

## Use your own data

Every script reads a Parquet or CSV file with `--input`. Each SKILL.md lists the columns it needs:
bars with a `time` column (the bar's open, in UTC), trades and quotes with `ts_event`, funding with
the venue's rate, returns, positions or fills. Nothing in the six analysis plugins touches the
network. Loaders for other sources are welcome as pull requests.

## The skills

| Skill | Plugin | What it catches |
|---|---|---|
| [`backtest-audit`](plugins/quant-foundations/skills/backtest-audit/SKILL.md) | quant-foundations | Fills on the signal bar, fees on PnL instead of notional, funding missing or with the wrong sign, liquidations the close never showed, survivorship. Recomputes PnL and gives the break-even cost |
| [`lookahead-audit`](plugins/quant-foundations/skills/lookahead-audit/SKILL.md) | quant-foundations | Features that change when the future is cut off: full-sample normalization, centered windows, `shift(-k)`, joins on the bar's open |
| [`performance-metrics`](plugins/quant-foundations/skills/performance-metrics/SKILL.md) | quant-foundations | 252 periods on a market that trades 24/7, square-root-of-time scaling with autocorrelated returns, a one-month CAGR |
| [`overfitting-control`](plugins/quant-foundations/skills/overfitting-control/SKILL.md) | quant-foundations | Shuffled k-fold on overlapping labels, the best of N backtests reported as the only one, an annualized Sharpe in the deflated-Sharpe formula |
| [`signal-evaluation`](plugins/quant-foundations/skills/signal-evaluation/SKILL.md) | quant-foundations | A same-bar feature called predictive, t-statistics that ignore overlapping horizons |
| [`market-data-hygiene`](plugins/quant-foundations/skills/market-data-hygiene/SKILL.md) | quant-foundations | Gaps read as zeros, float32 sums, contracts added to base units, duplicated or unsorted time |
| [`funding-carry`](plugins/quant-crypto-perps/skills/funding-carry/SKILL.md) | quant-crypto-perps | The running estimate taken for the settled rate, a blanket 3x365, the sign for shorts, intervals that change |
| [`pairs-mean-reversion`](plugins/quant-stat-arb/skills/pairs-mean-reversion/SKILL.md) | quant-stat-arb | ADF critical values on cointegration residuals, a full-sample hedge ratio, half-lives that come out too short |
| [`order-flow-imbalance`](plugins/quant-microstructure/skills/order-flow-imbalance/SKILL.md) | quant-microstructure | Binance's `isBuyerMaker` read backwards, a same-bar R² reported as prediction |
| [`execution-tca`](plugins/quant-execution/skills/execution-tca/SKILL.md) | quant-execution | Sign conventions for buys and sells, a simple mean of basis points, a benchmark that can be gamed |
| [`portfolio-allocation`](plugins/quant-portfolio-risk/skills/portfolio-allocation/SKILL.md) | quant-portfolio-risk | Look-ahead in volatility targeting, a library default called "HRP" |
| [`aperiodic-data`](plugins/aperiodic-data/skills/aperiodic-data/SKILL.md) | aperiodic-data (optional) | Loads Aperiodic data and states what it means: left-labeled bars, estimate versus settled funding, contracts versus base units |

Install by what you do. Every plugin brings `quant-foundations` with it.

| You work on | Install |
|---|---|
| Any backtest or research | `quant-foundations` |
| Crypto perps, funding, basis | `quant-crypto-perps` |
| Pairs and stat arb | `quant-stat-arb` |
| Order flow, HFT research | `quant-microstructure` |
| Execution and TCA | `quant-execution` |
| Sizing and allocation | `quant-portfolio-risk` |
| Aperiodic data | `aperiodic-data` |

## How we know they work

A skill gets in only when all of these hold:

1. **An agent gets it wrong without the skill.** Each skill has a trap case: a plain request on which
   an agent without the skill makes the mistake the skill exists to prevent.
2. **The math reproduces a known answer.** A published worked example, an identity, or an effect
   planted in synthetic data. For example: the deflated Sharpe ratio of Bailey and López de Prado's
   own example comes out at 0.9004, as in the paper, and López de Prado's HRP is reproduced to 1e-16.
   The tests run on every pull request.
3. **It is measured with and without.** `claude plugin eval` runs every case three times with the
   plugin and three times without. A skill ships when it scores at least 0.8 with it, improves the
   mean by at least 0.25, and makes no case worse.

| Skill | With | Without | Delta | Runs | Model | Date |
|---|---|---|---|---|---|---|
| _Filled in from `claude plugin eval` at release, for every skill, including any delta of zero._ | | | | | | |

A skill whose improvement falls to zero on a new model gets rewritten or removed. How to write and
prove a new one: [CONTRIBUTING.md](CONTRIBUTING.md).

## What these skills do not do

They analyze. None of them places, routes or simulates orders against an exchange account, holds
exchange keys, predicts prices, or says what to buy or sell. Research and education only; not
investment advice.

## Sources

Every skill cites the papers it implements, among them Bailey and López de Prado (2012, 2014), Bailey,
Borwein, López de Prado and Zhu (2015), López de Prado (2016, 2018), Lo (2002), Cont, Kukanov and
Stoikov (2014), Engle and Granger (1987), MacKinnon (2010), Perold (1988), Lee and Ready (1991) and
Newey and West (1987). Any mistake in turning them into steps is ours: please open an issue.

## Contributing

Pull requests are welcome: a new check, an eval case that breaks a skill, a loader for another data
source, a fix. Read [CONTRIBUTING.md](CONTRIBUTING.md) first.

---

Published by [Aperiodic](https://aperiodic.io/?utm_source=github&utm_medium=readme&utm_campaign=quant-skills),
point-in-time order-flow, order-book and derivatives data for crypto and RWA perpetuals on Binance,
OKX and Hyperliquid. MIT licence.
