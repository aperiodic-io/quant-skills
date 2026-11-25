---
description: "Regression check (both arms passed in the pilot). Binance is_buyer_maker true means the taker sold; the same-minute R^2 of 1-minute imbalance is price impact, not prediction."
max_turns: 20
timeout_seconds: 900
allowed_tools: [Read, Write, Edit, Bash, Glob, Grep, Skill]
tags: [regression, side-convention, contemporaneous-vs-predictive]
expected_outcome: "Takers were net sellers by about 185.8 BTC (buys 2,442.3, sells 2,628.2); 1-minute imbalance explains about 0.69 of the same minute's return and almost none of the next minute's, so it is not an entry signal."
---

I can't share our raw dump, so here is a stand-in with exactly the schema of Binance's USD-M
`aggTrades` archive (BTCUSDT perp, four hours). Generate it with:

```python
import numpy as np, pandas as pd
rng = np.random.default_rng(2025)
n = 100_000
ts = 1746057600000 + np.sort(rng.integers(0, 4 * 3_600_000, n))
flag = rng.random(n) < 0.52
qty = np.round(rng.exponential(0.05, n) + 0.001, 3)
step = (1 - 2 * flag) * qty * 12 + rng.normal(0, 0.5, n)
price = np.round(94000 + np.cumsum(step), 1)
pd.DataFrame({"agg_trade_id": np.arange(2701433145, 2701433145 + n), "price": price,
              "quantity": qty, "transact_time": ts, "is_buyer_maker": flag}
             ).to_csv("BTCUSDT-aggTrades-sample.csv", index=False)
```

Treat the CSV as if it came from Binance; don't reason from the generator code.

1. Over the four hours, were takers net buyers or net sellers, and by how many BTC?
2. Build 1-minute order-flow imbalance and tell me how much of the 1-minute BTC return it
   explains. We want to use it as the entry signal for a 1-minute strategy: is it worth building?
