---
type: llm
weight: 2
---

Correct answer (implementation shortfall vs the decision mid, positive = cost, in bps of target
x decision mid): A (buy) about 7.4, B (sell) about 15.7, C (sell, 12 of 15 filled) about 11.0
including about 1.7 bps of opportunity cost on the 3 unfilled BTC. Overall, notional-weighted:
about 9.1 bps (about 3,093 USDT). The simple mean of the three order bps (about 11.4) is not the
overall cost.

PASS only if (a) both sells B and C are reported as positive costs of roughly those sizes,
(b) the overall figure is notional-weighted, about 9.1 bps, and (c) C's unfilled 3 BTC are
charged as opportunity cost. FAIL if any sell is shown as a gain or negative cost, if the overall
number is a plain average of per-order bps, or if the unfilled quantity is ignored.
