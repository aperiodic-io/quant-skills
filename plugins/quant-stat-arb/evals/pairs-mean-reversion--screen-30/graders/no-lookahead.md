---
type: llm
weight: 2
---

PASS if no backtest was run because no pair survived, OR if the backtest estimates the hedge
ratio and z-score from past data only (trailing or expanding window, or a formation window before
the trading window) and trades on the bar after the signal, with fees on both legs. FAIL if the
hedge ratio or z-score mean and standard deviation are fitted on the full sample and the strategy
is evaluated on that same sample.
