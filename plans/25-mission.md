# 25 — Mission: Roskam fractions, Breguet cruise, reserves, payload–range A/B/C, K, block time

Implementation: S4 · Issue: #25 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.aircraft.mission import MissionDiscipline as M; d = M('A', 'config/reference'); print(d.evaluate({'oew_kg': 42950.0, 'mtow_kg': 78000.0, 'mzfw_kg': 62500.0, 'lift_to_drag': 16.0, 'tsfc_cruise_kg_ns': 1.5e-5, 'cd0': 0.0171, 'oswald': 0.833, 'aspect_ratio': 9.4, 'mach_cruise': 0.78, 'altitude_cruise_m': 10668.0, 'wing_area_m2': 122.4}))"`
Status: queued

## Goal
The mission of SPECIFICATIONS §2.8 (the mission half; field and climb performance are #26): turn
the coupled aircraft (L/D, TSFC, polar, weights) into range, fuel, take-off and landing weights,
cruise lift coefficient, block time and the range parameter K, for the payload–range points A, B,
C of the Airbus charts and for a design mission. The fuel chain follows the flight phases of
AH's UPM notes (AAF tema 8) with the reserves policy chosen in #24 (EASA basic fuel scheme,
200 NM alternate), in closed form, so it is smooth for SLSQP. Consumers: #26 (cruise C_L, TOC
weight, fuel, landing weight), #28/#30 (calibration on the payload–range points), #29 (MDA:
the C_L loop mission ↔ aerodynamics; MTOW in remodelled mode), questions 1–3.

## Done when
`.venv\Scripts\python -m pytest tests/aircraft/test_mission.py` passes: the closed forms reproduce
the hand cases of *Validation* (AAF tema 10 limit, primer K = 12 391 NM, the A320 points), the
design-mission inverse is consistent with the forward range, and `MissionDiscipline` passes its
standalone test for the four points.

## Context to read
- `SPECIFICATIONS.md` §2.8 *Mission and performance* (lines 313–326), §2.3 *Reference data* (lines 208–225), §3 *Data flow* (lines 422–437), §4 *Module rules* (lines 439–471)
- `docs/primer/primer.tex#sec:pesos` and `docs/primer/primer.tex#sec:pr` (§5 weights, §6 payload–range: eqs. 36–38 and Table `tab:pr_airbus`)
- `config/reference/mission.yaml` (whole file), `config/reference/a320ceo.yaml`, `config/reference/a320neo.yaml` (`weights_max`, `usable_fuel_l`), `config/reference/a320_airbus_ac.yaml` lines 1–80 (header, `payload_range`)
- `tests/reference/test_reference_data.py` lines 20–101 (`k_from_ab`: the primer K, the oracle reused here)
- `src/mdo/common/atmosphere.py` (`isa`, `IsaState`), `src/mdo/common/units.py`, `src/mdo/common/constants.py` (`G0_M_S2`, `GAMMA_AIR`), `src/mdo/common/data.py` lines 90–140 (suffix renaming: `_l` → `_m3`, `_nm` → `_m`, `_min` → `_s`)
- `src/mdo/core/discipline.py` (`Discipline`), `src/mdo/core/variables.py` (`Variable`), `docs/knowledge/spec/2.2-mdo-core.md` lines 60–75 (unit strings)
- `src/mdo/aircraft/weights.py` lines 288–427 (`WeightsDiscipline`: a discipline whose declared variables depend on a constructor argument — the pattern to copy)
- `src/mdo/aircraft/aero/discipline.py` lines 41–64 (output names `cd0`, `oswald`, `lift_to_drag`), `src/mdo/aircraft/propulsion/discipline.py` lines 25–56 (`tsfc_cruise_kg_ns`)
- `tests/aircraft/test_weights.py` lines 1–40 (how tests load `config/reference/`)

## Interfaces

```python
# src/mdo/aircraft/mission.py
MissionPoint = Literal["A", "B", "C", "design"]

@dataclass(frozen=True)
class MissionFractions:
    """W_end / W_start of the short segments (Roskam 1986 via AAF tema 8; mission.yaml)."""
    engine_start: float
    taxi: float
    takeoff: float
    climb: float
    descent: float
    landing_taxi: float

    @classmethod
    def from_reference(cls, mission: Any) -> MissionFractions:
        """From load(mission.yaml).segment_weight_fractions."""

    @property
    def trip(self) -> float:
        """takeoff * climb * descent * landing_taxi (engine start and taxi-out not in the trip)."""

    def scaled(self, k_short_segments: float) -> MissionFractions:
        """Every fraction f -> 1 - k (1 - f): k scales the fuel burnt in each short segment
        (k = 1 identity, k = 0 no short-segment fuel). ValueError for k < 0."""

@dataclass(frozen=True)
class ReservesPolicy:
    """EASA AMC1 CAT.OP.MPA.181 basic scheme as stored in mission.yaml (#24)."""
    contingency_fraction: float  # of trip fuel, 0.03 (Airbus "JAR3%" profile)
    alternate_distance_m: float  # 370 400 m (200 NM)
    final_hold_s: float  # 1800 s

    @classmethod
    def from_reference(cls, mission: Any) -> ReservesPolicy:
        """From load(mission.yaml).reserves."""

@dataclass(frozen=True)
class MissionResult:
    range_m: float
    takeoff_weight_kg: float
    zero_fuel_weight_kg: float
    landing_weight_kg: float   # at destination after landing and taxi-in, reserves on board
    trip_fuel_kg: float        # takeoff_weight_kg - landing_weight_kg
    reserve_fuel_kg: float     # landing_weight_kg - zero_fuel_weight_kg
    toc_weight_kg: float       # takeoff_weight_kg * takeoff * climb

def true_airspeed_mps(mach: float, altitude_m: float) -> float:
    """V = M a(h), ISA."""

def range_parameter_m(mach: float, altitude_m: float, lift_to_drag: float,
                      tsfc_kg_ns: float) -> float:
    """Breguet range parameter K = V (L/D) / (g0 TSFC) (AAF tema 6; primer eq. 2). m."""

def max_lift_to_drag(cd0: float, oswald: float, aspect_ratio: float) -> float:
    """E_max = 0.5 sqrt(pi A e / C_D0) of the parabolic polar (AAF tema 5)."""

def hold_time_constant_s(max_lift_to_drag: float, tsfc_kg_ns: float) -> float:
    """tau = E_max / (g0 TSFC): Breguet endurance dt = tau dln W (TUM ADB list 6.3, n_V = 0). s."""

def reserve_ratio(range_parameter_m: float, hold_time_constant_s: float,
                  fractions: MissionFractions, policy: ReservesPolicy) -> float:
    """r = climb * exp(-R_alt/K) * descent * exp(-t_hold/tau) * landing_taxi, in (0, 1)."""

def landing_weight_kg(takeoff_weight_kg: float, zero_fuel_weight_kg: float, reserve_ratio: float,
                      policy: ReservesPolicy, k_reserve: float = 1.0) -> float:
    """LW solving LW = ZFW + k [(ZFW + c (TOW - LW)) / r - ZFW] (closed form, see What)."""

def mission_range(takeoff_weight_kg: float, zero_fuel_weight_kg: float, range_parameter_m: float,
                  reserve_ratio: float, fractions: MissionFractions, policy: ReservesPolicy,
                  k_reserve: float = 1.0) -> MissionResult:
    """Range for a given TOW and ZFW: R = K ln(TOW * fractions.trip / LW).
    ValueError when LW >= TOW * fractions.trip (fuel does not reach the cruise)."""

def mission_for_range(range_m: float, zero_fuel_weight_kg: float, range_parameter_m: float,
                      reserve_ratio: float, fractions: MissionFractions, policy: ReservesPolicy,
                      k_reserve: float = 1.0) -> MissionResult:
    """TOW for a given range and ZFW (closed-form inverse of mission_range).
    ValueError when the denominator is <= 0 (range not reachable at any TOW)."""

def cruise_lift_coefficient(weight_kg: float, mach: float, altitude_m: float,
                            wing_area_m2: float) -> float:
    """C_L = W g0 / (0.5 GAMMA_AIR p(h) M**2 S), ISA."""

def block_time_s(range_m: float, mach: float, altitude_m: float) -> float:
    """range / true_airspeed_mps(mach, altitude): cruise time over the stage distance. s."""

def range_parameter_from_points(range_1_m: float, payload_1_kg: float, range_2_m: float,
                                payload_2_kg: float, oew_kg: float) -> float:
    """K = (R2 - R1) / ln((OEW + PL1) / (OEW + PL2)) (primer eq. 38; AAF tema 10). m.
    ValueError when PL1 == PL2."""

def fuel_capacity_kg(usable_fuel_m3: float, density_kg_m3: float) -> float:
    """MFW = usable volume x density."""

class MissionDiscipline(Discipline):
    def __init__(self, point: MissionPoint, reference_dir: str | os.PathLike[str],
                 k_reserve: float = 1.0, k_short_segments: float = 1.0,
                 sizes_mtow: bool = False, name: str | None = None) -> None:
        """Loads mission.yaml once; uses MissionFractions.from_reference(...).scaled(k_short_segments)
        in the trip and in the reserve chain. ValueError: unknown point, k_reserve < 0,
        k_short_segments < 0, sizes_mtow=True with point != "design"."""
```

Discipline variables (units as in `docs/knowledge/spec/2.2-mdo-core.md`; `ref` in brackets):

| Inputs | Points |
|---|---|
| `oew_kg` kg [4.5e4], `lift_to_drag` 1 [18], `tsfc_cruise_kg_ns` kg/(N*s) [1.5e-5], `cd0` 1 [0.02], `oswald` 1 [1], `aspect_ratio` 1 [10], `mach_cruise` 1 [1], `altitude_cruise_m` m [1e4], `wing_area_m2` m**2 [120] | all |
| `mtow_kg` kg [7.5e4] | A, B |
| `mzfw_kg` kg [6e4] | A |
| `fuel_capacity_kg` kg [2e4] | B, C |
| `design_payload_kg` kg [1.5e4], `design_range_m` m [5e6] | design |

| Outputs (all points) | ref |
|---|---|
| `range_m` m | 5e6 |
| `payload_kg` kg (ZFW − OEW) | 1.5e4 |
| `takeoff_weight_kg` kg — named `mtow_kg` when `sizes_mtow=True` | 7.5e4 |
| `landing_weight_kg`, `trip_fuel_kg`, `reserve_fuel_kg`, `toc_weight_kg` kg | 6.5e4, 1.5e4, 5e3, 7.5e4 |
| `cl_cruise` 1 | 0.5 |
| `block_time_s` s | 2e4 |
| `range_parameter_m` m | 2.5e7 |

Point definitions (TOW, ZFW), all with fuel = TOW − ZFW:
- `A`: (`mtow_kg`, `mzfw_kg`) — maximum payload.
- `B`: (`mtow_kg`, `mtow_kg − fuel_capacity_kg`) — MTOW with full tanks.
- `C`: (`oew_kg + fuel_capacity_kg`, `oew_kg`) — zero payload, full tanks.
- `design`: ZFW = `oew_kg + design_payload_kg`, TOW from `mission_for_range(design_range_m, ...)`.

Traps:
- K uses `lift_to_drag` from the aerodynamic discipline, which is evaluated at `cl_cruise`: the
  loop mission → `cl_cruise` → aero → `lift_to_drag` → mission is closed by the MDA (#29), never
  inside this discipline.
- `cl_cruise` is computed from `toc_weight_kg` at `altitude_cruise_m` (initial cruise altitude):
  with C_L and M constant along the cruise (cruise climb), the TOC point is the heaviest and the
  C_L is the same over the whole cruise.
- `ValueError` from the closed forms propagates out of `compute` unchanged (an unreachable
  mission is not a NaN).
- Weights in kg everywhere; the closed forms are homogeneous in weight, g0 cancels.

### Data contracts
- `load(mission.yaml)` (checked): `segment_weight_fractions.{engine_start_nd 0.99, taxi_nd 0.99, takeoff_nd 0.995, climb_nd 0.98, descent_nd 0.99, landing_taxi_nd 0.992}`; `reserves.{contingency_trip_fraction_nd 0.05 → changed to 0.03 by this step, contingency_min_hold_s 300, alternate_distance_m 370 400, final_reserve_hold_s 1800, final_reserve_altitude_m 457.2}`; `reference_cruise.{mach_nd 0.78, altitude_m 10 668}`.
- `load(a320ceo.yaml).usable_fuel_m3` = (23.859, 24.209); `load(a320neo.yaml).usable_fuel_m3` = 23.725 (checked). Only 24.209 m³ makes the implied OEW of the ceo 78 t chart consistent: point A gives 62 500 − 19 550 = 42 950 kg and point B 78 000 − 19 004 − 16 060 = 42 936 kg at 0.785 kg/l (23.859 m³ would give 43 211 kg). `test_mission.py` checks this on `payload_range.ceo_sharklet.mtow_78000`: |OEW_A − OEW_B| ≤ 50 kg with 24.209 m³ and > 200 kg with 23.859 m³ (negative control).
- New key (this step): `a320_airbus_ac.yaml` block `fuel` with `density_kg_m3: 785.0`, source Airbus AC rev. May 2023, section 2-1-1, "Usable Fuel Capacity (density = 0.785 kg/l)", read 17 Dec 2026, status verified.
- Changed value (this step, AH 17 Dec 2026): `mission.yaml` `reserves.contingency_trip_fraction_nd` 0.05 → **0.03**; the block's comment and source gain: Airbus A320 Family technical appendices (May 2009), range-capability charts "JAR3% flight profile, 200nm alternate" — the profile of the Airbus payload–range charts; definition of the 3 % option (JAR-OPS, with an en-route alternate): Airbus, *Getting to Grips with Fuel Economy*, issue 4, Oct 2004, contingency fuel section. Status stays `estimate`.
- New block (this step): `a320_design_data.yaml` `lido_flight_plans` — Aircraft Commerce no. 123 (2019), "A320 family flight operations analysis", fuel-burn table p. 34 (Lufthansa Systems Lido/Flight 4D: LRC, 85 % June winds, FAA domestic reserves with 45 min, alternates as listed, taxi out 20 min, 231 lb per passenger, OEW 99 000 / 101 400 lb), read 17 Dec 2026, url as `operating_empty_weight`. Per variant, lists in route order JFK–ORD, JFK–MCI, JFK–DEN, JFK–LAX:
  - `a320_214`: `esad_nm` [761, 1088, 1608, 2397], `payload_lb` [35343, 35343, 35343, 34881], `block_time_min` [144, 183, 255, 368], `block_fuel_lb` [11207.05, 15209.1, 21470.9, 31446.55]
  - `a320_251n`: `esad_nm` [764, 1089, 1608, 2398], `payload_lb` [37191, 37191, 37191, 37191], `block_time_min` [144, 183, 256, 369], `block_fuel_lb` [9628.5, 13060.7, 18425.15, 26972.9]
  - `alternate_distance_nm` [88, 370, 71, 56] (MKE, MEM, COS, ONT), `taxi_apu_fuel_range_lb` [635, 2111]
  - block fuel = the article's USG × 6.55 lb/USG (its own conversion; 1711, 2322, 3278, 4801 / 1470, 1994, 2813, 4118 USG), noted in the block. Comment: "a320_251n rows are validation data for question 1 only, never a calibration target (blueprint decision 13)". `test_mission.py` checks the three slopes of the ceo (5.55, 5.46, 5.73 kg/NM between consecutive routes, ± 0.005 kg/NM: the rounding of the listed values) from the loaded block.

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
- Create: `src/mdo/aircraft/mission.py` — functions, dataclasses, `MissionDiscipline`
- Create: `docs/knowledge/spec/2.8-mission.md` — contract: methods with sources, the closed-form derivation, the hypotheses, *Decisions of #25*, validation table, findings
- Modify: `config/reference/a320_airbus_ac.yaml` — add the `fuel` block (*Data contracts*)
- Modify: `config/reference/mission.yaml` — contingency 0.03 with its source (*Data contracts*)
- Modify: `config/reference/a320_design_data.yaml` — add the `lido_flight_plans` block (*Data contracts*)
- Modify: `SPECIFICATIONS.md` — §2.8 *Contract*: cruise at constant C_L and M with the altitude at TOC, reserves as decided here, point definitions, block time; §2.3 one line for the fuel density
- Modify: `STRATEGY.md` — row #25: step spec link
- Tests: `tests/aircraft/test_mission.py`
- Must not change: `config/reference/a320ceo.yaml`, `a320neo.yaml` (read only), `src/mdo/aircraft/aero/`, `src/mdo/aircraft/propulsion/`, `src/mdo/aircraft/weights.py`, `docs/primer/`

## Plan steps

### P1 — Closed-form mission and payload-range functions (tracer)
- **What:** dataclasses (with `MissionFractions.scaled`), `true_airspeed_mps`, `range_parameter_m`, `max_lift_to_drag`, `hold_time_constant_s`, `reserve_ratio`, `landing_weight_kg`, `mission_range`, `mission_for_range`, `cruise_lift_coefficient`, `block_time_s`, `range_parameter_from_points`, `fuel_capacity_kg`; the data edits of *Data contracts* (`fuel`, contingency 0.03, `lido_flight_plans`).
  - Closed form: with F = `fractions.trip`, c = contingency fraction, k = `k_reserve`:
    `LW = [ZFW (1 − k) + k (ZFW + c TOW)/r] / (1 + k c / r)`, `R = K ln(TOW F / LW)`;
    inverse `TOW = ZFW (1 − k + k/r) / (F e^(−R/K) (1 + k c/r) − k c/r)`.
  - `k_reserve = 0` gives LW = ZFW (no reserves); `k_reserve = 1` the physical EASA reserves.
  - Errors: `ValueError` for non-positive weights, `range_parameter_m <= 0`, `reserve_ratio` outside (0, 1), `k_reserve < 0`, `zero_fuel_weight_kg >= takeoff_weight_kg`, negative range, unreachable range (as in *Interfaces*).
- **Acceptance criterion:** every case of *Validation* except the discipline ones; `mission_for_range(mission_range(...).range_m, ...)` returns the same TOW within 1e-9 relative on points A, B, C.
- **Tests:** `tests/aircraft/test_mission.py::test_fractions_and_policy_from_reference`, `::test_range_parameter_and_airspeed`, `::test_max_lift_to_drag_and_hold_constant`, `::test_breguet_limit_without_reserves`, `::test_aaf_alpha_limit`, `::test_a320_points_hand_values`, `::test_inverse_consistency`, `::test_contingency_exceeds_five_minute_hold`, `::test_primer_k_from_points`, `::test_fuel_capacity_and_ceo_oew_consistency`, `::test_cruise_lift_coefficient_and_block_time`, `::test_short_segment_scaling`, `::test_lido_block_loads_and_slopes`, `::test_invalid_inputs_raise`
- **Still failing after this step (owned by later steps):** `::test_discipline_*` (P2)

### P2 — Discipline and documents
- **What:** `MissionDiscipline` with the variables of *Interfaces* per point; `compute_partials` returns `None`; documents of *Files → Modify* and `2.8-mission.md`.
- **Acceptance criterion:** each point returns the outputs of the functions of P1 for the same inputs; `sizes_mtow=True` renames the TOW output to `mtow_kg`; declared inputs differ per point exactly as in the table; central finite differences of `range_m` (A, B, C) and `takeoff_weight_kg` (design) with respect to every input lie on a plateau (steps 1e-3…1e-6 × ref of the input agree to 1e-6 relative; a derivative that is zero by construction, e.g. range of A with respect to `oew_kg`, is checked as |d| ≤ 1e-9 × ref(output)/ref(input)); `pickle.dumps` succeeds; the discipline builds through a problem YAML (`class: "mdo.aircraft.mission:MissionDiscipline"`); strict Sphinx build passes.
- **Tests:** `tests/aircraft/test_mission.py::test_discipline_points_match_functions`, `::test_discipline_variables_per_point`, `::test_discipline_sizes_mtow`, `::test_discipline_finite_difference_plateau`, `::test_discipline_from_problem_yaml`, `::test_discipline_picklable`, `::test_discipline_invalid_construction_raises`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Cruise at constant C_L and Mach (cruise climb), the altitude input being the initial cruise altitude (TOC) and C_L computed from the TOC weight — because then K is constant along the cruise (exactly in the stratosphere), the TOC is the critical point of buffet and thrust ceiling (#26), and no maximum along the mission needs KS aggregation. (AH, option 1a)
- Reserves: the EASA basic scheme of #24 computed with the same model, in the phase order of AAF tema 8 (missed-approach climb, cruise to alternate, descent, 30 min hold, landing), times one factor `k_reserve` calibrated in #28 — because the neo's reserves then drop with its better K, a real effect of question 1, while one factor still absorbs the model's bias. (AH, option 2a)
- Breguet range = the whole stage distance; the Roskam fractions charge only the fuel of the short segments — because it is the convention of AAF tema 10 and primer eqs. 36–38, and AH's notes give no climb or descent distances. (AH, option 3a)
- Hypotheses of the reserves (declared in `2.8-mission.md`, absorbed by `k_reserve`): the alternate cruise uses the main-cruise K; the hold flies at E_max of the cruise polar with the cruise TSFC; the contingency is carried unused to the alternate, so the alternate chain starts at ZFW + contingency; the missed approach starts at the destination landing weight. (AH)
- The 5 min minimum of the contingency is not modelled — because 3 % of trip fuel exceeds 5 min of holding above ~450 NM (hand values in *Validation*) and every mission of the project is longer (payload–range points ≥ 1 400 NM, Lido routes ≥ 760 NM, grid mission 2 933 NM), while a `max()` would break smoothness (SPECIFICATIONS §4). (AH)
- Contingency 3 % of trip fuel — because the Airbus payload–range charts are computed with the "JAR3% flight profile, 200nm alternate" (Airbus 2009 range-capability charts, the source of the 200 NM alternate), so the model reproduces their assumption; supersedes the 5 % of #24. (AH, 17 Dec 2026)
- `k_short_segments` scales the fuel of every short segment (1 − k(1 − f)), default 1 — because the Roskam fractions charge ~2.9 t at 70 t while the Lido flight plans of the A320 show ≤ 0.8 t of fixed fuel (taxi and APU included; intercept of block fuel vs ESAD) once the whole stage distance is credited to Breguet; #28 calibrates k on the ceo (Lido and Airbus data) and keeps the neo rows for validation. (AH, 17 Dec 2026)
- The Lido flight plans are stored now (data only, no model of them) — because #28 needs them as a second ceo target with a separate trip/reserve split, and question 1 as independent neo validation (−14.6 % fuel per NM). (AH, 17 Dec 2026)
- TOW is the brake-release weight; engine start and taxi-out fractions are loaded but not charged to the trip — because the Airbus MTOW and payload–range charts are at brake release (MRW = MTOW + taxi fuel). (AH)
- Block time = stage distance / TAS at the cruise point — because taxi, climb and descent allowances are the same for every design and cancel in the t_block ≤ t_ref constraint (#26, #39). (AH)
- Points A, B, C and the design mission inside one discipline selected by `point`, each with its own C_L — because a payload–range point is one MDA solve with its own polar point (#29 builds one problem per point), so K varies between points as it does physically. (AH)
- `sizes_mtow=True` names the design-mission TOW `mtow_kg` — because in remodelled mode the MTOW is the coupling variable from the mission (SPECIFICATIONS §2.7) while in fixed mode `WeightsDiscipline` already outputs `mtow_kg`. (AH)
- MFW of the ceo = 24.209 m³ × 785 kg/m³ = 19 004 kg (fuel capacity input of points B and C comes from #26/#29) — because it is the TCDS value that makes the implied OEW of chart points A and B agree (*Data contracts*). (AH)
- Free: private helper names; whether `MissionDiscipline` keeps the loaded numbers as the dataclasses or plain floats.

## Out of scope
- Field, climb, ceiling, buffet performance and the constraint set — #26.
- Fuel-capacity scaling with the wing, `GeometryDiscipline` — #26/#29.
- Calibration of `k_reserve`, `k_cd0`, `w_rest_kg`, M* against the Airbus points — #28/#30.
- Step-climb cruise, climb/descent distances and times, winds, other reserve schemes.
- The primer (the "(a verificar)" marks are not edited here).
- Refreshing the #25 numbers copied into the #26 spec (point B trip 14 160.718 / reserve 4 843.347 kg, point A landing weight 67 395.903 kg, TOC weight 76 058.1 kg): they predate the 3 % contingency; #26's preflight updates them (A: LW 67 176.180 kg, TOC 76 057.8 kg; B: trip 14 454.137, reserve 4 549.928 kg).

## Validation
Common inputs: fractions and policy of `mission.yaml` (contingency 0.03, `k_short_segments` 1); K = 25 158 179.62 m (V 231.2976 m/s at M 0.78, 10 668 m ISA; L/D 16.0; TSFC 1.5e-5 kg/(N s)); E_max(C_D0 0.0171, e 0.833, A 9.4) = 18.964147; τ = 128 920.32 s; r = 0.9352231. Tolerance 1e-6 relative unless stated. Hand values: AH-agent design session 17 Dec 2026 (independent script).
- `range_parameter_m` = 25 158 179.62 m (13 584.33 NM) — AAF tema 6, primer eq. 2.
- Breguet limit: k_reserve = 0, all fractions 1 → R = K ln(TOW/ZFW) exactly (1e-12).
- AAF tema 10 limit: contingency 0, fractions 1, k chosen so that k(1/r − 1) = α/(1 − α) with α = 0.07 → LW = ZFW/(1 − α) and R_A = K ln(MTOW(1 − α)/MZFW) (primer eq. 36) at MTOW 78 000, MZFW 62 500 kg.
- A320 points, OEW 42 950 kg, MTOW 78 000 kg, MZFW 62 500 kg, MFW 19 004.065 kg, k_reserve 1:

| Point | TOW kg | ZFW kg | R NM | LW kg | trip kg | reserve kg |
|---|---|---|---|---|---|---|
| A | 78 000 | 62 500 | 1 441.194 | 67 176.180 | 10 823.820 | 4 676.180 |
| B | 78 000 | 58 995.935 | 2 195.896 | 63 545.863 | 14 454.137 | 4 549.928 |
| C | 61 954.065 | 42 950 | 3 332.221 | 46 423.073 | 15 530.992 | 3 473.073 |

  (Uncalibrated: Airbus gives 2 201 / 2 920 / 3 774 NM; the gap is for #28, reported in `2.8-mission.md`, not a gate.)
- Inverse: `mission_for_range(R_A, 62 500, ...)` = 78 000 kg (1e-9); design case ZFW 60 150 kg (OEW + 17 200), 2 933 NM → TOW 84 146.32 kg (1e-6).
- `k_short_segments`: `scaled(1)` returns the fractions unchanged, `scaled(0)` all 1; point A with k = 0.2 → R = 1 912.379 NM, LW 67 176.180 kg (LW does not depend on the fractions).
- `cruise_lift_coefficient` at the TOC weight of A (78 000 × 0.995 × 0.98 = 76 057.8 kg), M 0.78, 10 668 m, 122.4 m² = 0.600134.
- Contingency vs 5 min hold (ZFW = 57 950 kg): 3 % of trip = 104.0 / 125.9 / 155.5 kg at 150 / 300 / 500 NM against 5 min hold = LW (1 − e^(−300/τ)) ≈ 144.3 kg: the floor would act below ~450 NM; the test asserts 3 % > hold at 500 and 1 000 NM and documents the 300 NM case.
- `range_parameter_from_points` on the ceo 73.5 t chart (A, B) with OEW = 60 500 − 18 040 = 42 460 kg: K = 12 391 NM ± 1 NM (primer `\ValKceo`, as `k_from_ab`); neo 73.5 t chart (`payload_range.neo.mtow_73500`, A and B) with MZFW 62 800 kg: 15 017 NM ± 1 NM.
- Negative controls: ZFW ≥ TOW, k_reserve < 0, k_short_segments < 0, r = 1.2, an unreachable design range (e.g. 20 000 NM) and `MissionDiscipline("D", ...)` each raise `ValueError`.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
