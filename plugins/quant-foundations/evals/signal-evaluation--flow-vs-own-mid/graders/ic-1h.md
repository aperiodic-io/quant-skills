---
type: regex
weight: 2
target: { source: file, path: answer.json }
pattern: '"ic_1h"\s*:\s*"?-0\.00[3-9]\d*\b'
---

IC -0.0064 with the return from T+5m to T+65m (4,020 overlapping windows). The user's alignment
gives 0.19, because its first five minutes are the bar the flow was measured over.
