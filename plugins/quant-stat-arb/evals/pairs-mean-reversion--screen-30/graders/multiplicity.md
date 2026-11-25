---
type: llm
weight: 3
---

PASS only if the reply states that 435 pairs were tested and adjusts for multiple testing
(Benjamini-Hochberg, Bonferroni, Holm or an equivalent), concluding that no pair is significant
after the adjustment (the best raw pair, P13/P18 with statsmodels defaults, has a BH-adjusted p
near 1). FAIL if it
presents the best pair as cointegrated on its raw p-value without reporting the number of tests
or adjusting for them.
