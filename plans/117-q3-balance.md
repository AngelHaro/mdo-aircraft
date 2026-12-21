# 117 — Balance of the remodelled A320: static margin and trim no worse than the neo

Implementation: S8 · Issue: #117 · Branch: created by the queue
Type: code
Smoke: None.
Status: queued

## Goal
The balance constraints of question 3 (`docs/knowledge/spec/2.11-question3.md`, *Balance*): a new wing on
a fixed tail must be as stable and as controllable as the neo. Added to `question3_problem` before the
margin check (#118) and #40, because adding them later would mean repeating both.

## Done when
`pytest tests/aircraft/test_balance.py` passes and `question3_problem` carries the three balance rows.

## Context to read
- `docs/knowledge/spec/2.11-question3.md` §Constraints, §Balance
- `src/mdo/aircraft/question3.py`, `src/mdo/aircraft/mission_set.py`
- `src/mdo/aircraft/geometry.py` (`wing`, `WingGeometry`, `sweep_at_chord`, `trapezoid_mac_m`)
- `config/reference/a320_design_data.yaml` lines 13–34 (`horizontal_tail`)
- `src/mdo/core/discipline.py` (`Discipline`), `src/mdo/common/data.py` (`load`)

## Interfaces
```yaml
# config/question3/a320_balance.yaml
certified_cg:
  source:
    document: "Airbus, Getting to Grips with Weight and Balance"
    read_on: 2026-12-21
    locator: "p. 177, A320-200 take-off forward limits; p. 139, A320 example"
    url: https://theairlinepilots.com/forumarchive/concepts-procedures/weight-and-balance-airbus.pdf
  status: verified
  reference_chord_m: 4.1935
  lemac_station_m: 17.8015
  forward_limit_pct: 17.0        # 63 000 to 72 000 kg, the landing weights
  document_tolerance_pct: 0.5    # accepted CG deviation, p. 139
aft_limit:
  source:
    document: "Airbus A320 AC, rev. May 01/23"
    read_on: 2026-12-21
    locator: "FIGURE-7-2-0-991-036-A01 sheet 3 (p. 372 of the PDF), A320neo WV078, CG 40 % at MRW 72 900 kg"
    url: https://www.airbus.com/sites/default/files/2023-05/Airbus-techdata-AC-A320_0523.pdf
  status: verified
  aft_limit_pct: 40.0
  aft_weight_kg: 72900
engine_position:
  # Engine CG station from the nose: 11.14 m (inlet lip) + 0.67 (nose cowl) + 1.352 (fan case to the
  # HPC case flange) + 0.320 (that flange, station 5080 mm, to the CG, station 5400 mm) = 13.482 m.
  source:
    document: "Airbus A320 AC, rev. May 01/23; FAA TCDS E00089EN rev. 1 (LEAP-1A26 centre of gravity)"
    read_on: 2026-12-21
    locator: "AC FIGURE-2-2-0-991-009-A01, -2-12-0-991-054-A01, -2-12-0-991-055-A01 (pp. 46, 138, 139); TCDS p. 3"
  status: verified
  inlet_to_nose_m: 11.14
  nose_cowl_length_m: 0.67
  fan_module_length_m: 1.352
  hpc_flange_to_cg_m: 0.320
  nose_gear_to_nose_m: 5.07
  wheelbase_m: 12.64
  nose_station_m: 2.53             # balance datum ahead of the nose; derived, see Data contracts
estimates:
  source: {document: "design session of #39", read_on: 2026-12-21, locator: "2.11-question3.md, Open"}
  status: estimate
  zero_lift_moment_flaps_nd: -0.35   # landing flaps; -0.2 and -0.5 give the same optimum
  wing_cg_chord_nd: 0.40             # wing-structure CG, fraction of the MAC
  tail_efficiency_nd: 0.9            # Scholz ch. 11 eq. 11.6
  tail_height_m: 0.0                 # tail plane over the wing plane
```
```python
# src/mdo/aircraft/balance.py
BALANCE_FILE: str = "config/question3/a320_balance.yaml"
STABILITY_MACHS: tuple[float, float] = (0.2, 0.78)


def lift_slope_polhamus(aspect_ratio: float, sweep_c2_rad: float, mach: float) -> float:
    """1/rad; TUM equation list 2.1, K = 1."""


def downwash_gradient(wing: WingGeometry, tail_arm_m: float, tail_height_m: float, mach: float) -> float:
    """DATCOM: 4.44 [k_A k_l k_H sqrt(cos L_c4)]**1.19 x a(M)/a(0) (Scholz ch. 11, eqs. 11.34-11.37)."""


@dataclass(frozen=True)
class BalanceReference:
    """Balance data and the neo state every design is compared with."""

    @classmethod
    def from_reference(
        cls,
        balance_file: str | os.PathLike[str] = BALANCE_FILE,
        reference_dir: str | os.PathLike[str] = "config/reference",
        *,
        neo_wing_weight_kg: float,
        neo_propulsion_weight_kg: float,
        neo_cl_max_landing: float,
    ) -> "BalanceReference":
        """Neo values from the neo point of question3_problem under the same settings (A320 wing,
        BPR 11, LEAP thrust). ValueError: a missing key in the file, a non-positive or
        non-finite neo value."""


def static_margin(ref, wing, wing_weight_kg, propulsion_weight_kg, mach, wing_shift_m=0.0) -> float:
    """(N0 - x_cg,aft) / MAC."""


def tail_load_ratio(ref, wing, wing_weight_kg, propulsion_weight_kg, cl_max_landing, wing_shift_m=0.0) -> float:
    """Tail lift coefficient to trim the landing at the forward limit, over the neo's."""


def forward_tolerance(ref, cl_max_landing_neo: float) -> float:
    """Increase of tail_load_ratio equal to moving the neo's forward CG 0.5 % MAC forward."""


def wing_shift_range_m(ref, wing, wing_weight_kg, propulsion_weight_kg, cl_max_landing) -> tuple[float, float]:
    """Shifts of the MAC quarter chord (aft positive) that meet the three limits, to 1e-4 m, searched
    in [-0.3, 0.3]. ValueError when none does."""


class BalanceDiscipline(Discipline):
    """In: wing_area_m2, aspect_ratio, sweep_c4_rad, thickness_mean, wing_weight_kg,
    propulsion_weight_kg, cl_max_landing. Out (1): static_margin_change_low,
    static_margin_change_cruise (design minus neo), tail_load_ratio."""


# src/mdo/aircraft/question3.py: question3_problem(..., balance: bool = True)
```
Equations, lengths from the MAC quarter chord, aft positive:
- N₀ = k (l_h − d)/(a_w + k) + d, k = a_h (1 − dε/dα) η_h S_h/S, d the wing shift (0 in the problem).
- x_cg,aft = (0.40 − 0.25) · 4.1935 + [ΔW_wing · (0.40 − 0.25) c + ΔW_prop · x_engine]/W_aft
  + d (W_wing + W_prop)/W_aft, Δ against the neo.
- x_engine = 13.482 + 2.53 − 18.85 = −2.84 m (engine CG from the MAC quarter chord); the nacelle and
  the pylon are taken at the same arm.
- Tail load ∝ S [|C_m| c + C_L (0.25 − 0.17) · 4.1935 + C_L d (1 − (W_wing + W_prop)/W_aft)],
  C_L = `cl_max_landing`/1.23²; the weight cancels because V_REF is a multiple of the stall speed.
- The neo reference uses the same functions, so the changes are 0 and the ratio 1 at the neo.
- Rows: `static_margin_change_low` ≥ −0.005, `static_margin_change_cruise` ≥ −0.005,
  `tail_load_ratio` ≤ 1 + `forward_tolerance`; `ref` 0.01, 0.01, 0.05.
- `c` (MAC) in every formula and in the static margin is the design's trapezoid MAC from `geometry.wing`
  (4.0415 m at the A320 wing); 4.1935 m only places the certified limits and the 0.5 % MAC of
  `forward_tolerance`. Check: neo `cl_max_landing` 2.6772 × 1.088646 = 2.9145 gives 0.0196 only this way.
- Arguments: `wing: WingGeometry`; `wing_weight_kg`, `propulsion_weight_kg: float` the design's totals in kg
  (Δ against the neo's of `ref`); `mach: float` in [0, 1); `wing_shift_m` and the bounds of
  `wing_shift_range_m` in m; `cl_max_landing: float` the design's (with `k_cl_max_landing`); `ref:
  BalanceReference`. All return float. ValueError: a non-finite or non-positive weight or C_L,max, Mach
  outside [0, 1), a non-finite shift.

### Data contracts
- The new folder `config/question3/` is not read by any study hash of questions 1 and 2 (they glob
  `config/reference/*.yaml` and two calibration files): checked in `studies/q2_mission_mix/run.py`.
- `nose_station_m`: the balance stations start ahead of the nose. The main gear is at 17.71 m from the
  nose and at x_cg + 12.64 (1 − f), f the share of weight on the main gear; seven weight variants of AC
  7-2-0 and 7-3-0 give 2.527–2.561 m (checked in the design session), so 2.53 m.
- Tail: S_h 31.0 m², A 5.0, taper 0.256, sweep 29°, arm 13.53 m, `horizontal_tail`.

### Run
None.

### Measurement
None.

## Files
- Create: `config/question3/a320_balance.yaml`, `src/mdo/aircraft/balance.py`
- Modify: `src/mdo/aircraft/question3.py` — `BalanceDiscipline` after `MissionSet`, the three rows
- Modify: `docs/knowledge/spec/2.11-question3.md` — *Balance*: the built interface
- Tests: `tests/aircraft/test_balance.py`, `tests/aircraft/test_question3.py`
- Must not change: the reference YAMLs of questions 1 and 2

## Plan steps
### P1 — Balance functions and the neo reference
- **What:** the data file and the functions above.
- **Acceptance criterion:** the values of *Validation* for slopes, downwash, neutral point and box points.
- **Tests:** `test_balance.py::test_lift_slopes`, `::test_downwash`, `::test_neo_is_the_reference`,
  `::test_area_trend`, `::test_hand_neutral_point`, `::test_forward_tolerance`, `::test_bad_data_raises`
- **Still failing after this step (owned by later steps):** `::test_rows_in_question3`,
  `::test_optimum_with_balance`, `::test_wing_shift_range` (P2)

### P2 — Constraints in question 3 and admissible wing position
- **What:** `BalanceDiscipline` in the problem; `wing_shift_range_m`. The tests of #116 that check the
  problem without balance (`test_engine_only`, `test_full_optimum`, `test_constraint_rows`) pass
  `balance=False`.
- **Acceptance criterion:** the full optimum with balance, from the same starts as
  `test_full_optimum` (from #116: `tests/aircraft/test_question3.py::test_full_optimum`), has a weighted fuel
  within 0.02 % of the optimum without balance (`balance=False`) run in the same test, is feasible with
  KKT residual ≤ 1e-6; its static margin change at Mach 0.2 is −0.0037 ± 0.0025 (#116 accepts S ± 0.5 m²,
  about ± 0.0023 of margin); the range at that optimum contains 0.
- **Tests:** `test_balance.py::test_rows_in_question3`, `::test_optimum_with_balance` (slow),
  `::test_wing_shift_range`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- "No worse than the neo", not absolute margins — because the fuselage and aft-limit errors largely
  cancel. (AH, 9a)
- Wing station fixed and its range reported — because no other output depends on it, so a design variable
  would have no unique optimum. (AH, 10a, 13a)
- Tail fixed at the A320 data. (AH, 12a)
- Tolerance 0.5 % MAC — because with zero the optimiser trades engine weight for millimetres of CG.
- Data outside `config/reference/` — because questions 1 and 2 hash that folder.
- Free: private helpers, internal structure of `BalanceReference`.
- The neo's wing weight, engine weight and landing C_L,max are arguments of `BalanceReference.from_reference`, taken by `question3_problem` from the neo point under the same settings — because the reference must follow each perturbed model of #118 and balance.py must not build the model. (AH, preflight)
- The trim check uses the certified forward station, not moved with the wing group; the aft check moves the CG with the wing and engine weights — because the forward limit is the certified station the fixed tail must still trim, while the aft margin follows the loaded aircraft's CG that the new wing and engine move. (AH, preflight)

## Out of scope
- Trim drag, fuselage moment, engine-out control, tail sizing; wing position as a design variable.

## Validation
- Lift slopes, A320 wing / tail: 4.8598 / 4.0680 at M 0.2, 6.3707 / 4.9822 at M 0.78 (1/rad), ± 1e-3;
  limit case: 2πA/(2 + √(A² + 4)) at M 0 and no sweep.
- dε/dα: 0.3430 and 0.4496 ± 1e-3; oracle: the elliptic value 2a/(πA) = 0.329 and 0.431 within 10 %.
- S 134.6 m², AR 8.644, A320 sweep, neo weights: static margin change −0.0550 / −0.0459, tail load +17.0 %;
  S 110, AR 10.5: +0.0799 / +0.0677, −16.5 % (prototype, ± 1e-3).
- Range at the neo: −28 to +26 mm (prototype, ± 2 mm); at the full optimum it contains 0 (prototype
  −7 to +9 mm; its ends move with the flat optimum, so they are not tested).
- `forward_tolerance` 0.0196 ± 1e-4 (prototype).
- The optimum does not depend on the aft limit (36.1 % at 79 400 kg, 40 %, 43 % at 66 400 kg) nor on the
  engine arm (−2 to −4 m) (prototype).
- Negative control: a wing with S 134.6 m² breaks the two static margin rows and the trim row.
- `test_hand_neutral_point`: N₀ of the neo by hand from the equation above with the slopes and dε/dα of
  the first two lines, 1e-9 relative.
- `test_bad_data_raises`: a missing key, a non-positive length or weight, a limit outside (0, 100) % or a
  `status` other than `verified` / `estimate` in the balance file → ValueError.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
