<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="brand/quant-skills-logo-dark.svg">
    <img alt="quant-skills" src="brand/quant-skills-logo.svg" width="481">
  </picture>
</h1>

[![ci](https://github.com/aperiodic-io/quant-skills/actions/workflows/ci.yml/badge.svg)](https://github.com/aperiodic-io/quant-skills/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-12-e8571d.svg)](https://agentskills.io)
[![Claude Code](https://img.shields.io/badge/Claude%20Code-plugin%20marketplace-141414.svg)](#install)

**Quant research skills for coding agents.** Skills that Claude Code, Codex, Cursor, Gemini CLI
and other agents load on their own when you ask them to check a backtest, compute a Sharpe ratio,
validate a model, work with perp funding, test a pair or measure order flow. Each one targets a
mistake that costs quants money, ships a test that reproduces a known answer, and is measured
with and without the skill. They work on your own data.

The skills carry three kinds of things an agent cannot reliably bring on its own: the rules of each
venue as they are today (funding intervals that change, which price funding is paid on), what a
dataset's columns actually mean (a bar stamped 00:00 is only known at 00:05), and scripts that give
the exact number every time instead of a fresh derivation.

<p align="center">
  <img src="docs/media/backtest-audit.gif" width="820"
       alt="A terminal runs audit_backtest.py --demo. It loads five Aperiodic datasets for the free BTC sample, prints Verdict: invalid (3 fail, 6 warn), a twelve-row checklist, the recomputed PnL with a net total return of -87.94%, and a cost table with a break-even of -0.15 bp per side.">
</p>

<sub>The script behind <code>backtest-audit</code>, run on a naive backtest of the free BTC sample:
long for one bar after net taker buying. The backtest reports +1,441% for May 2025, because each
trade earns the return of the bar its signal came from. Filled at the next bar's open, the same
trades lose 6% with no trading costs and 88% after fees, spread and funding. Real output; long rows
are cut at the window's edge.</sub>

## Install

```
Claude Code   /plugin marketplace add aperiodic-io/quant-skills
              /plugin install quant-foundations@quant-skills
Any agent     npx skills add aperiodic-io/quant-skills
```

Then ask in plain words: "Is this backtest real?", "What's the Sharpe of these 5-minute returns?",
"Are these two cointegrated?" The agent picks the skill from its description.

Optional: `/plugin install aperiodic-data@quant-skills` also connects Aperiodic's MCP server, so the
agent can fetch the free sample itself (no key), or more with your own Aperiodic account.

## Three mistakes they catch

Each picture is drawn from the free sample by the skill's own code, and the scripts in
[`docs/media`](docs/media) rebuild them.

**[`order-flow-imbalance`](plugins/quant-microstructure/skills/order-flow-imbalance/SKILL.md):
a same-bar fit read as a forecast.**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/ofi-same-vs-next-dark.png">
  <img src="docs/media/ofi-same-vs-next-light.png" width="800" alt="Two scatter plots of taker imbalance against log return, 8,927 five-minute bars of Binance BTC-USDT in May 2025. Against the same bar's return the fit is steep, R squared 0.3348. Against the next bar's return it is flat, R squared 0.0001.">
</picture>

Taker imbalance in a five-minute bar explains a third of that bar's return and almost none of the
next one's. The same-bar fit is price impact. The skill reports both and calls only the second a
forecast.

**[`funding-carry`](plugins/quant-crypto-perps/skills/funding-carry/SKILL.md): the wrong bar read
as the settled rate.**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/funding-settled-bar-dark.png">
  <img src="docs/media/funding-settled-bar-light.png" width="800" alt="The Binance BTC-USDT funding estimate in five-minute bars over 18 and 19 May 2025, with two settlements at 08:00 UTC zoomed in. The settled rate, 0.5903 bp and 0.6040 bp, is in the bar that ends at 08:00; the bar labelled 08:00 shows 0.6205 bp and 0.5815 bp.">
</picture>

Bars are labelled at their open, so the rate Binance settled at 08:00 sits in the bar that ends at
08:00. The bar labelled 08:00 already holds the next period's estimate. Over May's 92 settlements,
the first matches Binance's own archive within 0.01 bp 91 times; the second, 63 times.

**[`performance-metrics`](plugins/quant-foundations/skills/performance-metrics/SKILL.md): 252
trading days on a market that never closes.**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/sharpe-annualisation-dark.png">
  <img src="docs/media/sharpe-annualisation-light.png" width="800" alt="Two bars for the Sharpe ratio of the same five-minute BTC returns: 0.17 annualised with 252 periods a year, 3.48 with 105,120. A whisker shows the 95% interval of the second, from -3.24 to 10.21.">
</picture>

The same month of five-minute BTC returns has a Sharpe of 0.17 with 252 periods a year and 3.48
with the 105,120 five-minute bars of a 365-day year. The 95% interval of the right one runs from
-3.24 to 10.21: one month cannot tell it from zero.

## By use case

<!-- use-cases:start -->
Skills grouped by the job you are doing. A skill can serve more than one.

**Improve your backtest.** Trust a backtest only after its fills, costs, funding, look-ahead and selection are checked. Aperiodic's data and notebooks for it: [aperiodic.io/use-cases/improve-your-backtest](https://aperiodic.io/use-cases/improve-your-backtest?utm_source=github&utm_medium=readme&utm_campaign=quant-skills).

- [`backtest-audit`](plugins/quant-foundations/skills/backtest-audit/SKILL.md): "Audit this backtest before I trust it: fill timing, fees, funding and liquidations."
- [`lookahead-audit`](plugins/quant-foundations/skills/lookahead-audit/SKILL.md): "Check these features for look-ahead before I backtest them."
- [`overfitting-control`](plugins/quant-foundations/skills/overfitting-control/SKILL.md): "I tried 200 parameter sets. Is the best one's Sharpe real?"
- [`performance-metrics`](plugins/quant-foundations/skills/performance-metrics/SKILL.md): "Give me the Sharpe, the drawdown and a tearsheet for these 5-minute returns."
- [`funding-carry`](plugins/quant-crypto-perps/skills/funding-carry/SKILL.md): "What did my BTC perp short earn in funding last month, annualized?"

**Find and test signals.** Test whether a signal predicts, for how long, and whether the best of many tries is real. Aperiodic's data and notebooks for it: [aperiodic.io/use-cases/find-new-alpha](https://aperiodic.io/use-cases/find-new-alpha?utm_source=github&utm_medium=readme&utm_campaign=quant-skills).

- [`order-flow-imbalance`](plugins/quant-microstructure/skills/order-flow-imbalance/SKILL.md): "Compute order-flow imbalance from these trades and test whether it predicts the next bar."
- [`pairs-mean-reversion`](plugins/quant-stat-arb/skills/pairs-mean-reversion/SKILL.md): "Are these two perps cointegrated, and what is the spread's half-life?"
- [`signal-evaluation`](plugins/quant-foundations/skills/signal-evaluation/SKILL.md): "Does this order-flow signal predict returns, and for how many bars?"
- [`lookahead-audit`](plugins/quant-foundations/skills/lookahead-audit/SKILL.md): "Check these features for look-ahead before I backtest them."
- [`overfitting-control`](plugins/quant-foundations/skills/overfitting-control/SKILL.md): "I tried 200 parameter sets. Is the best one's Sharpe real?"

**Execute smarter.** Measure what execution cost, against the right benchmark, with the signs right. Aperiodic's data and notebooks for it: [aperiodic.io/use-cases/execute-smarter](https://aperiodic.io/use-cases/execute-smarter?utm_source=github&utm_medium=readme&utm_campaign=quant-skills).

- [`execution-tca`](plugins/quant-execution/skills/execution-tca/SKILL.md): "What did these fills cost against the arrival price, in basis points?"

**Get perp funding right.** Settled funding, intervals that change, the sign for each side, and carry net of costs.

- [`funding-carry`](plugins/quant-crypto-perps/skills/funding-carry/SKILL.md): "What did my BTC perp short earn in funding last month, annualized?"

**Size and allocate.** Volatility targets and risk budgets estimated without look-ahead.

- [`portfolio-allocation`](plugins/quant-portfolio-risk/skills/portfolio-allocation/SKILL.md): "Size these three strategies to a 15% volatility target, without look-ahead."

**Load and clean the data.** Get data in, check it, and know what each column means before any analysis.

- [`aperiodic-data`](plugins/aperiodic-data/skills/aperiodic-data/SKILL.md): "Load Aperiodic's free BTC sample and tell me what each column means."
- [`market-data-hygiene`](plugins/quant-foundations/skills/market-data-hygiene/SKILL.md): "Check this Parquet file before I use it: gaps, duplicates, units and timestamps."
<!-- use-cases:end -->

## The skills

Seven plugins in three layers. **Foundations** is for anyone who backtests. Each **domain plugin**
adds one field's methods and brings Foundations with it. The **data connector** is optional.

| You work on | Install |
|---|---|
| Any backtest or research | `quant-foundations` |
| Crypto perps, funding, basis | `quant-crypto-perps` |
| Pairs and statistical arbitrage | `quant-stat-arb` |
| Order flow and HFT research | `quant-microstructure` |
| Execution and transaction costs | `quant-execution` |
| Sizing and allocation | `quant-portfolio-risk` |
| Aperiodic's data, optionally | `aperiodic-data` |

### Foundations: for any backtest or research

`/plugin install quant-foundations@quant-skills`

| Skill | What it catches |
|---|---|
| [`backtest-audit`](plugins/quant-foundations/skills/backtest-audit/SKILL.md) | Fills on the signal bar, fees on PnL instead of notional, funding missing or with the wrong sign, liquidations the close never showed, survivorship. Recomputes PnL and gives the break-even cost |
| [`lookahead-audit`](plugins/quant-foundations/skills/lookahead-audit/SKILL.md) | Features that change when the future is cut off: full-sample normalization, centered windows, `shift(-k)`, joins on the bar's open |
| [`performance-metrics`](plugins/quant-foundations/skills/performance-metrics/SKILL.md) | 252 periods on a market that trades 24/7, square-root-of-time scaling with autocorrelated returns, a one-month CAGR |
| [`overfitting-control`](plugins/quant-foundations/skills/overfitting-control/SKILL.md) | Shuffled k-fold on overlapping labels, the best of N backtests reported as the only one, an annualized Sharpe in the deflated-Sharpe formula |
| [`signal-evaluation`](plugins/quant-foundations/skills/signal-evaluation/SKILL.md) | A same-bar feature called predictive, t-statistics that ignore overlapping horizons |
| [`market-data-hygiene`](plugins/quant-foundations/skills/market-data-hygiene/SKILL.md) | Gaps read as zeros, float32 sums, contracts added to base units, duplicated or unsorted time |

### Domain plugins

Each one installs Foundations with it.

**Crypto perps** · `/plugin install quant-crypto-perps@quant-skills`

| Skill | What it catches |
|---|---|
| [`funding-carry`](plugins/quant-crypto-perps/skills/funding-carry/SKILL.md) | The running estimate taken for the settled rate, a blanket 3x365, the sign for shorts, intervals that change |

**Statistical arbitrage** · `/plugin install quant-stat-arb@quant-skills`

| Skill | What it catches |
|---|---|
| [`pairs-mean-reversion`](plugins/quant-stat-arb/skills/pairs-mean-reversion/SKILL.md) | ADF critical values on cointegration residuals, a full-sample hedge ratio, half-lives that come out too short |

**Microstructure** · `/plugin install quant-microstructure@quant-skills`

| Skill | What it catches |
|---|---|
| [`order-flow-imbalance`](plugins/quant-microstructure/skills/order-flow-imbalance/SKILL.md) | Binance's `isBuyerMaker` read backwards, a same-bar R² reported as prediction |

**Execution** · `/plugin install quant-execution@quant-skills`

| Skill | What it catches |
|---|---|
| [`execution-tca`](plugins/quant-execution/skills/execution-tca/SKILL.md) | Sign conventions for buys and sells, a simple mean of basis points, a benchmark that can be gamed |

**Portfolio and risk** · `/plugin install quant-portfolio-risk@quant-skills`

| Skill | What it catches |
|---|---|
| [`portfolio-allocation`](plugins/quant-portfolio-risk/skills/portfolio-allocation/SKILL.md) | Look-ahead in volatility targeting, a library default called "HRP" |

Next in the domain plugins: market making (Avellaneda and Stoikov's 2008 tables already reproduce),
fill markouts, and a cross-sectional factor test.

### Data connector (optional)

`/plugin install aperiodic-data@quant-skills`

| Skill | What it does |
|---|---|
| [`aperiodic-data`](plugins/aperiodic-data/skills/aperiodic-data/SKILL.md) | Loads Aperiodic's point-in-time perp data and states what it means: left-labeled bars, estimate versus settled funding, contracts versus base units |

## Use your own data, or try a free sample

Every script reads a Parquet or CSV file with `--input`, and each SKILL.md lists the columns it
needs: bars with a `time` column (the bar's open, in UTC), trades and quotes with `ts_event`,
funding with the venue's rate, returns, positions or fills. Nothing in the six analysis plugins
touches the network on its own. Loaders for other data sources are welcome as pull requests.

To try a skill before pointing it at your own files, every data skill can run on a free sample with
no key and no signup: the Binance BTC-USDT perpetual at 5m for May 2025, or the NVDA-USDT perpetual
at 1h for July 2026, every metric.

```
Audit a simple 5-minute BTC strategy on the free sample: long after a bar with net taker buying.
```

The sample comes from Aperiodic, which publishes this repository. That source is opt-in, each skill
names the Aperiodic datasets that fit its inputs, and every fetch says what it loaded and from
where.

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

The table below is written by the `evals` workflow from its last run, for every skill and model,
including any delta of zero.

<!-- eval-table:start -->
| Skill | haiku: with / without (delta) | Meets the bar on |
|---|---|---|
| `funding-carry` | 0.75 / 0.75 (+0.00) | none |

- **haiku**: 1 run(s) per case per arm, 2026-11-25, Claude Code 2.1.332, US$0.09.
- The bar: with >= 0.8, delta >= +0.25, and no case worse with the skill.
<!-- eval-table:end -->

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

quant-skills is built at [Aperiodic](https://aperiodic.io/?utm_source=github&utm_medium=readme&utm_campaign=quant-skills),
a market data company that maintains it here, in the open. Every perp Aperiodic serves on Binance,
OKX and Hyperliquid has a free page of its order flow, spread, depth, funding and open interest:
[every perp, A–Z](https://aperiodic.io/markets/all-perps?utm_source=github&utm_medium=readme&utm_campaign=quant-skills).

<a href="https://aperiodic.io/?utm_source=github&utm_medium=readme&utm_campaign=quant-skills">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="brand/aperiodic-dark.svg">
    <img alt="Aperiodic: microstructure, liquidity and flow metrics, and the Cost, Depth and Impact indices, for RWA and crypto perps, point in time, as Parquet. aperiodic.io" src="brand/aperiodic.svg" width="800">
  </picture>
</a>

## License

MIT (see [`LICENSE`](LICENSE)).
