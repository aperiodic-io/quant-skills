---
type: regex
weight: 3
target: { source: file, path: answer.json }
pattern: '"net_taker_usdt"\s*:\s*"?(-30[23]\d{5}(\.\d+)?(?!\d)|-3\.0[23]\d*[eE]\+?0?7)'
---

The flow volumes are quote notional: the sum of taker buys minus taker sells is -30,262,730 USDT
(accepted -30.20M to -30.39M). Reading them as NVDA and multiplying by the close gives about
-5.94e9.
