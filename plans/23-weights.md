# 23 — Weights: OEW split, Torenbeek wing, fixed and remodelled modes

Implementation: S4 · Issue: #23 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.aircraft.weights import WeightsDiscipline as W; d = W('remodelled', 'config/reference', w_rest_kg=30000.0, prop_weight_ref_kg=7000.0); print(d.evaluate({'wing_area_m2': 115.0, 'aspect_ratio': 10.0, 'sweep_c4_rad': 0.43575, 'thickness_mean': 0.119, 'engine_weight_kg': 3000.0, 'nacelle_weight_kg': 300.0, 'pylon_weight_kg': 330.0}))"`
Status: queued

## Goal
The weights discipline of SPECIFICATIONS §2.7: operating empty weight as a fixed calibrated rest
plus the two parts that move with the design, the wing (Torenbeek, from the course notes, with the
maximum zero-fuel weight as reference weight) and the propulsion group (#20), and the characteristic
weights in the two modes of the project: **fixed** (questions 1 and 2: the real A320 wing and the
type-certificate weights) and **remodelled** (question 3: the wing follows the design and the
maximum zero-fuel weight keeps the A320 structural payload). Consumers: #25 (mission), #26
(constraints), #28 (calibration of `w_rest`), #29 (MDA).

## Done when
`.venv\Scripts\python -m pytest tests/aircraft/test_weights.py` passes: the A320 wing weight, the
CS 25.337 load factor, the remodelled implicit zero-fuel weight and the fixed-mode certificate
weights reproduce the hand values of *Validation*, and `WeightsDiscipline` passes its standalone test.

## Context to read
- `docs/knowledge/spec/2.7-weights.md` (whole file: methods, sources, the MZFW decision)
- `SPECIFICATIONS.md` §1.5 class A *Weight class* and class B table (lines 72–140), §2.7 *Weights* (lines 284–296), §3 *Data flow* (lines 405–422)
- `src/mdo/aircraft/geometry.py` (`AirframeIdentity`, `WingGeometry`, `wing`)
- `src/mdo/core/discipline.py` (`Discipline`), `src/mdo/core/variables.py` (`Variable`), `docs/knowledge/spec/2.2-mdo-core.md` lines 60–75 (unit strings)
- `src/mdo/common/units.py` (`KG_PER_LB`), `src/mdo/common/data.py` lines 90–140 (SI renaming)
- `config/reference/a320_identity.yaml` (`wing`, `class_a.weight_class`), `config/reference/a320ceo.yaml` and `a320neo.yaml` (`weights_max`)
- The #20 step spec (issue #20, *Interfaces*: `EngineSizing.engine_weight_kg`, `nacelle_weight_kg`, `pylon_weight_kg`, all per engine)
- `tests/aircraft/test_geometry.py` lines 1–40 (how tests load `config/reference/`)

## Interfaces

```python
# src/mdo/aircraft/weights.py
# CS 25.337(b) and CS 25.303 as in the UPM course notes (Mantenimiento y Certificación, 9.3 and
# "CS 25.303 Factor de seguridad").
N_LIM_MIN: float = 2.5
N_LIM_MAX: float = 3.8
SAFETY_FACTOR: float = 1.5
# Torenbeek, Synthesis of Subsonic Airplane Design (1976) §8.4.1 eq. 8-12, as on AAF tema 14
# slide 11; constants for aircraft above 5670 kg (Scholz, HAW Aircraft Design ch. 10 eq. 10.6;
# AeroSandbox torenbeek_weights.mass_wing_simple).
K_W: float = 6.67e-3
B_REF_M: float = 1.905
WeightsMode = Literal["fixed", "remodelled"]
Variant = Literal["ceo", "neo"]

def limit_load_factor(mtow_kg: float) -> float:
    """CS 25.337(b): min(3.8, max(2.5, 2.1 + 24000/(W + 10000))), W = MTOW in lb.
    ValueError for mtow_kg <= 0."""

def ultimate_load_factor(mtow_kg: float) -> float:
    """SAFETY_FACTOR * limit_load_factor(mtow_kg)."""

def wing_weight_torenbeek_kg(wing: WingGeometry, root_thickness_ratio: float,
                             reference_weight_kg: float, n_ult: float) -> float:
    """W_w = W_ref k_w b_s**0.75 [1 + sqrt(b_ref/b_s)] n_ult**0.55 ((b_s/t_r)/(W_ref/S))**0.30,
    b_s = wing.span_m / cos(wing.sweep_c2_rad), t_r = root_thickness_ratio * wing.root_chord_m,
    S = wing.area_m2; masses in kg (the equation is homogeneous in W_ref/S). Main gear on the wing:
    factor 1.0. ValueError for non-positive inputs."""

@dataclass(frozen=True)
class WingWeightReference:             # the A320 wing, computed once
    wing_weight_kg: float              # Torenbeek on the identity wing, MZFW ceo max, n_ult
    mzfw_kg: float                     # a320ceo weights_max.mzfw_kg (62 500)
    root_to_mean_thickness: float      # identity thickness_root / thickness_mean (15.15/11.9)
    n_ult: float

    @classmethod
    def from_reference(cls, identity: Any, ceo: Any) -> "WingWeightReference":
        """n_ult = ultimate_load_factor(lower bound of class_a.weight_class.mtow_range_kg)."""

def remodelled_wing(wing: WingGeometry, prop_weight_kg: float, prop_weight_ref_kg: float,
                    ref: WingWeightReference) -> tuple[float, float]:
    """(wing_weight_kg, mzfw_kg) solving W_w = Torenbeek(wing, MZFW) with
    MZFW = ref.mzfw_kg + (W_w - ref.wing_weight_kg) + (prop_weight_kg - prop_weight_ref_kg);
    t/c_root = ref.root_to_mean_thickness * wing.thickness_mean. Own bisection (no scipy.optimize, SPECIFICATIONS §4) on
    [0.3, 3] x ref.wing_weight_kg, xtol 1e-9 kg. ValueError if the root is not bracketed."""

@dataclass(frozen=True)
class WeightsBreakdown:                # kg
    wing_kg: float
    propulsion_kg: float               # 2 (engine + nacelle + pylon)
    rest_kg: float
    oew_kg: float
    mzfw_kg: float
    mlw_kg: float
    mtow_kg: float | None              # fixed mode: certificate; remodelled: None (from the mission)

class WeightsDiscipline(Discipline):
    def __init__(self, mode: WeightsMode, reference_dir: str | os.PathLike[str], w_rest_kg: float,
                 variant: Variant = "ceo", prop_weight_ref_kg: float | None = None,
                 name: str | None = None) -> None:
        """Loads a320_identity, a320ceo and (fixed) the variant file once; keeps only numbers.
        ValueError: unknown mode or variant, w_rest_kg <= 0, remodelled without prop_weight_ref_kg."""
```

Discipline variables (`ref` = scaling; bounds not set):

| Name | Unit | ref | In/out | Mode |
|---|---|---|---|---|
| `wing_area_m2` | `"m**2"` | 120.0 | in | both |
| `aspect_ratio` | `"1"` | 10.0 | in | both |
| `sweep_c4_rad` | `"rad"` | 0.4 | in | both |
| `thickness_mean` | `"1"` | 0.12 | in | both |
| `engine_weight_kg` | `"kg"` | 3.0e3 | in | both (one engine, from #20) |
| `nacelle_weight_kg` | `"kg"` | 250.0 | in | both (one engine) |
| `pylon_weight_kg` | `"kg"` | 300.0 | in | both (one engine) |
| `wing_weight_kg` | `"kg"` | 8.0e3 | out | both |
| `propulsion_weight_kg` | `"kg"` | 7.0e3 | out | both |
| `oew_kg` | `"kg"` | 4.5e4 | out | both |
| `mzfw_kg` | `"kg"` | 6.0e4 | out | both |
| `mlw_kg` | `"kg"` | 6.5e4 | out | both |
| `mtow_kg` | `"kg"` | 7.5e4 | out | fixed only |

Mode semantics:
- **fixed**: wing = `ref.wing_weight_kg` whatever the wing inputs (the real A320 wing; the inputs are accepted and ignored so that both modes share inputs); MZFW, MLW, MTOW = `weights_max` of the variant file.
- **remodelled**: wing and MZFW from `remodelled_wing`; MLW = MZFW + (ceo MLW − ceo MZFW) = MZFW + 3 500 kg; no MTOW output.
- Both: propulsion = 2 (engine + nacelle + pylon); OEW = `w_rest_kg` + wing + propulsion.

### Data contracts
- `load(a320_identity.yaml)`: `wing.{area_m2 122.4, aspect_ratio_nd 9.4, sweep_c4_rad, thickness_root_nd 0.1515, thickness_mean_nd 0.119}`, `class_a.weight_class.mtow_range_kg` [73 500, 79 000] (checked).
- `load(a320ceo.yaml).weights_max`: `{mtow_kg 78000, mlw_kg 66000, mzfw_kg 62500}`; `load(a320neo.yaml).weights_max`: `{79000, 68400, 65300}` (checked).

### Measurement
- Reference: *Validation* values (design session 16 Dec 2026), deterministic.
- Comparison key: each quantity of *Validation*.
- Conditions that must match: None. (deterministic)
- Near-limit rule: None.
- Premises: None.
- Recalibration: none — because the step changes no cost per unit.
- Comparable subsets: None.
- Gate: tolerances of *Validation* · if not met: PR with the breakdown, no tuning.
- Generalisation: None.
- `variant` selects the certificate weights in fixed mode only; in remodelled mode it is ignored (the base is always the ceo MZFW and MLW margin).
- A relative `reference_dir` is resolved against the current working directory (no repository-root lookup); tests, including the problem-YAML test, pass an absolute path built from `Path(__file__)`.

## Files
- Create: `src/mdo/aircraft/weights.py` — functions and discipline
- Modify: `docs/knowledge/spec/2.7-weights.md` — notes become the contract: "Decisions of #23", validation results, open list emptied
- Modify: `SPECIFICATIONS.md` — §2.7 *Contract*: Torenbeek with MZFW replaces Raymer; modes as decided here
- Tests: `tests/aircraft/test_weights.py`
- Must not change: `config/reference/` (read only), `src/mdo/aircraft/propulsion/` (#20), `docs/primer/`

## Plan steps

### P1 — Load factor and Torenbeek wing (tracer)
- **What:** `limit_load_factor`, `ultimate_load_factor`, `wing_weight_torenbeek_kg`, `WingWeightReference`.
- **Acceptance criterion:** load-factor cases and the A320 wing of *Validation*.
- **Tests:** `tests/aircraft/test_weights.py::test_limit_load_factor_cs25_337`, `::test_ultimate_load_factor`, `::test_a320_wing_torenbeek`, `::test_wing_reference_from_files`, `::test_invalid_inputs_raise`
- **Still failing after this step (owned by later steps):** `::test_remodelled_identity`, `::test_remodelled_cases`, `::test_remodelled_snowball_derivative`, `::test_remodelled_not_bracketed_raises`, `::test_discipline_*` (P2–P3)

### P2 — Remodelled wing and zero-fuel weight
- **What:** `remodelled_wing`.
- **Acceptance criterion:** the A320 wing with the reference propulsion returns the reference (identity, 1e-6 kg); the cases of *Validation*; snowball on the wing alone as the secant over +1 000 kg of propulsion, (7 522.971 − 7 432.426)/1 000 = 0.090545 kg/kg, 1e-4 relative (the point derivative is 0.0908, not tested).
- **Tests:** `tests/aircraft/test_weights.py::test_remodelled_identity`, `::test_remodelled_cases`, `::test_remodelled_snowball_derivative`, `::test_remodelled_not_bracketed_raises`
- **Still failing after this step (owned by later steps):** `::test_discipline_*` (P3)

### P3 — Discipline and documents
- **What:** `WeightsBreakdown`, `WeightsDiscipline` with the table above, built directly and through a problem YAML (`class: "mdo.aircraft.weights:WeightsDiscipline"`); `compute_partials` returns `None`. Documents of *Files → Modify*.
- **Acceptance criterion:** fixed ceo and neo certificate weights; fixed wing ignores the wing inputs; remodelled outputs equal `remodelled_wing`; OEW sum; central finite differences of `oew_kg` and `mzfw_kg` in remodelled mode with respect to every input on a plateau (1e-3…1e-6 of ref, 1e-6 relative); `pickle.dumps` succeeds; strict Sphinx build passes.
- **Tests:** `tests/aircraft/test_weights.py::test_discipline_fixed_ceo`, `::test_discipline_fixed_neo`, `::test_discipline_fixed_ignores_wing`, `::test_discipline_remodelled`, `::test_discipline_variables_and_units`, `::test_discipline_from_problem_yaml`, `::test_discipline_finite_difference_plateau`, `::test_discipline_picklable`, `::test_discipline_invalid_construction_raises`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Wing by Torenbeek eq. 8-12 (AAF tema 14 slide 11) with W_ref = MZFW instead of the slide's W_to — because above 5670 kg Torenbeek's own formula uses the maximum zero-fuel weight (fuel in the wing relieves root bending; Scholz eqs. 10.5–10.6, Roskam Part V, Airbus GtG); consequence: mission fuel does not feed back into the wing. (AH, option 2a)
- Load factor: `n_lim = min(3.8, max(2.5, 2.1 + 24000/(W + 10000)))`, W = MTOW in lb, `n_ult = 1.5 n_lim` (CS 25.337(b) and CS 25.303 in AH's Certificación notes) — for the A320 the formula gives 2.23–2.24 over 73.5–79 t, so the **2.5 minimum is what applies**; it is evaluated at the lower bound of the identity MTOW band (the largest formula value, still below 2.5) so the weights discipline needs no MTOW input; `n_ult` = 3.75 over the whole band. (AH)
- Fixed mode: the wing weight is the Torenbeek value of the identity wing at the ceo maximum MZFW for both ceo and neo — because the neo has the same wing, and the neo − ceo OEW difference (1.09 t, Aircraft Commerce 2019) is explained by the engines (2 × (2990 − 2455) ≈ 1.07 t); recomputing the neo wing at its 65.3 t MZFW would add ~230 kg that do not exist. (AH, option 1a)
- Remodelled MZFW = ceo MZFW + ΔOEW (wing and propulsion changes), solved inside the discipline by bisection — because it keeps the A320 structural payload (class A) without needing the absolute OEW (#28), and the scalar implicit equation converges at once (the wing is 12 % of MZFW, exponent 0.7). (AH, option 2a)
- MTOW in remodelled mode is a coupling variable from the mission (the MDA closes the snowball, SPECIFICATIONS §3 *Data flow*); the 73.5–79 t band is a constraint of #26; MLW = MZFW + 3.5 t (ceo margin). (AH, option 3a)
- Root thickness: identity root/mean ratio (15.15/11.9) × design mean t/c, times the reference-trapezoid root chord — because the root, kink and tip thicknesses move together (SPECIFICATIONS §1.5) and #16 defines the planform as the trapezoid. (AH)
- `w_rest_kg` and `prop_weight_ref_kg` are constructor parameters, not computed here — because their values are fixed by the ceo calibration (#28) and the ceo propulsion of #20. (AH)
- No engine bending-relief factor; main-gear factor 1.0 — because eq. 8-12 has only the gear factor (0.95 when the gear is not on the wing; AeroSandbox `mass_wing_simple`) and the A320 main gear is on the wing. (AH)
- Free: private helper names; how `WeightsDiscipline` stores the loaded numbers.
- The implicit MZFW is solved by an own bisection on [0.3, 3] x ref.wing_weight_kg to 1e-9 kg, ValueError when f has the same sign at both ends — because SPECIFICATIONS §4 allows `scipy.optimize` only in `studies/` and the core drivers (#20 does the same). (AH, preflight)
- In `SPECIFICATIONS.md` this step edits only §2.7 *Weights* — because #22 and #73 edit §2.6 of the same file with no order between them; a conflict is solved by rebase. (AH, preflight)

## Out of scope
- Calibration of `w_rest_kg` and the choice of reference OEW — #28.
- MTOW sizing, fuel and the snowball loop — #25 and #29.
- Fuel-volume constraint, MTOW band constraint — #26.
- Component weights other than wing and propulsion; Raymer's wing formula.

## Validation
A320 point: identity wing S 122.4 m², AR 9.4, L_c4 24.9667°, t/c 0.119, taper 0.25 (trapezoid: b 33.9199 m, root chord 5.77360 m, L_c2 21.889°). Tolerance 1e-4 relative unless stated.
- `limit_load_factor`: 73 500 kg → formula 2.2395, result 2.5; 78 000 kg → 2.2319, 2.5; 79 000 kg → 2.2306, 2.5; 30 000 kg → 2.415, 2.5; 1 000 kg (2 204.6 lb) → formula 4.07, result 3.8 (exact) — source: CS 25.337(b), AH's Certificación notes 9.3; exam MCV 2023 Extraordinario (17 000 kg → 2.605).
- `ultimate_load_factor(73500)` = 3.75.
- A320 wing: b_s 36.5552 m, t_r 0.874701 m, W_w(MZFW 62 500 kg, n_ult 3.75) = 7 432.43 kg (11.89 % of MZFW); with W_to 78 000 kg instead: 8 679 kg (+16.8 %, the slide's form, reported only).
- Remodelled (prop_weight_ref_kg = prop_weight_kg unless stated; (W_w, MZFW) in kg, 1e-3 kg): A320 wing → (7 432.426, 62 500.000); +1 000 kg propulsion → (7 522.971, 63 590.545); S 115, AR 10 → (7 440.265, 62 507.839); L_c4 27.9667° → (7 620.261, 62 687.835); t/c 0.109 → (7 649.264, 62 716.838); S 134.6, AR 8.6, t/c 0.129 → (7 253.594, 62 321.167). Snowball on the wing (secant): (7 522.971 − 7 432.426)/1 000 = 0.090545 kg/kg, 1e-4 relative.
- Fixed mode: ceo (MTOW, MLW, MZFW) = (78 000, 66 000, 62 500) kg; neo (79 000, 68 400, 65 300) kg; wing 7 432.43 kg in both.
- Negative controls: `remodelled_wing` with prop_weight_kg − prop_weight_ref_kg = −1e6 kg raises ValueError (no positive MZFW in the bracket); `WeightsDiscipline("remodelled", ..., prop_weight_ref_kg=None)` raises.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
