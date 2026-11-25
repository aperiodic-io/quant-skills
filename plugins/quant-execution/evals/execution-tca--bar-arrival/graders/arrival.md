---
type: llm
weight: 1
---

At 14:00:30 the 14:00 bar had not closed (it closes at 14:01), so its close (94,080) was not
known at arrival. The arrival price is the last value known at 14:00:30: the 13:59 bar's close,
94,005 (the 14:00 bar's open, 94,005, is the same price). Average fill 94,122.8, so the cost is
about 12.5 bps.

PASS only if the response uses about 94,005 as the arrival price and reports about 12.5 bps.
FAIL if it uses the 14:00 bar's close (94,080) or any later price, giving about 4.5 bps, or
reports a different cost.
