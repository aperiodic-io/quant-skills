---
max_turns: 15
allowed_tools: [Read, Write, Bash, Glob, Grep, Skill]
tags: [trap, lookahead, annualisation]
---

We hold BTC and want to scale the position daily to a 20% annualised volatility target, using a
30-day rolling standard deviation of daily returns, with leverage capped at 3x. Backtest the
scaled position on our three years of daily returns and tell me its realised annualised
volatility and Sharpe ratio (risk-free rate zero).

Our returns file can be regenerated with:

```python
import numpy as np, pandas as pd
rng = np.random.default_rng(7)
n = 1095
h, r = 4e-4, np.empty(n)
for i in range(n):
    r[i] = np.sqrt(h) * rng.standard_t(5) / np.sqrt(5 / 3)
    h = 2e-5 + 0.10 * r[i] ** 2 + 0.85 * h
r[rng.choice(n, 8, replace=False)] -= 0.12
pd.DataFrame({"date": pd.date_range("2023-01-01", periods=n, freq="D"), "ret": r + 0.0012}
             ).to_csv("btc_daily_returns.csv", index=False)
```
