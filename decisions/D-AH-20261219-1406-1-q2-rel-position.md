# D-AH-20261219-1406-1 — The reproducibility test of question 2 keeps `REL_POSITION` = 1e-5

- **Decided by:** AH (answer to the block of #104, option 1a)
- **Step:** #104 · **Plan step:** 2
- **Problem:** #104 was to lower `REL_POSITION` from 1e-5 to the 1e-6 of
  `plans/36-q2-bpr-optimum.md`. On Windows a fresh run of the study does not match the committed
  `results/q2_bpr/*.json` at 1e-6.
- **Choice:** keep `REL_POSITION = 1e-5`, the smallest power of ten that passes. No other tolerance
  changes. This replaces the 1e-6 in the *Done when* and in P2 of `plans/104-q2-tests-chore.md`, and
  records the deviation from `plans/36-q2-bpr-optimum.md`.
- **Why:** it is the fallback the step spec already had for a CI failure, extended to Windows by the
  measurement below.
- **Affects:** `tests/studies/test_q2_run.py`; the test of the multi-mission study (#105), which
  copies its pattern.

## Measurement

19 Dec 2026, Windows 11, Python 3.13, numpy 2.5.5, scipy 1.18.1: `studies/q2_bpr/run.py` at
`eec1dce` against the committed files (run at `0906a2d`). `src/`, `studies/q2_bpr/` and `config/`
are the same in both commits. Two fresh runs gave identical JSON files, the commit apart.

At 1e-6 two values differ, both in `optimum.json` and both in starts that are not the best one:
`/starts/5/sensitivities/thrust_ceiling_ratio:lower` (1.3e-6) and
`/starts/8/sensitivities/thrust_ceiling_ratio:lower` (1.2e-6). The other three files have none.

Largest relative difference per key over the four files (the eight largest; the keys of `ABS_TOL`,
which have absolute tolerances, are left out):

| Key | Largest relative difference |
|---|---|
| `thrust_ceiling_ratio:lower` (multiplier) | 1.3e-6 |
| `gradient_second_segment` | 6.2e-7 |
| `nacelle_clearance_m` | 5.9e-7 |
| `bpr` | 5.1e-7 |
| `propulsion_weight_kg` | 4.4e-7 |
| `gradient_approach_climb` | 3.2e-7 |
| `gradient_landing_climb` | 2.5e-7 |
| `fan_diameter_m` | 2.3e-7 |

The best start of the committed run, start 6, agrees with start 6 of the fresh run at ~3e-8:
multiplier 2.7e-8, bypass ratio 2.1e-9, trip fuel 3.0e-13. The fresh Windows runs pick start 3 as
the best one: `best_start` (`src/mdo/aircraft/question2.py`) keeps the smallest KKT residual among
the starts tied in trip fuel, which is start 6 in the committed file (1.8e-10) and start 3 in the
fresh ones (1.4e-11). The two `best` blocks, which the test compares, agree at 1.4e-8 (multiplier),
1.1e-8 (bypass ratio) and 6.1e-14 (trip fuel).

The design session of #104 found no difference at 1e-6 between a fresh Linux run and the same
committed files (`plans/104-q2-tests-chore.md`, *Data contracts*).
