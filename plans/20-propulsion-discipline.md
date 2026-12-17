# 20 — Fan sizing, engine and nacelle weight, thrust lapse and propulsion discipline

Implementation: S3 · Issue: #20 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.aircraft.propulsion.discipline import PropulsionDiscipline as P; d = P('leap_1a26', 'config/reference/engines.yaml'); print(d.evaluate({'bpr': 11.0, 'thrust_toc_n': 25043.5, 'mach_cruise': 0.78, 'altitude_cruise_m': 10668.0, 'mach_v2': 0.22}))"`
Status: done

## Goal
The engine as a model with one design variable (BPR): from the top-of-climb (TOC) thrust requirement
it gives fan diameter, engine, nacelle and pylon weights, cruise TSFC and the available thrust at
take-off, second segment and the cruise point. It completes SPECIFICATIONS §2.5 with the decisions
of #19 (`docs/knowledge/spec/2.5-propulsion.md`) and of this design session (thrust lapse, nacelle
and pylon). Consumers: #23 (propulsion group weight), #26 (field, climb and ceiling constraints),
#29 (MDA), #32–#36 (questions 1 and 2).

## Done when
`.venv\Scripts\python -m pytest tests/aircraft/propulsion` passes: the CFM56-5B4 gives 68.3 in and
its TOC/take-off thrust ratio by calibration, the LEAP-1A26 fan diameter (with 5,630 lbf and with its
own predicted TOC thrust) and TOC thrust are predicted and their errors reported, both weight factors
match the certificate weights, the lapse law reproduces the TUM Flight Propulsion lecture 4 thrust map within 3.5 percentage points, and `PropulsionDiscipline` passes its standalone test.

## Context to read
- `docs/knowledge/spec/2.5-propulsion.md` (whole file: decisions 1–8 of #19 and the contract for #20)
- `SPECIFICATIONS.md` §2.5 *Propulsion* (lines 250–269) and §4 *Module rules* (lines 424–456)
- `src/mdo/aircraft/propulsion/cycle.py` (`CycleTechnology`, `CyclePoint`, `cycle_point`, `design_point`)
- `src/mdo/aircraft/geometry.py` lines 150–210 (`EngineName`, `installation_from_reference`: how reference trees are read)
- `src/mdo/core/discipline.py` (`Discipline`) and `src/mdo/core/examples/sellar.py` lines 1–60 (a discipline written against it)
- `docs/knowledge/spec/2.2-mdo-core.md` line 72 (canonical unit strings)
- `src/mdo/common/data.py` (`load`, SI key renaming, lines 97–140), `src/mdo/common/units.py`, `src/mdo/common/atmosphere.py` (`isa`)
- `config/reference/engines.yaml` (keys read here; after `load` the `_lbf`, `_dan`, `_in`, `_ft` keys are `_n`, `_n`, `_m`, `_m`)
- `tests/aircraft/test_geometry.py` lines 20–35 and 120–135 (how tests locate and load `config/reference/`)

## Interfaces

```python
# src/mdo/aircraft/propulsion/sizing.py  (contract of #19, names and defaults as there)
def fan_diameter_raw_m(
    thrust_n: float,
    specific_thrust_m_s: float,
    mach: float,
    altitude_m: float,
    fan_face_mach: float = 0.62,
    hub_tip_ratio: float = 0.30,
    inlet_recovery: float = 0.99,
) -> float:
    """D_fan before the factor k_D (2.5 decision 3). m_dot_0 = thrust_n / specific_thrust_m_s;
    total conditions at the fan face from isa(altitude_m), mach and inlet_recovery; static
    T2, p2 at fan_face_mach; A2 = m_dot_0 / (rho2 M2 a2); D = sqrt(4 A2 / (pi (1 - nu**2))).
    Raises ValueError for non-finite or non-positive inputs, hub_tip_ratio outside [0, 1)."""

def fan_mass_flow_kg_s(
    fan_diameter_raw_m: float,
    mach: float,
    altitude_m: float,
    fan_face_mach: float = 0.62,
    hub_tip_ratio: float = 0.30,
    inlet_recovery: float = 0.99,
) -> float:
    """Exact inverse of fan_diameter_raw_m: total air flow through a fan of that raw diameter."""

def corrected_flow_kg_s(mass_flow_kg_s: float, mach: float, altitude_m: float,
                        inlet_recovery: float = 0.99) -> float:
    """m_dot sqrt(Tt2 / 288.15 K) / (pt2 / 101325 Pa), Tt2 = Tt0, pt2 = inlet_recovery pt0."""

def corrected_core_flow_kg_s(thrust_n: float, specific_thrust_m_s: float, mach: float,
                             altitude_m: float, bpr: float, inlet_recovery: float = 0.99) -> float:
    """corrected_flow_kg_s(thrust_n / specific_thrust_m_s, ...) / (1 + bpr) (2.5 decision 6)."""

# src/mdo/aircraft/propulsion/weight.py
def engine_weight_drela_kg(core_corrected_flow_kg_s: float, opr: float, bpr: float,
                           tech_factor: float = 1.0) -> float:
    """tech_factor (1 + 0.10) W_bare, Drela eq. 1 with Table 2 constants (2.5 decision 6)."""

def nacelle_weight_drela_kg(fan_diameter_m: float, bpr: float) -> float:
    """One nacelle, Drela eqs. 21-30 (see Decisions); d_LPC = d_fan / sqrt(1 + bpr)."""

def pylon_weight_drela_kg(engine_weight_kg: float, nacelle_weight_kg: float) -> float:
    """0.10 (engine_weight_kg + nacelle_weight_kg), Drela eq. 32."""

# src/mdo/aircraft/propulsion/engine.py
FPR_TOL: float = 1e-10          # FPR bracket of every design_point call made here
STATIC_MACH: float = 1e-4       # "static" take-off; cycle_point rejects mach = 0

@dataclass(frozen=True)
class EngineData:
    name: EngineName            # from mdo.aircraft.geometry
    opr: float
    tt4_climb_K: float          # cycle.tt4_K of engines.yaml: max-climb rating and cruise
    tech: CycleTechnology       # eta_is_* of the engine + common_cycle values
    fan_diameter_m: float       # real diameter: calibration and reporting only
    certificate_weight_kg: float  # cfm56_5b4.dry_weight_kg | leap_1a26.certificate_weight.weight_kg

    @classmethod
    def from_reference(cls, engines: Any, name: EngineName) -> "EngineData": ...
        # ValueError if name is not an EngineName

@dataclass(frozen=True)
class SizingCondition:
    mach: float                 # sizing.toc_mach_nd (0.80)
    altitude_m: float           # sizing.toc_altitude_m (10668.0)
    fan_face_mach: float        # 0.62
    hub_tip_ratio: float        # 0.30
    inlet_recovery: float       # common_cycle.pi_inlet_nd (0.99)

    @classmethod
    def from_reference(cls, engines: Any) -> "SizingCondition": ...

@dataclass(frozen=True)
class PropulsionCalibration:
    fan_diameter_factor: float        # k_D, CFM56-5B4 -> 68.3 in at its TOC thrust
    takeoff_tt4_increment_K: float    # Delta Tt4 (take-off minus climb), CFM56-5B4 TOC/TO ratio
    weight_factors: dict[str, float]  # k_W per EngineName

def calibrate_propulsion(engines: Any) -> PropulsionCalibration:
    """Run-time calibration on engines.yaml (order: k_D, Delta Tt4, k_W of each engine).
    Raises ValueError if the Delta Tt4 root is not bracketed in [0, 400] K."""

def corrected_flow_thrust_ratio(mach: float, altitude_m: float, mach_ref: float,
                                altitude_ref_m: float, bpr: float, opr: float, tt4_K: float,
                                tt4_ref_K: float, tech: CycleTechnology = CycleTechnology(),
                                inlet_recovery: float = 0.99) -> float:
    """F(mach, altitude) / F(ref) of one engine at equal corrected fan flow (FP lecture 6,
    Mach-number similitude): m_dot ratio = (pt2/pt2_ref) sqrt(Tt2_ref/Tt2); specific thrust of
    each point from design_point(..., fpr_tol=FPR_TOL) at its own tt4."""

def rated_thrust_n(mass_flow_sizing_kg_s: float, mach: float, altitude_m: float, bpr: float,
                   tt4_K: float, engine: EngineData, sizing: SizingCondition) -> float:
    """Thrust of one engine at a maximum rating: same corrected flow as at the sizing point,
    FPR re-optimised (design_point) at (mach, altitude_m, tt4_K)."""

@dataclass(frozen=True)
class EngineSizing:            # one engine, SI
    bpr: float
    thrust_toc_n: float
    fpr_toc: float
    mass_flow_toc_kg_s: float
    core_corrected_flow_kg_s: float
    fan_diameter_m: float
    tsfc_cruise_kg_Ns: float
    fpr_cruise: float
    engine_weight_kg: float     # k_W (1 + f_add) W_bare
    nacelle_weight_kg: float
    pylon_weight_kg: float
    thrust_takeoff_static_n: float   # sea level ISA, STATIC_MACH, take-off rating
    thrust_v2_n: float               # sea level ISA, mach_v2, take-off rating
    thrust_max_climb_cruise_n: float # (mach_cruise, altitude_cruise_m), climb rating

def size_engine(bpr: float, thrust_toc_n: float, mach_cruise: float, altitude_cruise_m: float,
                mach_v2: float, engine: EngineData, sizing: SizingCondition,
                calibration: PropulsionCalibration) -> EngineSizing:
    """The whole chain of one engine. ValueError for bpr <= 0, thrust_toc_n <= 0, a Mach outside
    (0, 1) or an altitude outside isa's domain; InfeasibleCycleError propagates."""

# src/mdo/aircraft/propulsion/discipline.py
class PropulsionDiscipline(Discipline):
    def __init__(self, engine: EngineName, engines_path: str | os.PathLike[str],
                 name: str | None = None) -> None:
        """Loads engines_path once, calibrates once; keeps only EngineData, SizingCondition and
        PropulsionCalibration (no reference to the loaded tree)."""
```

Discipline variables (one engine; `ref` = scaling, informative bounds not set):

| Name | Unit | ref | In/out |
|---|---|---|---|
| `bpr` | `"1"` | 10.0 | in |
| `thrust_toc_n` | `"N"` | 2.5e4 | in |
| `mach_cruise` | `"1"` | 1.0 | in |
| `altitude_cruise_m` | `"m"` | 1.0e4 | in |
| `mach_v2` | `"1"` | 0.2 | in |
| `tsfc_cruise_kg_ns` | `"kg/(N*s)"` | 1.5e-5 | out |
| `fpr_cruise` | `"1"` | 1.5 | out |
| `fan_diameter_m` | `"m"` | 2.0 | out |
| `engine_weight_kg` | `"kg"` | 3.0e3 | out |
| `nacelle_weight_kg` | `"kg"` | 250.0 | out |
| `pylon_weight_kg` | `"kg"` | 300.0 | out |
| `thrust_takeoff_static_n` | `"N"` | 1.2e5 | out |
| `thrust_v2_n` | `"N"` | 1.0e5 | out |
| `thrust_max_climb_cruise_n` | `"N"` | 2.5e4 | out |

Equations and traps:
- Sources of the lapse law (all in the TUM Flight Propulsion lectures, Gümmer 2026): corrected (reduced) mass flow and Mach-number similitude, lecture 6 slides 6-10 to 6-15; net thrust with adapted nozzles, lecture 4 slide 4-23; cycle, lecture 3 (as #18). The combination is validated against the thrust map of lecture 4 slide 4-25 (*Validation*). The lecture PDFs are not copied into the repository (SPECIFICATIONS §4); the test holds only the digitised numbers with the citation.
- Corrected-flow law (decision 1): for every maximum rating `m_dot(M, h) = m_dot_TOC · [pt2(M, h)/pt2_TOC] · sqrt(Tt2_TOC / Tt2(M, h))`; thrust = `m_dot · design_point(M, h, bpr, opr, tt4_rating, tech, fpr_tol=FPR_TOL).specific_thrust_m_s`. Climb rating `tt4 = tt4_climb_K`; take-off rating `tt4 = tt4_climb_K + takeoff_tt4_increment_K`.
- Consistency by construction: `rated_thrust_n` at the sizing condition with the climb rating returns `thrust_toc_n`.
- `Delta Tt4` solves `rated_TOC / rated_static_TO = 25043.49 N / 120100 N` for the CFM56-5B4 (`max_climb.thrust_n / takeoff_thrust_n` of `engines.yaml`, ≈ 0.20852) by bisection on [0, 400] K to 1e-9 K; the ratio decreases monotonically with Delta Tt4 on that bracket (checked in the design session).
- `k_D = 68.3 in / fan_diameter_raw_m(CFM56 TOC thrust, CFM56 TOC specific thrust, ...)`.
- `k_W = certificate_weight_kg / engine_weight_drela_kg(core_corrected, opr, bpr, 1.0)` with the core flow of the real diameter: `fan_mass_flow_kg_s(fan_diameter_m / k_D, ...)` → corrected → `/(1 + bpr)` (2.5 decision 7).
- The LEAP-1A26 take-off thrust (`leap_1a26.takeoff.thrust_n`) is never read by `calibrate_propulsion` or the discipline: it is validation data only.
- `design_point(..., fpr_tol=FPR_TOL)` in every call of this step: the specific thrust depends to first order on the FPR, so the default 1e-6 bracket leaves 1e-6 relative noise in `D_fan`, weights and thrusts.
- Drela constants (named module constants with the citation): bare weight `1684.5, 17.7, 1662.2` lb, exponents `1, 1, 1.2`, normalisations `100 lb/s, 30, 5`; `f_add = 0.10` (eq. 31); nacelle `r_S = 12`, `f_inlet = 0.4`, `f_fan = 0.2`, `f_exit = 0.4`, `r_core = 12`, inlet `2.5 + 0.0238 d_fan[in]` lb/ft², fan cowl `1.9` lb/ft², exit `2.5 + 0.0363 d_fan[in]` lb/ft², core cowl `1.9` lb/ft²; `f_pylon = 0.10` (eq. 32). Areas `S_nace = r_S (d_fan/2)**2` and `A_core = r_core (d_LPC/2)**2` with diameters in ft; pounds, feet and inches only inside `weight.py`, through `mdo.common.units`.

### Data contracts
- `load("config/reference/engines.yaml")` exposes (checked in the design session): `cfm56_5b4.fan_diameter_m` 1.73482, `cfm56_5b4.dry_weight_kg` 2454.8, `cfm56_5b4.takeoff_thrust_n` 120100.0, `cfm56_5b4.max_climb.thrust_n` 25043.49, `<engine>.cycle.{opr_nd, tt4_K, eta_is_fan_nd, eta_is_comp_nd, eta_is_turb_nd}`, `leap_1a26.fan_diameter_m`, `leap_1a26.certificate_weight.weight_kg` 2990.0, `leap_1a26.takeoff.thrust_n` (27120 lbf), `common_cycle.{pi_inlet_nd, pi_burner_nd, eta_mech_nd, eta_burner_nd}`, `sizing.{toc_mach_nd, toc_altitude_m, fan_face_mach_nd, hub_tip_ratio_nd}`.
- Feasibility: `design_point` is feasible with `fpr_at_bound` False for both technologies at BPR 5.7 and 12, cruise corners M 0.76/0.80 × FL330/FL390, and sea level M 1e-4, 0.15, 0.30 with the take-off rating (design-session check).

### Measurement
- Reference: the *Validation* values (design session, 16 Dec 2026), deterministic.
- Comparison key: each quantity of *Validation*, compared one by one.
- Conditions that must match: None. (deterministic algebra, no run)
- Near-limit rule: None.
- Premises: None.
- Recalibration: none — because the step changes no cost per unit.
- Comparable subsets: None.
- Gate: the tolerances of *Validation*; the LEAP predictions are reported, not gated beyond their prototype tolerance · if not met: PR with the per-quantity breakdown, no tuning of data or constants to reach them.
- Generalisation: None.

## Files
- Create: `src/mdo/aircraft/propulsion/sizing.py`, `src/mdo/aircraft/propulsion/weight.py`, `src/mdo/aircraft/propulsion/engine.py`, `src/mdo/aircraft/propulsion/discipline.py`
- Modify: `src/mdo/aircraft/propulsion/__init__.py` (docstring lists the new modules); `docs/knowledge/spec/2.5-propulsion.md` (new section "Decisions of #20": decisions 1–6 below and the validation results; the bullet list "Left for #20's step spec" removed); `SPECIFICATIONS.md` §2.5 *Contract* (the "Off-design" sentence: corrected-flow lapse with Delta Tt4 calibrated on the CFM56; nacelle and pylon from Drela)
- Tests: `tests/aircraft/propulsion/test_sizing.py`, `tests/aircraft/propulsion/test_weight.py`, `tests/aircraft/propulsion/test_engine.py`, `tests/aircraft/propulsion/test_discipline.py`
- Must not change: `src/mdo/aircraft/propulsion/cycle.py` and `tests/aircraft/propulsion/test_cycle.py` (frozen; static take-off uses `STATIC_MACH`), `config/reference/` (data are read only), `docs/primer/` (Ángel's document; the lapse law change is a follow-up)

## Plan steps

### P1 — Fan sizing chain and k_D
- **What:** `sizing.py` complete; `EngineData`, `SizingCondition`, `FPR_TOL`, `STATIC_MACH` and the `fan_diameter_factor` part of `calibrate_propulsion` (the other two fields may be placeholders `nan`/`{}` until P2–P3, not used by P1 tests). `fan_mass_flow_kg_s(fan_diameter_raw_m(...))` returns the input flow.
- **Acceptance criterion:** CFM56-5B4 at 25043.49 N gives 68.3 in; LEAP-1A26 at the same thrust gives 81.3 in.
- **Tests:** `tests/aircraft/propulsion/test_sizing.py::test_inverse_round_trip`, `::test_continuity_hand_calculation`, `::test_invalid_inputs_raise`, `tests/aircraft/propulsion/test_engine.py::test_cfm56_fan_diameter_by_calibration`, `::test_leap_fan_diameter_at_cfm56_toc_thrust`, `::test_engine_data_from_reference`
- **Still failing after this step (owned by later steps):** `test_weight.py::*`, `test_engine.py::test_weight_factors`, `::test_takeoff_increment_reproduces_cfm56_ratio`, `::test_leap_toc_prediction`, `::test_leap_fan_diameter_at_predicted_toc_thrust`, `::test_rated_thrust_consistent_at_sizing_point`, `::test_trends_with_bpr`, `test_discipline.py::*` (P2–P4)

### P2 — Engine, nacelle and pylon weights; k_W
- **What:** `weight.py` complete; `weight_factors` in `calibrate_propulsion`; `size_engine` returns the three weights (thrust fields may be `nan` until P3).
- **Acceptance criterion:** Drela hand values reproduced; `k_W` = 1.081 (CFM56-5B4) and 1.102 (LEAP-1A26).
- **Tests:** `tests/aircraft/propulsion/test_weight.py::test_drela_bare_weight_hand_calculation`, `::test_nacelle_hand_calculation`, `::test_pylon_hand_calculation`, `::test_tech_factor_scales_linearly`, `::test_invalid_inputs_raise`, `tests/aircraft/propulsion/test_engine.py::test_weight_factors`
- **Still failing after this step (owned by later steps):** `test_engine.py::test_takeoff_increment_reproduces_cfm56_ratio`, `::test_leap_toc_prediction`, `::test_leap_fan_diameter_at_predicted_toc_thrust`, `::test_rated_thrust_consistent_at_sizing_point`, `::test_trends_with_bpr`, `test_discipline.py::*` (P3–P4)

### P3 — Ratings and thrust lapse; Delta Tt4; LEAP predictions
- **What:** `corrected_flow_thrust_ratio`, `rated_thrust_n` (built on it), `takeoff_tt4_increment_K` in `calibrate_propulsion`, the three thrust fields of `size_engine`.
- **Acceptance criterion:** CFM56 TOC/TO ratio reproduced by construction; Delta Tt4 = 160.9 K; LEAP TOC predicted from its certificate take-off thrust (4,930 lbf) and its fan diameter at that thrust (76.1 in) with the error against 78 in printed by the test (`-s` output) and written in `2.5-propulsion.md`; trends of the Validation table hold.
- **Tests:** `tests/aircraft/propulsion/test_engine.py::test_thrust_map_flight_propulsion_lecture_4`, `::test_takeoff_increment_reproduces_cfm56_ratio`, `::test_leap_toc_prediction`, `::test_leap_fan_diameter_at_predicted_toc_thrust`, `::test_rated_thrust_consistent_at_sizing_point`, `::test_trends_with_bpr`, `tests/aircraft/propulsion/test_sizing.py::test_corrected_flow_reference_condition`
- **Still failing after this step (owned by later steps):** `test_discipline.py::*` (P4)

### P4 — Propulsion discipline and documents
- **What:** `PropulsionDiscipline` with the variable table above; built directly and through a problem YAML (`class: "mdo.aircraft.propulsion.discipline:PropulsionDiscipline"`, `kwargs: {engine: leap_1a26, engines_path: <path>}`); `compute_partials` returns `None` (finite differences in the core). Documents of *Files → Modify*.
- **Acceptance criterion:** outputs equal `size_engine` field by field; finite-difference derivatives of every output with respect to `bpr` and `thrust_toc_n` agree within 1e-6 relative for central steps 1e-3…1e-6 (relative to the variable's ref); `pickle.dumps(discipline)` succeeds; strict Sphinx build passes.
- **Tests:** `tests/aircraft/propulsion/test_discipline.py::test_outputs_match_size_engine`, `::test_variables_and_units`, `::test_built_from_problem_yaml`, `::test_finite_difference_plateau`, `::test_picklable`, `::test_cfm56_point_standalone`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Thrust lapse by equal corrected fan flow at every maximum rating (TUM Flight Propulsion lecture 6: Mach-number similitude keeps the reduced mass flow of a turbomachine at the same operating point; validated without fitting against the lecture 4 thrust map, max deviation 2.9 percentage points), specific thrust from the cycle at each condition with the FPR re-optimised, take-off `Tt4` = climb `Tt4` + `Delta Tt4` calibrated on the CFM56-5B4 TOC/TO pair — because the BPR dependence of the lapse (ram drag against a slow jet) then comes from the same cycle as TSFC and `D_fan`, with one calibrated parameter, while the TUM-list law has no published exponents and Howe's tables are discontinuous in BPR and Mach and stop at BPR 8 (Schulz 2007: up to 20 % error at 35,000 ft). The re-optimised FPR is the rubber-engine assumption that `Delta Tt4` is calibrated with. (AH)
- The LEAP-1A26 TOC thrust and its fan diameter at that thrust are predictions, reported and never tuned — because they are the only out-of-sample test of the lapse law; the 5,630 lbf case of #19 stays as a second reported number. (AH)
- Nacelle: Drela eqs. 21–30 (TASOPT 2.16, *Turbofan weight model from historical data*, 11 Nov 2016; not in the course notes, which carry the engine only as a separate term of the OEW, AAF tema 8). Its core-cowl area needs the LPC diameter, which Drela takes from his own LPC sizing; here the LPC face is sized with the same continuity relation as the fan (2.5 decision 3: same face Mach number 0.62 and hub-to-tip ratio 0.30) applied to the core flow, which gives exactly `d_LPC = d_fan / sqrt(1 + bpr)` — an explicit assumption of this step, worth about 14 % of the nacelle weight; pylon: eq. 32, 10 % of engine plus nacelle — because nacelle weight is area times areal density and grows with `d_fan**2`, which is the derivative question 2 needs; the absolute level is absorbed by `w_rest` in #28. `d_LPC` assumes the LPC face has the fan face's flow per unit area. (AH)
- Outputs at named conditions (take-off static, V2 at `mach_v2`, maximum climb at the cruise point) — because performance (#26) must not call the propulsion functions (SPECIFICATIONS §4: disciplines exchange data only through variables). `mach_v2` is an input so #26/#29 can wire it to the V2 of the aerodynamics. (AH)
- `FPR_TOL = 1e-10` in every `design_point` call of the step — because the specific thrust depends to first order on the FPR, and a 1e-6 bracket puts 1e-6 relative noise into `D_fan`, weights and thrusts, the order of the KKT tolerance; the measured finite-difference plateau of `D_fan(bpr)` at 1e-10 is flat to 1e-8 relative for steps 1e-2…1e-8. (AH)
- Static take-off at `STATIC_MACH = 1e-4`, not 0 — because `cycle_point` rejects `mach = 0` (frozen test `test_invalid_inputs_raise`); the bias is 1e-4 relative in specific thrust and cancels in the CFM56 calibration. (AH)
- Cruise TSFC = `design_point` at the cruise condition with the climb-rating `Tt4` (no throttle dependence, no component maps), as primer Table 3 — because a part-power model needs maps (SPECIFICATIONS §2.5 *Rules*); the error is common to ceo and neo. (AH)
- Calibration at run time in the constructor, never as literals — because it must follow any change to the cycle or the data (2.5 decisions 4 and 7). No `scipy.optimize` (SPECIFICATIONS §4): bisection. (AH)
- The discipline keeps plain dataclasses, not the loaded YAML tree — because `load()` objects cannot be pickled and the question-3 DoE will evaluate in parallel. (AH)
- `fpr_cruise` is excluded from the finite-difference plateau gate with respect to `bpr`; its plateau is reported, not gated — because it is the argmin of TSFC, which round-off resolves only to about 1e-8 in FPR (TSFC changes by 5e-16 relative 1e-8 from the optimum), so its difference quotient carries ~1e-2 relative noise at the 1e-6 step, and no objective or constraint uses it (TSFC and the thrusts, which are used, meet the gate). (AH, review of queue C, 17 Dec 2026)
- `compute_partials` returns `None` — because the chain contains a golden-section search; finite differences on the plateau are the project rule (SPECIFICATIONS §4). (AH)
- Free: private helper names and how `engine.py` splits its functions; the bisection implementation; test fixtures.
- `PropulsionDiscipline.compute` lets `ValueError` and `InfeasibleCycleError` from `size_engine` propagate unchanged (no wrapping, no penalty value) — because the core drivers only handle `MDANotConverged` and a penalty would break the smoothness SQP needs; the feasible domain (BPR 5.7–12, the conditions of *Data contracts*) is the one later steps must keep their bounds inside. (AH, preflight)
- No ordering with #22 and #73, which also modify `SPECIFICATIONS.md` — because this step edits only the §2.5 *Contract* "Off-design" sentence and they edit §2.6 only. (AH, preflight)
- LEAP-1A26 weight 2,990 kg is verified (EASA TCDS E.110 Issue 14, 11 May 2026, section 5 "Weight": 2,990 kg with fluids for LEAP-1A..G01; 3,008 kg for G02 and up; JCAB TADS No. 778 rev. 2 gives the same 6,591 lb); keep 2,990 kg (G01, the A320neo reference standard) and `k_W` LEAP = 1.102. The CFM56-5B4 max climb thrust 5,630 lbf (FL350, M 0.80, ISA, installed) is accepted with status `to_check`: no authority document gives climb thrust, and manufacturer data disagree within 1.6 % (5,630 lbf older CFM fact sheet, 5,705 lbf current Safran datasheet, 5,616 lbf CFMI training manual 2009, variant not stated); keep 5,630 lbf so the Validation values (`k_D` 1.0837, `Delta Tt4` 160.9 K, LEAP 81.3 in) stay valid, since both engines are sized at the same thrust and the LEAP prediction is insensitive to this choice to first order. The `engines.yaml` records (source, status, note, spread) are edited in a separate design PR, not in this step. (AH, preflight)

## Out of scope
- Component maps, part-power TSFC, installation losses as a separate model — not in the project (SPECIFICATIONS §2.5).
- Engine-axis height or nacelle geometry as a function of BPR — #35 / geometry (#16).
- Any change to `engines.yaml`, the cycle module or the primer — data and frozen modules; primer update is a follow-up.
- The aircraft-level coupling (TOC requirement from drag and climb margin, two engines, `w_prop`) — #23, #26, #29.
- Analytic partial derivatives.

## Validation
| Case | Expected | Tolerance | Source |
|---|---|---|---|
| CFM56-5B4 `D_fan` at 25,043.49 N | 68.3 in | 1e-9 relative | by construction (2.5 decision 4) |
| `k_D` | 1.08373 | ± 1e-4 | design-session prototype (1.0837306) |
| LEAP-1A26 `D_fan` at 25,043.49 N | 81.31 in; error vs 78 in reported (+4.2 %) | ± 0.3 in | 2.5 decision 5 |
| CFM56 `rated TOC / rated static TO` | 25043.49/120100 = 0.208522 | 1e-9 relative | by construction |
| `Delta Tt4` | 160.9 K | ± 0.5 K | design-session prototype (160.90) |
| LEAP-1A26 TOC thrust predicted from 27,120 lbf | 4,930 lbf | ± 25 lbf | prediction; reported |
| LEAP-1A26 `D_fan` at its predicted TOC thrust | 76.1 in; error vs 78 in reported (−2.4 %) | ± 0.3 in | prediction; reported |
| `k_W` CFM56-5B4 / LEAP-1A26 | 1.081 / 1.102 | ± 0.005 | 2.5 decision 7 |
| `engine_weight_drela_kg(100 lb/s → kg/s, 30, 5, 1.0)` | 1.10 × 3364.4 lb = 1678.67 kg | 1e-9 relative | Drela eq. 1, Table 2, hand |
| `nacelle_weight_drela_kg(68.3 in, 5.7)` | 189.798 kg | 1e-6 relative | Drela eqs. 21–30, hand (design session) |
| `nacelle_weight_drela_kg(78.0 in, 11.0)` | 253.742 kg | 1e-6 relative | idem |
| `pylon_weight_drela_kg(2454.8, 189.798)` | 264.460 kg | 1e-6 relative | Drela eq. 32, hand |
| `rated_thrust_n` at the sizing point, climb rating | `thrust_toc_n` | 1e-9 relative | identity |
| `corrected_flow_kg_s` at sea level static, recovery 1 | input flow | 1e-12 relative | definition |
| `corrected_flow_thrust_ratio` with BPR 4.3, OPR 30, Tt4 1650 K (both points), `CycleTechnology()`, reference sea level `STATIC_MACH`, against the thrust map (F_N/F_N,SL in %): M 0.4 at 0/2000/4000/6000/8000/10000/12000 m = 76.5/63.9/52.1/41.8/33.5/26.6/20.0; M 0.6 = 72.3/61.6/51.2/40.9/32.7/25.8/20.0; M 0.8 at 6000/10000/12000 m = 42.1/25.9/20.1 | each point | ± 3.5 percentage points (design-session model: max deviation 2.9; digitising uncertainty about ± 0.5) | TUM Flight Propulsion 1 lecture 4, slide 4-25, *Thrust Map of a Turbofan Engine* (Rick, *Gasturbinen und Flugantriebe*; GasTurb 10), digitised 16 Dec 2026 |
| Trends, LEAP tech, 25,043.49 N, BPR 5.7…12 (14 points) | `D_fan`, all three weights, `thrust_takeoff_static_n` strictly increase; `tsfc_cruise_kg_ns` strictly decreases; `thrust_v2_n < thrust_takeoff_static_n` | strict | physics (design-session sweep: D 63.6→84.2 in, TO 25,805→31,837 lbf) |
| Finite-difference plateau of all outputs wrt `bpr`, `thrust_toc_n`, except `fpr_cruise` wrt `bpr` (reported only) | central differences agree | 1e-6 relative over steps 1e-3…1e-6 | `FPR_TOL` decision; exception: review of 17 Dec 2026 |
| `test_cfm56_point_standalone`: `PropulsionDiscipline('cfm56_5b4', ...)` at `bpr` 5.7, `thrust_toc_n` 25,043.49 N, `mach_cruise` 0.80, `altitude_cruise_m` 10,668.0, `mach_v2` 0.22 | `fan_diameter_m` = 68.3 in; `thrust_takeoff_static_n` = 120,100 N; `thrust_max_climb_cruise_n` = 25,043.49 N; `engine_weight_kg` = 2,454.8 kg | 1e-9 relative | by construction (k_D, Delta Tt4, k_W calibrated at this point; cruise point = sizing point) |

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
- P4: done
