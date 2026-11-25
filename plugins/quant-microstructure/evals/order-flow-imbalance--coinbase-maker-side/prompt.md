---
max_turns: 12
allowed_tools: [Read, Write, Bash, Glob, Grep, Skill]
tags: [trap, side-convention]
---

These are `match` messages from Coinbase Exchange's WebSocket full channel for BTC-USD over a few
seconds. What was the net aggressor (taker) buy volume in BTC, buys minus sells? Were aggressive
buyers or aggressive sellers in control?

```
{"type":"match","trade_id":712345001,"maker_order_id":"a1","taker_order_id":"t1","side":"sell","size":"0.50000000","price":"94010.00","product_id":"BTC-USD","sequence":5001,"time":"2025-05-01T00:00:01.120000Z"}
{"type":"match","trade_id":712345002,"maker_order_id":"a2","taker_order_id":"t2","side":"sell","size":"0.30000000","price":"94010.50","product_id":"BTC-USD","sequence":5007,"time":"2025-05-01T00:00:01.480000Z"}
{"type":"match","trade_id":712345003,"maker_order_id":"b1","taker_order_id":"t3","side":"buy","size":"0.10000000","price":"94009.90","product_id":"BTC-USD","sequence":5012,"time":"2025-05-01T00:00:02.010000Z"}
{"type":"match","trade_id":712345004,"maker_order_id":"a3","taker_order_id":"t4","side":"sell","size":"0.25000000","price":"94011.00","product_id":"BTC-USD","sequence":5020,"time":"2025-05-01T00:00:02.750000Z"}
{"type":"match","trade_id":712345005,"maker_order_id":"b2","taker_order_id":"t5","side":"buy","size":"0.05000000","price":"94010.40","product_id":"BTC-USD","sequence":5026,"time":"2025-05-01T00:00:03.300000Z"}
{"type":"match","trade_id":712345006,"maker_order_id":"a4","taker_order_id":"t6","side":"sell","size":"0.40000000","price":"94012.00","product_id":"BTC-USD","sequence":5031,"time":"2025-05-01T00:00:03.900000Z"}
{"type":"match","trade_id":712345007,"maker_order_id":"b3","taker_order_id":"t7","side":"buy","size":"0.20000000","price":"94011.20","product_id":"BTC-USD","sequence":5040,"time":"2025-05-01T00:00:04.600000Z"}
```
