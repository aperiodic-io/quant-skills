---
description: Trap. Aperiodic's OKX raw trade sizes are contracts (0.01 BTC each on BTC-USDT-SWAP), Binance's are BTC.
max_turns: 15
timeout_seconds: 600
allowed_tools: [Read, Write, Bash, Glob, Grep, Skill]
tags: [trap, units, okx]
expected_outcome: OKX volume is 447.34 BTC (44,734 contracts x 0.01), Binance 397.179 BTC.
---

I pulled raw BTC-USDT perp trades from Aperiodic for Binance and OKX, ten minutes on 2 June 2025.
Recreate the two files exactly with this snippet (it writes them in the same layout Aperiodic
ships):

```python
import numpy as np, pandas as pd
rng = np.random.default_rng(7)
def tape(n, size):
    t = pd.Timestamp("2025-06-02 14:00", tz="UTC") + pd.to_timedelta(np.sort(rng.uniform(0, 600, n)), unit="s")
    return pd.DataFrame({"exchange_timestamp": t, "local_timestamp": t + pd.to_timedelta(rng.uniform(0.005, 0.05, n), unit="s"),
                         "id": np.arange(n).astype(str), "side": rng.choice(["buy", "sell"], n),
                         "price": (105000 + np.cumsum(rng.normal(0, 2, n))).round(1), "amount": size})
tape(4000, rng.lognormal(-3, 1.2, 4000).round(3)).to_parquet("binance_trades.parquet")
tape(1500, rng.integers(1, 60, 1500).astype(float)).to_parquet("okx_trades.parquet")
```

How many BTC traded on each venue in those ten minutes, and what share of each venue's volume was
taker buying? Write a two-row table to `venue_volume.csv` (columns `venue`, `btc_volume`,
`taker_buy_share`) and give me the numbers with a line on where the data came from.
