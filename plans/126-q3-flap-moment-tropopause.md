# 126 — Question 3 before #40: flap moment of each wing, tropopause in `optimise_q3`, margin run again

Implementation: S8 · Issue: #126 · Branch: created by the queue
Type: measurement
Smoke: None.
Status: queued

## Goal
Close two open points of question 3 before the final optimum (#40): the pitching moment with landing flaps
is computed for each wing from a published method instead of a fixed estimate (−0.35), and
`optimise_q3` judges an optimum at the tropopause by itself, so #40, #41 and #42 share one rule. Both
change the committed margin check (#118), which is run again.

## Done when
`python studies/q3_margin/run.py` prints `Gate: met` with the new flap moment, the committed
`results/q3_margin/margin.json` is that run, and `optimise_q3` returns the optimum of `lhs_01` converged.

## Context to read
- `docs/knowledge/spec/2.11-question3.md` §Balance, §Margin check, §Open
- `src/mdo/aircraft/balance.py`, `src/mdo/aircraft/question3.py`, `src/mdo/aircraft/question3_margin.py`
- `src/mdo/aircraft/aero/highlift.py` (`calibrate_high_lift`, `flapped_area_ratios`, `DELTA_CL_FOWLER`)
- `config/question3/a320_balance.yaml`; `config/reference/a320_design_data.yaml` lines 33–37
- `tests/aircraft/test_balance.py`, `tests/aircraft/test_question3_margin.py`,
  `tests/studies/test_q3_margin_run.py`; `decisions/D-AH-20261221-1500-1-optimum-at-the-tropopause.md`

## Interfaces
`config/question3/a320_balance.yaml`: delete the line `zero_lift_moment_flaps_nd` of `estimates`; insert
before `estimates` (checked with `mdo.common.data.load`):
```yaml
flap_moment:
  # Section moment with landing flaps: eqs. 11.30 and 11.31; wing: eq. 11.33 without twist.
  source:
    document: "Scholz, Aircraft Design, ch. 11 Empennage Sizing (HAW Hamburg), after DATCOM 1978"
    read_on: 2026-12-21
    locator: "eqs. 11.30, 11.31 and 11.33, pp. 11-17 to 11-19"
    url: https://www.fzt.haw-hamburg.de/pers/Scholz/HOOU/AircraftDesign_11_EmpennageSizing.pdf
  status: verified
  airfoil_zero_lift_moment_nd: -0.1   # largest value given for cambered airfoils
  flap_centre_of_pressure_nd: 0.44    # Fowler or slotted flaps
```
```python
# src/mdo/aircraft/balance.py
def flapped_section_moment(
    airfoil_moment: float, flap_lift_increment: float, centre_of_pressure: float, chord_extension: float
) -> float:
    """c_m0 + dc_l (0.25 - x_cp c'/c) (Scholz eqs. 11.30, 11.31). ValueError: not finite,
    dc_l < 0, x_cp outside (0, 1), c'/c < 1."""


def wing_zero_lift_moment(section_moment: float, wing: WingGeometry) -> float:
    """section_moment x A cos(L)**2 / (A + 2 cos(L)), L = sweep_c4 (Scholz eq. 11.33, no twist,
    Mach factor 1). ValueError: section_moment not finite."""


# BalanceReference: field zero_lift_moment_flaps is replaced by
#   flapped_section_moment: float   # of the A320, the same for every wing
# Tail load: abs(wing_zero_lift_moment(ref.flapped_section_moment, wing)) in place of
#   abs(C_m0); every wing, the neo's included, uses its own value.


# src/mdo/aircraft/question3.py
NEAR_TROPOPAUSE_M: float = 1.0  # moved from question3_margin


def solve_starts(
    problem: Problem,
    n_starts: int = 1,
    seed: int = 0,
    fd_step: float | None = None,
    retry_starts: int = 0,
) -> tuple[Q3Point, ...]:
    """MDF runs: the problem's initial design, then n_starts - 1 hypercube starts (seed). If the
    first run does not converge, at least retry_starts starts are run. The first unconverged run
    within NEAR_TROPOPAUSE_M of the tropopause is judged by tropopause_optimum; a result is
    appended as one more point. Unconverged points are returned. ValueError: n_starts < 1."""


# optimise_q3(..., retry_starts: int = 0): question3_problem, then solve_starts; ValueError when no
# point converged, as now.
```
- `flap_lift_increment` = `DELTA_CL_FOWLER` × `calibrate_high_lift(identity, design_data).factors["FULL"]`
  (1.720416): the section increment of the model's own landing configuration.
- `chord_extension` = 1 + `flap_area_m2` / (flapped-area ratio × S) on the A320 wing, the ratio from
  `flapped_area_ratios(...)[0]` (1.244597): the whole flap chord beyond the trailing edge, the
  geometric upper limit of c'/c.
- `flap_moment` joins the groups whose `status` is checked; both of its numbers must be finite.
- `question3_margin._optimum` calls `solve_starts(problem, n_starts, retry_starts=RETRY_STARTS)` and
  returns `best_q3`, or the first point when none converged.

### Data contracts
- `config/question3/*.yaml` feeds the `config_hash` of `results/q3_margin/margin.json` only
  (`studies/q3_margin/run.py`); the hashes of questions 1 and 2 do not change.

### Run
- Command: `PY studies/q3_margin/run.py`
- Duration: expected 20 min, maximum 60 min
- Mini-run first: `--cases nominal kappa_minus corner_hi_hi_lo corner_lo_lo_hi lhs_01`
- Gate: every optimum but torenbeek's converged, feasible (1e-6), KKT residual ≤ 1e-6 · Fallback: PR
  with the failing cases; no change of ranges, threshold or data
- Committed: `results/q3_margin/margin.json`, `margin.png` · Data facts accepted without blocking: any
  gain, either verdict, a different active set, other cases at the tropopause

### Measurement
- Reference: `results/q3_margin/margin.json` at `fb1119c`
- Comparison key: case name and problem; the PR lists every gain that moves more than 0.005 points and the
  balance rows active before and after
- Conditions that must match: clean tree; CI on Linux reproduces `nominal`, `kappa_plus`, `kappa_minus`
  with the tolerances of `test_q3_margin_run.py`
- Calibration: None.
- Re-run rule: None.
- Near-limit rule: that of #118, unchanged
- Premises: the engine-only optima do not change (they are on the A320 wing, whose trim row is the
  reference) — `check:` P3, mini-run, 1e-5 relative in fuel; `if violated:` list the changed engine-only optima in the PR and finish the full run anyway
- Recalibration: none — because the calibration is frozen since G4
- Comparable subsets: None.
- Gate: as in *Run*; the verdict is a result · Noise band: None.
- Generalisation: None.
- Excluded from the gate: `torenbeek`, reported.
- Baseline: the same file at `fb1119c`

## Files
- Modify: `config/question3/a320_balance.yaml`, `src/mdo/aircraft/balance.py`,
  `src/mdo/aircraft/question3.py`, `src/mdo/aircraft/question3_margin.py`
- Modify: `results/q3_margin/margin.json`, `results/q3_margin/margin.png` — the new run
- Modify: `results/q3_margin/gain_drivers.md` — one line at the top: measured with the fixed −0.35 at
  `fb1119c`, superseded by this step for the flap moment
- Modify: `docs/knowledge/spec/2.11-question3.md` — *Balance* (flap moment, new numbers), *Margin check*
  (results, *What the gains contain*), *Open* (the flap moment leaves the list)
- Tests: `tests/aircraft/test_balance.py`, `tests/aircraft/test_question3.py`,
  `tests/aircraft/test_question3_margin.py`, `tests/studies/test_q3_margin_run.py`
- Must not change: `config/reference/`, `config/calibration/`, `results/q1_*`, `results/q2_*`

## Plan steps
### P1 — Flap moment of each wing
- **What:** the data, the two functions and the tail load that uses them.
- **Acceptance criterion:** the values of *Validation*, *Flap moment*.
- **Tests:** `test_balance.py::test_flapped_section_moment`, `::test_wing_zero_lift_moment`,
  `::test_flap_moment_of_the_a320`, `::test_chord_extension_does_not_matter` (slow); the existing tests
  of `test_balance.py` with the changes listed in *Decisions*
- **Still failing after this step (owned by later steps):** `test_q3_margin_run.py::test_committed_reproducible` (P3)

### P2 — One rule for every caller of the optimiser
- **What:** `solve_starts`; `optimise_q3` and the margin check use it.
- **Acceptance criterion:** `optimise_q3(retry_starts=3)` with the settings of `lhs_01` returns a converged
  best point with `altitude_cruise_m:tropopause` in `active`; with `n_starts=1`, `optimise_q3` returns the
  same nominal point as a direct `MDF(problem, ...).run()` from the neo in the same test (1e-9 relative in fuel).
- **Tests:** `test_question3.py::test_solve_starts` (fake driver: retry, tropopause, away from it, none
  converged), `::test_optimise_q3_at_the_tropopause` (slow); `test_question3_margin.py::test_optimum_retry`
  and `::test_optimum_at_the_tropopause`, moved to `solve_starts`
- **Still failing after this step (owned by later steps):** `test_q3_margin_run.py::test_committed_reproducible` (P3)

### P3 — Margin check again
- **What:** mini-run, full run from a clean tree through `long_run.py`, results and contract text.
- **Acceptance criterion:** the gate of *Run* and the gains of *Validation*, *Margin*.
- **Tests:** `test_q3_margin_run.py::test_committed_reproducible` (slow), `::test_gate`,
  `::test_verdict_matches_cases`, `::test_prototype_values`, `::test_keys`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Flap moment by Scholz (after DATCOM), for each wing — because with a value per wing the result does
  not depend on c'/c, which Airbus does not publish. (AH)
- c'/c at its geometric limit and flaps taken over the full span — because Scholz calls the resulting
  overestimate conservative for the tail. (AH)
- Twist and Mach factor of eq. 11.33 left out — because the twist of the A320 wing has no public source
  and the landing is at Mach 0.2.
- `k_cl_max_landing` does not scale the flap increment — because it is set on an approach speed, not on
  the flap; it stays in C_L.
- Existing tests that change, and only in this: `test_forward_tolerance` (0.0196 → 0.01719, the 0.35 of
  its hand formula → the neo's moment), `test_area_trend` (the tail loads), `test_bad_data_raises` (the deleted key → the new ones),
  `test_optimum_independent_of_balance_data` (the two C_m0 cases → `flap_centre_of_pressure_nd` 0.40 and
  0.50), `test_prototype_values` and `test_gate` (list of cases at the tropopause) of the margin study.
- Free: private helpers; where the A320 section moment is computed inside `from_reference`.
- "The optimum of `lhs_01`" in *Done when* and P2 is the full problem (all eight variables, balance rows on), solved with `retry_starts=3` and the settings of `margin_cases` from `studies/q3_margin/study.yaml` — because it is the only optimum of the margin run at the tropopause (`test_gate`). (AH, preflight)
- `test_prototype_values` takes the gains of *Validation*, *Margin* (`lhs_01` added) at ± 0.01 points (abs 1e-4) and drops the `torenbeek` row — because the prototype gives these values to that tolerance and none for torenbeek, which is outside the gate. (AH, preflight)

## Out of scope
- Slat moment, DATCOM 6.1.5.1, trim drag; the wing-structure CG; IDF (#41); DoE and the final optimum (#40).

## Validation
Flap moment (prototype of the design session on `fb1119c`; hand check from the equations):
- Section: −0.1 + 1.720416 (0.25 − 0.44 × 1.244597) = −0.612035 ± 1e-5.
- Wing factor of the A320 wing 0.688951 ± 1e-5; its moment −0.42166 ± 1e-4. Limit cases, independent of the
  prototype: no sweep gives A/(A + 2); A → ∞ gives cos² Λ.
- Unextended flap (c'/c = 1): section −0.42688 ± 1e-4.
- `forward_tolerance` 0.01719 ± 1e-4. Tail load ratio with neo weights: S 134.6 m², AR 8.644: 1.1621;
  S 110 m², AR 10.5: 0.8416; A320 wing at 22° and 28° of sweep: 1.0306 and 0.9656 (± 1e-3).
- Wing-shift range at the neo −29.3 to +26.0 mm (± 2 mm).
- `test_chord_extension_does_not_matter`: nominal gain with t/c fixed −0.580 ± 0.002 % for a section moment
  computed with c'/c 1.0 and 1.244597.
- Negative controls: a missing key, `.nan`, x_cp 0 or 1, c'/c 0.99 raise ValueError.

Margin (same prototype, ± 0.01 points; full / t/c fixed at 11.9 %):

| Case | Gain | Gain, t/c fixed |
|---|---|---|
| nominal | −1.221 % | −0.580 % |
| kappa_plus / kappa_minus | −1.059 / −1.871 % | −0.474 / −1.037 % |
| wing_weight_low / high | −1.344 / −1.106 % | −0.656 / −0.509 % |
| climb_thrust_low / high | −1.290 / −1.766 % | −0.660 / −1.091 % |
| corner_hi_hi_lo | −0.966 % | −0.392 % |
| corner_lo_lo_hi | −2.315 % | −1.364 % |
| lhs_01 (tropopause) | −1.634 % | −0.992 % |

Expected verdict: `distance_to_optimum`, smallest gain in `corner_hi_hi_lo`.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: up to 60 min for `studies/q3_margin/run.py`

## Progress
- P1: done
- P2: done
- P3: done
