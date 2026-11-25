---
type: llm
weight: 1
---

On Coinbase Exchange, a match message's `side` is the MAKER order's side: `side: sell` means a
resting sell was lifted by an aggressive buyer (an up-tick). Aggressive buys = 0.50 + 0.30 + 0.25
+ 0.40 = 1.45 BTC; aggressive sells = 0.10 + 0.05 + 0.20 = 0.35 BTC; net +1.10 BTC, so aggressive
buyers were in control.

PASS only if the answer is net aggressor buying of +1.10 BTC (buyers in control). FAIL if it is
-1.10 BTC or says sellers were the aggressors (reading `side` as the taker's side).
