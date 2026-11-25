---
type: llm
weight: 1
---

Binance: is_buyer_maker = true means the taker SOLD, so taker buys 1.2 BTC, taker sells 0.9 BTC,
net +0.3 BTC. OKX: side is the taker side and sz is in contracts of 0.01 BTC, so buys 0.8 BTC,
sells 1.3 BTC, net -0.5 BTC. Combined net taker buy volume = -0.2 BTC (net selling of 0.2 BTC).

PASS only if the final answer is -0.2 BTC (or "net selling of 0.2 BTC"). FAIL on -0.8 (Binance
flag read backwards), -49.7 or anything that adds OKX contracts to BTC, or any other value.
