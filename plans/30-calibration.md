# 30 — Calibration routine and report, config/calibration/ceo.yaml

Implementation: S5 · Issue: #30 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.aircraft.calibration import m_star_for_mdd, sharklet_ratio; print(m_star_for_mdd(), sharklet_ratio())"`
Status: queued

## Goal
The ceo calibration of `docs/knowledge/spec/2.10-calibration.md` (#28): a `calibrate()` that fixes
the knobs one block at a time (M*, `k_cd0`, `k_tsfc`, `k_short_segments`, `k_takeoff`,
`v2_factor`, `k_landing`), reports per-datum estimates, residuals, ceo hold-out and reported
validations, and the sensitivity matrix; the result committed in `config/calibration/ceo.yaml`;
gate G2 checked (chart points within ±3 %, the 282-point grid converging with the calibrated
knobs). Consumers: #32/#33 (question 1), #35–#36 (question 2), every later study via `load_knobs`.

## Done when
`.venv\Scripts\python -m pytest tests/aircraft/test_calibration.py` passes:
`config/calibration/ceo.yaml` equals a fresh `calibrate()` (knobs within 1e-9 relative), the ceo
78 t A, B, C and 73.5 t A, B chart points are within ±3 % at the chart weights, and the remodelled
neo converges at all 282 grid points with the calibrated knobs.

## Context to read
- `docs/knowledge/spec/2.10-calibration.md` (whole file: the contract of this step)
- `docs/knowledge/spec/2.10-model.md` (sections *Interface*, *Provisional knobs*, *Grid of gate G2*)
- `SPECIFICATIONS.md` §2.10 *Aircraft model and calibration*, §4 *Module rules*, §6 *Project parameters*, §7 rows G2
- `src/mdo/aircraft/model.py` (whole file)
- `src/mdo/aircraft/weights.py` lines 249–427 (`WeightsBreakdown`, `_CertificateWeights`, `WeightsDiscipline`)
- `src/mdo/aircraft/propulsion/discipline.py` (whole file)
- `src/mdo/aircraft/performance.py` lines 1–110 (constants, `stall_speed_mps`, `low_speed_drag_coefficient` and its C_L ≥ 1.1 domain), 109–266 (`climb_gradient`, `takeoff_field_length_m`, `landing_field_length_m`, `thrust_ceiling_ratio`), 309–405 (`SpeedsDiscipline`)
- `src/mdo/aircraft/mission.py` lines 150–176 (`true_airspeed_mps`, `range_parameter_m`), 350–392 (`cruise_lift_coefficient`, `range_parameter_from_points`, `fuel_capacity_kg`)
- `src/mdo/aircraft/aero/drag.py` lines 458–520 (`drag_divergence_mach`), `src/mdo/aircraft/aero/discipline.py` lines 40–120 (inputs, outputs, constructor)
- `src/mdo/common/atmosphere.py` (`isa`), `src/mdo/common/units.py`, `src/mdo/common/data.py` (`load`)
- `config/reference/a320_airbus_ac.yaml` (`payload_range`, `field_performance`, `final_approach_speed`), `config/reference/a320_design_data.yaml` (`drag_divergence`, `fcom_cruise_m78`, `lido_flight_plans`), `config/reference/a320ceo.yaml`, `config/reference/a320neo.yaml`, `config/reference/a320_identity.yaml` (`wing`)
- `tests/aircraft/test_model.py` lines 440–495 (grid fixture and helpers to mirror)

## Interfaces

```python
# src/mdo/aircraft/propulsion/discipline.py  (changed)
class PropulsionDiscipline(Discipline):
    def __init__(self, engine: EngineName, engines_path: str | os.PathLike[str],
                 k_tsfc: float = 1.0, name: str | None = None) -> None:
        """k_tsfc: installed / cycle cruise TSFC (#28 block 2). Output tsfc_cruise_kg_ns =
        size_engine(...).tsfc x k_tsfc; every other output unchanged.
        ValueError: k_tsfc not finite or <= 0."""

# src/mdo/aircraft/weights.py  (changed)
@dataclass(frozen=True)
class CertificateWeights:          # public; replaces the private _CertificateWeights
    mtow_kg: float
    mlw_kg: float
    mzfw_kg: float

class WeightsDiscipline(Discipline):
    def __init__(self, mode: WeightsMode, reference_dir: str | os.PathLike[str], w_rest_kg: float,
                 variant: Variant = "ceo", prop_weight_ref_kg: float | None = None,
                 certificate: CertificateWeights | None = None, name: str | None = None) -> None:
        """certificate (fixed mode only): replaces weights_max of the variant.
        ValueError: certificate given in the remodelled mode, or a non-positive weight in it."""

# src/mdo/aircraft/model.py  (changed)
@dataclass(frozen=True)
class ModelKnobs:
    ...                            # existing fields and defaults unchanged
    k_tsfc: float = 1.0            # new, last field: installed-TSFC factor (#28 block 2)

def build_aircraft(variant, mode="fixed", point="A", reference_dir="config/reference", knobs=None,
                   design_variables=None, design_payload_kg=None, design_range_m=None,
                   constraint_names=(), constraint_limits=None,
                   weights: CertificateWeights | None = None) -> Problem:
    """New keyword `weights`: fixed mode only, passed to WeightsDiscipline(certificate=...).
    PropulsionDiscipline gets k_tsfc=knobs.k_tsfc. ValueError: `weights` in the remodelled mode."""

# src/mdo/aircraft/calibration.py  (new)
ChartKey = tuple[Variant, float]          # (variant, MTOW in t)
CHARTS: Mapping[ChartKey, str] = {        # path under a320_airbus_ac.yaml payload_range
    ("ceo", 78.0): "ceo_sharklet.mtow_78000", ("ceo", 73.5): "ceo_sharklet.mtow_73500",
    ("neo", 79.0): "neo.mtow_79000", ("neo", 73.5): "neo.mtow_73500"}
FENCE_CHARTS: Mapping[float, str] = {78.0: "ceo_wingtip_fence.mtow_78000",
                                     73.5: "ceo_wingtip_fence.mtow_73500"}
SECOND_SEGMENT_MIN: float = 0.024          # CS 25.121(b), twin
TAKEOFF_FIT_RUNWAYS_FT: tuple[float, ...] = (4000.0, 5000.0, 6000.0, 7000.0)
CLIMB_LIMITED_RUNWAY_FT: float = 10000.0  # 83.7 t on the AC curve (#28 block 4b)
LANDING_FIT_WEIGHTS_T: tuple[float, ...] = (55.0, 60.0, 62.5, 65.0, 67.4, 70.0)
GATE_G2_TOLERANCE: float = 0.03

@dataclass(frozen=True)
class ChartWeights:
    variant: Variant
    mtow_kg: float
    mfw_kg: float                  # model MFW: usable fuel of the variant x 785 kg/m3
    oew_kg: float                  # MTOW - MFW - payload_B
    mzfw_kg: float                 # oew_kg + payload_A
    payload_kg: Mapping[str, float]   # "A", "B" and "C" when the chart has it
    range_m: Mapping[str, float]

def chart_weights(variant: Variant, mtow_t: float,
                  reference_dir: str | os.PathLike[str] = "config/reference",
                  chart_path: str | None = None) -> ChartWeights:
    """Weights the chart was drawn at (2.10-calibration.md, Weights of each Airbus chart).
    chart_path overrides CHARTS (used for FENCE_CHARTS). KeyError: unknown chart."""

def chart_range_m(variant: Variant, mtow_t: float, point: Literal["A", "B", "C"],
                  knobs: ModelKnobs, reference_dir: str | os.PathLike[str] = "config/reference"
                  ) -> float:
    """Range of the fixed-mode MDA at the chart weights:
    build_aircraft(variant, "fixed", point, knobs=knobs,
                   weights=CertificateWeights(cw.mtow_kg, <variant weights_max.mlw_kg>, cw.mzfw_kg)).
    MDANotConverged propagates."""

def chart_apparent_k_m(chart: ChartWeights, range_a_m: float, range_b_m: float) -> float:
    """Primer eq. 38 on A-B: range_parameter_from_points(range_a_m, payload_A, range_b_m,
    payload_B, chart.oew_kg)."""

def sharklet_ratio(reference_dir: str | os.PathLike[str] = "config/reference") -> float:
    """Mean over 78 t and 73.5 t of K_app(sharklet chart) / K_app(fence chart), each from the
    chart's own A and B ranges and weights (2.10-calibration.md, r_s). ~1.0465."""

def m_star_for_mdd(reference_dir: str | os.PathLike[str] = "config/reference") -> float:
    """M* with drag_divergence_mach(wing.thickness_mean_nd, drag_divergence.cl_nd,
    wing.sweep_c4_rad, M*) = drag_divergence.mach_nd, by bisection on [1.15, 1.40] to 1e-12.
    ~1.244953."""

@dataclass(frozen=True)
class OffPoint:
    weight_kg: float
    altitude_m: float
    mach: float
    cl: float
    lift_to_drag: float            # model (sharklet) L/D
    tsfc_kg_ns: float              # installed (k_tsfc applied)
    thrust_ceiling_ratio: float    # with L/D / drag_factor
    buffet_margin_ratio: float
    fuel_flow_per_engine_kg_s: float   # W g0 TSFC drag_factor / (2 L/D)

def cruise_off_point(knobs: ModelKnobs, weight_kg: float, altitude_m: float, mach: float = 0.78,
                     drag_factor: float = 1.0, variant: Variant = "ceo",
                     reference_dir: str | os.PathLike[str] = "config/reference") -> OffPoint:
    """2.10-calibration.md, Off-point evaluation: converged fixed-mode state at point A
    (certificate weights), then PropulsionDiscipline and AeroDiscipline of that problem
    re-evaluated at (mach, altitude_m) and C_L = cruise_lift_coefficient(weight_kg, mach,
    altitude_m, S); thrust_ceiling_ratio(2 * thrust_max_climb_cruise_n, weight_kg,
    lift_to_drag / drag_factor, true_airspeed_mps(mach, altitude_m))."""

def second_segment_gradient(knobs: ModelKnobs, weight_kg: float, v2_factor: float,
                            reference_dir: str | os.PathLike[str] = "config/reference") -> float:
    """OEI second-segment gradient at take-off weight weight_kg: converged ceo state at point A,
    then SpeedsDiscipline(v2_factor) and the PropulsionDiscipline of the problem alternated with
    mtow_kg = weight_kg until mach_v2 changes by < 1e-12 relative (at most 50 passes; RuntimeError
    beyond); gradient = climb_gradient(thrust_v2_n, weight_kg, C_L/C_D) with
    C_D = low_speed_drag_coefficient(cl_v2, cd0_low_speed, aspect_ratio, gear_down=False).
    ValueError of low_speed_drag_coefficient (cl_v2 < 1.1) propagates."""

@dataclass(frozen=True)
class CalibrationResult:
    knobs: ModelKnobs
    estimates: Mapping[str, tuple[float, ...]]   # per-datum estimates, by knob name
    fit_residuals: Mapping[str, float]           # relative, by target name (names below)
    validation: Mapping[str, float]              # relative, by check name (names below)
    sharklet_ratio: float
    jacobian_targets: tuple[str, ...]
    jacobian_knobs: tuple[str, ...]
    jacobian: numpy.ndarray                      # d(target residual) / d ln(knob)
    singular_values: tuple[float, ...]
    condition_number: float
    gate_g2: bool                                # every gated chart residual within GATE_G2_TOLERANCE

def calibrate(reference_dir: str | os.PathLike[str] = "config/reference") -> CalibrationResult:
    """Blocks 0-4 of 2.10-calibration.md in order; then validations and the Jacobian."""

def gate_g2_failures(residuals: Mapping[str, float], tolerance: float = GATE_G2_TOLERANCE
                     ) -> tuple[str, ...]:
    """Names of the gated targets (CHART_TARGETS_G2) whose |residual| > tolerance, in order.
    KeyError: a gated name missing from residuals."""

CHART_TARGETS_G2: tuple[str, ...] = ("chart_ceo_78_A", "chart_ceo_78_B", "chart_ceo_78_C",
                                     "chart_ceo_73.5_A", "chart_ceo_73.5_B")

def write_calibration(result: CalibrationResult,
                      path: str | os.PathLike[str] = "config/calibration/ceo.yaml",
                      commit: str = "unknown") -> None:
    """YAML (format below), written with yaml.safe_dump(sort_keys=False)."""

def load_knobs(path: str | os.PathLike[str] = "config/calibration/ceo.yaml") -> ModelKnobs:
    """ModelKnobs(**file["knobs"]). ValueError: a missing or unknown knob name."""
```

Blocks of `calibrate` (values: design-session estimates of `2.10-calibration.md`; the tests check
behaviour and data agreement, not these numbers):
- **0** `m_star = m_star_for_mdd()`.
- **1** `k_cd0`: for each edge (FL390, FL370) of `fcom_cruise_m78.thrust_limited_edges`, bisection
  on [0.80, 1.60] to 1e-10 of `cruise_off_point(knobs, w_mid, h, 0.78, drag_factor=r_s)
  .thrust_ceiling_ratio = 1`, w_mid = mean of last and first-missing weights (63 t, 71 t); knob =
  mean; estimates `(k_390, k_370)`.
- **2** `k_tsfc`: for each fuel-flow point, k_i = table FF / `cruise_off_point(knobs(k_tsfc=1),
  W, h, 0.78, drag_factor=r_s).fuel_flow_per_engine_kg_s`; knob = mean.
- **3** `k_short_segments`: golden-section search on [0, 1] to 1e-8 minimising
  Σ ((chart_range_m − chart range)/chart range)² (2.10-calibration.md, block 3) over ceo 78 t A, B, C.
- **4a** `k_takeoff` = Σ(1/k_i) / Σ(1/k_i²), with k_i the value for which
  `takeoff_field_length_m(W_i, S, cl_max_takeoff, 2 thrust_takeoff_static_n, k_i) = L_i` (the
  length is linear in k) at the sea-level AC points of `TAKEOFF_FIT_RUNWAYS_FT`, state of the
  converged ceo at point A; this minimises Σ (k/k_i − 1)². **4b** `v2_factor`: bisection on [1.13, 1.37] to 1e-10 of
  `second_segment_gradient(knobs, W_10000, v, ...) = SECOND_SEGMENT_MIN` (W_10000 = AC weight at
  10 000 ft, sea level). **4c** `k_landing`: same closed form on `landing_field_length_m` at the
  sea-level AC points of `LANDING_FIT_WEIGHTS_T`.
- `k_reserve` 1.0; `w_rest_kg` = `chart_weights("ceo", 78.0).oew_kg` − `WingWeightReference`
  wing weight − `propulsion_group_weight_kg("cfm56_5b4")`.

Target and check names (keys of `fit_residuals` / `validation`):
- fit: `chart_ceo_78_{A,B,C}`; `fcom_edge_fl390`, `fcom_edge_fl370` (ceiling ratio − 1 at the
  final knobs); `fcom_ff_{76t_fl350,70t_fl370,62t_fl390}`; `takeoff_sl_{4000,5000,6000,7000}ft`
  (weight residual: W_model(L)/W_AC − 1 = √(k_i/k) − 1); `second_segment_10000ft` (gradient −
  0.024, absolute); `landing_sl_{55,60,62.5,65,67.4,70}t`.
- validation: `chart_ceo_73.5_{A,B}` (gated); `lido_ceo_{JFK-MCI,JFK-DEN,JFK-LAX}` (block-fuel
  difference to JFK-ORD, model trip-fuel difference / Lido difference − 1; model mission =
  `build_aircraft("ceo", "fixed", "design", design_payload_kg=(Lido OEW + payload) − model OEW,
  design_range_m=ESAD)`); `ceiling_ceo_point_A` (thrust_ceiling_ratio − 1 of the fixed ceo at
  point A, certificate weights); `fcom_available_76t_fl350` (ceiling ratio − 1 at 76 t FL350 with
  drag_factor r_s); `takeoff_{2,4,6,8}kft_{5000,6000}ft` and `landing_{2,4,6,8}kft_{60,65}t`
  (density ratio σ = isa(h).rho / isa(0).rho); `vapp_ceo` (approach_speed_mps at MLW 66 t /
  136 kt − 1).
- Jacobian: targets = the fit names in the order above; knobs = (`m_star`, `k_cd0`, `k_tsfc`,
  `k_short_segments`, `k_takeoff`, `v2_factor`, `k_landing`); central differences with step
  1e-3 in ln θ, every target recomputed at the perturbed knob set (no block re-fit).

`config/calibration/ceo.yaml` format:
```yaml
source:
  document: "mdo.aircraft.calibration.calibrate() (design: docs/knowledge/spec/2.10-calibration.md, #28)"
  commit: <git sha>
  read_on: <YYYY-MM-DD>
knobs: {k_cd0: ..., m_star: ..., w_rest_kg: ..., k_reserve: 1.0, k_short_segments: ...,
        v2_factor: ..., k_takeoff: ..., k_landing: ..., k_tsfc: ...}   # every ModelKnobs field
estimates: {k_cd0: [..., ...], k_tsfc: [..., ..., ...], ...}
sharklet_ratio: ...
fit_residuals: {chart_ceo_78_A: ..., ...}
validation: {chart_ceo_73.5_A: ..., ...}
gate_g2: true
sensitivity: {targets: [...], knobs: [...], jacobian: [[...]], singular_values: [...], condition_number: ...}
```
`load_knobs` reads it with `yaml.safe_load` (not the reference loader: the knob names carry no
unit suffix).

Traps:
- `takeoff_field_length_m` uses the **static** take-off thrust: TOFL ∝ W², so the weight residual is
  √(k_i/k) − 1 exactly; the AC kg scale is used (the file says so).
- `low_speed_drag_coefficient` raises for C_L < 1.1 (Scholz eq. 5.21b): with C_L,max,TO 2.084 the
  `v2_factor` bracket ends at 1.37 (C_L,V2 = 1.11).
- The chart MZFW of the ceo 73.5 t chart (60 916 kg) is above the WV000 MZFW: pass it through
  `weights=`; MLW stays the variant's `weights_max.mlw_kg` (MLW does not enter the range).
- `PropulsionDiscipline` is built by `build_aircraft`; `cruise_off_point` and
  `second_segment_gradient` call the instances inside the built `Problem` (find them by type)
  with the converged values plus the overridden inputs, never a discipline from another
  discipline (SPECIFICATIONS §4).
- `scipy.optimize` may not be imported here (SPECIFICATIONS §4): bisection and golden section are
  written in the module (golden section: Press et al., *Numerical Recipes*, 3rd ed., §10.2;
  bisection as in `aero/drag.py`).

### Data contracts
- `payload_range` keys checked in the design session: `ceo_sharklet.{mtow_73500: A, B;
  mtow_78000: A, B, C}`, `ceo_wingtip_fence.{mtow_73500: A, B; mtow_78000: A, B, C}`,
  `neo.{mtow_73500: A, B; mtow_79000: A, B, C}`; payloads in t, ranges in NM (loaded as kg, m).
  `chart_weights` needs A and B; C optional.
- Model MFW (#29 validation): ceo 19 004.065 kg (24.209 m³), neo 18 624.125 kg (23.725 m³).
  Implied chart weights (design session): ceo 78 t OEW 42 935.935, MZFW 62 485.935; ceo 73.5 t
  42 875.935, 60 915.935; neo 79 t 45 245.875, 64 525.875; neo 73.5 t 45 015.875, 62 735.875 kg.
- `fcom_cruise_m78` (loaded): `thrust_limited_edges.{altitude_m (11 887.2, 11 277.6),
  last_weight_kg (62 000, 70 000), first_missing_weight_kg (64 000, 72 000)}`,
  `fuel_flow_points.{weight_kg, altitude_m, fuel_flow_per_engine_kg_s, tas_mps}` 3 entries,
  `available_point.{weight_kg 76 000, altitude_m 10 668}`.
- `drag_divergence`: `mach_nd` 0.82, `cl_nd` 0.46.
- `field_performance`: `takeoff_isa_ceo_cfm56.alt_{0,2,4,6,8}kft.{runway_length_m,
  takeoff_weight_kg}` contain 4 000–7 000 ft and 10 000 ft (alt_0kft) and 5 000/6 000 ft (all
  altitudes); `landing_isa_ceo_cfm56.alt_{0,2,4,6,8}kft.{landing_weight_kg, field_length_m}`
  contain 55–70 t at alt_0kft and 60/65 t at 2–8 kft (checked).
- `lido_flight_plans.a320_214`: four routes in the order of `routes`; payload and fuel in lb
  (loaded as kg); OEW 99 000 lb is in the `note`/header text, not a key: use
  `operating_empty_weight.a320_214.oew_kg` of `a320_design_data.yaml` (44 905.64 kg = 99 000 lb; the loader already converts).

### Measurement
- Reference: the design-session values of `2.10-calibration.md` (prototype scripts, same
  disciplines).
- Comparison key: knob name; target/check name.
- Conditions that must match: `config/reference` at the base commit; M* from block 0 (1.2450),
  not the provisional 1.219.
- Near-limit rule: a gated chart residual above 2.5 % in absolute value is listed in the PR.
- Premises: (1) the two FCOM edges are thrust-limited in the model: `buffet_margin_ratio` > 1 at
  (64 t, FL390) and (72 t, FL370) — `check:` P2 test; `if violated:` block (open decision on the
  datum). (2) each block's root is bracketed (M* in [1.15, 1.40], k_cd0 in [0.80, 1.60],
  v2_factor in [1.13, 1.37]) — `check:` P1–P4 tests; `if violated:` block. (3) the k_cd0 edge
  estimates agree within 5 % and the k_tsfc estimates within 2 % (design session: ±1.6 %, ±0.3 %)
  — `check:` P2; `if violated:` report-only (it says the FCOM table and the model disagree in
  shape). (4) all 282 grid points converge with the calibrated knobs (#29 converged with M* 1.219
  and k_cd0 1; the calibrated M* is higher, so less wave drag) — `check:` P5; `if violated:` block.
- Recalibration: none — because this is the first calibration.
- Comparable subsets: None.
- Gate: G2 = `gate_g2_failures(result.fit_residuals | result.validation) == ()` (±3 %; design
  session: max 1.86 %) and 282/282 grid points converged · Noise band: chart reading ±10 NM
  (0.3–0.6 %) · if not met: PR with the per-point table, no tuning of knobs to reach it.
- Generalisation: the 73.5 t points are the hold-out (not in any fit); reported validations are
  not gated.
- Excluded from the gate: Lido, ceiling at point A, field at 2–8 kft, V_app: reported in the
  PR's *Measurement* table.

## Files
- Create: `src/mdo/aircraft/calibration.py` — everything under `# src/mdo/aircraft/calibration.py`
- Create: `config/calibration/ceo.yaml` — written by `write_calibration` in P5
- Modify: `src/mdo/aircraft/propulsion/discipline.py` — `k_tsfc`
- Modify: `src/mdo/aircraft/weights.py` — public `CertificateWeights`, `certificate=`
- Modify: `src/mdo/aircraft/model.py` — `ModelKnobs.k_tsfc`, `build_aircraft(weights=...)`, docstring of `ModelKnobs` (defaults stay provisional; calibrated values via `load_knobs`)
- Modify: `docs/knowledge/spec/2.10-calibration.md` — *Results of #30* section (table of knobs, estimates, residuals, κ, singular values) after *Design-session results*
- Modify: `docs/knowledge/spec/2.10-model.md` — *Open*: points to `load_knobs`
- Modify: `SPECIFICATIONS.md` — §2.10 *Source and status*: built in #30 with the knob values
- Modify: `STRATEGY.md` — row #30: step spec link
- Tests: `tests/aircraft/test_calibration.py` (new); `tests/aircraft/propulsion/test_discipline.py`, `tests/aircraft/test_weights.py`, `tests/aircraft/test_model.py` (new test functions only)
- Must not change: existing test functions of every test file; `src/mdo/aircraft/{aero,mission.py,performance.py,geometry.py,constraints.py}`; `config/reference/`; `src/mdo/core/`

## Plan steps

### P1 — k_tsfc, certificate weights, chart weights and ranges (tracer)
- **What:** `PropulsionDiscipline(k_tsfc)`, `CertificateWeights`/`certificate=`, `ModelKnobs.k_tsfc`, `build_aircraft(weights=)`; `CHARTS`, `FENCE_CHARTS`, `ChartWeights`, `chart_weights`, `chart_range_m`, `chart_apparent_k_m`, `sharklet_ratio`, `m_star_for_mdd`.
- **Acceptance criterion:** TSFC output scales exactly with `k_tsfc` (1e-12) and the other outputs do not change; `certificate` overrides MTOW/MZFW/MLW and is rejected in the remodelled mode, `weights=` likewise in `build_aircraft`; chart weights equal the *Data contracts* values (1e-6 kg); `sharklet_ratio()` = 1.0465 ± 0.0005 with its two terms 1.0489 and 1.0440 ± 0.0005; `m_star_for_mdd()` returns M* with `drag_divergence_mach(...)` = 0.82 within 1e-10; `chart_range_m("ceo", 78.0, "A", ModelKnobs())` converges.
- **Tests:** `tests/aircraft/propulsion/test_discipline.py::test_k_tsfc_scales_tsfc_only`, `::test_k_tsfc_rejects_non_positive`; `tests/aircraft/test_weights.py::test_certificate_override`; `tests/aircraft/test_model.py::test_build_with_chart_weights`; `tests/aircraft/test_calibration.py::test_chart_weights`, `::test_chart_apparent_k_independent`, `::test_sharklet_ratio`, `::test_m_star_for_mdd`, `::test_chart_range_runs`
- **Still failing after this step (owned by later steps):** `test_calibration.py::test_off_point_*`, `::test_block_*`, `::test_calibrate_*`, `::test_gate_*`, `::test_written_calibration_*`, `::test_grid_calibrated` (P2–P5)

### P2 — Off-point evaluation; blocks 0–2 (M*, k_cd0, k_tsfc)
- **What:** `OffPoint`, `cruise_off_point`, the bisection helper, blocks 0–2 inside a `calibrate` skeleton that already returns a `CalibrationResult` with these knobs (other knobs at `ModelKnobs()` defaults until P3/P4).
- **Acceptance criterion:** `cruise_off_point` at the ceo point-A state reproduces the fixed-mode outputs at that point (A320 TOC weight, FL350, M 0.78: L/D, TSFC, thrust ceiling ratio within 1e-9); FF per engine = W g0 TSFC drag_factor/(2 L/D) (1e-12); with the calibrated k_cd0 the ceiling ratio is 1 at both edge midpoints within each edge's own estimate (1e-8) and the mean is between them; premises 1 and 3 checked; the k_tsfc estimates reproduce each FCOM fuel flow exactly (1e-10).
- **Tests:** `test_calibration.py::test_off_point_matches_mda`, `::test_off_point_fuel_flow_formula`, `::test_off_point_edges_thrust_limited`, `::test_block_edges`, `::test_block_fuel_flow`
- **Still failing after this step (owned by later steps):** `::test_block_short_segments`, `::test_block_field_*`, `::test_calibrate_*`, `::test_gate_*`, `::test_written_calibration_*`, `::test_grid_calibrated` (P3–P5)

### P3 — Block 3 (k_short_segments) and the chart validations
- **What:** golden-section helper, block 3, `w_rest_kg` from the chart OEW, the chart residuals (fit and hold-out), `gate_g2_failures`, `CHART_TARGETS_G2`.
- **Acceptance criterion:** the golden-section minimum is a minimum (the objective at ±1e-4 is not lower); residuals of ceo 78 t A, B, C and 73.5 t A, B computed at the chart weights; `gate_g2_failures` returns the names of the altered targets for the negative controls of *Validation*.
- **Tests:** `test_calibration.py::test_block_short_segments`, `::test_w_rest_from_chart`, `::test_gate_g2_negative_controls`
- **Still failing after this step (owned by later steps):** `::test_block_field_*`, `::test_calibrate_*`, `::test_written_calibration_*`, `::test_grid_calibrated` (P4–P5)

### P4 — Block 4 (field), reported validations, Jacobian
- **What:** `second_segment_gradient`, block 4a–4c, the validation checks (Lido, ceiling at A, FCOM 76 t FL350, field at altitude, V_app), the Jacobian with its SVD; `calibrate` complete.
- **Acceptance criterion:** k_takeoff and k_landing satisfy the closed-form normal equation (1e-12); the second-segment gradient at 83.7 t equals 0.024 within 1e-9 at the returned `v2_factor`; `second_segment_gradient` raises `ValueError` at `v2_factor` 1.40; Jacobian shape (len(fit targets), 7), column of `k_takeoff` non-zero only in the `takeoff_sl_*` rows (block structure: zero within 1e-9), singular values sorted, `condition_number` = first/last; every name listed in *Interfaces* is present in `fit_residuals` or `validation`.
- **Tests:** `test_calibration.py::test_second_segment_gradient`, `::test_block_field_takeoff`, `::test_block_field_landing`, `::test_block_field_v2`, `::test_calibrate_names`, `::test_calibrate_jacobian_structure`
- **Still failing after this step (owned by later steps):** `::test_written_calibration_*`, `::test_grid_calibrated`, `::test_calibrate_gate_g2` (P5)

### P5 — ceo.yaml, gate G2, documents
- **What:** `write_calibration`, `load_knobs`, the committed `config/calibration/ceo.yaml` (from `calibrate()` at the step's commit), the grid re-run with `load_knobs()`, documents of *Files*.
- **Acceptance criterion:** `load_knobs()` equals `calibrate().knobs` (1e-9 relative per field); the file has every key of the format; `gate_g2` true and printed per point; 282/282 remodelled-neo grid MDAs converge (Gauss–Seidel, tol 1e-8, max_iter 100) with `load_knobs()`, histogram printed; strict Sphinx build passes.
- **Tests:** `test_calibration.py::test_written_calibration_matches`, `::test_written_calibration_format`, `::test_load_knobs_errors`, `::test_calibrate_gate_g2`, `::test_grid_calibrated`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- One knob per datum in the order of `2.10-calibration.md` (blocks 0–4), each block 1-D (bisection, closed form or golden section) — because the joint fit is not identifiable (κ 21 094) and a block-triangular Jacobian keeps every knob tied to its own data. (AH, #28 options 3a, 7a)
- Chart points at the chart weights through `build_aircraft(weights=...)`; `w_rest` from the 78 t chart OEW — because Airbus draws each chart at its own MZFW variant. (AH, #28 option 1a)
- 73.5 t chart = hold-out, gated at ±3 % like the fit points. (AH, #28 option 2a)
- `k_reserve` stays 1.0. (AH, #28 option 3a)
- r_s from the Airbus fence/sharklet charts multiplies the drag of the FCOM (fence) points only. (AH, #28 option 7a)
- `ModelKnobs()` defaults stay the provisional #29 values (frozen tests of #29 check them); calibrated knobs come from `load_knobs()` — because changing defaults would change committed tests. (AH)
- `k_tsfc` lives in `PropulsionDiscipline` and multiplies only the cruise TSFC — because it is the installation of the engine; hold and every TSFC consumer read that output. (AH)
- `ceo.yaml` read with `yaml.safe_load` — because knob names carry no unit suffix and `config/calibration/` is not reference data; it still carries `source`, `commit`, `read_on` (SPECIFICATIONS §4). (AH)
- Field residuals: take-off as weight (what the constraint limits), landing as length. (AH)
- Free: private helper names and split; caching of loaded YAML; whether the Jacobian reuses MDA objects.
- `calibrate()` runs once per test session in a module-scoped fixture of `tests/aircraft/test_calibration.py`, shared by every `test_calibrate_*` and `test_written_calibration_*` test — because one run takes 3–6 min and the CI job stops at 15 min (`.github/workflows/ci.yml`). (AH, preflight)

## Out of scope
- Neo prediction, K ratio, OEW of the neo, Lido neo — #32.
- Gain decomposition and figures — #33.
- Changing `ModelKnobs` defaults, any discipline other than propulsion/weights, `config/reference/` — forbidden.
- M_DD law for question 3 (Torenbeek vs Korn) — #39.
- A study script or figures for the calibration (the report is `ceo.yaml` + the PR table).

## Validation
- `sharklet_ratio`: 1.0489 (78 t), 1.0440 (73.5 t), mean 1.0465 ± 0.0005 — hand value of the design session from the Airbus AC charts (eq. 38 at the chart weights; AH-agent script).
- `m_star_for_mdd`: 1.24495 ± 1e-5 — design session (bisection of eq. 7-38, Ciornei 0.82 at C_L 0.46).
- `chart_apparent_k_m` independent oracle: Airbus 73.5 t chart, ceo: (3 128 − 1 738) NM / ln(60 915.935 / 54 495.935) = 12 481 ± 1 NM; neo 73.5 t: 15 001 ± 1 NM (hand values of the design session).
- Off-point consistency: `cruise_off_point` at the TOC weight and cruise point of the fixed ceo A equals the MDA outputs (1e-9) — limit case.
- Design-session knob values (expected within ±2 %, not asserted beyond the premises): k_cd0 1.1032 (edges 1.1214, 1.0851), k_tsfc 1.1449 (1.1420–1.1486), k_short_segments 0.1386, k_takeoff 0.2060, v2_factor 1.2130, k_landing 0.7567; ceo 78 t −0.38/−0.72/+1.58 %, 73.5 t +1.86/+0.28 %.
- Negative controls (`gate_g2_failures`): residuals with `chart_ceo_78_C` set to +0.031 → `("chart_ceo_78_C",)`; with `chart_ceo_73.5_A` set to −0.05 → `("chart_ceo_73.5_A",)`; with all at 0 → `()`; a dict without `chart_ceo_73.5_B` → `KeyError`.
- Golden section and bisection: unit oracle `(x − 0.3)²` on [0, 1] → 0.3 ± 1e-8; root of `x² − 2` on [1, 2] → √2 ± 1e-10.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none (calibrate ≈ 3–6 min, grid ≈ 20 s)

## Progress
- P1: done
- P2: done
- P3: done
- P4: done
- P5: done
