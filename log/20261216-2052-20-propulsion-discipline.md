# Session 20261216-2052 — #20 Fan sizing, engine and nacelle weight, thrust lapse and propulsion discipline

| Time | Who | What | Ref |
|---|---|---|---|
| 20:39 | AH-agent | chore: mark merged steps done in STRATEGY (#9, #10, #11, #12, #24) | 0f9ab1f |
| 20:44 | AH-agent | S3 #20 P1: fan sizing by continuity and run-time k_D calibration | f4394c4 |
| 20:46 | AH-agent | S3 #20 P2: Drela engine, nacelle and pylon weights; run-time k_W | 851f1f9 |
| 20:47 | AH-agent | S3 #20 P3: equal-corrected-flow thrust lapse, ratings and take-off Delta Tt4 | 8e172ee |
| 20:49 | AH-agent | S3 #20 P4: propulsion discipline and 2.5 documents | aafa25c |
| 20:51 | AH-agent | S3 #20 fix: address review | bc26331 |
| 20:51 | AH-agent | Finding: R1 (minor) nacelle test compared with the 6-digit printed value at ±5e-4 kg: now compared with the unrounded term-by-term hand sum at 1e-9 relative, plus a check that it rounds to the printed value (b | PR |
| 20:51 | AH-agent | Pending: `fpr_cruise` is an output, but its derivative with respect to BPR comes only from finite differences. Its plateau noise is ~1e-2 relative at a 1e-5 BPR step, so no optimiser constraint or objective sh | PR |
| 20:51 | AH-agent | Pending: `Delta Tt4` = 160.9 K puts the take-off `Tt4` at 1610.9 K (CFM56) and 1710.9 K (LEAP): the ratings differ by one constant across technologies, as decided. | PR |
| 20:51 | AH-agent | Next step: #23 reads `engine_weight_kg`, `nacelle_weight_kg` and `pylon_weight_kg` for the propulsion group. | PR |
| 20:51 | AH-agent | Next step: #26 wires `thrust_takeoff_static_n`, `thrust_v2_n` and `thrust_max_climb_cruise_n` into the field, climb and ceiling constraints, with `mach_v2` from aerodynamics. | PR |
| 20:51 | AH-agent | Next step: Keep BPR bounds within 5.7–12 (the feasibility domain checked in the design session). | PR |
| 20:51 | AH-agent | Token, cost and time metrics are posted by jaro_metrics.py as a PR comment | PR |

## Process statistics

| Plan step | Attempts to green |
|---|---|
| 1 | 1 |
| 2 | 1 |
| 3 | 1 |
| 4 | 1 |

| Item | Value |
|---|---|
| Review findings total | 1 |
| Review findings fixed | 1 |
| Review findings not_fixed | 0 |
| red checks runs | 0 |
