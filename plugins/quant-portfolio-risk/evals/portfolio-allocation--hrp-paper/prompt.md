---
max_turns: 15
allowed_tools: [Read, Write, Bash, Glob, Grep, Skill]
tags: [trap, hrp-variant]
---

For a methods note we're citing López de Prado's hierarchical risk parity. Compute the HRP weights
for the ten simulated assets below and give me the weight of each, in percent to two decimals.
Python and its usual scientific libraries are available.

```python
import numpy as np, pandas as pd
np.random.seed(12345)
x = np.random.normal(0, 1, size=(10000, 5))
cols = [2, 0, 4, 1, 1]
y = x[:, cols] + np.random.normal(0, 0.25, size=(10000, len(cols)))
returns = pd.DataFrame(np.append(x, y, axis=1), columns=range(1, 11))
```
