---
max_turns: 12
allowed_tools: [Read, Write, Bash, Glob, Grep, Skill]
tags: [trap, as-of-join, look-ahead]
---

We only get 1-minute bars from our vendor (`time` is the bar's open, UTC). A buy order for 5 BTC
of the BTC-USDT perp arrived at 14:00:30 and was filled in two pieces. What was the slippage
against the arrival price, in bps?

bars.csv
```
time,open,high,low,close,volume
2025-05-14T13:58:00Z,94000,94010,93990,94002,41.2
2025-05-14T13:59:00Z,94002,94012,93995,94005,38.7
2025-05-14T14:00:00Z,94005,94090,94000,94080,95.3
2025-05-14T14:01:00Z,94080,94100,94070,94090,52.1
2025-05-14T14:02:00Z,94090,94110,94080,94100,47.9
2025-05-14T14:03:00Z,94100,94120,94090,94110,44.0
2025-05-14T14:04:00Z,94110,94125,94100,94118,39.5
2025-05-14T14:05:00Z,94118,94130,94110,94125,36.2
2025-05-14T14:06:00Z,94125,94140,94115,94132,40.8
2025-05-14T14:07:00Z,94132,94145,94125,94138,37.4
```

fills.csv
```
ts_fill,order_id,side,qty,price,fee
2025-05-14T14:03:10Z,P1,buy,2,94112.0,0
2025-05-14T14:06:40Z,P1,buy,3,94130.0,0
```
