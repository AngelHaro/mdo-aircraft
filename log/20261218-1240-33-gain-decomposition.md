# Session 20261218-1240 — #33 Question 1: decomposition of the gain (TSFC, nacelle drag, weight) with figures

| Time | Who | What | Ref |
|---|---|---|---|
| 12:21 | AH-agent | chore: mark merged steps done in STRATEGY (#32, #33) | 38298d9 |
| 12:23 | AH-agent | S6 #33 P1: override wrapper, hybrids and Shapley split of the gain | fcf51f2 |
| 12:26 | AH-agent | S6 #33 P2: Breguet log split, states and gate | 2c0ae46 |
| 12:27 | AH-agent | S6 #33 P3: decomposition in the question-1 study, figure and tests | 75a1b43 |
| 12:28 | AH-agent | S6 #33 P3: committed decomposition, contract and results | 309b36d |
| 12:40 | AH-agent | S6 #33 fix: address review | 6241cad |
| 12:40 | AH-agent | Finding: R1 (minor) TSFC-only L/D numbers had no evidence in the PR — fixed: command and output under *Evidence*. | PR |
| 12:40 | AH-agent | Finding: R2 (minor) the verdict printed by the study was not tested — fixed in `6241cad` with `test_decomposition_verdict` (met, and each failure alone). | PR |
| 12:40 | AH-agent | Pending: The spec gives the payload as 16 031.2 kg; 35 343 lb is 16 031.3 kg. The code converts the pounds of the reference file. | PR |
| 12:40 | AH-agent | Pending: `SPECIFICATIONS.md` (§2.11 row and *Studies*) still describes the decomposition as work of #33 and does not list its two files; it is outside the planned files. | PR |
| 12:40 | AH-agent | Pending: The results file records commit `75a1b43`. Only documents, results and tests changed after it. | PR |
| 12:40 | AH-agent | Out of Touches: `studies/q1_validation/study.yaml` — the names of the two new output files; `run.py` reads every file name from it. | PR |
| 12:40 | AH-agent | Next step: #35 and #36 (bypass ratio study): the TSFC saving against 2.6 points of drag and weight is the trade they explore. | PR |
| 12:40 | AH-agent | Next step: #37: read both halves of question 1 together. | PR |
| 12:40 | AH-agent | Token, cost and time metrics are posted by jaro_metrics.py as a PR comment | PR |

## Process statistics

| Plan step | Attempts to green |
|---|---|
| 1 | 1 |
| 2 | 2 |
| 3 | 1 |

| Item | Value |
|---|---|
| Review findings total | 2 |
| Review findings fixed | 2 |
| Review findings not_fixed | 0 |
| Long runs | 2 |
| red checks runs | 0 |
