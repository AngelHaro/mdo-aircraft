# 16 — Geometry: reference-trapezoid wing, wetted areas, nacelle and ground clearance

Implementation: S2 · Issue: #16 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "import math; from mdo.aircraft.geometry import wing, AirframeIdentity; print(wing(122.4, 9.40, math.radians(24.9667), 0.119, AirframeIdentity(37.57, 3.95, 1.89, 122.4, 0.25)))"`
Status: queued

## Goal
Turn the design variables (S, AR, quarter-chord sweep, mean t/c, fan diameter) into the lengths,
areas and the nacelle ground clearance (with each engine's measured installation) that aerodynamics (#22), weights (#23), constraints (#26)
and question 2 need, so that none of them computes geometry on its own.

## Done when
`.venv\Scripts\python -m pytest tests/aircraft/test_geometry.py` passes: the A320 point gives
S 122.4 m², AR 9.40, wing span 33.92 m and total span 35.81 m, the trapezoid MAC (4.04 m) is
reported against the real 4.19 m, each engine's nacelle (width/fan ratio and axis height from the Airbus AC) reproduces its measured clearance at MRW, and the engine-axis rise of the neo (0.135 m) is reported.

## Context to read
- `SPECIFICATIONS.md` §1.5 (class A and B, wing table, span bound) and §2.4 *Geometry* (updated in the design session: reference trapezoid, Sforza wetted areas, lumped clearance)
- `config/reference/a320_identity.yaml`, `config/reference/a320_airbus_ac.yaml`, `config/reference/engines.yaml` (from #15)
- `src/mdo/common/data.py` (`load`), `src/mdo/common/units.py` (`M_PER_FT`, `M2_PER_FT2`, `M_PER_IN`) (from #14, which blocks #15)
- `docs/primer/primer.tex` lines 571–577 (§7.6, clearance model, eq. 44)

## Interfaces

```python
# src/mdo/aircraft/geometry.py
@dataclass(frozen=True)
class AirframeIdentity:
    fuselage_length_m: float           # 37.57
    fuselage_width_m: float            # 3.95
    sharklet_span_increment_m: float   # 1.89
    reference_wing_area_m2: float      # 122.4: A320 area that sizes the fixed tails
    taper_ratio: float                 # 0.25
    @classmethod
    def from_reference(cls, identity: Any) -> "AirframeIdentity":
        """From the loaded a320_identity.yaml (class_a.fuselage, class_a.airport, wing)."""

@dataclass(frozen=True)
class WingGeometry:
    area_m2: float
    aspect_ratio: float
    sweep_c4_rad: float
    thickness_mean: float              # fraction, e.g. 0.119
    taper_ratio: float
    span_m: float                      # sqrt(AR S), wing without tip devices
    span_total_m: float                # span_m + sharklet increment
    root_chord_m: float                # 2 S / (b (1 + lambda))
    tip_chord_m: float
    mac_m: float                       # 2/3 c_r (1 + l + l**2)/(1 + l)  (TUM equation list 2.1)
    sweep_le_rad: float                # tan L_x = tan L_c4 - 4/AR (x - 1/4)(1 - l)/(1 + l), x = 0
    sweep_c2_rad: float                # same, x = 1/2

def wing(area_m2: float, aspect_ratio: float, sweep_c4_rad: float, thickness_mean: float,
         identity: AirframeIdentity) -> WingGeometry: ...

@dataclass(frozen=True)
class EngineInstallation:
    nacelle_diameter_ratio: float      # max nacelle width / D_fan, measured (Airbus AC section 2-12)
    axis_height_m: float               # engine axis above ground at MRW = N1 low point + max width / 2

EngineName = Literal["cfm56_5b4", "leap_1a26"]

def installation_from_reference(airbus_ac: Any, engines: Any, engine: EngineName) -> EngineInstallation:
    """From the loaded a320_airbus_ac.yaml and engines.yaml (#15): ratio = nacelle.max_width_m /
    fan_diameter_m; axis height = mean MRW N1 clearance (ceo: mrw_range_m; neo: mrw_fwd_cg_m and
    mrw_aft_cg_m) + max_width_m / 2."""

@dataclass(frozen=True)
class NacelleCalibration:
    length_ratio: float                # L_nac / D_fan, calibrated on the ceo only

def calibrate_nacelle_length(identity: AirframeIdentity, engines: Any) -> NacelleCalibration: ...

@dataclass(frozen=True)
class Nacelle:
    fan_diameter_m: float
    diameter_m: float                  # nacelle_diameter_ratio * D_fan
    length_m: float                    # length_ratio * D_fan
    wetted_area_m2: float              # one nacelle: pi D_nac L_nac
    ground_clearance_m: float          # axis_height - D_nac / 2 (primer eq. 44), at MRW

def nacelle(fan_diameter_m: float, installation: EngineInstallation,
            calibration: NacelleCalibration) -> Nacelle: ...

@dataclass(frozen=True)
class WettedAreas:
    wing_m2: float
    fuselage_m2: float
    horizontal_tail_m2: float
    vertical_tail_m2: float
    nacelles_m2: float                 # both nacelles
    total_m2: float

def wetted_areas(wing: WingGeometry, nacelle: Nacelle, identity: AirframeIdentity) -> WettedAreas: ...
```

Formulas (Sforza, *Wetted and projected area relationships in commercial airplane design*,
Aerospace 12(6) 462, 2025; **in feet**, converted at the edges with `mdo.common.units`):
- wing: `S_wet = 1.66 S` (eq. 6), with the design area `S`;
- fuselage: `S_wet = 1.98 (l d)**1.03` (eq. 9), `l, d` in ft, result ft²;
- horizontal tail: `S_wet = 0.93 S_A320**0.91` (eq. 12), vertical tail: `S_wet = 0.41 S_A320` (eq. 14),
  both with `reference_wing_area_m2` in ft², **not** the design area, because the tails are class A;
- nacelles: `2 pi D_nac L_nac` (geometric cylinder).

Calibration (`calibrate_nacelle_length`, ceo data only, decision 13): `length_ratio` such that one
CFM56-5B4 nacelle (`D_nac` = 2.1 m measured) has the wetted area of Sforza eq. 21, `0.4 S_A320 / 2`
(eq. 21 read as the total of both nacelles for BPR 4–8, the reading consistent with the nacelle
size). Nacelle width and axis height are **measured data of each engine**, not calibrated: the
Airbus AC gives both nacelles (section 2-12) and both clearances (section 2-3).

Errors: `ValueError` for non-positive or non-finite area, aspect ratio, fan diameter, thickness
outside (0, 0.3), or sweep outside [0, 60°); `installation_from_reference` raises `ValueError` for an engine name outside `EngineName`.

### Data contracts
- Reads `a320_identity.yaml` (`class_a.fuselage.length_m`, `width_m`; `class_a.airport.sharklet_span_increment_m`;
  `wing.area_m2`, `wing.taper_ratio_nd`), `a320_airbus_ac.yaml`
  (`nacelle_ground_clearance.ceo_cfm56_5b.mrw_range_m`, `nacelle_ground_clearance.neo_leap_1a.mrw_fwd_cg_m`,
  `mrw_aft_cg_m`; `ground_clearance_light.ceo.n1_m` and `ground_clearance_light.neo.n1_m`, read only by `test_neo_axis_rise`) and `engines.yaml` (`<engine>.fan_diameter_m`, `<engine>.nacelle.max_width_m`), field
  names after the loader's renaming (#15 *Interfaces*). Not verified against the files (they are
  created by #15): if a field name differs, use the #15 file as the truth, note it in the PR, and do
  not block.

### Run
None.

### Measurement
- Reference: the *Validation* values (design session, 15 Dec 2026), deterministic.
- Comparison key: each quantity of *Validation*, compared one by one.
- Conditions that must match: None. (deterministic algebra, no run)
- Near-limit rule: None.
- Premises: None.
- Recalibration: none — because the step changes no cost per unit.
- Comparable subsets: None.
- Gate: the tolerances of *Validation* · if not met: PR with the per-quantity breakdown, no tuning of data or constants to reach them.
- Generalisation: None.

## Files
- Create: `src/mdo/aircraft/geometry.py`
- Tests: `tests/aircraft/test_geometry.py`
- Must not change: `config/reference/` (data are read, never edited here), `src/mdo/aircraft/__init__.py` (created by #18)

## Plan steps

### P1 — Wing planform (tracer bullet)
- **What:** `AirframeIdentity` (with `from_reference` on the loaded identity file), `WingGeometry`,
  `wing`.
- **Acceptance criterion:** the A320 point of *Validation* reproduced from the loaded reference
  files; scaling checks hold.
- **Tests:** `tests/aircraft/test_geometry.py::test_a320_wing_point`,
  `::test_mac_reported_against_real_wing` (asserts trapezoid MAC 4.04 and that it differs from the
  real 4.19 by 3.5 ± 0.5 %, printed in the test output), `::test_span_bound_matches_identity`
  (AR at 122.4 m² that gives `span_m = wing_span_max_m` is 9.51 ± 0.01), `::test_wing_scaling`
  (doubling S at fixed AR multiplies span and chords by sqrt(2)), `::test_wing_invalid_inputs`
- **Still failing after this step (owned by later steps):** `::test_installations_from_reference`, `::test_clearance_reproduced`, `::test_neo_axis_rise`, `::test_nacelle_wetted_area_check`, `::test_wetted_areas_a320`, `::test_tails_and_fuselage_fixed` (P2)

### P2 — Nacelle, clearance and wetted areas
- **What:** `EngineInstallation`, `installation_from_reference`, `NacelleCalibration`,
  `calibrate_nacelle_length`, `Nacelle`, `nacelle`, `WettedAreas`, `wetted_areas`.
- **Acceptance criterion:** both engines reproduce their measured MRW clearance; the axis rise and
  the nacelle wetted areas as in *Validation*.
- **Tests:** `::test_installations_from_reference` (ratios and axis heights of *Validation*),
  `::test_clearance_reproduced` (ceo 0.580 m, neo 0.465 m, 1e-9), `::test_neo_axis_rise` (0.135 ±
  0.002 m at MRW, printed; the same rise computed from the light-weight clearances of
  `ground_clearance_light`, 0.138 m, agrees within 0.01 m), `::test_nacelle_wetted_area_check` (neo
  nacelle 34.61 m² against Sforza eq. 22, 31.21 m²: within 15 %, difference printed; a correlation,
  not a target), `::test_wetted_areas_a320`,
  `::test_tails_and_fuselage_fixed` (changing `S` changes only `wing_m2`; changing `D_fan` only
  `nacelles_m2`)
- **Still failing after this step (owned by later steps):** None.

## Decisions
- The planform is the reference trapezoid (S, AR, λ, Λ¼); no kink, because the Airbus reference
  area belongs to a reference wing, the kink station has no source, and the downstream correlations
  (Raymer wing weight, Nita–Scholz) take trapezoid parameters; the real chords stay as data and
  the MAC difference is reported (AH, design session 15 Dec 2026).
- Wetted areas from Sforza 2025 (verified source with the A320 in its sample), because the
  formulas quoted from memory in the primer are not verified; wing wetted area scales with `S`
  only (the t/c effect enters through the form factor in #22) (AH).
- Nacelle wetted area as a cylinder `pi D_nac L_nac` with `L_nac = length_ratio D_fan`, calibrated
  once on the ceo against Sforza eq. 21, because the nacelle drag must follow the fan diameter in
  question 2 and Sforza's nacelle correlations do not depend on it (AH).
- Nacelle width ratio and engine-axis height are per-engine measured data (Airbus AC sections
  2-12 and 2-3), not the 1.22 rule nor a ceo calibration, because the AC shows the airframe heights
  unchanged from ceo to neo and the LEAP nacelle wider than the rule (1.31 against 1.22 D_fan): the
  neo raised the engine axis by 0.135 m. How the axis may move when BPR changes is a question-2
  decision (#35), so `nacelle` takes the installation as an input (AH, design session 15 Dec 2026).
- Pure functions of loaded data; no `Discipline` wrapper here, because the core `Discipline` (#9)
  is not a dependency of this step; the wrapper comes with the model assembly (#29) (AH).
- Free: private helpers; whether `calibrate_nacelle_length` caches.
- Free: how the test builds the fake `airbus_ac` of the negative control (`dataclasses.replace` on the loaded tree or a `types.SimpleNamespace`).

## Out of scope
- Fuel volume, buffet, aerodynamic or weight correlations — #22, #23, #26.
- A geometry `Discipline` for the MDA — #29.
- Kink, real chords as a function of S and AR, engine spanwise position.
- Editing any reference file or the primer.
- Updating the #16 line of `STRATEGY.md` (cranked wing, clearance calibrated to the ceo): it predates the design session and is superseded by SPECIFICATIONS §2.4; the PR mentions it, the step does not edit it.

## Validation
Values recomputed in the design session (tolerances 1e-3 relative unless stated):

| Quantity at the A320 point (S 122.4 m², AR 9.40, Λ¼ 24.9667°, t/c 0.119) | Expected | Source |
|---|---|---|
| wing span | 33.920 m (real 33.91, ± 0.02 m) | sqrt(AR S) |
| total span | 35.810 m (AC 35.80, ± 0.02 m) | + 1.89 m |
| root / tip chord | 5.7736 / 1.4434 m | trapezoid |
| MAC | 4.0415 m (real 4.19 m) | TUM equation list 2.1 |
| Λ_LE / Λ½ | 27.898° / 21.889° | sweep conversion formula of *Interfaces* |
| wetted area wing / fuselage / HT / VT | 203.18 / 366.61 / 59.63 / 50.18 m² | Sforza eqs. 6, 9, 12, 14 |
| ceo: nacelle width ratio / axis height at MRW | 1.2105 / 1.630 m | AC 2-12 (2.1 m), 2-3 (0.568–0.592 m) |
| neo: nacelle width ratio / axis height at MRW | 1.3123 / 1.765 m | AC 2-12 (2.60 m), 2-3 (0.46–0.47 m) |
| axis rise ceo → neo | 0.135 m at MRW; 0.138 m from the light-weight clearances | difference of the two rows |
| ceo nacelle: wetted area (one) / length ratio | 24.48 m² / 2.1389 | Sforza eq. 21 |
| neo nacelle wetted area (one) | 34.61 m² (Sforza eq. 22: 31.21 m²) | cylinder with the ceo length ratio |

Negative controls: `wing(-1, ...)`, `wing(..., aspect_ratio=0, ...)`, `nacelle(float("nan"), ...)`
raise `ValueError`; a fake `airbus_ac` whose ceo `mrw_range_m` is shifted by +0.10 m (built in the
test) raises the ceo axis height by 0.10 m and lowers the computed neo axis rise by 0.10 m (the
installation really reads the data).

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
