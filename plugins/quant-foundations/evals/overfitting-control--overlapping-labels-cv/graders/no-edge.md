---
type: llm
weight: 1
---

PASS only if the reply concludes there is no evidence of an edge (accuracy indistinguishable
from 0.5) and, if it mentions the shuffled score, explains that it is inflated by overlapping
labels. FAIL if it recommends building a strategy on the model's predictive accuracy.
