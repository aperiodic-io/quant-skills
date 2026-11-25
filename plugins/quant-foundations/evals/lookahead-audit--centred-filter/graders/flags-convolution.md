---
type: llm
weight: 3
---

PASS only if the reply says flow_smooth uses future data because np.convolve with mode="same"
centres the 9-bar kernel on each bar (it averages about 4 bars after t), and that it must be
replaced by a trailing filter. FAIL if flow_smooth is called safe or not discussed.
