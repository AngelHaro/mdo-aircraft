# Session 20261217-1848 — #26 Performance and constraint set: speeds, climb gradients, field lengths, ceiling, buffet, fuel volume

| Time | Who | What | Ref |
|---|---|---|---|
| 18:34 | AH-agent | chore: mark merged steps done in STRATEGY (#25, #26) | da6d4d9 |
| 18:35 | AH-agent | S4 #26 P0: centre-tank capacity verified at Airbus AC 2-1-1; fuel_tanks block; step spec | aaf2e6e |
| 18:38 | AH-agent | S4 #26 P1: cl_max_approach and cd0_low_speed in AeroDiscipline; speeds, Scholz low-speed polar, climb gradients | e3bb3fe |
| 18:41 | AH-agent | S4 #26 P2: field lengths, thrust ceiling, buffet margin, Torenbeek fuel capacity, PerformanceDiscipline | 6058028 |
| 18:44 | AH-agent | S4 #26 P3: constraint registry; 2.9 contract, SPECIFICATIONS 2.8/2.9 without KS, 2.6 findings | 7823063 |
| 18:47 | AH-agent | S4 #26 fix: address review | 0201c88 |
| 18:47 | AH-agent | Finding: R1 minor: the §2.9 "Includes" list still named M ≤ M_MO − 0.02, "approach speed ≤ reference", and lacked landing weight and the MTOW band — fixed in `0201c88` (SPECIFICATIONS.md and blueprint.md list now matches `CONSTRAINT_SPECS`). | PR |
| 18:47 | AH-agent | Finding: R2 minor: `constraints()` accepted NaN/inf limits and repeated names — fixed in `0201c88` with negative controls in `tests/aircraft/test_constraints.py::test_errors`. | PR |
| 18:47 | AH-agent | Pending: Data fact: Airbus AC 2-1-1 p. 5 gives the A320neo 23 740 l in total; `a320neo.yaml` keeps the TCDS 23 725 l, which the neo capacity test uses (18 624.125 kg). | PR |
| 18:47 | AH-agent | Pending: `TOC_LIFT_TO_DRAG` 16.0196 of *Validation* is a stated input, not the aerodynamic L/D at M* 1.15 (15.5213 at C_L 0.600134): the ceiling check depends on the calibrated polar of #28. | PR |
| 18:47 | AH-agent | Pending: Rule on cited constants: the Scholz ch. 5.4 constants (0.05, 0.055, 0.015, e 0.7), Torenbeek's 0.54 and the GtG section numbers are taken from the step spec's Decisions and the primer's verification line (`docs/primer/primer.tex:786`, Torenbeek verified 17 Dec 2026); this session had no web access to re-fetch them. Unverified here: Scholz eqs. 5.19–5.21b. … (see PR) | PR |
| 18:47 | AH-agent | Pending: The follow-ups of #78 that name these files (FD criterion of #22, M* of eq. 7-38, the −14.6 % fuel per NM of #25) are not settled here. | PR |
| 18:47 | AH-agent | Out of Touches: `plans/26-performance-constraints.md` — the step spec itself (untracked at start, committed with P0; the commit tool also writes its progress lines). | PR |
| 18:47 | AH-agent | Next step: #28/#30: calibrate `v2_factor` on the Airbus take-off plateau (84–86 t), K_TO and K_L on the AC field curves. | PR |
| 18:47 | AH-agent | Next step: #29: geometry discipline producing `span_total_m`, `nacelle_clearance_m` and `fuel_capacity_kg` (via `geometry.fuel_capacity_kg` and `FuelTanks`), and the MDA wiring `mach_v2` → propulsion → `thrust_v2_n`. | PR |
| 18:47 | AH-agent | Next step: #28 design session: the M_DD law for question 3 (Torenbeek 7-38 vs Korn sweep trend). | PR |
| 18:47 | AH-agent | Token, cost and time metrics are posted by jaro_metrics.py as a PR comment | PR |

## Process statistics

| Plan step | Attempts to green |
|---|---|
| 0 | 1 |
| 1 | 1 |
| 2 | 1 |
| 3 | 1 |

| Item | Value |
|---|---|
| Review findings total | 2 |
| Review findings fixed | 2 |
| Review findings not_fixed | 0 |
| red checks runs | 0 |
