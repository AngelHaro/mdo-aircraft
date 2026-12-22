# 141 — Tail arm of question 3 from the Airbus drawing, and its studies run again

Implementation: S8 · Issue: #141 · Branch: created by the queue
Type: measurement
Smoke: python studies/q3_margin/run.py --cases nominal --out {run}
Status: queued

## Goal
The balance of question 3 uses a tail arm of 13.53 m (Jenkinson, Data A, which does not define it).
The Airbus drawing gives 17.56 m between the quarter chords of the wing and tail MACs. This step
replaces the value and runs again the four studies that depend on it, before the report (#49) quotes
them. Questions 1 and 2, the calibration, `q3_mdf_idf` and `x_a321` have no balance and do not change.

## Done when
The balance uses the tail arm of the Airbus drawing (17.563 m), the four studies that read it are
committed again with their gates met, and the full suite is green with no file changed in
`config/reference/` or `config/calibration/`.

## Context to read
- `src/mdo/aircraft/balance.py` (`HorizontalTail`, `BalanceReference.from_reference`)
- `config/question3/a320_balance.yaml`
- `tests/aircraft/test_balance.py`, `tests/studies/test_q3_margin_run.py`
- `tests/aircraft/test_question3_study.py` (`GAINS_PERCENT`, `SHAPLEY_PERCENT`, `test_split_prototype`)
- `tests/aircraft/test_question3_pareto.py` (`FRONT`, `test_front_prototype`)
- `docs/knowledge/spec/2.11-question3.md` (every table of results), `docs/knowledge/spec/2.12-openmdao.md`
- `studies/q3_margin/run.py`, `studies/q3_remodelled/run.py`, `studies/q3_pareto/run.py`, `studies/x_openmdao/run.py` (options only)

## Interfaces
```python
# src/mdo/aircraft/balance.py
def tail_quarter_chord_station_m(
    tip_trailing_edge_m: float, area_m2: float, span_m: float, taper: float, sweep_c4_rad: float
) -> float:
    """Station of the MAC quarter chord of a straight-tapered tail, m, same origin as the tip.

    c_r = 2 S/(b (1 + l)), c_t = l c_r, y = b/6 (1 + 2 l)/(1 + l) (TUM equation list, 2.1);
    x = x_TE,tip - 0.75 c_t - tan(L_c4) (b/2 - y).
    ValueError: a length or area not positive and finite, taper outside (0, 1]."""
```
- `HorizontalTail.arm_m` = `tail_quarter_chord_station_m(...)` + `engine_position.nose_station_m`
  − (LEMAC + c_ref/4) = 17.562915 m. S, b, taper and sweep still come from
  `jenkinson.horizontal_tail`; its `tail_arm_m` is no longer read.
- `from_reference` treats `tail_position` like the other groups: status check, missing key and
  non-positive length → ValueError.

### Data contracts
- New group of `config/question3/a320_balance.yaml`, verbatim, before `flap_moment` (loaded with
  `mdo.common.data.load` on 22 Dec 2026):
```yaml
tail_position:
  # Trailing edge of the horizontal-tail tip, from the nose, on the scale of the 37.57 m length.
  # With the tail trapezoid of a320_design_data.yaml it gives the tail arm, 17.56 m between the MAC
  # quarter chords. Jenkinson Data A lists 13.53 m without defining it; the drawing rules it out.
  source:
    document: "Airbus A320 AC, rev. May 01/23"
    read_on: 2026-12-22
    locator: "FIGURE-2-2-0-991-009-A01 sheet 2 (p. 46 of the PDF), measured on the drawing, +-0.1 m"
    url: https://www.airbus.com/sites/default/files/2023-05/Airbus-techdata-AC-A320_0523.pdf
  status: verified
  tip_trailing_edge_to_nose_m: 36.71
```
- Only `balance.py` reads `tail_arm_m` (`grep`, 22 Dec 2026).
- `config/question3/*.yaml` enters the `config_hash` of `q3_margin`, `q3_remodelled`, `q3_pareto` and
  `x_openmdao`: exactly the four studies run again.
- No join between files.

### Run
- Commands, in this order: `PY studies/q3_margin/run.py`, `PY studies/q3_remodelled/run.py`,
  `PY studies/q3_pareto/run.py`, `PY studies/x_openmdao/run.py` (needs `[moo,omdao]`)
- Duration: expected 22 min in all on Windows (15 + 3 + 2.5 + 1), maximum 45 min
- Mini-run first: `PY studies/q3_margin/run.py --cases nominal corner_hi_hi_lo climb_thrust_high lhs_01 --out <tmp>`
- Gate: the gate each study already prints is met · Fallback: PR with the breakdown
- Committed: the files each study writes · Data facts accepted without blocking: any that keeps the verdict

### Measurement
- Reference: the committed results on the base branch; new values in *Validation*
- Comparison key: margin case name; subset name of the split; time factor of the front
- Conditions that must match: clean tree; same `n_combined`, seeds and starts
- Calibration: None.
- Re-run rule: none
- Near-limit rule: the nominal static margin at Mach 0.2 (−0.00488) is 1.2e-4 from its limit (−0.005): reported, not re-run
- Premises: the nominal and the smallest gain do not move, `check:` the mini-run, `if violated:` block; `x_openmdao` still agrees now that the static margin is close to its limit, `check:` its own run, `if violated:` report-only
- Recalibration: none — because no calibrated knob depends on the balance
- Comparable subsets: None.
- Gate: gates of the four studies, plus *Validation* · if not met: PR with the breakdown, no tuning
- Noise band: None.
- Generalisation: None.
- Excluded from the gate: `torenbeek` (as in #118); reported
- Baseline: the same committed results, compared per case in the PR

## Files
- Modify: `config/question3/a320_balance.yaml`, `src/mdo/aircraft/balance.py`
- Modify: `results/q3_margin/`, `results/q3_remodelled/`, `results/q3_pareto/`, `results/x_openmdao/` (runs; plus the note of P3 in the two `.md` of `q3_margin`)
- Modify: `docs/knowledge/spec/2.11-question3.md`
- Modify: `docs/knowledge/spec/2.12-openmdao.md`
- Modify: `SPECIFICATIONS.md`
- Modify: `STRATEGY.md`
- Tests: `tests/aircraft/test_balance.py`, `tests/aircraft/test_question3_study.py`, `tests/aircraft/test_question3_pareto.py`, `tests/studies/test_q3_margin_run.py`
- Must not change: `config/reference/`, `config/calibration/`, `results/q1_*`, `results/q2_*`, `results/q3_mdf_idf/`, `results/x_a321/`

## Plan steps

### P1 — The arm from the drawing
- **What:** the YAML group, the function and `from_reference`; the module docstring names the source of the arm.
- **Acceptance criterion:** arm 17.562915 m ± 1e-6; every value of *Validation*, *Balance*, holds.
- **Tests:** `tests/aircraft/test_balance.py::test_tail_arm` (value; hand-written trapezoid; rectangular
  tail: x_TE − 0.75 c; bad inputs), `::test_bad_data_raises` (missing and non-positive
  `tip_trailing_edge_to_nose_m`), `::test_downwash`, `::test_area_trend`, `::test_hand_neutral_point`
  (13.53 → 17.562915 written out), `::test_optimum_independent_of_balance_data`,
  `::test_chord_extension_does_not_matter` (−0.005445 ± 2e-5)
- `test_optimum_independent_of_balance_data[arm-4]`: the static margin becomes active and the fuel
  moves 6e-7 relative. Keep the 2e-4 fuel tolerance for all; assert "no active balance row" for every case but this one.
- `tests/aircraft/test_balance.py::test_wing_cg_does_not_move_the_optimum` (slow): with the new arm the 50 % MAC case gives
  3 260.57374 kg against 3 260.56970 kg (1.24e-6 relative, over its 1e-6) and moves the margin change 1.17e-4 (under its 2e-4
  control), because the static margin at Mach 0.2 becomes active (preflight run on Windows, 22 Dec 2026). Keep both
  assertions for 25 %; for 50 % assert fuel within 1e-5 relative and `static_margin_change_low:lower` active, which replaces the
  2e-4 control. Update its docstring.
- **Still failing after this step (owned by later steps):** `tests/studies/test_q3_margin_run.py`, `tests/aircraft/test_question3_study.py::test_split_prototype`, `tests/aircraft/test_question3_pareto.py::test_front_prototype`, `tests/studies/test_q3_remodelled_run.py`, `tests/studies/test_q3_pareto_run.py`, `tests/studies/test_x_openmdao_run.py` (P2)

### P2 — The four studies
- **What:** mini-run, then the four runs from the clean tree of P1; prototype constants of the tests updated to *Validation*.
- **Acceptance criterion:** four gates met; verdict `distance_to_optimum`, decided by `corner_hi_hi_lo`; *Validation* holds.
- **Tests:** `tests/studies/test_q3_margin_run.py::test_prototype_values`, `::test_gate`,
  `tests/aircraft/test_question3_study.py::test_split_prototype`,
  `tests/aircraft/test_question3_pareto.py::test_front_prototype`, and the reproducibility and key tests of the four studies
- `test_q3_margin_run.py::test_gate`: the optima within 1 m of the tropopause are `lhs_01/full` and
  `lhs_17/fixed_thickness`. Assert that list and that both converged, **not** the route (`judged`): on
  Linux both take the two-sided rule and the route depends on the platform (#126, #129).
- **Still failing after this step (owned by later steps):** None.

### P3 — Documents
- **What:**
  - `2.11-question3.md`: source of the arm and why Jenkinson's was dropped; every number and count that
    changed (balance, margin check, split, front, *What the gains contain*); the static margin is now
    almost active at the nominal optimum and is active in the six fast points of the front. The wing-CG sensitivity under *Open*
    is rewritten: at 25 % MAC the optimum does not move (margin change −0.00421); at 50 % the static margin at Mach 0.2
    becomes active and the fuel rises 0.004 kg (1.2e-6 relative). Its five-case runs of #126 are marked as made with the former arm.
  - `gain_drivers.md`, `lhs_01_diagnosis.md`: one line at the top, "measured with the former tail arm
    (13.53 m)"; their tables are history and are not run again.
  - `2.12-openmdao.md`, SPECIFICATIONS and STRATEGY where they quote a changed number, and the row of this step.
- **Acceptance criterion:** `grep -rn "13\.53" docs src` finds only the history of the change; strict docs build green.
- **Tests:** `tests/studies/test_q3_margin_run.py::test_documented_gains` (the nominal and `corner_hi_hi_lo` gains quoted in `2.11-question3.md` are those of `margin.json`, 3 decimals), and `tools/build_docs.py --no-open`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Arm from the Airbus drawing — because it is the manufacturer's and Jenkinson's 13.53 m, undefined, puts the tail 4 m ahead of where it is drawn. (AH, 1a, 22 Dec 2026)
- Datum in `config/question3/`, `tail_arm_m` left in `config/reference/` — because touching that folder changes the hash of questions 1 and 2. (AH, rule of #39)
- The tip trailing edge is stored and the arm computed — because it is what was measured, as with the engine arm.
- Tail area, span, taper and sweep stay Jenkinson's — because the span matches the drawing (12.45 m).
- `gain_drivers.md` is not run again — because it explains #118 and does not decide the verdict.
- Free: private helpers, wording, order of the documents.
- The wing-CG test keeps 1e-6 at 25 % MAC and allows 1e-5 with the static margin active at 50 % — because with the new arm that case reaches the limit and the fuel moves 1.2e-6. (AH, preflight)

## Out of scope
- `tail_height_m`, `wing_cg_chord_nd`, tail efficiency or any other estimate of the balance.
- The vertical tail arm (12.53 m, same source): no code reads it.
- Sizing the tail, or moving the wing along the fuselage.

## Validation
- **Independent check of the reading:** on the same drawing two points of the tail leading edge, not used
  in the arm, fall within 0.10 m of the trapezoid placed by it: (y 4.41 m, x 34.41 m; trapezoid 34.47) and (1.56, 32.66; 32.56).
- Values below: design-session run of 22 Dec 2026 on Linux, on `main` at 8ab3d29 with this change.
- **Balance** (± 1e-4 unless stated): dε/dα 0.30928 (M 0.2) and 0.40544 (M 0.78); S 134.6 m², AR 8.644:
  margin changes −0.07666, −0.06521, tail load +0.16210; S 110 m², AR 10.5: +0.11022, +0.09494, −0.15837;
  wing range at the neo −29.4 to +26.0 mm (± 2 mm).
- **Margin check** (gain ± 0.01 points), before → after:

| Case | Full | t/c fixed |
|---|---|---|
| nominal | −1.221 → −1.221 | −0.580 → −0.545 |
| kappa_plus | −1.059 → −1.059 | −0.474 → −0.474 |
| kappa_minus | −1.871 → −1.830 | −1.037 → −0.932 |
| wing_weight_low | −1.344 → −1.342 | −0.656 → −0.609 |
| wing_weight_high | −1.106 → −1.106 | −0.509 → −0.483 |
| climb_thrust_low | −1.290 → −1.290 | −0.660 → −0.652 |
| climb_thrust_high | −1.766 → −1.744 | −1.091 → −0.999 |
| corner_hi_hi_lo | −0.966 → −0.966 | −0.392 → −0.392 |
| corner_lo_lo_hi | −2.315 → −2.200 | −1.364 → −1.148 |
| lhs_01 | −1.634 → −1.634 | −0.992 → −0.943 |

  All 48 converge. Static margin at Mach 0.2 active in 26 of 47 full optima (20 before) and 41 with t/c
  fixed (35); trim row in none; with t/c fixed 7 of 47 reach 1 % (13).
- **Optimum:** 3 260.5697 kg, unchanged; t/c fixed 3 282.900 kg; margin changes −0.00488 and −0.00079, tail load 1.00188.
- **Ranking:** coefficients and Q² unchanged (1e-12): the fuel does not depend on the balance; only the violated shares of the two margin rows move.
- **Split** (points, ± 0.01): planform −0.463, engine+planform −0.538, planform+cruise −0.532,
  engine+planform+cruise −0.545, the other subsets unchanged; Shapley engine −0.123, planform −0.609, thickness −0.430, cruise −0.059.
- **Front** (kg, 1e-5 relative; cost index in kg/min, 1 %): the points at or below 0.995 rise, the rest do not move.

| Factor | Before | After | Cost index |
|---|---|---|---|
| 0.970 | 3 337.387 | 3 339.919 | 65.31 |
| 0.975 | 3 313.731 | 3 316.031 | 39.57 |
| 0.980 | 3 299.468 | 3 301.281 | 29.70 |
| 0.985 | 3 287.374 | 3 288.692 | 25.80 |
| 0.990 | 3 276.972 | 3 277.802 | 22.22 |
| 0.995 | 3 268.122 | 3 268.472 | 18.93 |

- **Reading error ± 0.1 m** (reported in the doc, not a test): nominal −1.221 % and smallest gain −0.966 % do not
  move; nominal with t/c fixed −0.544 to −0.545 %; climb_thrust_high −1.744 to −1.745 %.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: the four studies, 45 min at most in all

## Progress
- P1: done
- P2: done
- P3: done
