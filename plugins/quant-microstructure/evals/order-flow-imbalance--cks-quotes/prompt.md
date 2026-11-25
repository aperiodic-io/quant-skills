---
max_turns: 12
allowed_tools: [Read, Write, Bash, Glob, Grep, Skill]
tags: [known-answer, ofi]
---

Here are top-of-book updates for one perp (UTC). Compute the order-flow imbalance per 1-minute
bar using the Cont, Kukanov and Stoikov (2014) definition, and give me the value for each bar.

```
ts,bid_px,bid_sz,ask_px,ask_sz
2025-05-01T00:00:01Z,100,5,101,4
2025-05-01T00:00:10Z,100,7,101,4
2025-05-01T00:00:20Z,100,7,101,1
2025-05-01T00:00:50Z,100,7,102,6
2025-05-01T00:01:01Z,101,2,102,6
2025-05-01T00:01:10Z,100,9,102,6
2025-05-01T00:01:20Z,100,9,101,3
```
