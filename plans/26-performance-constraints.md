# 26 — Performance and constraint set: speeds, climb gradients, field lengths, ceiling, buffet, fuel volume

Implementation: S4 · Issue: #26 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.aircraft.constraints import constraints; print([c.name for c in constraints(['second_segment', 'approach_climb', 'landing_climb', 'approach_speed', 'thrust_ceiling', 'buffet_margin', 'fuel_volume', 'landing_weight', 'span'])])"`
Status: done

## Goal
The performance half of SPECIFICATIONS §2.8 and the constraint set of §2.9: the certification
speeds, the three climb gradients of CS 25.121/25.119 with a low-speed polar, the take-off and
landing field lengths of AH's UPM notes (AAF tema 7), the thrust ceiling, the 1.3 g buffet margin,
the fuel-volume and landing-weight checks, the wing fuel capacity (Torenbeek), and a registry that
returns every constraint of §2.9 by name as a scaled core `Constraint` with its source. It adds to
the aerodynamic discipline the two numbers the gradients need (C_L,max in the approach
configuration, C_D0 at take-off speed). Consumers: #29 (MDA: `mach_v2` to propulsion, constraint
outputs), #30 (calibration of K_TO, K_L), questions 2 and 3.

## Done when
`.venv\Scripts\python -m pytest tests/aircraft/test_performance.py tests/aircraft/test_constraints.py tests/aircraft/aero/test_aero_discipline.py tests/aircraft/test_geometry.py`
passes: the A320 hand values of *Validation* are reproduced, every constraint of §2.9 is available
by name with its source and scale, and the aerodynamic discipline gives `cl_max_approach` and
`cd0_low_speed`.

## Context to read
- `SPECIFICATIONS.md` §1.5 class A and class C (lines 72–140), §2.8 and §2.9 (lines 313–340), §4 *Module rules* (lines 439–471)
- `docs/primer/primer.tex#sec:restr` (lines 436–587, §7: Table `tab:restr`, second segment eq. `eq:2seg`, approach and field-length forms, Table `tab:crucero`, clearance, fuel volume, buffet)
- `docs/knowledge/spec/2.6-aerodynamics.md` (whole file: C_L,max in VS1g basis, buffet `cl_buffet`), `docs/knowledge/spec/2.5-propulsion.md` lines 95–133 (rated thrusts per engine, `mach_v2`)
- `src/mdo/aircraft/aero/discipline.py` (whole file: the class extended here), `src/mdo/aircraft/aero/drag.py` lines 309–430 (`ZeroLiftDrag`, `zero_lift_drag`), `src/mdo/aircraft/aero/highlift.py` lines 19–35 and 178–226 (`APPROACH_FACTOR`, `cl_max`, `approach_speed_mps`)
- `tests/aircraft/aero/test_aero_discipline.py` (whole file: the two module-level tables changed here)
- `src/mdo/aircraft/geometry.py` lines 35–82 and 186–246 (`AirframeIdentity`, `WingGeometry`, `wing`), `src/mdo/aircraft/weights.py` lines 137–182 (`WingWeightReference`: how the root t/c ratio is taken from the identity)
- `src/mdo/aircraft/propulsion/discipline.py` lines 25–56 (output names and the per-engine convention)
- `src/mdo/core/problem.py` lines 66–90 (`Constraint`), `src/mdo/core/discipline.py`, `src/mdo/core/variables.py`
- `config/reference/a320_identity.yaml` (`class_a.airport`, `class_a.weight_class`, `wing`), `config/reference/a320_design_data.yaml` lines 1–60, `config/reference/a320ceo.yaml`, `a320neo.yaml` (`usable_fuel_l`)
- The #25 step spec (issue #25: `MissionDiscipline` output names `toc_weight_kg`, `cl_cruise`, `trip_fuel_kg`, `reserve_fuel_kg`, `landing_weight_kg`, `mtow_kg`, `block_time_s`; `true_airspeed_mps`)
- `tests/aircraft/test_weights.py` lines 1–40 (how tests load `config/reference/`)

## Interfaces

```python
# src/mdo/aircraft/aero/discipline.py (extended; everything else unchanged)
LOW_SPEED_MACH: float = 0.2        # take-off/approach Mach for C_D0 (Scholz ch. 5.4 uses the clean C_D0)
LOW_SPEED_ALTITUDE_M: float = 0.0  # sea-level ISA, the field condition of every constraint here
class AeroDiscipline(Discipline):
    def __init__(self, engine, reference_dir, m_star, k_cd0=1.0, takeoff_config="1+F",
                 landing_config="FULL", approach_config: str = "3", name=None): ...
# new outputs: Variable("cl_max_approach", "1", ref=2.5), Variable("cd0_low_speed", "1", ref=0.02)
#   cl_max_approach = cl_max(high_lift, design_wing, approach_config)
#   cd0_low_speed = zero_lift_drag(..., LOW_SPEED_MACH, LOW_SPEED_ALTITUDE_M, k_cd0).total

# src/mdo/aircraft/geometry.py (added; nothing else changes)
TORENBEEK_TANK_FACTOR: float = 0.54  # Torenbeek 1988 via Scholz, HAW Aircraft Design ch. 7 eq. 7.35
def wing_tank_volume_m3(wing: WingGeometry, root_thickness: float, tip_thickness: float) -> float:
    """V = 0.54 (S**2/b) (t/c)_r (1 + l sqrt(tau) + l**2 tau) / (1 + l)**2, tau = (t/c)_t/(t/c)_r,
    l = wing.taper_ratio, b = wing.span_m. Sweep has no effect (Scholz). m**3."""

@dataclass(frozen=True)
class FuelTanks:
    center_m3: float          # fixed: centre tank in the fuselage wing box
    wing_reference_m3: float  # usable wing tanks of the variant at the A320 wing = usable - centre
    wing_volume_reference_m3: float  # wing_tank_volume_m3 of the A320 identity wing
    root_to_mean_thickness: float    # identity 15.15/11.9
    tip_to_mean_thickness: float     # identity 10.84/11.9
    density_kg_m3: float      # 785 (Airbus AC 2-1-1, added by #25)

    @classmethod
    def from_reference(cls, identity: Any, design_data: Any, airbus_ac: Any,
                       usable_fuel_m3: float) -> FuelTanks: ...

def fuel_capacity_kg(wing: WingGeometry, tanks: FuelTanks) -> float:
    """density [centre + wing_reference * V(wing)/V_reference], with the root and tip t/c of the
    design = ratios x wing.thickness_mean. Equals usable x density at the A320 wing."""

# src/mdo/aircraft/performance.py
V2_FACTOR_MIN: float = 1.13           # V2 >= 1.13 V_SR, CS 25.107(b)(1); V_SR = VS1g (CS 25.103)
APPROACH_CLIMB_FACTOR: float = 1.41   # approach climb at 1.41 VS1g, Airbus GtG §E.3.3.1 (upper end 1.41)
SCHOLZ_OSWALD_EXTENDED: float = 0.7   # e with flaps and slats out, Scholz ch. 5.4
FLAP_DRAG_SLOPE: float = 0.05         # dC_D,flap = 0.05 C_L - 0.055, Scholz eq. 5.21b (Loftin 1980)
FLAP_DRAG_OFFSET: float = 0.055
GEAR_DRAG: float = 0.015              # dC_D,gear with the gear down, Scholz ch. 5.4
CEILING_CLIMB_RATE_MPS: float = 300.0 * M_PER_FT / S_PER_MIN  # 1.524 m/s; Airbus GtG §G.2.1.3 p. 155
BUFFET_LOAD_FACTOR: float = 1.3       # 1.3 g margin (primer Table tab:crucero; Airbus GtG §F.3.3.2.3)

def stall_speed_mps(weight_kg: float, wing_area_m2: float, cl_max: float) -> float:
    """VS1g = sqrt(2 W g0 / (rho0 S C_L,max)), ISA sea level (CAS = TAS)."""

def low_speed_drag_coefficient(cl: float, cd0_low_speed: float, aspect_ratio: float,
                               gear_down: bool) -> float:
    """C_D = C_D0 + (0.05 C_L - 0.055) + 0.015 [gear] + C_L**2/(pi A 0.7) (Scholz eqs. 5.19-5.21b).
    ValueError when 0.05 C_L - 0.055 < 0 (C_L < 1.1, outside the correlation)."""

def climb_gradient(thrust_n: float, weight_kg: float, lift_to_drag: float) -> float:
    """gamma = T/(W g0) - 1/E (small angles; AAF tema 7, primer eq. 2seg)."""

def takeoff_field_length_m(mtow_kg: float, wing_area_m2: float, cl_max_takeoff: float,
                           thrust_takeoff_total_n: float, k_takeoff: float,
                           density_ratio: float = 1.0) -> float:
    """s_TO = K_TO (W/S) / (sigma C_L,max,TO (T/W)), W in N (AAF tema 7). K_TO in m**3/N."""

def landing_field_length_m(mlw_kg: float, wing_area_m2: float, cl_max_landing: float,
                           k_landing: float, density_ratio: float = 1.0) -> float:
    """s_L = K_L (W_L/S) / (sigma C_L,max,L) (AAF tema 7). K_L in m**3/N."""

def thrust_ceiling_ratio(thrust_max_climb_total_n: float, weight_kg: float, lift_to_drag: float,
                         true_airspeed_mps: float) -> float:
    """T / (W g0 (1/E + CEILING_CLIMB_RATE_MPS / V)); >= 1 means 300 ft/min available."""

def buffet_margin_ratio(cl_buffet: float, cl_cruise: float) -> float:
    """cl_buffet / (1.3 cl_cruise); >= 1 means the 1.3 g margin holds."""

class SpeedsDiscipline(Discipline):
    def __init__(self, v2_factor: float = V2_FACTOR_MIN, name: str | None = None) -> None:
        """V2 = v2_factor VS1g(MTOW, C_L,max,TO). ValueError for v2_factor < V2_FACTOR_MIN
        (below the CS 25.107 minimum). Calibrated in #28/#30."""
class PerformanceDiscipline(Discipline):
    def __init__(self, k_takeoff: float, k_landing: float, name: str | None = None) -> None:
        """ValueError for non-positive constants (calibrated in #30; no default)."""

# src/mdo/aircraft/constraints.py
@dataclass(frozen=True)
class ConstraintSpec:
    key: str                     # registry name
    output: str                  # discipline output it bounds
    kind: Literal["lower", "upper", "band"]
    limit: float | tuple[float, float] | None  # None: the caller must give it in `limits`
    ref: float
    source: str

CONSTRAINT_SPECS: Mapping[str, ConstraintSpec]   # the table below, in that order
def constraints(names: Sequence[str],
                limits: Mapping[str, float | tuple[float, float]] | None = None) -> list[Constraint]:
    """Core Constraints (name = the output) for `names`, in the given order.
    KeyError: unknown name, or a None-limit entry without its key in `limits`.
    ValueError: a limit key not in `names`, or a band with lower >= upper."""
```

Discipline variables (unit; ref):

| Discipline | Inputs | Outputs |
|---|---|---|
| `SpeedsDiscipline` | `mtow_kg` kg 7.5e4, `mlw_kg` kg 6.5e4, `wing_area_m2` m**2 120, `cl_max_takeoff`, `cl_max_approach`, `cl_max_landing` 1 (2.0, 2.5, 2.7) | `v2_mps` m/s 80, `mach_v2` 1 0.2, `cl_v2` 1 1.6, `v_approach_climb_mps` m/s 85, `cl_approach_climb` 1 1.2, `approach_speed_mps` m/s 70 (V_REF), `cl_landing_climb` 1 1.8 |
| `PerformanceDiscipline` | `mtow_kg`, `mlw_kg`, `wing_area_m2`, `aspect_ratio` 1 10, `cd0_low_speed` 1 0.02, `cl_v2`, `cl_approach_climb`, `cl_landing_climb`, `cl_max_takeoff`, `cl_max_landing`, `thrust_v2_n` N 1e5, `thrust_takeoff_static_n` N 1.2e5, `thrust_max_climb_cruise_n` N 2.5e4, `lift_to_drag` 1 18, `toc_weight_kg` kg 7.5e4, `mach_cruise` 1 1, `altitude_cruise_m` m 1e4, `cl_cruise` 1 0.5, `cl_buffet` 1 0.9, `trip_fuel_kg` kg 1.5e4, `reserve_fuel_kg` kg 5e3, `fuel_capacity_kg` kg 2e4, `landing_weight_kg` kg 6.5e4 | `gradient_second_segment`, `gradient_approach_climb`, `gradient_landing_climb` 1 (0.03), `takeoff_field_length_m` m 2e3, `landing_field_length_m` m 1.5e3, `thrust_ceiling_ratio` 1 1, `buffet_margin_ratio` 1 1, `fuel_volume_ratio` 1 1, `landing_weight_ratio` 1 1 |

Definitions (ISA sea level for the field quantities; thrusts are per engine, as #20 gives them):
- `v2_mps` = `v2_factor` × VS1g(MTOW, C_L,max,TO); `mach_v2` = v2/a0; `cl_v2` = C_L,max,TO / `v2_factor`².
- `v_approach_climb_mps` = 1.41 VS1g(MLW, C_L,max,app); `cl_approach_climb` = C_L,max,app / 1.41².
- `approach_speed_mps` = 1.23 VS1g(MLW, C_L,max,L) (= `highlift.approach_speed_mps`); `cl_landing_climb` = C_L,max,L / 1.23².
- `gradient_second_segment` = climb_gradient(1 × `thrust_v2_n`, MTOW, E(cl_v2, gear up)) — one engine out.
- `gradient_approach_climb` = climb_gradient(1 × `thrust_v2_n`, MLW, E(cl_approach_climb, gear up)) — one engine out.
- `gradient_landing_climb` = climb_gradient(2 × `thrust_v2_n`, MLW, E(cl_landing_climb, gear down)) — both engines.
- `takeoff_field_length_m` with T = 2 × `thrust_takeoff_static_n` at MTOW; `landing_field_length_m` at MLW; σ = 1.
- `thrust_ceiling_ratio` with T = 2 × `thrust_max_climb_cruise_n`, W = `toc_weight_kg`, E = `lift_to_drag`, V = TAS at the cruise point (`mission.true_airspeed_mps`).
- `fuel_volume_ratio` = (trip + reserve) / `fuel_capacity_kg`; `landing_weight_ratio` = `landing_weight_kg` / `mlw_kg`.

Constraint registry (`CONSTRAINT_SPECS`, in this order):

| key | output | kind, limit | ref | source |
|---|---|---|---|---|
| `second_segment` | `gradient_second_segment` | lower 0.024 | 0.01 | CS 25.121(b) |
| `approach_climb` | `gradient_approach_climb` | lower 0.021 | 0.01 | CS 25.121(d) |
| `landing_climb` | `gradient_landing_climb` | lower 0.032 | 0.01 | CS 25.119 |
| `takeoff_field_length` | `takeoff_field_length_m` | upper, caller | 2000 | CS 25.113; AAF tema 7 |
| `landing_field_length` | `landing_field_length_m` | upper, caller | 1500 | CS 25.125; AAF tema 7 |
| `approach_speed` | `approach_speed_mps` | upper 141 kt = 72.536 m/s | 70 | ICAO Doc 8168 Vol. I, category C (121 ≤ V_at < 141 kt IAS) |
| `thrust_ceiling` | `thrust_ceiling_ratio` | lower 1.0 | 1 | Airbus GtG §G.2.1.3 (300 ft/min) |
| `buffet_margin` | `buffet_margin_ratio` | lower 1.0 | 1 | 1.3 g margin, primer Table tab:crucero; Airbus GtG §F.3.3.2.3 |
| `fuel_volume` | `fuel_volume_ratio` | upper 1.0 | 1 | primer §7 fuel volume |
| `landing_weight` | `landing_weight_ratio` | upper 1.0 | 1 | MLW, AAF tema 8 (MLW ≥ LW) |
| `span` | `span_total_m` | upper 36.0 (identity `class_a.airport.span_max_m`) | 36 | ICAO Annex 14 code C |
| `nacelle_clearance` | `nacelle_clearance_m` | lower, caller (h_min, #35) | 0.5 | primer §7 clearance |
| `mtow_band` | `mtow_kg` | band (73 500, 79 000) (identity `class_a.weight_class`) | 7.5e4 | SPECIFICATIONS §1.5 class A |
| `block_time` | `block_time_s` | upper, caller (t_ref, #39) | 2e4 | primer §7 cruise, decision of the project |

Traps:
- The identity limits (36 m, 73.5–79 t) are read from `a320_identity.yaml` when the registry is
  built, never written as literals (SPECIFICATIONS §4: class A only from that file).
- `span_total_m` and `nacelle_clearance_m` are outputs of the geometry discipline of #29; the
  registry only names them.
- `M ≤ M_MO − 0.02` is not a constraint: `mach_cruise` is a design variable whose class-B upper
  bound is already 0.80 = M_MO − 0.02, and core constraints apply only to outputs.
- `PerformanceDiscipline` must not take `cl_max_approach`: speeds and C_L at the climb points
  come from `SpeedsDiscipline`, so the MDA sees no false cycle through `mach_v2` (speeds →
  propulsion → performance).
- Adding outputs to `AeroDiscipline` changes the module-level tables of
  `tests/aircraft/aero/test_aero_discipline.py` (`OUTPUTS` and the expected-values helper): that
  test change goes through `step_commit.py --allow-test-change "#26 adds cl_max_approach and cd0_low_speed to AeroDiscipline (AH, design session 17 Dec 2026)"`; no assertion on an existing output changes.

### Data contracts
- `load(a320_design_data.yaml).stall_speeds.vs1g_conf_3_mps` = 64.3056 m/s at 78 000 kg (checked; K of CONF 3 = 1.121 in #22, so `cl_max(…, "3")` at the A320 wing = 2.467350).
- `load(a320_identity.yaml).wing.{thickness_root_nd 0.1515, thickness_tip_nd 0.1084, thickness_mean_nd 0.119, taper_ratio_nd 0.25}`, `class_a.airport.span_max_m` 36.0, `class_a.weight_class.mtow_range_kg` [73 500, 79 000] (checked).
- New key (this step): `a320_design_data.yaml` block `fuel_tanks` with `center_tank_l: 8250`, status `to_check`, source "Airbus A320 FCOM DSC-28 fuel system, via FlyByWire A32NX documentation (Fuel control panel: outer 2 × 880 l, inner 2 × 6 924.5 l, centre 8 250 l)", url https://docs.flybywiresim.com/pilots-corner/a32nx/a32nx-briefing/flight-deck/ovhd/fuel/, read 17 Dec 2026. Note in the block: those three sum to 23 859 l (the other TCDS variant); the wing share of the 24 209 l variant is 24 209 − 8 250 l.
- `fuel_density` from `a320_airbus_ac.yaml` `fuel.density_kg_m3` 785 (added by #25).

### Measurement
- Reference: *Validation* values (design session 17 Dec 2026), deterministic.
- Comparison key: each quantity of *Validation*.
- Conditions that must match: None. (deterministic)
- Near-limit rule: None.
- Premises: None.
- Recalibration: none — because the step changes no cost per unit.
- Comparable subsets: None.
- Gate: tolerances of *Validation* · if not met: PR with the breakdown, no tuning.
- Generalisation: None.

## Files
- Create: `src/mdo/aircraft/performance.py` — functions, `SpeedsDiscipline`, `PerformanceDiscipline`
- Create: `src/mdo/aircraft/constraints.py` — `ConstraintSpec`, `CONSTRAINT_SPECS`, `constraints`
- Create: `docs/knowledge/spec/2.9-performance-constraints.md` — contract: methods and sources, the two-discipline split, hypotheses, *Decisions of #26*, validation table, findings
- Modify: `src/mdo/aircraft/aero/discipline.py` — `approach_config`, outputs `cl_max_approach`, `cd0_low_speed`
- Modify: `src/mdo/aircraft/geometry.py` — add `TORENBEEK_TANK_FACTOR`, `wing_tank_volume_m3`, `FuelTanks`, `fuel_capacity_kg` (additions only)
- Modify: `config/reference/a320_design_data.yaml` — `fuel_tanks` block (*Data contracts*)
- Modify: `docs/knowledge/spec/2.6-aerodynamics.md` — the two new outputs (one line each, *Decisions of #26* pointer); in *Findings*: the transcription of eq. 7-38 checked against the AAF slide image (17 Dec 2026), its simple-sweep origin, the opposite sweep trend of Korn's equation (κ ≈ 0.93 reproduces Ciornei's A320 M_DD 0.82 at C_L 0.46), and "M_DD law for question 3: decided in #28"
- Modify: `SPECIFICATIONS.md` — §2.8 performance contract, §2.9 contract (registry, two disciplines, KS removed with its reason), §4 *Correctness* KS line replaced by the reason; `docs/blueprint/blueprint.md` — the same two KS lines (the blueprint changes with SPECIFICATIONS)
- Modify: `STRATEGY.md` — row #26: title without "KS aggregation", step spec link
- Tests: `tests/aircraft/test_performance.py`, `tests/aircraft/test_constraints.py`; `tests/aircraft/aero/test_aero_discipline.py` (tables + new tests), `tests/aircraft/test_geometry.py` (new tests only)
- Must not change: `src/mdo/aircraft/propulsion/`, `src/mdo/aircraft/weights.py`, `src/mdo/aircraft/mission.py` (#25), `src/mdo/core/`, `config/reference/` except the `fuel_tanks` block, `docs/primer/`

## Plan steps

### P0 — Edits asked by the preflight answers
- **What:** Verify the centre-tank usable capacity (8 250 l) against the primary source: Airbus A320 Aircraft Characteristics rev. May 2023, section 2-1-1 (usable fuel capacity by tank), or the A320 FCOM DSC-28. If it matches, store `fuel_tanks.center_tank_l` with that primary source and status `verified`; if it differs, store the primary value and recompute the wing-share hand value of *Validation* as (24.209 m³ − centre) × 785 kg/m³. If no primary source gives the per-tank split, keep `to_check` and report it in the PR.
- **Acceptance criterion:** each edit is in the files listed in Touches, with its source where the answer gives one.
- **Tests:** the existing tests of those files pass.
- **Still failing after this step (owned by later steps):** None.

### P1 — Aerodynamic outputs and low-speed polar (tracer)
- **What:** the `AeroDiscipline` extension; `stall_speed_mps`, `low_speed_drag_coefficient`, `climb_gradient` and `SpeedsDiscipline`; the second-segment gradient end to end from the A320 aero and propulsion values.
- **Acceptance criterion:** A320 values of *Validation* for `cl_max_approach`, `cd0_low_speed`, speeds, `cl_*` and the three gradients; `approach_speed_mps` equals `highlift.approach_speed_mps(…, mlw, "FULL")` to 1e-12; `low_speed_drag_coefficient` raises below C_L 1.1.
- **Tests:** `tests/aircraft/aero/test_aero_discipline.py::test_approach_config_and_low_speed_cd0`, `::test_outputs_match_functions` (table changed), `::test_variables_and_units` (table changed); `tests/aircraft/test_performance.py::test_stall_speed_and_speeds_a320`, `::test_low_speed_polar_scholz`, `::test_climb_gradients_a320`, `::test_v2_factor`, `::test_speeds_discipline`
- **Still failing after this step (owned by later steps):** `tests/aircraft/test_performance.py::test_field_lengths_a320`, `::test_ceiling_and_buffet_a320`, `::test_performance_discipline*`; `tests/aircraft/test_geometry.py::test_fuel_*`; `tests/aircraft/test_constraints.py::*` (P2–P3)

### P2 — Field lengths, ceiling, buffet, fuel capacity, performance discipline
- **What:** `takeoff_field_length_m`, `landing_field_length_m`, `thrust_ceiling_ratio`, `buffet_margin_ratio`, `wing_tank_volume_m3`, `FuelTanks`, `fuel_capacity_kg`, the `fuel_tanks` data block, `PerformanceDiscipline`.
- **Acceptance criterion:** *Validation* values; `fuel_capacity_kg` at the A320 wing = usable × 785 for ceo (24.209 m³) and neo (23.725 m³) to 1e-12; capacity grows with S and t/c, falls with AR, does not move with sweep; discipline outputs equal the functions; central finite differences of every output with respect to every input on a plateau (steps 1e-4…1e-6 × ref of the input agree to 1e-6 relative; at 1e-3 × ref the central truncation of the 1/S and 1/E terms is ~1e-6 and would fail); a derivative that is zero by construction (e.g. `gradient_second_segment` with respect to `trip_fuel_kg`) is checked as |d| ≤ 1e-9 × ref(output)/ref(input); `pickle.dumps` succeeds.
- **Tests:** `tests/aircraft/test_performance.py::test_field_lengths_a320`, `::test_ceiling_and_buffet_a320`, `::test_performance_discipline_matches_functions`, `::test_performance_discipline_finite_difference_plateau`, `::test_performance_discipline_picklable`, `::test_invalid_inputs_raise`; `tests/aircraft/test_geometry.py::test_fuel_capacity_at_a320_wing`, `::test_fuel_capacity_trends`, `::test_wing_tank_volume_torenbeek`
- **Still failing after this step (owned by later steps):** `tests/aircraft/test_constraints.py::*` (P3)

### P3 — Constraint registry and documents
- **What:** `constraints.py`; documents of *Files → Modify*.
- **Acceptance criterion:** every key of the table returns one core `Constraint` with the output as name, the bound on the right side, `ref` and `source` as in the table; caller limits applied; the errors of *Interfaces*; a `Problem` built with `SpeedsDiscipline` + `PerformanceDiscipline`, no design variables, objective `takeoff_field_length_m`, every external input as a parameter and the constraints whose outputs these two disciplines produce (`span`, `nacelle_clearance`, `mtow_band`, `block_time` excluded: `Problem` raises `ProblemDefinitionError` for a constraint on a name that is not a discipline output) evaluates its rows; strict Sphinx build passes.
- **Tests:** `tests/aircraft/test_constraints.py::test_registry_table`, `::test_identity_limits_from_file`, `::test_caller_limits`, `::test_errors`, `::test_problem_with_performance_constraints`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Low-speed polar of Scholz (HAW *Aircraft Design* ch. 5.4, eqs. 5.19–5.21b, after Loftin 1980): C_D0 of the build-up at M 0.2 sea level + 0.05 C_L − 0.055 (flaps) + 0.015 (gear down) + C_L²/(π A 0.7) — because AH's AAF notes give the second-segment equation but take E₂ as data (E₂ = 9 in the class problems), and this form follows AR and S in question 3; checked: E₂ = 9.56 at the A320 point. (AH, option 4a)
- Go-around thrust for the approach and landing climbs = `thrust_v2_n` (take-off rating, sea level, M ≈ 0.23 vs ≈ 0.24 at the approach climb) — because it is the same rating at a similar Mach (~1 % error, declared) and does not touch #20. (AH, option 5a)
- No KS aggregation; SPECIFICATIONS §2.9 and §4 corrected — because with the constant-C_L cruise of #25 no maximum along the mission remains (the TOC is the critical point), so there is nothing to aggregate; it comes back with a step-altitude cruise. (AH, option 6a)
- Thrust ceiling with ḣ_min = 300 ft/min at maximum climb thrust — because it is Airbus's definition of the climb ceiling (GtG §G.2.1.3, p. 155, verified 17 Dec 2026). (AH, option 7a)
- Approach climb in CONF 3 (new output `cl_max_approach`) at 1.41 VS1g — because CONF 3 is the A320 approach configuration for a FULL landing (Airbus GtG §E.3.3.1: CONF 2 or 3, 1.23–1.41 VS1g, VS1g ≤ 1.1 VS1g of the landing configuration) and E is largest at the fast end since C_L,md ≈ 1.1 lies below the allowed C_L range. (AH, options 9a, 10a)
- V2 = `v2_factor` × VS1g, a constructor parameter (default and lower limit 1.13, CS 25.107(b)(1)) calibrated in #28/#30 on the plateau of the Airbus AC take-off curve of the ceo (sea level ISA, 84–86 t: the climb-limited weight) — because Airbus schedules V2 above the minimum when the runway allows ("improved climb"; a CONF 3, 81 t RTOW training example gives V2/VS1g ≈ 1.22), and at 1.13 the model gives 2.32 % at 78 t while the real A320 meets 2.4 % up to ~85 t; at 1.2 the low-speed polar gives E₂ = 10.81, the ~10.7 the plateau implies. Landing climb at V_REF = 1.23 VS1g (CS 25.125(b)(2)(i), the VS1g basis of #22). (AH, 17 Dec 2026)
- The Torenbeek 7-38 sweep trend (M_DD falls with sweep at C_L 0.5 because the simple-sweep transformation raises the section C_L as 1/cos²Λ; Korn's equation gives the opposite trend) is recorded in `2.6-aerodynamics.md` *Findings*; the M_DD law for question 3 is decided in the #28 design session. Nothing changes in the code here — because sweep is fixed in questions 1 and 2. (AH, 17 Dec 2026)
- Field lengths by AAF tema 7 with K_TO and K_L as required constructor parameters — because their calibration on the Airbus AC curves is part of #28/#30 (SPECIFICATIONS §2.10) with the other knobs. (AH)
- Approach speed bounded by ICAO category C (V_at < 141 kt at MLW), no neo-specific factor — because that is the question-3 constraint (AH, 16 Dec 2026), and fitting a factor to the neo's 131.5 kt would use neo data (blueprint decision 13); the neo's 137.2 kt is reported. (AH)
- Fuel capacity: centre tank fixed at 8 250 l, wing tanks scaled by Torenbeek's eq. 7.35 relative to the A320 wing — because the centre tank is in the fuselage wing box and does not grow with the wing. (AH, option 13a)
- Two disciplines (`SpeedsDiscipline`, `PerformanceDiscipline`) — because V2 feeds `mach_v2` to propulsion, whose `thrust_v2_n` feeds the gradients: in one discipline the MDA would iterate a false cycle. (AH)
- Thrusts per engine from #20; the OEI cases use one engine, the AEO cases two; OEI windmilling and trim drag are not modelled (AAF tema 7 form; declared in `2.9-performance-constraints.md`). (AH)
- Free: private helper names; how the registry stores the identity limits; the order of the variables inside each discipline.

## Out of scope
- Calibration of K_TO, K_L and the comparison with the Airbus field curves at other weights and altitudes — #28/#30.
- `GeometryDiscipline` (span, clearance, fuel capacity as MDA outputs) and the MDA itself — #29.
- The clearance value h_min, t_ref and the field-length limits — #35/#39 (callers give them).
- Balanced field length, V1, obstacle clearance, VMC, centre of gravity; ISA+15 or airport altitude cases (σ ≠ 1 is supported by the functions but not used).
- Editing the primer (follow-up: remove "(a verificar)" from ḣ_min).

## Validation
A320 ceo point (identity wing, CFM56-5B4 at 68.3 in, k_cd0 1, m_star 1.15): MTOW 78 000 kg, MLW 66 000 kg, S 122.4 m², A 9.4, `thrust_v2_n` 97 731.66 N at `mach_v2` 0.22, `thrust_takeoff_static_n` 120 100 N, `thrust_max_climb_cruise_n` 25 041.15 N, ρ0 1.225 kg/m³, a0 340.294 m/s. Hand values: independent script, design session 17 Dec 2026; tolerance 1e-5 relative unless stated.
- `cd0_low_speed` 0.0151919 (cruise 0.0171347); `cl_max_approach` (CONF 3) 2.467350; C_L,max TO 2.084361, FULL 2.677246.
- Speeds (default `v2_factor` 1.13): V2 79.0598 m/s, `mach_v2` 0.232328, `cl_v2` 1.632361; approach climb 83.4050 m/s, `cl_approach_climb` 1.241059; V_REF 69.8473 m/s = 135.772 kt (Airbus AC ceo 136.0 kt, −0.2 %, #22).
- Low-speed polar: ΔC_D,flap(1.632361) = 0.026618; E₂ = 9.56213 (AAF class problems: 9); approach E = 12.82696; landing E (gear down) = 8.22459.
- Gradients: second segment 0.023188 (below 2.4 %: V2 at the CS minimum, reported, not a gate); approach climb 0.073037; landing climb 0.180409.
- `v2_factor` 1.2: V2 83.9573 m/s, `mach_v2` 0.246720, `cl_v2` 1.447473, ΔC_D,flap 0.017374, E₂ 10.80845, second segment 0.035247 (same thrust; in the MDA the thrust follows `mach_v2`).
- Field lengths with the placeholder constants K_TO = 0.260 m³/N (AAF tema 7, N_e = 2) and K_L = 1/(g0 0.107) = 0.953006 m³/N (Scholz eq. 5.5): TOFL 2 482.43 m (AC curve at 78 t, sea level: ~2 077 m), LFL 1 882.31 m (AC at 66 t: ~1 509 m) — reported; #30 calibrates.
- Ceiling at the TOC of point A (W 76 057.8 kg, E 16.0196, M 0.78, 10 668 m): ratio 0.97300 to four decimals, 0.972954 (< 1 uncalibrated, reported; W refreshed in review, 17 Dec 2026, as the #25 spec required — it was 76 058.1 kg from before the 3 % contingency). Buffet: `cl_buffet` 0.832, `cl_cruise` 0.600134 → ratio 1.066429.
- Fuel: ceo 24.209 m³ → 19 004.065 kg; neo 23.725 m³ → 18 624.125 kg; wing share of the ceo 12 527.815 kg. Torenbeek volume of the A320 identity wing computed by hand in the test from the eq. 7.35 form (no literal).
- Ratios: point B of #25 (trip 14 454.137 + reserve 4 549.928 kg, MFW 19 004.065 kg) → `fuel_volume_ratio` 1.0 (1e-9); point A landing 67 176.180 kg at MLW 66 000 kg → `landing_weight_ratio` 1.017821 (reported). (Refreshed in review, 17 Dec 2026, to the 3 % contingency of #25; previously trip 14 160.718, reserve 4 843.347, landing 67 395.903 kg, ratio 1.021150.)
- Negative controls: `SpeedsDiscipline(v2_factor=1.10)` → ValueError; a sweep change alone leaves `fuel_capacity_kg` unchanged; `constraints(["no_such"])` → KeyError; `constraints(["nacelle_clearance"])` without limit → KeyError; a limit for a key not requested → ValueError; `PerformanceDiscipline(k_takeoff=0, …)` → ValueError; `low_speed_drag_coefficient(1.0, …)` → ValueError.
- Independent oracles (in `test_performance.py`, each citing its source): (1) published value: `approach_speed_mps` at MLW 66 000 kg = Airbus AC ceo V_REF 136.0 kt within 0.5 % (model 135.772 kt, −0.2 %; Airbus AC as recorded in #22); (2) published value: `stall_speed_mps(78 000, 122.4, cl_max_approach)` = `a320_design_data.yaml` `stall_speeds.vs1g_conf_3_mps` 64.3056 m/s (A320 FCOM) to 1e-9 relative; (3) limit case: `climb_gradient(T, W, E)` = 0 (abs 1e-15) when T = W g0 / E; (4) limit case: `thrust_ceiling_ratio` = 1 (1e-12) when T = W g0 (1/E + 1.524/V); (5) invariance: `wing_tank_volume_m3` unchanged when only the sweep changes and scales as S^1.5 at fixed A, λ and t/c.
- Tolerance of printed values: 0.023188, 0.026618, 0.017374 and 0.035247 are given to six decimals (rounding up to 2.9e-5 relative), so they are checked to 1e-6 absolute; every other value at 1e-5 relative as stated.

## Pre-approved
Pre-approved: packages: none; downloads: Airbus A320 Aircraft Characteristics (rev. May 2023) PDF, section 2-1-1, to verify the centre-tank capacity; long runs: none

## Progress
- P0: done
- P1: done
- P2: done
- P3: done
