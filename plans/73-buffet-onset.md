# 73 — Buffet onset: Bérard–Isikveren transfer of the A320 FCOM curve

Implementation: S4 · Issue: #73 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.aircraft.aero.discipline import AeroDiscipline as A; d = A('cfm56_5b4', 'config/reference', m_star=1.15); print(d.evaluate({'wing_area_m2': 122.4, 'aspect_ratio': 9.4, 'sweep_c4_rad': 0.43575, 'thickness_mean': 0.119, 'fan_diameter_m': 1.73482, 'mach_cruise': 0.78, 'altitude_cruise_m': 10668.0, 'cl_cruise': 0.5})['cl_buffet'])"`
Status: done

## Goal
The 1.0 g buffet-onset lift coefficient C_LB(M) of any remodelled A320 wing, by the semi-empirical
method of Bérard and Isikveren (2009): the A320 curve read from its FCOM chart is the seed, carried to
the wing section by simple sweep theory, changed by fractional-change factors for sweep and tip
thickness, and carried back. It completes SPECIFICATIONS §2.6 (buffet was split from #22) and adds
`cl_buffet` to `AeroDiscipline`. Consumer: #26 (1.3 g buffet constraint).

## Done when
`.venv\Scripts\python -m pytest tests/aircraft/aero/test_buffet.py` passes: the paper's worked example
and generic-wing check are reproduced, the A320 target returns the seed curve, the sweep and thickness
trends of *Validation* hold, and `AeroDiscipline` returns `cl_buffet`.

## Context to read
- *Interfaces* of this spec: the equations (eq. numbers of the paper) and the Table 6 coefficients as read in the design session; the paper itself is copyrighted and not in the repository (Bérard and Isikveren, J. Aircraft 46(5) 2009, 1593–1606, doi:10.2514/1.41367)
- `config/reference/a320_design_data.yaml` blocks `buffet_onset_curve` (seed) and `buffet_example` (flagged, not used)
- `config/reference/a320_identity.yaml` block `wing` (`sweep_c4_deg`, `aspect_ratio_nd`, `taper_ratio_nd`, `thickness_tip_pct`, `thickness_mean_pct`)
- `src/mdo/aircraft/aero/drag.py` (`X_TMAX_CHORD`), `src/mdo/aircraft/aero/discipline.py` (`AeroDiscipline`), `src/mdo/aircraft/geometry.py` (`WingGeometry`, `sweep_at_chord`) — all from #22
- `docs/knowledge/spec/2.6-aerodynamics.md` (after #22), `SPECIFICATIONS.md` §2.6 (lines 271–282 before #22's edit)

## Interfaces

```python
# src/mdo/aircraft/aero/buffet.py
# Bérard and Isikveren, J. Aircraft 46(5) 2009, 1593-1606, doi:10.2514/1.41367, Table 6
# (all-aircraft fit, ESDU reference-wing convention).
TAU: float = 10.000
K1: float = -0.1024
K2: float = 1.0000
K3: float = 2.4872
K4: float = 0.2963
K5: float = -1.0000
K6: float = 3.1464
BETA: float = 25.353
THETA: float = 2.0364
GAMMA: float = 10.050
TIP_CAMBER_HYPOTHESIS: float = 0.0115   # generic wing of Table 8; A320 tip camber not public

@dataclass(frozen=True)
class BuffetWing:                         # ESDU-convention inputs of the method
    sweep_c4_rad: float
    aspect_ratio: float
    taper: float
    tip_thickness_ratio: float            # tip-section t/c
    tip_camber: float                     # tip-section maximum camber / chord
    x_tmax: float                         # chordwise position of maximum thickness

    @classmethod
    def from_wing(cls, wing: WingGeometry, tip_to_mean_thickness: float) -> "BuffetWing":
        """tip t/c = wing.thickness_mean * tip_to_mean_thickness; camber TIP_CAMBER_HYPOTHESIS;
        x_tmax = drag.X_TMAX_CHORD."""

@dataclass(frozen=True)
class BuffetSeed:
    mach: tuple[float, ...]               # increasing
    cl_b: tuple[float, ...]
    wing: BuffetWing

    @classmethod
    def from_reference(cls, design_data: Any, identity: Any) -> "BuffetSeed":
        """design_data.buffet_onset_curve.{mach_nd, c_lb_nd}; wing from identity.wing
        (sweep_c4_rad, aspect_ratio_nd, taper_ratio_nd, thickness_tip_nd, camber hypothesis,
        X_TMAX_CHORD)."""

def sweep_tmax_rad(wing: BuffetWing) -> float:
    """Eq. 1: tan L_tmax = tan L_c4 + 4/AR (l - 1)/(l + 1) (x_tmax - 0.25) (= geometry.sweep_at_chord)."""

def alpha(mach_2d: float) -> float:       # eq. 3: K1 + K2 M**K3
def omega(mach_2d: float) -> float:       # eq. 5: K4 + K5 M**K6

def fractional_factor(mach_2d: float, seed: BuffetWing, target: BuffetWing) -> float:
    """Phi_L Phi_t/c Phi_c of eqs. 16-17 (angles in degrees, t/c and camber in the 2-D plane:
    x_2D = x sec L_tmax, eqs. 10-13). ValueError if a seed L_tmax, (t/c)_2D or c_2D is <= 0."""

def buffet_curve(seed: BuffetSeed, target: BuffetWing) -> tuple[np.ndarray, np.ndarray]:
    """Eqs. 8-9, 18-21 at every seed point: M_2D = M0 cos L0, C_2D = C0 sec² L0,
    C_1,2D = C_2D Phi, M1 = M_2D sec L1, C1 = C_1,2D cos² L1. Returns (mach, cl_b), increasing mach."""

def buffet_cl(seed: BuffetSeed, target: BuffetWing, mach: float) -> float:
    """scipy.interpolate.PchipInterpolator of buffet_curve at mach. ValueError outside
    [mach[0], mach[-1]] of the transformed curve."""
```

`AeroDiscipline` (#22) gains one output and keeps every other name:

| Name | Unit | ref | In/out | Meaning |
|---|---|---|---|---|
| `cl_buffet` | `"1"` | 0.9 | out | 1.0 g C_LB at `mach_cruise` of the design wing |

- The seed is built once in `__init__` (`BuffetSeed.from_reference`); the target is
  `BuffetWing.from_wing(wing, identity.wing.thickness_tip_nd / identity.wing.thickness_mean_nd)`.
- Traps: angles in degrees inside the Phi factors (paper: "the angles are expressed in degrees");
  alpha and omega take the 2-D Mach of each seed point (alpha = 0 at M_2D 0.400, omega = 0 at 0.679);
  the transformed Mach range moves with the target sweep (A320 seed 0.52–0.82; sweep −3 deg:
  0.509–0.802; +3 deg: 0.533–0.841), so a cruise Mach outside it raises instead of extrapolating.

### Equations and data of the paper (verbatim)
Read from the paper by AH-agent (Bérard and Isikveren, J. Aircraft 46(5), 2009, doi:10.2514/1.41367; AH's copy, not in the repository). These equations and numbers are facts to implement.

Fractional change operator: ◁X = X1/X0 - 1 (0 = seed, 1 = target).
2-D transforms at the t/c-max sweep of each wing (simple sweep theory, eqs. 8-13):
  M_B,2D = M_B * cos(Λ_t/cmax),  C_LB,2D = C_LB / cos²(Λ_t/cmax),
  (t/c)_T,2D = (t/c)_T / cos(Λ_t/cmax),  c_T,2D = c_T / cos(Λ_t/cmax)   (tip-section values)
Eq. 16:  C_LB1,2D / C_LB0,2D = Φ_Λ · Φ_t/c · Φ_c, evaluated at M_B,2D (eq. 19: M_B1,2D = M_B0,2D)
Eq. 17a: Φ_Λ   = [1 + τΛ0/(τΛ0 + 1) · ◁Λ]^α(M_B,2D),  Λ = Λ_t/cmax@T in DEGREES, Λ0 ≠ 0
Eq. 17b: Φ_t/c = [1 + ω(M_B,2D)·(t/c)_T0,2D / (ω(M_B,2D)·(t/c)_T0,2D + 1) · ◁(t/c)_T,2D]^β,  (t/c)_T0,2D > 0
Eq. 17c: Φ_c   = (1 + ϑ·c_T0,2D / (ϑ·c_T0,2D + 1) · ◁c_T,2D)^γ,  c_T0,2D ≠ 0
Back to 3-D (eqs. 20-21): M_B1 = M_B1,2D / cos(Λ_t/cmax,1),  C_LB1 = C_LB1,2D · cos²(Λ_t/cmax,1)
Constants (Table 6): τ = 10.000, β = 25.353, ϑ = 2.0364, γ = 10.050; α(M) = -0.1024 + 1.0·M^2.4872; ω(M) = 0.2963 - 1.0·M^3.1464 (M = M_B,2D).

Table 7, generic 3-D 1.0 g buffet onset curve (ESDU convention), `GENERIC_MACH` / `GENERIC_CL` (test data only):
  M:  0.31 0.33 0.35 0.37 0.39 0.41 0.43 0.45 0.47 0.49 0.51 0.53 0.55 0.57 0.59 0.61 0.63 0.65 0.67 0.69 0.71 0.73 0.75 0.77 0.79 0.81 0.83
  CL: 1.2178 1.1953 1.1733 1.1520 1.1313 1.1112 1.0912 1.0717 1.0529 1.0346 1.0166 0.9993 0.9826 0.9664 0.9501 0.9333 0.9160 0.8997 0.8841 0.8671 0.8486 0.8287 0.8050 0.7722 0.7224 0.6541 0.5750
Table 8, generic reference wing: Λ_c/4 = 26.14 deg, Λ_t/cmax = 24.42 deg, (t/c)_T = 0.1101, c_T = 0.0115, X_t/cmax@T = 0.3763, AR = 7.889, λ = 0.2698.
Consistency check (already in *Validation*): `sweep_tmax_rad` on the Table 8 planform gives 24.415 deg against the tabulated 24.42.
The *Validation* values stay as written. No download is needed.

### Data contracts
- `load("config/reference/a320_design_data.yaml").buffet_onset_curve`: `mach_nd` and `c_lb_nd`, 16 points each, mach increasing 0.52–0.82 (checked); `status: estimate`. M 0.82 from one flight level only (block comment): accepted.
- `identity.wing.thickness_tip_nd` 0.1084, `thickness_mean_nd` 0.119 after `load` (`_pct` → `_nd`, checked).

### Measurement
- Reference: *Validation* values (design session 16 Dec 2026), deterministic.
- Comparison key: each quantity of *Validation*.
- Conditions that must match: None. (deterministic)
- Near-limit rule: None.
- Premises: None.
- Recalibration: none — because the step changes no cost per unit.
- Comparable subsets: None.
- Gate: tolerances of *Validation*; the generic-seed errors are reported, not gated · if not met: PR with the breakdown, no tuning.
- Generalisation: None.

## Files
- Create: `src/mdo/aircraft/aero/buffet.py` — the method
- Modify: `src/mdo/aircraft/aero/discipline.py` — output `cl_buffet`
- Modify: `docs/knowledge/spec/2.6-aerodynamics.md` — section "Decisions of #73" (Decisions below, validation results, the GtG-box finding); the "Buffet onset" row of *Decided* rewritten (seed = A320 FCOM curve `buffet_onset_curve`, not the GtG n 1.3 example)
- Modify: `SPECIFICATIONS.md` — §2.6 *Contract*: buffet onset by Bérard–Isikveren with the A320 FCOM curve as seed
- Tests: `tests/aircraft/aero/test_buffet.py`
- Must not change: `config/reference/` (read only), `tests/aircraft/aero/test_aero_discipline.py` and the other #22 tests (frozen, except adding `cl_buffet` to an expected list of output names in `test_aero_discipline.py` if one lists them exactly), `docs/primer/`

## Plan steps

### P1 — Method and seed (tracer)
- **What:** `buffet.py` complete.
- **Acceptance criterion:** the worked example of the paper, the generic-wing sweep and the A320 identity case of *Validation*; trends and thresholds.
- **Tests:** `tests/aircraft/aero/test_buffet.py::test_paper_example_transformations`, `::test_generic_wing_sweep_tmax`, `::test_alpha_omega_thresholds`, `::test_identity_returns_seed`, `::test_sweep_and_thickness_trends`, `::test_outside_range_raises`, `::test_invalid_seed_raises`, `::test_generic_seed_error_reported`
- **Still failing after this step (owned by later steps):** `::test_discipline_cl_buffet` (P2)

### P2 — Discipline output and documents
- **What:** `cl_buffet` in `AeroDiscipline`; documents of *Files → Modify*.
- **Acceptance criterion:** at the A320 point `cl_buffet` = `buffet_cl(seed, A320 wing, 0.78)` within 1e-12 and = 0.832 within 1e-3 absolute; central finite differences of `cl_buffet` with respect to `sweep_c4_rad`, `thickness_mean` and `mach_cruise` sit on a plateau (steps 1e-3…1e-6 of ref, agreement 1e-5 relative; at M 0.78, a PCHIP knot where the second derivative jumps, C¹ is checked instead — forward and backward differences at 1e-6 of ref agree within 1e-4 — and the plateau at M 0.77 off the knot, 1e-4…1e-6; C¹ is what SQP needs, Martins & Ning §1.4.1 — review of queue C); the #22 discipline tests still pass; strict Sphinx build passes.
- **Tests:** `tests/aircraft/aero/test_buffet.py::test_discipline_cl_buffet`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Method of Bérard and Isikveren (2009) with the Table 6 coefficients — because it is the only published conceptual-design buffet method found that separates sweep, thickness and camber, its data set includes the A320-100, and its standard error (0.0262) is known. (AH, option 2a)
- Seed = the A320 curve of the FCOM chart (`buffet_onset_curve`), not the generic curve of Table 7 — because the generic seed predicts the A320 chart 8–11 % low at M 0.74–0.82 (design-session check) while the A320 seed makes the remodelled wing a small change from a known curve; the reference-wing convention and the camber then cancel. (AH, option a)
- Tip t/c moves in proportion to the design mean t/c (A320 ratio 0.1084/0.119) and the tip camber is held at the generic 0.0115 — because the design variables are the mean t/c and the section family is fixed (SPECIFICATIONS §1.5); with equal camber Phi_c = 1. (AH)
- The reference trapezoid of #16 is used as the ESDU wing (sweep, AR, taper) — because the method's convention conversion (eqs. 22-24) multiplies seed and target by the same area ratio when both use one convention. (AH)
- PCHIP interpolation of the transformed points — because the constraint needs C¹ (Martins & Ning §1.4.1) and PCHIP does not overshoot between the 0.02-spaced chart points. (AH)
- The GtG example box (n 1.3, M 0.73–0.82) is not used: its red path starts at n ≈ 1.58 and the chart gives C_LB 0.89 at M 0.73. (AH)
- Free: private helper names; vectorised or scalar evaluation.
- `test_aero_discipline.py` may only gain `cl_buffet` in an exact list of expected outputs — because a new output of `AeroDiscipline` must not fail #22's variable-table test. (AH, preflight)
- #73 is launched only after #22 is merged — because #22 creates `aero/drag.py`, `aero/discipline.py` and `AeroDiscipline`, which #73 extends. (AH, preflight)
  Not honoured by the queue (16 Dec 2026): Jaro 1.3.0 has no wait-for-merge state and stacked #73 on the #22 branch (PR #80 on PR #77). Consequence handled in review: the #22 review fix was merged into this branch, so #80 is reviewed and merged after #77. (AH-agent)
- #73 runs independently of #20 and #23 although all edit `SPECIFICATIONS.md` — because each changes only its own subsection (§2.5, §2.6, §2.7); a merge conflict is resolved by keeping both. (AH, preflight)

## Out of scope
- The 1.3 g constraint itself and the buffet-limited ceiling — #26.
- Re-reading the chart, CG corrections, other weights or flight levels — the seed is fixed data.
- The generic seed of Table 7 as an option of the code (it appears only in a test).

## Validation
- Paper worked example (seed L_c4 33.1 deg, AR 6.81, l 0.328, x_tmax 0.370, t/c 0.105, c 0.0110; target 27.0 deg, 9.00, 0.250, 0.400, 0.130, 0.0150): L_tmax 31.6424 and 25.1513 deg (paper 31.6 and 25.2); (t/c)_2D 0.12334 and 0.14362, c_2D 0.012921 and 0.016571 (paper Table 3: 0.1233, 0.1436, 0.01292, 0.01658); fractional changes −0.20514, +0.16444, +0.28251 (paper −0.2025 from the rounded angles, +0.1646, +0.2833); tolerance 1e-4 absolute against the values here — source: Bérard and Isikveren 2009, Tables 1–3 and text.
- Generic wing (Table 8: L_c4 26.14 deg, AR 7.889, l 0.2698, x_tmax 0.3763): L_tmax 24.415 deg (paper 24.42).
- alpha = 0 at M_2D 0.40002; omega = 0 at M_2D 0.67937 (paper 0.400, 0.679).
- A320 seed wing (L_c4 24.9667 deg, AR 9.4, l 0.25, tip t/c 0.1084, x_tmax 0.35): L_tmax 23.7528 deg; target equal to seed returns the seed points (1e-12).
- Trends at the A320 point (other inputs unchanged; 1e-3 absolute): C_LB(0.74), C_LB(0.78) = seed 0.888, 0.832; sweep +3 deg 0.8865, 0.8634; sweep −3 deg 0.8746, 0.7666; mean t/c 0.109 (tip 0.09929) 0.8874, 0.8426; AR 9.0 0.8879, 0.8312. Transformed Mach range: +3 deg 0.5333–0.8410, −3 deg 0.5088–0.8023.
- Generic seed (Tables 7–8) → A320 against the chart, relative error at M 0.52…0.82 step 0.02: +1.0, +1.8, +1.4, +0.9, +0.4, −0.2, −1.2, −2.1, −3.3, −5.0, −6.9, −8.4, −10.1, −11.1, −10.8, −8.7 % (linear interpolation of the generic transformed curve; reported, tolerance 0.3 points).
- Negative controls: a seed with sweep 0 raises; `buffet_cl(seed, target, 0.85)` raises (outside the range); a target equal to the seed but with camber doubled changes C_LB (Phi_c ≠ 1).

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
