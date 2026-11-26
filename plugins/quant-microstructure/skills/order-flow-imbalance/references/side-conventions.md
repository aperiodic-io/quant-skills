# Aggressor-side conventions by venue

Read this before signing any trade. The column name rarely tells you whose side it is. `ofi.py`
takes the convention as `--side-convention`; this table says which one a feed needs. Each row was
checked against the venue's API documentation (Binance, OKX, Bybit, Hyperliquid, Coinbase
Exchange) or, for Aperiodic, against Binance's own kline totals.

| Source | Field | Meaning | `--side-convention` |
|---|---|---|---|
| Binance USD-M and spot, `aggTrades` archive and `@aggTrade` / `@trade` streams | `m`, `is_buyer_maker`, `isBuyerMaker` (bool) | true: the buyer was the maker, so the **taker sold**. false: the taker bought | `binance-m` |
| Binance klines | `taker_buy_volume`, `taker_buy_quote_volume` | taker-buy base and quote volume per bar; taker sell = volume - taker buy | (bars mode) |
| Aperiodic raw trades | `side` | taker side: `buy`, `sell` or `unknown` | `taker` |
| Aperiodic `flow` metrics | `taker_buy_volume`, `taker_sell_volume` | taker volumes per bar, in **quote notional** (USDT) | (bars mode) |
| OKX public trades | `side` | the taker's side (`buy` / `sell`); `sz` is in contracts for swaps | `okx` + `--contract-value` |
| Bybit v5 public trades | `S` | the taker's side (`Buy` / `Sell`) | `taker` |
| Hyperliquid trades | `side` | `B` (bid, buy) or `A` (ask, sell): the aggressor's side ("Side is aggressing side for trades", API notation page) | `hyperliquid` |
| Coinbase Exchange `match` messages | `side` | the **maker** order's side: `sell` means a resting sell was lifted, an uptick | `maker` |
| No side at all | | infer it: tick rule, or Lee-Ready with quotes | `tick`, `lee-ready` |

## Two ways to verify a convention on your own data

1. **Rebuild the venue's own aggregate.** For Binance, sum `quantity` where `m` is false per 5m
   bar and compare with the kline archive's `taker_buy_volume` for the same bars
   (data.binance.vision, `futures/um/daily/klines/<SYMBOL>/5m/`). Right way round it matches to
   floating-point precision except for trades on a bar boundary (they move between adjacent bars
   and the two-bar sum agrees). The wrong way round it matches the sell volume instead.
2. **The impact sign.** Regress each bar's mid (or last-price) return on the bar's taker
   imbalance. Buying pressure moves the price up, so the slope is positive and strongly
   significant on any liquid market. `ofi.py` prints a WARNING when it is negative with
   t < -3. R^2 is no help: flipping every sign leaves it unchanged.

## When there is no side

- **Tick rule**: uptick buy, downtick sell, zero tick repeats the last non-zero tick. Cheap and
  good on a one-tick-spread market traded on trade-level data; worse with wide spreads and on
  aggregated prints.
- **Lee-Ready (1991)**: above the prevailing mid a buy, below a sell, at the mid the tick rule.
  The prevailing quote is the last one strictly before the trade. The 5-second quote lag of the
  original paper corrected NYSE quotes that were recorded ahead of the trades that triggered them;
  do not apply it to exchange-timestamped crypto data.
- **Bulk volume classification** (Easley, López de Prado and O'Hara 2012): the buy share of a
  bar's volume is Phi(dP / sigma). `ofi.py` takes sigma from trailing bars only (the paper used
  the whole sample). BVC is a function of the bar's own return, so never regress that return on it.

Whatever you infer, say in the report that sides were inferred, with which rule, and that a
classification error flattens any measured relationship.
