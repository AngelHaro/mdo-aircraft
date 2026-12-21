# 116 — Question 3 problem: Korn's law, anchored weights and the mission set with the wing free

Implementation: S8 · Issue: #116 · Branch: created by the queue
Type: code
Smoke: None.
Status: queued

## Goal
The aircraft model and the optimisation problem of question 3, following
`docs/knowledge/spec/2.11-question3.md`, without the balance constraints (#117 adds them). The margin check
(#118) and #40 call it.

## Done when
`pytest tests/aircraft/test_question3.py` passes: the neo point reproduces `neo_as_built` of question 2 and
the full optimum reproduces the prototype; every committed result of questions 1 and 2 is unchanged.

## Context to read
- `docs/knowledge/spec/2.11-question3.md` (whole)
- `src/mdo/aircraft/aero/drag.py` (`drag_divergence_mach`), `src/mdo/aircraft/aero/discipline.py`
- `src/mdo/aircraft/weights.py` (`remodelled_wing`, `CertificateWeights`, `WeightsDiscipline`)
- `src/mdo/aircraft/performance.py` (`PerformanceDiscipline`)
- `src/mdo/aircraft/model.py` (`DESIGN_VARIABLES`, `ModelKnobs`, `build_aircraft`, `solve_aircraft`,
  `toc_thrust_n`, `propulsion_group_weight_kg`, `DesignBox`)
- `src/mdo/aircraft/mission_set.py`, `src/mdo/aircraft/question2_mix.py` (whole),
  `src/mdo/aircraft/question2.py` (`best_start`, `takeoff_field_length_limit_m`)
- `src/mdo/aircraft/constraints.py` (`constraints`, `CONSTRAINT_SPECS`)
- `src/mdo/core/drivers.py` (`MDF`, `DriverOptions`, `multistart`), `src/mdo/core/problem.py`

## Interfaces
```python
# src/mdo/aircraft/aero/drag.py
def korn_drag_divergence_mach(
    thickness_ratio: float, cl: float, sweep_c4_rad: float, kappa: float
) -> float:
    """M_DD = kappa/c - (t/c)/c**2 - cl/(10 c**3), c = cos(sweep) (Mason, Configuration
    Aerodynamics ch. 7 eq. 7-4). ValueError: cl < 0 or not finite, kappa <= 0, result <= 0."""


def korn_kappa(mach_dd: float, thickness_ratio: float, cl: float, sweep_c4_rad: float) -> float:
    """kappa of the equation above that gives mach_dd. ValueError: cl < 0, any argument not finite,
    result <= 0."""


# src/mdo/aircraft/model.py
@dataclass(frozen=True)
class RemodelSettings:
    """What question 3 changes in the model. The defaults are the model of questions 1 and 2."""

    kappa: float | None = None  # None: Torenbeek 7-38 with knobs.m_star
    k_cl_max_landing: float = 1.0  # factor on cl_max_landing only
    k_wing_weight: float = 1.0  # factor on the wing-weight change from the A320 wing
    k_climb_thrust: float = 1.0  # factor on the climb thrust of the ceiling only


# new keyword arguments, defaults = present behaviour
# AeroDiscipline(..., kappa: float | None = None, k_cl_max_landing: float = 1.0)
# WeightsDiscipline(mode="anchored", variant="neo", prop_weight_ref_kg=<LEAP group>,
#                   k_wing_weight: float = 1.0)
# PerformanceDiscipline(..., k_climb_thrust: float = 1.0)
# build_aircraft(..., mode="anchored", settings: RemodelSettings | None = None)
# MissionSet(..., mode: ModelMode = "fixed", design_variables: Sequence[str] = ("bpr",),
#            settings: RemodelSettings | None = None, extra_outputs: Sequence[str] = ())

# src/mdo/aircraft/question3.py
Q3_VARIABLES: tuple[str, ...] = (*DESIGN_VARIABLES, "thrust_toc_n")
ENGINE_VARIABLES: tuple[str, ...] = ("bpr", "thrust_toc_n")
EXTRA_OUTPUTS: tuple[str, ...] = (
    "block_time_s", "span_total_m", "wing_weight_kg", "mzfw_kg", "mlw_kg", "cl_max_landing",
)


def default_settings(
    knobs: ModelKnobs, reference_dir: str | os.PathLike[str] = "config/reference"
) -> RemodelSettings:
    """kappa from a320_design_data.yaml drag_divergence on the A320 wing; k_cl_max_landing from
    final_approach_speed.neo of a320_airbus_ac.yaml; the other factors 1."""


@dataclass(frozen=True)
class NeoLimits:
    """The modelled neo (BPR 11, LEAP thrust, A320 wing, M 0.78, FL350) under the settings."""

    takeoff_field_length_m: float
    landing_field_length_m: float
    block_time_s: float  # of the design-range mission
    weighted_trip_fuel_kg: float


@dataclass(frozen=True)
class Q3Point:
    design: Mapping[str, float]  # every name of Q3_VARIABLES, SI
    weighted_trip_fuel_kg: float
    converged: bool
    kkt_residual: float
    active: tuple[str, ...]
    outputs: Mapping[str, float]  # as mix_point_from_result, plus EXTRA_OUTPUTS
    message: str


def neo_limits(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> NeoLimits: ...  # MDANotConverged propagates unchanged


def question3_problem(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    free: Sequence[str] = Q3_VARIABLES,
    fixed_values: Mapping[str, float] | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Problem:
    """Names of Q3_VARIABLES not in free are parameters at fixed_values or at the neo value.
    ValueError: an unknown or repeated name, a fixed value of a free variable, no free variable."""


def optimise_q3(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    free: Sequence[str] = Q3_VARIABLES,
    fixed_values: Mapping[str, float] | None = None,
    n_starts: int = 1,
    seed: int = 0,
    fd_step: float | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> tuple[Q3Point, ...]:
    """MDF runs: the first from the neo point, the rest a Latin hypercube. fd_step None: the
    step study of multistart. Starts in order; the caller takes the best with best_q3."""


def best_q3(points: Sequence[Q3Point]) -> Q3Point: ...  # rule of question2.best_start; ValueError: no converged point
```
- Anchored mode: wing and ΔMZFW from `remodelled_wing(planform, prop, prop_ref, reference)` with
  `prop_ref` = `propulsion_group_weight_kg("leap_1a26")`; MZFW, MLW = `weights_max` of the neo file +
  (returned MZFW − `reference.mzfw_kg`); MTOW = `weights_max.mtow_kg`. It is an output, as in the
  fixed mode, so the mission does not size it (`sizes_mtow=False`).
- `k_wing_weight` ≠ 1: solve W = W_ref + k (Torenbeek(W) − W_ref) with the same bisection. With k = 1 run
  the present code path, so existing numbers keep every digit.
- Bounds: the table of 2.11-question3.md. `bpr` uses `MIX_BPR_BOUNDS`; the others `DesignBox`.
- Constraints: the table of 2.11-question3.md except the balance rows; limits from `neo_limits`.
  With only the engine free, `span` is a constant row: keep it.
- `block_time_s` comes from the design-range mission: the limit is the same speed on every mission.

### Data contracts
- `drag_divergence`: `mach_nd` 0.82, `cl_nd` 0.46; the wing is `a320_identity.yaml` `wing`.
- `final_approach_speed.neo`: `vapp_kt` 131.5 at `mlw_kg` 67 400.
- No YAML of `config/reference/` changes (it would change the hash of every committed result).

### Run
None.

### Measurement
None.
- `Q3Point.active` uses the names of `Q2Point.active` (the driver's `OptResult.active`: constraint output names and bound names); `optimise_q3` raises ValueError when no start converges, as `optimise_mix`.

## Files
- Create: `src/mdo/aircraft/question3.py`
- Modify: `src/mdo/aircraft/aero/drag.py`, `src/mdo/aircraft/aero/discipline.py`,
  `src/mdo/aircraft/weights.py`, `src/mdo/aircraft/performance.py`, `src/mdo/aircraft/model.py`,
  `src/mdo/aircraft/mission_set.py` — the arguments above
- Modify: `docs/knowledge/spec/2.6-aerodynamics.md`, `2.7-weights.md`, `2.9-performance-constraints.md`,
  `2.10-model.md` — one entry each for the new option
- Tests: `tests/aircraft/test_question3.py`, `tests/aircraft/aero/test_korn.py`
- Must not change: `config/`, `results/`, `studies/`, `question1.py`, `question2.py`,
  `question2_mix.py` — questions 1 and 2 are frozen

## Plan steps
### P1 — Neo point through the new path (tracer bullet)
- **What:** anchored mode, `settings` and the generalised `MissionSet` run end to end at the neo point.
- **Acceptance criterion:** with `RemodelSettings()` the weighted fuel equals `neo_as_built` of
  `results/q2_mission_mix/optimum.json` within 1e-6 relative and the neo of `question2_mix.neo_reference_mix` computed in the same test within 1e-9 relative; MZFW, MLW, MTOW equal the neo certificate
  within 1e-6 kg.
- **Tests:** `test_question3.py::test_neo_reproduces_question2`, `::test_anchored_weights_at_neo`,
  `::test_wing_weight_factor` (k 0.8 and 1.2 scale the change, none at the A320 wing)
- **Still failing after this step (owned by later steps):** `test_korn.py` (P2), `::test_engine_only`,
  `::test_full_optimum` (P3)

### P2 — Korn, landing lift and climb-thrust factor
- **What:** the two Korn functions, `default_settings`, and the factors in their disciplines.
- **Acceptance criterion:** values of *Validation* for κ, `k_cl_max_landing` and the neo fuel; the
  ceiling ratio scales with `k_climb_thrust` and nothing else does.
- **Tests:** `test_korn.py::test_a320_datum`, `::test_sweep_trend`, `::test_bad_arguments`,
  `test_question3.py::test_default_settings`, `::test_neo_korn`, `::test_climb_thrust_factor`,
  `::test_landing_lengths_of_the_neo`
- **Still failing after this step (owned by later steps):** `::test_engine_only`, `::test_full_optimum` (P3)

### P3 — The optimisation problem
- **What:** `neo_limits`, `question3_problem`, `optimise_q3`, `best_q3`.
- **Acceptance criterion:** the two optima of *Validation*, feasible and with KKT residual ≤ 1e-6.
- **Tests:** `test_question3.py::test_engine_only`, `::test_full_optimum` (marked `slow`; one start from the neo point, `n_starts=1`; the builder runs it once in this plan step and writes its duration in Progress; the CI slow job judges it too),
  `::test_problem_arguments`, `::test_constraint_rows`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Korn only in question 3, κ from the datum of M* — because the sweep trend of Torenbeek is contradicted
  by data and questions 1 and 2 are frozen. (AH, 1a, 2a)
- A new `anchored` mode; `remodelled` (#23) stays — because its tests and the G2 grid use it. (AH, 5a)
- Options go in `RemodelSettings`, not in `ModelKnobs` — because `ModelKnobs` is written in the committed
  results, and a new field would change them.
- `MissionSet` is extended, not copied — because its defaults keep question 2 identical.
- Free: private names; how `MissionSet` passes the settings on.
- The neo reproduction is checked at 1e-9 against question 2's code run in the same test and at 1e-6 against the committed number — because Windows and Linux differ at about 1e-6 (the REL_PLATFORM of the study tests) and the committed number was made on Windows. (AH, preflight)
- `test_full_optimum` and `test_engine_only` use one start from the neo point; the full optimum is run locally in P3 and in the CI slow job, and a miss on either platform marks the PR `needs decision` — because #117 and #118 build on this reference and slow tests are otherwise left out of the plan-step checks. (AH, preflight)

## Out of scope
- Balance constraints — #117. Margin study — #118. DoE and committed results — #40. IDF — #41.

## Validation
- Neo, `RemodelSettings()`: 3 305.326055 kg — `results/q2_mission_mix/optimum.json#neo_as_built`,
  1e-6 relative (Windows and Linux differ in the last digits); the neo of `neo_reference_mix` run in the same test, 1e-9 relative (independent path: question 2).
- κ = 0.9306121 ± 1e-6; hand: (0.82 + 0.119/c² + 0.046/c³) c, c = cos 24.9667°.
- `k_cl_max_landing` = 1.088646 ± 1e-5. Oracle outside the fit: the AC landing lengths of the neo at 62.5,
  65 and 67.4 t within ± 1 % (`checks.landing_neo_sl_*` give +8.55, +9.04, +9.39 % without the factor).
- Korn trend at t/c 0.119, C_L 0.46: 0.8076, 0.8200, 0.8345 ± 1e-4 at 22, 24.9667, 28°.
- Neo with `default_settings`: 3 300.6668 kg ± 1e-6 relative (prototype).
- Engine only: 3 300.88 kg ± 0.05 %, BPR 10.99 ± 0.05 (prototype).
- Full: 3 260.57 kg ± 0.05 %; BPR 10.74 ± 0.1, S 123.7 ± 0.5 m², sweep 25.9 ± 0.5°, t/c at its lower bound;
  active: TOFL, ceiling, span, block time, landing length (prototype, from three starts).
- The engine-only optimum (3 300.88 kg) lies 0.21 kg above its neo start (3 300.67 kg): `test_engine_only` also evaluates the problem at the neo point and the PR reports the rows it violates and by how much, because #118 measures its gains against this reference.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done; test_full_optimum ran locally (Windows) in 8.8 s: 3 260.570 kg, KKT 7.7e-8
