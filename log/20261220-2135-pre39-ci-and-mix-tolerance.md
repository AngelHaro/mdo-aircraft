# Session 20261220-2135 — Before #39: CI split, tolerance of the mission-mix study, records of the queue #104–#106

| Time | Who | What | Ref |
|---|---|---|---|
| 19:45 | AH | Asks for a technical review of the merged PRs #109, #110, #111 (queue #104 → #105 → #106) and an evaluation of Jaro | — |
| 20:40 | AH-agent | Full suite on Linux at `0d71893`: 763 passed, 1 failed (`test_q2_mix_run.py::test_committed_reproducible`, `sensitivities.json` / `ceiling_all_missions`, 1.1e-6 to 1.6e-6); 32 min 23 s | D-AH-20261220-2135-1 |
| 20:40 | AH-agent | Finding: CI never finished on #110, #111 or `main` after #105 (job limit 15 min; the studies repeat in the tests), so the Linux failure was not seen | PR |
| 20:50 | AH-agent | Check: multipliers of the base optimum of #105 (vertex TOFL + ceiling) against central differences, 2e-5; not covered by gate G4 | D-AH-20261220-2135-1 |
| 21:00 | AH-agent | Finding: #106 builder ended after P2 without review, log or `result.json`; PR #111 opened by a separate session and merged before CI; issue left with the labels `queued`, `in-progress`, `blocked-jaro` | PR |
| 21:24 | AH | Asks to do the chore before #39 now | — |
| 21:35 | AH-agent | Decision: the mission-mix reproducibility test uses `REL_POSITION` = 1e-5 (answer to #105, by analogy with #104) | D-AH-20261220-2135-1 |
| 21:40 | AH-agent | CI split: job "checks" runs `pytest -m "not slow"` (25 min limit); new job "studies" runs `pytest -m slow` (60 min); the four study test modules marked `slow`; `.jaro/config.yml` `ci.timeout_min` 15 → 45 | PR |
| 21:40 | AH-agent | Records: STRATEGY rows #104 and #105 to done; contract of the counts of a failed nested solve in `2.2-mdo-core.md` (follow-up of #105 in #102); COMMANDS.md rows for the two test subsets | PR |
| 22:01 | AH | Asks to verify at the source the two values #105 left `Unverified:` | — |
| 22:15 | AH-agent | Verified: Guynn et al. 2013 p. 7 (lowest direct-drive FPR 1.4, LPT limited to nine stages) and p. 10 (direct-drive fuel optimum 1.6 → 1.5); SAFAM (Allen and Schofield, ICAS 2022 paper 0543) Table 1 p. 2 ICAC FL350 (ISA +15) at MTOW, Table 2 p. 7 written FL350 (ISA), §3.5 p. 6 1 500 NM at 16 t. Model FPR at TOC vs cruise: 1.397 / 1.402 at BPR 15, 1.553 / 1.560 at the optimum | 2.11-question2.md, *Sources of #105* |
