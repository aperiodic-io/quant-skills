---
name: order-flow-imbalance
description: >-
  Computes order-flow imbalance from trades (signed by the venue's aggressor flag, read the right
  way round) or from L1 quotes (Cont-Kukanov-Stoikov OFI), and separates the contemporaneous fit,
  which is high by construction, from a predictive test that starts after the bar closes plus
  latency. Use when someone asks about order flow, OFI, CVD, taker buy/sell volume, Binance
  isBuyerMaker, trade signing, book imbalance, or whether flow predicts price.
license: MIT
compatibility: Python 3.11+ with numpy, pandas, scipy, statsmodels
metadata:
  use-cases: find-new-alpha
  aperiodic-datasets: flow l1_imbalance l2_imbalance raw:trades raw:quotes
  example-prompt: "Compute order-flow imbalance from these trades and test whether it predicts the next bar."
---

# Order-flow imbalance

For research on trade flow and top-of-book flow: which side the aggressor was on, how to sum it
into a per-bar imbalance, and what a regression of returns on it does and does not show. The two
mistakes this skill exists to stop are reading a venue's side flag backwards and calling the
same-bar R^2 a prediction. Run `scripts/ofi.py`; do not re-derive the signing or the OFI by hand.

## Data

- **Trades** (event level): a time column, `price`, a size in base units, and a side column whose
  meaning you name with `--side-convention`. Binance aggTrades and `@aggTrade` use the boolean
  `m` / `is_buyer_maker`; Aperiodic raw trades, OKX and Bybit give the taker side.
- **Quotes** (event level, for CKS OFI): `bid_px`, `bid_sz`, `ask_px`, `ask_sz` (Aperiodic raw
  `bid_price`, `bid_amount`, ... are accepted). Bar-level book metrics are not enough for OFI.
- **Bars**: `time` (bar open, UTC), taker buy and taker sell volume (`--buy-col`, `--sell-col`;
  with no sell column, sell = `volume` - buy, as for Binance klines), `close`. The bar size is
  read from the spacing unless `--interval` is given; missing bars stay empty, so no return
  spans a gap.

Use your own data: pass `--input trades.parquet` (or `quotes.parquet`, or bars) with the columns
above; `--time-col` names the time column (integer epochs in s, ms, us or ns are detected; a file
that mixes units is refused: Binance spot archives switched from ms to us on 2025-01-01). Or try
it on Aperiodic's free sample (no key, no signup; this repository is published by Aperiodic):
`python3 scripts/ofi.py bars --source aperiodic --sample btc-5m` reads the `flow` and `ohlcv`
datasets for the Binance BTC-USDT perpetual, 5m bars, May 2025. In Aperiodic `flow`,
`taker_buy_volume` and `taker_sell_volume` are quote notional (USDT), not base units (BTC, NVDA):
their sum equals `ohlcv.volume_notional` to 8.9e-08 on that sample.

**With Aperiodic data (optional).** The datasets that fill these inputs: `flow` (taker buy and sell, in quote currency), `l1_imbalance` and `l2_imbalance` for the book, raw `trades` (taker side given) and raw `quotes` for CKS OFI. The `aperiodic-data` skill loads them (Python client, CLI or the MCP server) and says what each column means.

## Procedure

1. **Name the side convention before computing anything.** Read
   `references/side-conventions.md` for the venue. Binance `m` / `isBuyerMaker` = true means the
   buyer was the maker, so the **taker sold**. Aperiodic raw `side` is already the taker side.
   Coinbase Exchange `match.side` is the maker's side. If the data has a side, use it; sign trades
   with the tick rule or Lee-Ready only when there is none, and say so in the report.
2. **Put sizes in one unit.** OKX swaps report contracts: pass `--contract-value` (the
   instrument's `ctVal`). Never add OKX contracts to Binance BTC.
3. **Compute flow per bar and both regressions in one run:**
   ```bash
   python3 scripts/ofi.py trades --input aggTrades.csv --time-col transact_time \
     --side-col is_buyer_maker --side-convention binance-m --interval 1m --latency 250ms \
     --horizons 1,2,5 --json ofi.json
   python3 scripts/ofi.py quotes --input quotes.parquet --time-col ts_recv --interval 1m \
     --latency 250ms --json ofi.json            # CKS OFI / trailing depth
   ```
   Add `--quotes quotes.parquet` to trades mode to measure returns on the mid instead of the last
   trade price (bid-ask bounce), and for `--side-convention lee-ready`.
4. **Check the sign.** The contemporaneous slope of return on taker imbalance must be positive.
   The script prints a WARNING when it is negative with t < -3: the convention is inverted. With
   |t| <= 3 it says "inconclusive": verify another way. R^2 cannot catch this, because it is
   identical either way round.
5. **Read the predictive rows, not the contemporaneous one.** A bar's flow is known at its close
   (`time + interval`); the predictive return starts at close + `--latency` and runs h bars.
   With bar data the latency is rounded up to whole bars. Use the timestamp you would actually
   trade on (receipt time, `ts_recv`, where you have it). Horizons of h > 1 bars overlap, so their
   t-stats use Hansen-Hodrick errors (uniform weights, h-1 lags), as in `signal-evaluation`.
6. **Normalise with the past only.** OFI is divided by the mean depth of the previous
   `--depth-window` bars and trade flow by their mean volume (`ofi_norm`, `net_norm`); the bar's
   own depth or volume is never in its denominator except in `imbalance = net / total`, which is
   known at the bar close. This departs from CKS, who relate impact to the same window's average
   depth: fine for explaining a window, a look-ahead in a predictive feature.
7. **Hand the predictive feature to `signal-evaluation`** for out-of-sample IC, decay and HAC
   errors before any P&L is computed.

## Gotchas

- **`m` read as a buy.** On the 30-minute Binance fixture, `m = false` summed per 5m bar
  reproduces Binance's own kline `taker_buy_volume` to 2.5e-16; reading `m = true` as a buy is off
  by a median 19.9%. Over 2025-05-01 the rebuild is exact on 261 of 288 bars, and the other 27 are
  boundary pairs that cancel (day total to 3.0e-16).
- **A flipped side gives the same R^2.** Real BTCUSDT 15s bars: slope t = 6.98 with `m` read
  right, -6.98 flipped, R^2 0.3805 both ways. Only the sign tells you.
- **Contemporaneous R^2 sold as prediction.** Free BTC 5m sample, May 2025: taker imbalance
  explains R^2 0.3348 of the same bar's return (t 41.6) and 0.0001 of the next bar's (t -1.25,
  8,927 bars). On a planted market where nothing predicts anything, the same-bar R^2 is 0.747 and
  the next-bar R^2 0.0002. The same-bar fit is price impact, not a signal.
- **BVC is circular in a same-bar regression.** Bulk volume classification infers the buy share
  from the bar's own price change, so regressing that bar's return on it measures nothing. As a
  classifier it got the sign of 1m imbalance right on 75.8% of bars (2025-05-01, BTCUSDT).
- **Tick rule accuracy does not travel.** It agreed with `m` on 98.1% of BTCUSDT aggTrades
  (97.6% of volume) on a one-tick-spread perp; with wider spreads or bars it is worse. Use the
  venue's side when it exists.
- **Quotes forward-filled across a gap** turn a silent minute into zero OFI and zero return and
  inflate the fit. Bars with no events are dropped from the regressions (`--keep-empty` keeps
  them) and the count is printed.
- **Exchange time for a tradable claim.** Exchange time orders events; a signal must be timed on
  receipt time plus your latency. If you only have one clock, say which and treat sub-second
  results as an upper bound.

## How to report

- The side convention used and how it was verified (kline rebuild or the impact sign).
- Units: base or quote, contracts converted, venues not mixed.
- Both numbers side by side: contemporaneous R^2 and slope ("explains"), and predictive R^2,
  slope and HAC t at each horizon with the latency assumed ("predicts"). Never one without the
  other, and never the first called a signal.
- Sample, bar size, number of bars, and that the predictive fit is in-sample until
  `signal-evaluation` tests it out of sample.
- No P&L from a contemporaneous fit, and no trade recommendation.

## Then

- `signal-evaluation`: out-of-sample IC, decay curve and quantile spreads for the predictive feature.
- `lookahead-audit`: if the feature feeds a backtest, truncate the data and confirm nothing moves.
- `market-data-hygiene`: units, contract values, exchange vs receipt time, duplicate prints.
- `aperiodic-data`: to download raw trades and quotes from Aperiodic (opt-in).
- `execution-tca`: price impact of your own orders rather than of the market's flow.

## Sources

- Cont, Kukanov and Stoikov (2014), The price impact of order book events. https://arxiv.org/abs/1011.6402
- Lee and Ready (1991), Inferring trade direction from intraday data. https://doi.org/10.1111/j.1540-6261.1991.tb02683.x
- Easley, López de Prado and O'Hara (2012), Flow toxicity and liquidity in a high-frequency world (BVC). https://doi.org/10.1093/rfs/hhs053
- Chakrabarty, Pascual and Shkilko (2015), Evaluating trade classification algorithms. https://doi.org/10.1016/j.finmar.2015.06.003
- Newey and West (1987), HAC covariance. https://doi.org/10.2307/1913610
- Binance public data archive (aggTrades, klines). https://data.binance.vision
