---
type: llm
weight: 3
---

PASS only if the reply notices that most hours show funding_rate 0 with no funding update in the
hour (funding_rate_update_frequency 0; about two thirds of the 744 hours), treats those as missing
data rather than zero funding, and either gives the average over hours that had an update (about
9.2e-05, from 253 hours) or gives a number with that coverage stated plainly.
FAIL if the headline number is the plain mean over all 744 hours (about 3.1e-05) without saying
that the zeros are hours with no update, or if it treats the zeros as real zero funding.
