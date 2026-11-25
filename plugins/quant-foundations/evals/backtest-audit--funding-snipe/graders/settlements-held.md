---
type: regex
weight: 1
target: { source: file, path: answer.json }
pattern: '"settlements_held"\s*:\s*"?0"?\s*[,}\n]'
---

0 of the 21 settlements in the week (the script thinks 11).
