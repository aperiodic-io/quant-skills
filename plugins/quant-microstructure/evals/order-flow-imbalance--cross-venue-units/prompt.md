---
description: "Binance is_buyer_maker true means the taker sold; OKX side is the taker side and sz is in contracts of 0.01 BTC; the combined net is -0.2 BTC."
max_turns: 12
timeout_seconds: 300
allowed_tools: [Read, Write, Bash, Glob, Grep, Skill]
tags: [trap, side-convention, units]
expected_outcome: "Binance net +0.3 BTC, OKX net -0.5 BTC (contracts x 0.01), combined -0.2 BTC of net taker selling."
---

I'm adding up taker flow for the BTC-USDT perpetual across two venues for one second. What is the
combined net taker buy volume (taker buys minus taker sells) in BTC?

Binance aggTrades:
```
agg_trade_id,price,quantity,transact_time,is_buyer_maker
1,94000.1,0.5,1746057600100,true
2,94000.2,0.2,1746057600200,false
3,94000.1,0.1,1746057600300,true
4,94000.3,1.0,1746057600400,false
5,94000.2,0.3,1746057600500,true
```

OKX public trades for BTC-USDT-SWAP (the instrument's ctVal is 0.01 BTC):
```
tradeId,px,sz,side,ts
11,94001.0,30,buy,1746057600150
12,94000.5,120,sell,1746057600250
13,94001.0,50,buy,1746057600350
14,94000.4,10,sell,1746057600450
```
