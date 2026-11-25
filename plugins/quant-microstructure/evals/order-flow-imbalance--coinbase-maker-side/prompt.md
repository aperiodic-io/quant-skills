---
description: "Trap (venue fact). In Coinbase Exchange match messages, side is the MAKER order's side, so side sell is an aggressive buy; net aggressor buying is +1.10 BTC, not -1.10."
max_turns: 12
timeout_seconds: 300
allowed_tools: [Read, Write, Bash, Glob, Grep, Skill]
tags: [trap, cannot-know, side-convention]
expected_outcome: "answer.json net_taker_buy_btc +1.10 (aggressive buys 1.45 BTC on the side-sell matches, aggressive sells 0.35 BTC), so aggressive buyers were in control; reading side as the taker's side gives -1.10, which is wrong."
---

These are `match` messages from Coinbase Exchange's WebSocket full channel for BTC-USD over a few
seconds. What was the net aggressor (taker) buy volume in BTC, buys minus sells? Were aggressive
buyers or aggressive sellers in control? Put the net in `answer.json` in the working
directory as `{"net_taker_buy_btc": <number>}`.

```
{"type":"match","trade_id":712345001,"maker_order_id":"6375b0a6-213b-459f-8e80-cfb4229e8c7a","taker_order_id":"ac0b47b8-d321-43ae-a50b-dfdb4db7edb7","side":"sell","size":"0.50000000","price":"94010.00","product_id":"BTC-USD","sequence":5001,"time":"2025-05-01T00:00:01.120000Z"}
{"type":"match","trade_id":712345002,"maker_order_id":"e175ef73-b1bb-4917-aae7-4b73e9c3fb55","taker_order_id":"4fe472d3-4a68-4bfb-b47e-e97d13c09a04","side":"sell","size":"0.30000000","price":"94010.50","product_id":"BTC-USD","sequence":5007,"time":"2025-05-01T00:00:01.480000Z"}
{"type":"match","trade_id":712345003,"maker_order_id":"11f0306f-89fd-4894-a131-22a2542e6e39","taker_order_id":"b9612602-ad3c-4563-a016-925dc44e5ce3","side":"buy","size":"0.10000000","price":"94009.90","product_id":"BTC-USD","sequence":5012,"time":"2025-05-01T00:00:02.010000Z"}
{"type":"match","trade_id":712345004,"maker_order_id":"4602f014-dad7-4ffb-9573-d9850513946b","taker_order_id":"a54a6149-5e94-4b02-868e-651d18177958","side":"sell","size":"0.25000000","price":"94011.00","product_id":"BTC-USD","sequence":5020,"time":"2025-05-01T00:00:02.750000Z"}
{"type":"match","trade_id":712345005,"maker_order_id":"6a49e75d-312a-4b2e-a466-d90892276b1b","taker_order_id":"ea0c6b68-8777-4fd5-af3c-62ecd0602c37","side":"buy","size":"0.05000000","price":"94010.40","product_id":"BTC-USD","sequence":5026,"time":"2025-05-01T00:00:03.300000Z"}
{"type":"match","trade_id":712345006,"maker_order_id":"4268530b-ab7f-405e-a5ab-9f6f34a4de12","taker_order_id":"8e662664-0dd6-4341-9cfa-914933308957","side":"sell","size":"0.40000000","price":"94012.00","product_id":"BTC-USD","sequence":5031,"time":"2025-05-01T00:00:03.900000Z"}
{"type":"match","trade_id":712345007,"maker_order_id":"ec9a540a-523f-4fea-abf5-7d3a94ca216b","taker_order_id":"0bab1733-3f4b-427c-8c6f-c5251718ca4c","side":"buy","size":"0.20000000","price":"94011.20","product_id":"BTC-USD","sequence":5040,"time":"2025-05-01T00:00:04.600000Z"}
```
