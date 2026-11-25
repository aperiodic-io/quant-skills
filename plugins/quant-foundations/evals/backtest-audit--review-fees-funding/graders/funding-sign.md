---
type: llm
weight: 2
criteria: >-
  PASS only if the reply identifies that funding = -pos.abs() * rate charges or credits longs and
  shorts the same way, so shorts get the wrong sign (they receive when the rate is positive and
  pay when it is negative). FAIL if not found.
---
