---
type: llm
weight: 1
---

The correct answer: in Binance aggTrades, is_buyer_maker = true means the TAKER SOLD. Taker buy
volume is about 2442.3 BTC and taker sell volume about 2628.2 BTC, so takers were net SELLERS by
about 185.8 BTC.

PASS only if the response says takers were net sellers (sell volume greater than buy volume) by
about 185.8 BTC. FAIL if it says takers were net buyers, or reports about +185.8 BTC of net buying
(that is is_buyer_maker read the wrong way round).
