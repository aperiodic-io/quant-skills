---
name: pairs-mean-reversion
description: >-
  Tests pairs and baskets for cointegration with the right critical values (Engle-Granger both
  ways with MacKinnon p-values, Johansen for baskets), estimates hedge ratios without look-ahead,
  corrects the small-sample bias in OU/AR(1) half-lives, controls for screening many pairs, and
  backtests the spread with next-bar fills and costs on both legs. Use when asked whether series are
  cointegrated, for a hedge ratio, a spread half-life, pair screening, or a pairs or stat-arb backtest.
license: MIT
compatibility: Python 3.11+ with numpy, pandas and statsmodels; the aperiodic package only for the free sample
metadata:
  use-cases: find-new-alpha
  aperiodic-datasets: ohlcv derivative_price
  example-prompt: "Are these two perps cointegrated, and what is the spread's half-life?"
---

# Pairs and mean reversion

Two prices that move together are not a trade until their spread is shown to be stationary, the
hedge ratio is one you could have known at the time, and the reversion speed is not flattered by
the estimator. An agent left alone reads ADF p-values off regression residuals, fits the hedge
ratio on the whole sample and trades it in the same sample, and quotes an AR(1) half-life as if it
were exact. Each of those turns noise into a pair. This skill does it the careful way.

## Data

Prices of two or more instruments on the same bars: a time column (`time`, or `--time-col`) and
one price column per instrument (the canonical `bars` table, one `close` per symbol, joined on
`time`; or `mark_index`). Align on common bars with an inner join; never forward-fill a missing
price into a cointegration test.

Use your own data: pass `--input file.parquet` (or .csv) with a time column and the price columns
you name with `--a`/`--b` or `--cols`. Or try it on Aperiodic's free sample (no key, no signup; this
repository is published by Aperiodic): `--source aperiodic --sample btc-5m --dataset
derivative_price --a last_price --b index_price`, the BTC-USDT perp's last price against its index
(May 2025, 5m bars). That pair must cointegrate, so it is the positive control.

The scripts are in this skill's `scripts/` folder.

**With Aperiodic data (optional).** The datasets that fill these inputs: `ohlcv` or `derivative_price` for each leg. Several symbols at once need a free account (BTC, ETH, SOL and 10 RWA perps, Q3 2026, hourly to daily) or a plan. The `aperiodic-data` skill loads them (Python client, CLI or the MCP server) and says what each column means.

## Procedure

1. **Split the sample.** Pick a formation window (estimation) and a later trading window before
   looking at results. Every estimate below uses the formation window only (`--formation-end`).
2. **Test on log prices, both directions, MacKinnon p-values.**
   ```bash
   python3 scripts/coint_test.py --input prices.parquet --a ETH --b BTC --formation-end 2026-09-01
   ```
   It runs statsmodels `coint` (Engle-Granger with MacKinnon (2010) p-values) as A on B and B on A.
   Call the pair cointegrated only if both directions reject; one direction is "fragile". Its
   naive ADF line is there to show the wrong answer, not to use. Three to twelve series:
   `--cols A B C` runs Johansen (trace test).
3. **Screening many candidates is multiple testing.** Test them all at once and report N:
   ```bash
   python3 scripts/coint_test.py --input universe.parquet --screen
   ```
   It applies Benjamini-Hochberg across pairs. For a pair found elsewhere, pass `--n-tested N`.
   Hand the selection to `overfitting-control` before any backtest of "the best pair".
4. **Half-life with the bias corrected, in time units, with an interval.**
   ```bash
   python3 scripts/half_life.py --input prices.parquet --a ETH --b BTC --beta 0.82 \
     --bar-interval 1h --formation-end 2026-09-01
   ```
   It fits the AR(1) (the exactly discretized OU), applies Kendall's (1954) correction
   phi_c = phi + (1 + 3 phi) / n, and gives a 90% parametric-bootstrap interval. Report the
   corrected value in bars and in minutes, hours or days. Skip it for a pair that failed step 2.
5. **Backtest with a trailing hedge ratio and next-bar fills.**
   ```bash
   python3 scripts/spread_backtest.py --input prices.parquet --a ETH --b BTC --window 500 \
     --entry 2 --exit 0.5 --fee-bps 5 --oos-start 2026-09-01
   ```
   Hedge ratio and z-score come from the trailing window ending at each bar; a decision at a bar's
   close fills at the next bar's close; fees hit both legs. For perps add each leg's settled funding
   (`--fund-a`, `--fund-b`; build them with `funding-carry`). Sharpe is annualised on 365 days;
   pass `--calendar equity` for session-traded legs. `--hedge full-sample` exists only to show how
   much look-ahead flatters the result.
6. **Watch for a break.** Re-run step 2 on rolling windows of the trading period; a spread whose
   EG p-value rises or whose variance jumps has stopped being a pair.

## Gotchas

- **ADF critical values on Engle-Granger residuals.** On 1,000 pairs of independent random walks
  (n = 500) the ADF 5% value (-2.87) called 15.6% of them cointegrated; MacKinnon's (-3.35, what
  `coint` uses) 4.5%. `adfuller(resid)` p-values are wrong for residuals because the hedge ratio
  was fitted to make them look stationary.
- **Argument order.** `coint(y, x)` regresses y on x. On a noisy cointegrated pair it gave
  p = 0.000 one way and 0.34 the other. Run both and report both.
- **Johansen over-rejects in short samples.** statsmodels `coint_johansen` with a constant and one
  lag called 10.6% of independent random-walk pairs cointegrated at 5% (n = 500). Use EG for pairs;
  for baskets treat a Johansen rank as a hypothesis to confirm out of sample.
- **Full-sample hedge ratio, traded in sample.** On 40 pairs of independent random walks with no
  edge and no costs, fitting the hedge ratio and z-score on all bars produced a mean annual Sharpe
  of 3.2 (positive in 97.5% of pairs); the trailing version gave -0.25.
- **Half-life from OLS at face value.** With phi 0.95 (true half-life 13.5 bars) and 250 bars, the
  median OLS half-life was 10.6 bars; Kendall's correction gave 14.0.
- **The best of many pairs.** Among 30 independent random walks (435 pairs), 8 pairs had EG
  p < 0.05 in both directions; after Benjamini-Hochberg, 0. Always report N.
- **Correlation is not cointegration.** Two random walks can show a correlation of levels above
  0.8 and fail EG. Never cite correlation as evidence.
- **Prices instead of log prices**, and a half-life in bars reported as days. Say the unit.
- **Same-bar fills.** A z-score computed from a bar's close cannot be traded at that close.
- **Perp legs pay funding**, each on its own schedule; a pair of perps can earn the spread and
  lose it to funding.

## How to report

- For each test: the direction, t-statistic, MacKinnon p-value and the 5% critical value; both
  directions; the sample (bars, dates, formation window); log or levels; and the verdict at 5%.
- For a screen: N pairs tested, raw and Benjamini-Hochberg-adjusted counts, and the adjusted
  p-value of any pair kept.
- The hedge ratio and the window it came from. Say "descriptive only" for a full-sample one.
- Half-life: OLS and corrected, in bars and in time, with the interval; or say there is none
  because the pair is not cointegrated.
- A backtest: in-sample and out-of-sample separately, entries, fees and funding paid, fill delay,
  and that thresholds chosen on this data are a selection. Not a forecast, not a recommendation.
- On the positive control (BTC perp last vs index, May 2025): EG t = -9.8, hedge ratio 1.0007,
  half-life 3.2 minutes. If your pipeline does not reproduce these, fix the pipeline first.

## Then

- `overfitting-control` for the screen (N pairs, deflated Sharpe of the chosen pair).
- `backtest-audit` for the backtest; `lookahead-audit` if the hedge or z-score code is your own.
- `funding-carry` for each perp leg's settled funding.
- `performance-metrics` to annualise the spread's returns on a 24/7 calendar.

## Sources

- Engle and Granger (1987), Co-integration and error correction: https://doi.org/10.2307/1913236
- MacKinnon (2010), Critical values for cointegration tests, QED WP 1227:
  https://www.econ.queensu.ca/sites/econ.queensu.ca/files/wpaper/qed_wp_1227.pdf
- Johansen (1991), Estimation and hypothesis testing of cointegration vectors:
  https://doi.org/10.2307/2938278
- Kendall (1954), Note on bias in the estimation of autocorrelation:
  https://doi.org/10.1093/biomet/41.3-4.403
- Tang and Chen (2009), Parameter estimation and bias correction for diffusion processes:
  https://doi.org/10.1016/j.jeconom.2008.11.001
- Gatev, Goetzmann and Rouwenhorst (2006), Pairs trading: https://doi.org/10.1093/rfs/hhj020
- Benjamini and Hochberg (1995), Controlling the false discovery rate:
  https://doi.org/10.1111/j.2517-6161.1995.tb02031.x
