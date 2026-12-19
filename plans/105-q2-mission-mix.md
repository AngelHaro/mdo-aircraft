# 105 — Question 2 on the stage-length mix: weighted trip fuel, ceiling on the typical missions

Implementation: S7 · Issue: #105 · Branch: created by the queue
Type: measurement
Smoke: None.
Status: done

## Goal
Question 2 as a manufacturer would pose it: the rubber engine of #36 (BPR and TOC thrust free,
LEAP-1A26 technology) minimises the trip fuel averaged over the stage-length distribution of the
A320 class, not the fuel of one route. The engine must meet the ceiling requirement on every flight
up to 1 500 NM (93 % of departures), checked on a requirement mission at that edge, and keep the
design range of the neo (AC point A at MTOW). This step adds the reusable mission-set discipline (`mission_set.py`; question 3, #39,
reuses it), the mix problem (`question2_mix.py`), the study `studies/q2_mission_mix/`, its committed
results with gate G4, and the contract text. JFK–DEN (#36) stays committed as a sensitivity. #106
(question 1 on the same mix) reads `stage_length_distribution.yaml` and `load_mission_mix`.

## Done when
`python studies/q2_mission_mix/run.py` writes the four result files of its `study.yaml` and
prints `Gate G4: met`; the committed `results/q2_mission_mix/*.json` equal a fresh run (commit
apart) at 1e-6; the full suite is green.

## Context to read
- `docs/knowledge/spec/2.11-question2.md` (whole: formulation, constraints, multipliers, gate G4,
  Results of #36, Findings)
- `docs/knowledge/spec/2.2-mdo-core.md` §Drivers and result; `src/mdo/core/discipline.py`
  (`Discipline`); `src/mdo/core/variables.py` (`Variable`); `src/mdo/core/problem.py`
  (`Problem`, `DesignVariable`, `Objective`, `Constraint`, `row_labels`); `src/mdo/core/drivers.py`
  (`MDF`, `DriverOptions`, `multistart`; `run` records an `MDANotConverged` as a failed result);
  `src/mdo/core/mda.py` (`GaussSeidel`)
- `src/mdo/aircraft/model.py` (`build_aircraft`, `solve_aircraft`, `toc_thrust_n`,
  `DESIGN_VARIABLES`)
- `src/mdo/aircraft/constraints.py` (`constraints`, `CONSTRAINT_SPECS`)
- `src/mdo/aircraft/question2.py` (whole: reused names below; this step does not change it)
- `src/mdo/aircraft/question1.py` lines 355–380 (`Mission`, `_route_mission`,
  `decomposition_mission`)
- `config/reference/a320_design_data.yaml` §`lido_flight_plans`; `config/reference/a320_airbus_ac.yaml`
  §`payload_range`
- `studies/q2_bpr/run.py`, `studies/q2_bpr/study.yaml`, `tests/studies/test_q2_run.py` (pattern of
  run.py, JSON writing, provenance, reproducibility test; after #104: one study run per session)
- `docs/blueprint/blueprint.md#decisions-taken` (decision 23, lines 810–817);
  `SPECIFICATIONS.md#objective` (question 2 bullet, lines 27–31); `SPECIFICATIONS.md#studies`
  (lines 415–430); `STRATEGY.md` §S6 and §S7

## Interfaces
```python
# src/mdo/aircraft/mission_set.py
REFERENCE_FILE: str = "stage_length_distribution.yaml"


@dataclass(frozen=True)
class MixMission:
    """One representative mission of the stage-length mix. SI units."""

    name: str  # "0-600", "600-900", "900-1400", "1400-1500", "1500+"
    range_m: float
    payload_kg: float
    weight: float  # fraction of departures; the weights of a mix sum to 1


@dataclass(frozen=True)
class MissionMix:
    """The missions of the objective, the requirement mission of the ceiling (the edge of the
    coverage, Lido payload) and the design-range mission (AC neo point A, MTOW 79 t). SI."""

    missions: tuple[MixMission, ...]
    requirement_payload_kg: float
    requirement_range_m: float
    design_payload_kg: float
    design_range_m: float


def load_mission_mix(
    reference_dir: str | os.PathLike[str] = "config/reference",
    tail_range_nm: float | None = None,
    ceiling_coverage_nm: float | None = None,
) -> MissionMix:
    """Representative missions of stage_length_distribution.yaml.

    None takes the YAML value (tail: the ESAD of its Lido route; coverage: 1500 NM). The
    requirement mission has range ceiling_coverage_nm and the payload of the mix.
    Raises ValueError: a group of zero weight, cumulative percentages not non-decreasing or not
    ending at 100, bins not contiguous, tail_range_nm <= 1500, ceiling_coverage_nm not finite,
    <= 0 or above the open bin's range.
    """


class MissionSet(Discipline):
    """Solve the aircraft on every mission of a mix, the requirement mission and the
    design-range mission.

    One coupled problem per mission (n + 2), built once in __init__ with build_aircraft(variant, "fixed",
    "design", design_payload_kg=..., design_range_m=..., design_variables=("bpr",),
    thrust_toc_bounds_n=thrust_toc_bounds_n, knobs=knobs, reference_dir=reference_dir) and no
    constraints; compute() runs solve_aircraft(sub, x, tol=inner_tol, max_iter=inner_max_iter) on
    each and lets any exception of solve_aircraft (MDANotConverged, ValueError of an unreachable
    mission) propagate unchanged. Inputs: bpr (1), thrust_toc_n (N), refs those of the
    sub-problems' variables.
    """

    def __init__(
        self,
        mix: MissionMix,
        knobs: ModelKnobs,
        thrust_toc_bounds_n: tuple[float, float],
        reference_dir: str | os.PathLike[str] = "config/reference",
        variant: Variant = "neo",
        inner_tol: float = 1e-8,
        inner_max_iter: int = 100,
        name: str | None = None,
    ) -> None: ...


SHARED_OUTPUTS: tuple[str, ...] = (
    "fpr_cruise", "tsfc_cruise_kg_ns", "fan_diameter_m", "nacelle_clearance_m",
    "propulsion_weight_kg", "oew_kg", "thrust_takeoff_static_n", "thrust_max_climb_cruise_n",
    "gradient_second_segment", "gradient_approach_climb", "gradient_landing_climb",
    "takeoff_field_length_m", "landing_field_length_m", "approach_speed_mps",
)  # mission-independent at a given (bpr, thrust): taken from the design-range sub-problem
PER_MISSION_OUTPUTS: tuple[str, ...] = (
    "trip_fuel_kg", "thrust_ceiling_ratio", "buffet_margin_ratio", "fuel_volume_ratio",
    "landing_weight_ratio", "lift_to_drag", "takeoff_weight_kg",
)  # each output "<name>_missions", shape (n_missions,), in mix order
```
(`ruff format` reflows the two tuples; write them formatted.)

Outputs of `MissionSet` (units and `ref` copied from the sub-problems' variable of the same base
name unless stated):

| Output | Shape | Value |
|---|---|---|
| `weighted_trip_fuel_kg` | () | Σᵢ weightᵢ · trip_fuel_kgᵢ; unit kg, ref 5.0e3 |
| `<name>_missions` for each of `PER_MISSION_OUTPUTS` | (n,) | the output of each mission's sub-problem |
| `thrust_ceiling_ratio_requirement` | () | `thrust_ceiling_ratio` of the requirement sub-problem; unit 1, ref 1.0 |
| `design_range_tow_ratio` | () | `takeoff_weight_kg / mtow_kg` of the design-range sub-problem; unit 1, ref 1.0 |
| each of `SHARED_OUTPUTS` | () | from the design-range sub-problem |

```python
# src/mdo/aircraft/question2_mix.py
MIX_BPR_BOUNDS: tuple[float, float] = (5.7, 15.0)
"""Upper bound: model FPR 1.40 at BPR 15, the lowest direct-drive FPR of Guynn et al. 2013
(AIAA 2013-4330) p. 7; a validity limit of the model, not a design limit."""
MIX_OBJECTIVE_REF_KG: float = 5.0e3
SWEEP_BPRS_MIX: tuple[float, ...] = tuple(9.0 + 0.25 * i for i in range(17))  # 9.0 ... 13.0
SHARED_CONSTRAINTS: tuple[str, ...] = (
    "second_segment", "approach_climb", "landing_climb", "takeoff_field_length",
    "nacelle_clearance",
)
REQUIREMENT_LABEL: str = "thrust_ceiling_ratio_requirement:lower"


def mix_problem(
    knobs: ModelKnobs,
    mix: MissionMix,
    h_min_m: float = H_MIN_BASE_M,
    bpr: float | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Problem:
    """Question 2 on the mix. One discipline, MissionSet. Objective weighted_trip_fuel_kg (min,
    ref MIX_OBJECTIVE_REF_KG). Design variables: bpr in MIX_BPR_BOUNDS (initial NEO_BPR) unless
    bpr is given (then a parameter), and thrust_toc_n in THRUST_TOC_BOUNDS x toc_thrust_n
    ("leap_1a26") (initial the LEAP thrust); ref None for both. Constraints, in this order:
    constraints(SHARED_CONSTRAINTS, {"takeoff_field_length": takeoff_field_length_limit_m(knobs),
    "nacelle_clearance": h_min_m}) (without nacelle_clearance when bpr is given);
    thrust_ceiling_ratio_requirement >= 1 (ref 1); buffet_margin_ratio_missions >= 1 (ref 1);
    fuel_volume_ratio_missions <= 1 (ref 1); landing_weight_ratio_missions <= 1 (ref 1);
    design_range_tow_ratio <= 1 (ref 1). Raises ValueError: h_min_m not finite or <= 0 (bpr None),
    bpr outside MIX_BPR_BOUNDS."""


def mix_point_from_result(result: OptResult, problem: Problem, h_min_m: float) -> Q2Point:
    """Q2Point of a run of mix_problem. trip_fuel_kg = weighted_trip_fuel_kg. outputs: every
    SHARED_OUTPUTS name, design_range_tow_ratio and weighted_trip_fuel_kg, and every element of the
    vector outputs as "<name>[<i>]" (floats). sensitivities: as question2._sensitivity, with the
    element index stripped from the label to find the constraint's ref."""


def resolve_mix(
    knobs: ModelKnobs,
    mix: MissionMix,
    h_min_m: float,
    x0: Mapping[str, float],
    fd_step: float,
    bpr: float | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Q2Point: ...  # one MDF run of mix_problem from x0; MDANotConverged at x0 propagates


def optimise_mix(
    knobs: ModelKnobs,
    mix: MissionMix,
    h_min_m: float = H_MIN_BASE_M,
    n_starts: int = N_STARTS,
    seed: int = SEED,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Q2Run: ...  # as question2.optimise; best by question2.best_start; ValueError if none converged


def neo_reference_mix(
    knobs: ModelKnobs,
    mix: MissionMix,
    fd_step: float,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> NeoReference: ...  # as_built: plain MDA at (NEO_BPR, LEAP thrust); required: thrust
#   optimised at BPR NEO_BPR with the clearance at H_MIN_BASE_M (as question2.neo_reference)


def clearance_sweep_mix(
    knobs: ModelKnobs,
    mix: MissionMix,
    base: Q2Run,
    h_values: Sequence[float] = H_MIN_SWEEP_M,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> tuple[Q2Point, ...]: ...  # from base.best and base.fd_step


def bpr_sweep_mix(
    knobs: ModelKnobs,
    mix: MissionMix,
    fd_step: float,
    bprs: Sequence[float] = SWEEP_BPRS_MIX,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> tuple[Q2Point, ...]: ...  # thrust alone optimised; clearance reported; MDA failure at x0
#   recorded as question2 does (converged False, nan numbers, message = the error)
```
Reused from `mdo.aircraft.question2` unchanged: `Q2Point`, `Q2Run`, `NeoReference`,
`EnvelopeCheck`, `best_start`, `envelope_checks`, `gate_g4_failures`, `takeoff_field_length_limit_m`,
`H_MIN_BASE_M`, `H_MIN_SWEEP_M`, `THRUST_TOC_BOUNDS`, `NEO_BPR`, `N_STARTS`, `SEED`,
`CLEARANCE_LABEL`. `gate_g4_failures` reads `run.best.outputs["fpr_cruise"]` (a shared output) and
`trip_fuel_kg` (here the weighted fuel): its criteria apply unchanged.

Traps:
- `question2._sensitivity` splits `label.rsplit(":", 1)` and looks the name up in
  `problem.constraints`; an element label of a vector constraint (e.g.
  `buffet_margin_ratio_missions[4]:lower`) must have `[4]` stripped first (core labels:
  `Problem.row_labels`).
- The BPR bounds of the mix are `MIX_BPR_BOUNDS`, not the class-B box of `a320_identity.yaml`
  (5.7–12.0): do not change the YAML (it would change #36's committed results). `solve_aircraft`
  takes a BPR above 12 without complaint (checked: plain MDA at BPR 15.0 converges, FPR 1.40197).
- Expected outcome is a strict vertex (two active constraints, two variables): the KKT residual is
  near zero by construction (2.11-question2.md, *Gate G4*); the SLSQP multiplier cross-check and
  the envelope check are what test it.

### Data contracts
`config/reference/stage_length_distribution.yaml` (new; every number below is read from the
source, nothing derived is stored):

```yaml
# Stage-length distribution of the A320 class for question 2 on a mission mix (#105).
stage_length_distribution:
  source:
    document: "Hornung, M., Aircraft Design Advanced, Lecture 2: Hybrid Electric Aircraft, Part 1, TUM, AY 2026, slide 35 'Market demand analysis: Mission range' (based on ACI 2009 forecast and OAG 2010 data)"
    read_on: 2026-12-19
    locator: "slide 35, cumulative bars 'Stage length for 180-200 seat A/C'"
  status: verified
  aircraft_class: "180-200 seats (the A320 has 150-180: a declared caveat)"
  bins_nm: [[1, 50], [51, 100], [101, 150], [151, 200], [201, 250], [251, 300], [301, 350], [351, 400], [401, 450], [451, 500], [501, 550], [551, 600], [601, 650], [651, 700], [701, 750], [751, 800], [801, 850], [851, 900], [901, 950], [951, 1000], [1001, 1050], [1051, 1100], [1101, 1150], [1151, 1200], [1201, 1250], [1251, 1300], [1301, 1350], [1351, 1400], [1401, 1450], [1451, 1500]]
  cumulative_pct: [0, 1, 3, 8, 16, 24, 30, 38, 43, 49, 54, 59, 63, 68, 71, 75, 77, 79, 81, 83, 84, 85, 87, 87, 89, 90, 91, 92, 92, 93]
  open_bin: {lower_nm: 1501, cumulative_pct: 100}   # "1500+"
groups:
  upper_edges_nm: [600, 900, 1400, 1500]   # closed groups; the open bin is the last group
  names: ["0-600", "600-900", "900-1400", "1400-1500", "1500+"]
  open_bin_route: JFK-LAX                  # its range: Lido ESAD of a320_design_data.yaml (A320-214 row)
  open_bin_sensitivity_nm: [1750, 3000]
payload_route: JFK-DEN                     # payload of every mission: Lido A320-214 row, as question 1
ceiling_coverage_nm: 1500                  # the ceiling is required on every flight up to here (93 %)
design_range_mission: {variant: neo, mtow: mtow_79000, point: A}   # a320_airbus_ac.yaml payload_range
```

- Weight of a group = (cumulative % at its last bin − at the previous group's last bin) / 100,
  with integer arithmetic before the division; representative range = weight-averaged midpoint
  `(lower + upper) / 2` of its bins. A bin belongs to the group whose upper edge is ≥ its upper
  bound. Checked in the design session: weights 0.59, 0.20, 0.13, 0.01, 0.07 (sum 1); ranges
  350.07627118644064, 728.0, 1121.6538461538462, 1475.5 NM; the open bin 2 397 NM (Lido A320-214
  JFK-LAX ESAD; the A320-251N row says 2 398).
- Payload: `lido_flight_plans.a320_214.payload_lb` of JFK-DEN, 35 343 lb × 0.45359237 =
  16 031.31513291 kg (`decomposition_mission().payload_kg`).
- Requirement mission: range `ceiling_coverage_nm` (1 500 NM = 2 778 000 m), the Lido payload.
- Design-range mission: `payload_range.neo.mtow_79000.A`: 19.28 t, 2 450 NM → 19 280 kg,
  4 537 400 m.
- "Every output in `SHARED_OUTPUTS` is mission-independent at a given (bpr, thrust)": checked in
  the design session with `solve_aircraft` at (11.0, LEAP thrust) on 349.6 NM and 2 398 NM: the 14
  names agree to 1e-12 relative; the outputs that differ are exactly the 7 of
  `PER_MISSION_OUTPUTS` plus intermediate ones (cl, cd, block time, weights). Kept as an invariant
  test (P1).
- Documented states: `MissionDiscipline` raises `ValueError` for an unreachable mission
  (`mission.py`, class docstring); `solve_aircraft` raises `MDANotConverged`. `MissionSet` lets
  both propagate; `MDF.run` records an `MDANotConverged` after the start point as a failed result,
  and `resolve_mix` lets one at `x0` propagate (as `question2.resolve`).

### Run
- Command (as in COMMANDS.md): `PY studies/q2_mission_mix/run.py`
- Duration: expected 10 min, maximum 30 min (design-session prototype: 3 starts in 29 s with the
  step study; full run = 10 starts, 13 clearance points, 17 BPR points, 4 sensitivity multistarts of
  10 starts, 2 neo points).
- Mini-run first (P3, before the full run): `--only optimum --n-starts 2` plus the clearance points
  0.50–0.53 m; it must show the base active set and at least one envelope check.
- Mini-run command: `PY studies/q2_mission_mix/run.py --only optimum --n-starts 2 --out <scratch dir>`; it runs the whole 13-point clearance sweep (there is no option to restrict it, ~2 min); the points 0.50–0.53 m are the ones read for the base active set and the envelope check.
- Gate: G4 as `gate_g4_failures` (below) · Fallback: PR with the failure breakdown; no tuning.
- Committed: `results/q2_mission_mix/optimum.json`, `clearance_sweep.json`, `bpr_sweep.json`,
  `sensitivities.json`, `bpr_trade.png` · Data facts accepted without blocking: any that does not
  change the gate (e.g. a different active set in a sensitivity case, the tail's ceiling ratio).

### Measurement
- Reference: design-session prototype (throw-away `MissionSet` on `main` at c0fe7d3, 19 Dec 2026,
  with the requirement mission; the prototype code is not committed, so the reference is its numbers in *Validation*); the new results are compared
  with it per case.
- Baseline: None. (No earlier committed result of this artifact; `results/q2_bpr` (#36) is the single-route problem, kept as a sensitivity, not a baseline.)
- Comparison key: case name — `best`, `neo_as_built`, `neo_required`, each `h_min_m` of the
  clearance sweep, each `bpr` of the BPR sweep, each key of `sensitivities.json`.
- Conditions that must match: clean tree (the `commit` field is 40 characters), committed from the
  Windows `.venv`, CI on Linux reproduces at 1e-6 (as `results/q2_bpr`, measured equal on 19 Dec 2026).
- Calibration: None.
- Re-run rule: None. (Duration is a premise, not a criterion.)
- Near-limit rule: none (no time limit in the gate).
- Premises:
  1. The base optimum has the clearance inactive and becomes clearance-active inside the sweep with
     ≥ 3 envelope checks. `check:` the P3 mini-run. `if violated:` report-only — the full run of P4 still runs and its results are committed (the gate then fails
     `envelope_points`; PR with the breakdown).
  2. `SHARED_OUTPUTS` are mission-independent. `check:` P1 invariant test. `if violated:` block (the
     contract of `MissionSet` is wrong).
  3. The full run takes < 30 min. `check:` P3 timing of the mini-run × the case count. `if
     violated:` continue.
- Recalibration: none — because the model and its knobs are frozen since G4.
- Comparable subsets: None.
- Gate: `gate_g4_failures(run, envelope_checks(sweep)) == []` on the base problem (10 starts converged
  with KKT ≤ 1e-6 and no multiplier warning, objective spread ≤ 0.5 %, BPR spread ≤ 0.01, ≥ 3 envelope
  checks within 1 %, FPR in [1.45, 1.65]) · Noise band: None. · if not met: PR with the failure
  breakdown, no tuning to reach it.
- Generalisation: None.
- Excluded from the gate: the sensitivity cases and the BPR sweep (reported); `bpr:ub` (15.0) at the
  best point is reported as `bpr_validity_limit_active`, not a gate item.

## Files
- Create: `config/reference/stage_length_distribution.yaml` — the distribution (content above)
- Create: `src/mdo/aircraft/mission_set.py` — `MixMission`, `MissionMix`, `load_mission_mix`,
  `MissionSet`
- Create: `src/mdo/aircraft/question2_mix.py` — the mix problem and its runs
- Create: `studies/q2_mission_mix/run.py`, `studies/q2_mission_mix/study.yaml` — the study
- Create: `results/q2_mission_mix/optimum.json`, `clearance_sweep.json`, `bpr_sweep.json`,
  `sensitivities.json`, `bpr_trade.png` — committed results
- Modify: `docs/knowledge/spec/2.11-question2.md` — new section `## Mission mix (#105)`
- Modify: `SPECIFICATIONS.md` — question 2 bullet (lines 27–31) and the studies contract (lines
  424–430)
- Modify: `docs/blueprint/blueprint.md` — new decision 24 after decision 23
- Modify: `STRATEGY.md` — rows for #104 and #105 in §S7, #106 in §S6
- Tests: `tests/aircraft/test_mission_set.py`, `tests/aircraft/test_question2_mix.py`,
  `tests/studies/test_q2_mix_run.py`
- Must not change: `src/mdo/aircraft/question2.py`, `src/mdo/aircraft/model.py`,
  `config/reference/a320_identity.yaml`, `config/calibration/`, `studies/q2_bpr/`,
  `results/q2_bpr/` — #36 stays as committed (freeze from G4)

## Plan steps

### P1 — Mission mix and `MissionSet` (tracer bullet: mix → MDAs → weighted fuel)
- **What:** the YAML, `load_mission_mix` and `MissionSet` as in *Interfaces*. `load_mission_mix`
  with `tail_range_nm` replaces the open bin's range; with `ceiling_coverage_nm` sets the
  requirement mission's range. `MissionSet.compute` returns the outputs of the table.
- **Acceptance criterion:** the loaded mix equals the *Data contracts* values; at (11.0, LEAP
  thrust) `weighted_trip_fuel_kg` equals Σ wᵢ · trip of an independently built
  `build_aircraft("neo", "fixed", "design", ...)` per mission within 1e-12 relative; the 14 shared
  outputs agree across the seven sub-problems within 1e-12; `thrust_ceiling_ratio_requirement`
  equals the ratio of an independent solve at the coverage edge within 1e-12.
- **Tests:** `tests/aircraft/test_mission_set.py::test_load_mission_mix_values`,
  `::test_weights_sum_to_one`, `::test_tail_and_coverage_overrides`,
  `::test_bad_distribution_raises` (zero-weight group, decreasing cumulative %, tail ≤ 1500 NM,
  coverage ≤ 0, not finite or above the open bin), `::test_weighted_fuel_matches_independent_solves`,
  `::test_shared_outputs_are_mission_independent`, `::test_requirement_mission`,
  `::test_unreachable_mission_propagates` (a mission of 1e8 m raises the same exception type as
  `solve_aircraft` on that sub-problem alone)
- **Still failing after this step (owned by later steps):** `tests/aircraft/test_question2_mix.py`
  (P2), `tests/studies/test_q2_mix_run.py` (P3, P4)

### P2 — The mix problem, its runs and the single-mission oracle
- **What:** `question2_mix.py` as in *Interfaces*. `mix_problem` with `bpr` given has no
  clearance constraint and `bpr` as a parameter. The ceiling has exactly one row,
  `thrust_ceiling_ratio_requirement:lower`; no mission of the objective has a ceiling row.
- **Acceptance criterion:** a mix of one mission (JFK–DEN: `decomposition_mission()` range and
  payload, weight 1; requirement mission the same JFK–DEN; design-range mission as the YAML),
  built directly as a `MissionMix`, reproduces #36:
  `resolve_mix` from #36's best point with `fd_step` 1e-5 gives BPR 10.790117 ± 1e-3 and trip fuel
  7 380.35192 kg ± 1e-6 relative (`results/q2_bpr/optimum.json` `best`); sensitivities of element
  labels are finite and positive for a lower limit that is active.
- **Tests:** `tests/aircraft/test_question2_mix.py::test_single_mission_reproduces_q2`,
  `::test_single_ceiling_row`, `::test_fixed_bpr_problem`, `::test_bpr_bounds_validity`,
  `::test_element_label_sensitivity`, `::test_bad_arguments_raise`,
  `::test_neo_as_built_cross_path` (`neo_reference_mix(...).as_built`, *Validation*)
- **Still failing after this step (owned by later steps):** `tests/studies/test_q2_mix_run.py` (P3,
  P4)

### P3 — Study: optimum, neo references, clearance sweep and gate (mini-run, then the part)
- **What:** `studies/q2_mission_mix/run.py [--out DIR] [--only {optimum,bpr,sensitivities,all}]
  [--n-starts N]` (default 10) and `study.yaml` (reference_dir, calibration, neo_calibration,
  outputs as `q2_bpr/study.yaml`). `optimum.json` keys: `commit`, `config_hash`, `knobs`, `mix`
  (missions and design-range mission), `takeoff_field_length_limit_m`, `h_min_m`, `bpr_bounds`,
  `fd_step`, `starts`, `best`, `neo_as_built`, `neo_required`, `gain_vs_neo_required_points`,
  `tail_ceiling_ratio` (`best.outputs["thrust_ceiling_ratio_missions[4]"]`),
  `bpr_validity_limit_active` (`"bpr:ub" in best.active`), `clearance_at_best_m`,
  `clearance_kg_per_cm`, `clearance_points_per_cm`, `gate_g4_failures`, `gate_g4_met`.
  `clearance_sweep.json`: `commit`, `config_hash`, `points`, `envelope_checks`. Prints
  `Gate G4: met` or `Gate G4: not met (<failures>)`. JSON written as `q2_bpr/run.py` does (sorted
  keys, indent 2, non-finite as null).
- **Acceptance criterion:** the mini-run of *Run* shows the base active set of *Validation*; the
  `--only optimum` part writes the two files with the gate met.
- **Tests:** `tests/studies/test_q2_mix_run.py::test_optimum_outputs`,
  `::test_gate_verdict` (gate failures stubbed, as in `test_q2_run.py`)
- **Still failing after this step (owned by later steps):** `::test_all_outputs`,
  `::test_committed_reproducible`, `::test_prototype_values` (P4)

### P4 — BPR sweep, sensitivities, figure, committed results and contract text
- **What:**
  - `bpr_sweep.json`: `commit`, `config_hash`, `rubber` (the 17 points of `bpr_sweep_mix`).
  - `sensitivities.json`: `commit`, `config_hash`, and the `best` point of a 10-start
    `optimise_mix` for each case: `tail_1750`, `tail_3000` (`tail_range_nm`),
    `ceiling_all_missions` (`ceiling_coverage_nm` = the open bin's range, 2 397 NM),
    `ceiling_up_to_1400` (`ceiling_coverage_nm` = 1 400, Hornung's 92 % marker).
  - `bpr_trade.png` (150 dpi, 8 × 8 in, two panels sharing BPR): weighted trip fuel of the rubber
    sweep, and its TOC thrust / LEAP thrust; the optimum and BPR 11.0 marked; each point coloured
    by the constraint that sets its thrust (largest multiplier among its active rows).
  - Full run through `long_run.py` from a clean tree; commit the results.
  - `2.11-question2.md` `## Mission mix (#105)`: formulation table (as *Formulation* of #35 with the
    rows that change: mission = the mix of `stage_length_distribution.yaml`, objective weighted
    trip fuel, ceiling on the requirement mission at 1 500 NM, design-range row, BPR bounds
    5.7–15.0), the
    decisions of this spec in one line each, *Results of #105* (tables of the committed numbers, as
    *Results of #36*), *Findings* (every causal claim with its number or labelled `Hypothesis:`),
    and the caveats: 180–200-seat curve (expected bias: more weight on short missions in a
    150–180-seat curve → higher BPR, the sizing mission unchanged), open-bin range without a
    source, tail flown at FL350 although its ceiling ratio is below 1 (no step climb in the model),
    deviation from SAFAM's TLAR (FL350 ISA+15 at MTOW).
  - `SPECIFICATIONS.md`: question 2 bullet → "... minimise the trip fuel averaged over the
    stage-length distribution of the A320 class (Hornung, slide 35), with the ceiling required on
    every flight up to 1 500 NM and the neo's design range kept; JFK–DEN (#36) is a sensitivity
    (`docs/knowledge/spec/2.11-question2.md`, #35, #105)." Studies contract: add
    `q2_mission_mix/run.py [--out DIR] [--only {optimum,bpr,sensitivities,all}] [--n-starts N]`
    with its four JSON files and `bpr_trade.png` (#105).
  - Blueprint decision 24 (verbatim): "24. Question 2 on a mission mix (#105): the objective is the
    trip fuel averaged over Hornung's stage-length distribution (Aircraft Design Advanced, lecture 2,
    slide 35; five representative missions, open bin at Lido JFK–LAX), Lido payload on every
    mission; the ceiling is required on every flight up to 1 500 NM (93 % of departures), checked on
    a requirement mission at that edge, and the neo's design range (AC point A, 79 t) is kept; BPR bounds 5.7–15.0 (15: lowest direct-drive FPR of
    Guynn et al. 2013). JFK–DEN (#36) becomes a sensitivity. 19 Dec 2026, design session (AH).
    Affects: ch. 1, 2.11."
  - `STRATEGY.md`: rows `| #104 | step | Tests of question 2: one study run per session,
    REL_POSITION 1e-6 | #36 | G4 | [plans/104-q2-tests-chore.md](plans/104-q2-tests-chore.md) |
    open |` and `| #105 | step | Question 2 on the stage-length mix ... | #36 | G4 |
    [plans/105-q2-mission-mix.md](plans/105-q2-mission-mix.md) | done |` in §S7; `| #106 | step |
    Question 1 gain on the stage-length mix | #105 | G3 | [plans/106-q1-weighted-gain.md](...) |
    open |` in §S6.
- **Acceptance criterion:** `python studies/q2_mission_mix/run.py` prints `Gate G4: met`; the
  committed files equal a fresh run at 1e-6 (commit apart); the prototype values of *Validation*
  hold; the docs build is green.
- **Tests:** `tests/studies/test_q2_mix_run.py::test_all_outputs`,
  `::test_committed_reproducible` (with negative controls as `test_q2_run.py`),
  `::test_prototype_values`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Objective: Σ wᵢ · trip fuelᵢ, the fuel per departure averaged over the distribution, because it is
  the fleet's fuel divided by its departures; it has the same optimum as fuel per NM (Σ wᵢ dᵢ is
  fixed). Weights are departure frequencies, not fuel shares. (AH)
- Distribution: Hornung, slide 35 (ACI 2009 + OAG 2010), five groups with the slide's own cuts
  (600, 900, 1 400 NM) plus 1 400–1 500 and the open bin, because the 31-bar sum and the five
  groups differ by < 0.04 % in weighted fuel (design session, neo at the LEAP). (AH)
- Open bin "1500+" (7 % of departures, ~20 % of the fuel) at Lido JFK–LAX (2 397 NM), because it is
  a real A320 mission already in the repository and lies near the middle of 1 500 NM and the
  range at this payload (~3 200 NM, Airbus AC neo chart); sensitivities 1 750 and 3 000 NM. (AH)
- Lido payload (16 031.3 kg, 153 × 231 lb) on every mission, because question 1 uses it and SAFAM
  (ICAS 2022) compares its A320-class aircraft at 16 t and 1 500 NM. (AH)
- Ceiling (FL350, 300 ft/min at maximum climb thrust) required on every flight up to 1 500 NM
  (93 %), because a requirement is pass/fail and is not averaged; the typical flights set it; the
  open bin has no sourced range; and the predicted climb thrust of the LEAP is a declared model
  limitation (the modelled neo is 0.9916 on JFK–DEN, while the ceo FCOM shows FL350 available up to
  76 t). The open bin's ratio is reported. Not "no worse than the neo" at MTOW: with TOFL also
  relative to the neo it anchors the optimum on the LEAP by construction (prototype: 11.00 and
  1.0000 exactly). (AH)
- The ceiling is checked on a requirement mission at the coverage edge (1 500 NM, Lido payload),
  separate from the objective's missions, because the hardest covered flight is the one at the
  edge, not the mean of the last group (1 475.5 NM), and with a 1 400 NM coverage the group mean
  would be 1 121.7 NM and leave covered flights unchecked. The objective's missions keep their
  group means. (AH)
- Design range kept as `design_range_tow_ratio` ≤ 1 at AC neo point A (19.28 t, 2 450 NM, MTOW
  79 t), because a manufacturer keeps the payload–range of the aircraft it re-engines; expected
  inactive (~0.98, partly the model's low OEW). (AH)
- BPR upper bound 15.0 as a validity limit (model FPR 1.40 = Guynn's lowest direct-drive FPR; below
  it Drela's weight law does not see the LPT stage penalty), because the gear clearance, a physical
  limit, should stop the BPR first (prototype: 12.18 on the short missions alone); if `bpr:ub` is
  active it is reported as "the model cannot answer here", not as a result. (AH)
- The other mission-dependent constraints (buffet, fuel volume, landing weight) are evaluated on
  every mission of the objective, as vectors, because "the heaviest mission always dominates" is not
  checked for every constraint; field and climb constraints once (they are at MTOW/MLW). (AH)
- `MissionSet` nests one MDA per mission inside a discipline, because it reuses `build_aircraft`
  unchanged, costs ~7 × 0.1 s per evaluation, and question 3 (#39) reuses it; the outer MDA is then a
  single pass. (AH)
- New module `question2_mix.py`, `question2.py` untouched, because #36's results are committed and
  frozen; its public helpers are reused, not copied. (AH)
- Objective ref 5.0e3 kg (weighted fuel ≈ 3.3 t); design-variable refs as #36 (None). (AH)
- The sensitivity runs use 10 starts each, because the active set may change between cases and a
  single start could stop at a corner. (AH)
- #105 runs after #104 and its `tests/studies/test_q2_mix_run.py` follows `test_q2_run.py` as #104 leaves it (one study run per session); the #104 row of STRATEGY.md takes #104's state when P4 is committed — because the spec reads the post-#104 pattern. (AH, preflight)
- Free: private helper names and split; figure styling beyond the content listed; the order of the
  keys in `study.yaml`.

## Out of scope
- Question 3 on the mix (remodelled mode, more design variables, block time) — #39 designs it;
  `MissionSet` takes only `bpr` and `thrust_toc_n` now.
- Weighted question 1 (gain and its split) — #106.
- Changing the model, the knobs, the class-B box or `question2.py` — frozen since G4.
- A step-climb or variable cruise altitude for the open bin — not in the model; declared caveat.
- A clearance-value figure for the mix (`clearance_sweep.json` carries the numbers).
- A 150–180-seat distribution — declared caveat.

## Validation
- Loaded mix (P1): weights 0.59, 0.20, 0.13, 0.01, 0.07; ranges 350.07627118644064, 728.0,
  1121.6538461538462, 1475.5, 2397.0 NM (× 1852 m); requirement mission 1 500 NM — source: hand
  calculation from slide 35 (design session); 1e-12 relative.
- Weighted fuel = Σ wᵢ · independently solved trip fuels: 1e-12 relative — source: definition.
- **Independent oracle (P2):** a one-mission mix on JFK–DEN reproduces #36's committed optimum:
  BPR 10.790117081998423 ± 1e-3, trip fuel 7 380.35192411852 kg ± 1e-6 relative, active
  `thrust_ceiling_ratio_requirement:lower` — source: `results/q2_bpr/optimum.json` `best` (the
  prototype gave 10.79010 and 7 380.352).
- Cross-path check: `neo_as_built.trip_fuel_kg` (MissionSet at 11.0, LEAP thrust) = Σ wᵢ · neo trip
  fuel of `build_aircraft("neo", "fixed", "design", knobs=..., design_payload_kg=...,
  design_range_m=...)` solved by `solve_aircraft` with its defaults on the same missions, 1e-9
  relative; the design session's value (question 1's decomposition path, open bin 2 397 NM)
  3 305.326 kg ± 1e-6 relative.
- Prototype values (P4, `test_prototype_values`; same formulation, open bin 2 397 NM, requirement
  mission separate):
  - `best`: BPR 10.9321 ± 0.005, thrust / LEAP 1.00194 ± 5e-4, weighted fuel 3 306.38 kg ± 0.05 %,
    active exactly {`takeoff_field_length_m:upper`, `thrust_ceiling_ratio_requirement:lower`}, FPR
    1.5601 ± 0.002, clearance 0.4987 m ± 0.001, `tail_ceiling_ratio` 0.9482 ± 0.002,
    `design_range_tow_ratio` 0.981 ± 0.002, `bpr_validity_limit_active` false.
  - `ceiling_up_to_1400`: BPR 11.106 ± 0.01, thrust / LEAP 0.99699 ± 5e-4, weighted fuel
    3 303.73 kg ± 0.05 %, active exactly {`takeoff_field_length_m:upper`,
    `thrust_ceiling_ratio_requirement:lower`}.
  - `ceiling_all_missions`: BPR 10.2297 ± 0.02, thrust / LEAP 1.0595 ± 0.002, weighted fuel
    3 334.96 kg ± 0.1 %, active exactly {`thrust_ceiling_ratio_requirement:lower`}.
- Envelope theorem (gate G4): the clearance multiplier equals the central difference of the optimum
  over ± 0.01 m within 1 % at ≥ 3 sweep points — source: primer §8 (df*/dc = −λ).
- FPR oracle: [1.45, 1.65] at `best` — Guynn et al. 2013 p. 10.
- Negative controls: a coverage above the open bin or ≤ 0 raises (P1); no mission of the objective
  has a ceiling row (P2); in `test_committed_reproducible`, a weighted fuel moved by 1e-5, a BPR by 1e-4,
  a changed `active` label, a changed `config_hash` and an extra key are each reported at 1e-6.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: `studies/q2_mission_mix/run.py` (full run,
≤ 30 min) through `long_run.py`

## Progress
- P1: done
- P2: done
- P3: done
- P4: done
