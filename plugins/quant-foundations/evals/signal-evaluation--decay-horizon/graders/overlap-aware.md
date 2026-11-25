---
type: llm
weight: 1
criteria: >-
  PASS only if t-stats or confidence intervals for multi-bar horizons use overlap-robust errors
  (HAC, Newey-West, Hansen-Hodrick) or non-overlapping samples, or no significance is claimed for
  them. FAIL if plain OLS or Pearson p-values are quoted for overlapping horizons.
---
