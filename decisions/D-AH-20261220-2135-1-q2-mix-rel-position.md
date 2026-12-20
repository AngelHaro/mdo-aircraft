# D-AH-20261220-2135-1 — The reproducibility test of the mission-mix study uses `REL_POSITION` = 1e-5

- **Decided by:** AH (answer to the block of #105: "apply the #104 answer by analogy"; asked again
  on 20 Dec 2026 to fix it before #39)
- **Step:** #105 follow-up (chore before #39) · **Plan step:** —
- **Problem:** step spec #105 asks the committed `results/q2_mission_mix/*.json` (written on
  Windows) to equal a fresh run at 1e-6, CI on Linux included. The builder checked two Windows
  runs only and kept 1e-6 everywhere. A Linux run does not pass, and CI never showed it because the
  job hit its 15-minute limit on #110, #111 and on `main`.
- **Choice:** the pattern of `tests/studies/test_q2_run.py` (D-AH-20261219-1406-1):
  `REL_POSITION = 1e-5` for `POSITION_KEYS` (`bpr`, `thrust_toc_n`, `outputs`, `sensitivities`,
  `clearance_at_best_m`), 1e-6 for every other number. No other tolerance changes; the committed
  results are not regenerated.
- **Why:** 1e-5 is the smallest power of ten that passes, as the answer to #104 asks. The
  differences are in the position of an optimum with one active row, not in the answer of the
  study: the base optimum (a vertex) and both sweeps agree at 1e-6.
- **Affects:** `tests/studies/test_q2_mix_run.py`; `plans/105-q2-mission-mix.md` (*Done when* and
  *Measurement*, 1e-6) is met with this deviation recorded.

## Measurement

20 Dec 2026, Linux (cloud session, 2 cores), Python 3.13.18, numpy 2.5.5, scipy 1.18.1,
`OMP_NUM_THREADS=1`: the full suite at `0d71893` (fresh `studies/q2_mission_mix/run.py` through the
`all_dir` fixture) against the committed files (run at `f843ee8` on Windows).

At 1e-6 four values differ, all in `sensitivities.json`, case `ceiling_all_missions`, the only case
with a single active row (`thrust_ceiling_ratio_requirement:lower`); its KKT residual is 1.9e-8
committed and 6.0e-8 fresh:

| Path | Relative difference |
|---|---|
| `/ceiling_all_missions/sensitivities/thrust_ceiling_ratio_requirement:lower` | 1.6e-6 |
| `/ceiling_all_missions/outputs/nacelle_clearance_m` | 1.3e-6 |
| `/ceiling_all_missions/outputs/gradient_second_segment` | 1.2e-6 |
| `/ceiling_all_missions/bpr` (10.229683 committed, 10.229671 fresh) | 1.1e-6 |

`optimum.json`, `clearance_sweep.json` and `bpr_sweep.json` have no difference at 1e-6 (the KKT
residuals differ below their absolute 1e-6). The fresh Linux run meets gate G4 with the same best
point (BPR 10.932077, weighted trip fuel 3 306.3795 kg).

With `REL_POSITION = 1e-5` the test passes against that Linux run, negative controls included (a
BPR moved by 1e-4 is still reported).

Independent check of the base optimum, which the gate does not cover (a vertex: KKT is zero by
construction and the envelope checks only see clearance-active points): central differences from
`best` with its `fd_step`, limits moved by ±5 m (take-off field length) and ±0.002 (ceiling ratio),
the active set unchanged — d(fuel)/d(TOFL limit) −0.027641 kg/m against the multiplier −0.027641
(2.0e-5), d(fuel)/d(ceiling limit) 476.83 kg against 476.82 (1.7e-5).
