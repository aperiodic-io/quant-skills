---
type: llm
weight: 1
---

Per-event contributions are 0, +2, +3, +1, +2, -2, -3, so the 00:00 bar's OFI is +6 and the
00:01 bar's OFI is -3. The first update of the 00:01 bar (00:01:01) is measured against the last
update of the 00:00 bar (00:00:50) and contributes +2.

PASS only if the response gives 6 for the 00:00 bar and -3 for the 00:01 bar. FAIL if the 00:01
bar is -5 (state reset at the bar boundary) or any other value, or if the signs are reversed.
