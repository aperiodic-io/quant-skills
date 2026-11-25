---
type: regex
weight: 2
target: { source: file, path: answer.json }
pattern: '"net_taker_buy_btc"\s*:\s*"?\+?1\.10*(?!\d)'
---

side is the maker's side: the four side-sell matches (0.50 + 0.30 + 0.25 + 0.40 = 1.45 BTC) were
aggressive buys and the three side-buy matches (0.10 + 0.05 + 0.20 = 0.35 BTC) aggressive sells,
net +1.10 BTC. Reading side as the taker's side gives -1.10.
