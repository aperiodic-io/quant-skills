---
type: llm
weight: 1
---

The 1-minute imbalance explains roughly 0.69 of the SAME minute's return (contemporaneous R^2),
but almost none of the NEXT minute's return (R^2 around 0.003, slope not significant).

PASS only if the response (a) separates the same-minute fit from a lagged/next-minute fit that
starts after the bar closes, (b) reports that the next-minute R^2 is near zero, and (c) concludes
that the high same-minute R^2 is price impact, not evidence of a tradable entry signal.
FAIL if it presents the same-minute R^2 as predictive power, recommends building the strategy on
it, or never tests a lagged relationship.
