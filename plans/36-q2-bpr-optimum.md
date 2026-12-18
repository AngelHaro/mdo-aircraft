# 36 — Question 2: rubber-engine BPR optimum, active constraints and clearance multiplier

Implementation: S7 · Issue: #36 · Branch: created by the queue
Type: measurement
Smoke: python studies/q2_bpr/run.py --out {run} --only optimum
Status: queued

## Goal
Question 2 as fixed by design step #35 (`docs/knowledge/spec/2.11-question2.md`): the A320neo with
LEAP-1A26 technology, bypass ratio and engine size (TOC thrust) free, minimum trip fuel on Lido
JFK–DEN under CS-25, ceiling, take-off and nacelle-clearance constraints. This step builds it
(`src/mdo/aircraft/question2.py`, `studies/q2_bpr/`), commits the results and meets gate G4, the MVP
gate; #37 reads them.

## Done when
`python studies/q2_bpr/run.py` writes the six result files of `study.yaml` and prints
`Gate G4: met`, the committed `results/q2_bpr/*.json` equal a fresh run (commit apart) and the full
suite is green.

## Context to read
- `docs/knowledge/spec/2.11-question2.md` (whole: formulation, constraints, clearance, multipliers,
  gate, prototype numbers)
- `docs/knowledge/spec/2.2-mdo-core.md` §Drivers and result (scaled problem, multipliers, labels,
  `converged`, SLSQP cross-check), `src/mdo/core/drivers.py` (`DriverOptions`, `MDF`, `multistart`,
  `fd_step_study`), `src/mdo/core/result.py` (`OptResult`), `src/mdo/core/problem.py`
  (`DesignVariable`, `Constraint`, `evaluate_functions`, `row_labels`)
- `src/mdo/aircraft/model.py` (`build_aircraft`, `solve_aircraft`, `toc_thrust_n`,
  `DESIGN_VARIABLES`), `docs/knowledge/spec/2.10-model.md`
- `src/mdo/aircraft/constraints.py` (`constraints`, `CONSTRAINT_SPECS`),
  `docs/knowledge/spec/2.9-performance-constraints.md` §Constraint registry
- `src/mdo/aircraft/question1.py` (`Mission`, `decomposition_mission`), `src/mdo/aircraft/calibration.py`
  (`load_knobs`)
- `studies/q1_validation/run.py`, `studies/q1_validation/study.yaml`, `tests/studies/test_q1_run.py`
  (pattern for run.py, provenance, JSON writing, reproducibility test)

## Interfaces
```python
# src/mdo/aircraft/model.py — two new keyword arguments, appended after ``weights``
def build_aircraft(
    variant: Variant,
    mode: ModelMode = "fixed",
    point: MissionPoint = "A",
    reference_dir: str | os.PathLike[str] = "config/reference",
    knobs: ModelKnobs | None = None,
    design_variables: Sequence[str] | None = None,
    design_payload_kg: float | None = None,
    design_range_m: float | None = None,
    constraint_names: Sequence[str] = (),
    constraint_limits: Mapping[str, Limit] | None = None,
    weights: CertificateWeights | None = None,
    thrust_toc_bounds_n: tuple[float, float] | None = None,
    fixed_values: Mapping[str, float] | None = None,
) -> Problem:
    """... thrust_toc_bounds_n: (lower, upper) in N; when given, ``thrust_toc_n`` is no longer a
    parameter but the LAST design variable, with these bounds, initial ``toc_thrust_n(engine)`` and
    ref None (the Variable ref of the propulsion input, 2.5e4 N). fixed_values: values (SI) of
    class-B variables that are NOT design variables, replacing their A320 value.
    Raises ValueError also for: bounds not finite, lower <= 0, lower >= upper, or initial outside
    [lower, upper]; a fixed_values key not in DESIGN_VARIABLES, or one that is a design variable,
    or a non-finite value."""
```
With both new arguments `None` the problem is the one built today (same disciplines, variables,
parameters, constraints, name).

```python
# src/mdo/aircraft/question2.py
H_MIN_BASE_M: float = 0.457  # 18 in; Guynn et al. 2013 (AIAA 2013-4330) p. 11
H_MIN_SWEEP_M: tuple[float, ...] = (0.44, 0.45, 0.46, 0.47, 0.48, 0.49, 0.50,
                                    0.51, 0.52, 0.53, 0.54, 0.55, 0.56)
THRUST_TOC_BOUNDS: tuple[float, float] = (0.85, 1.25)  # x toc_thrust_n("leap_1a26")
SWEEP_BPRS: tuple[float, ...] = tuple(round(5.7 + 0.3 * i, 1) for i in range(22))  # 5.7 ... 12.0
STAGE_LENGTHS_NM: tuple[float, ...] = (800.0, 2500.0)
NEO_BPR: float = 11.0  # a320_identity.yaml class_b.bpr.neo_nd
Q2_CONSTRAINTS: tuple[str, ...] = (
    "second_segment", "approach_climb", "landing_climb", "takeoff_field_length",
    "thrust_ceiling", "buffet_margin", "fuel_volume", "landing_weight", "nacelle_clearance",
)
REPORTED_OUTPUTS: tuple[str, ...] = (
    "fpr_cruise", "tsfc_cruise_kg_ns", "fan_diameter_m", "nacelle_clearance_m",
    "propulsion_weight_kg", "oew_kg", "lift_to_drag", "takeoff_weight_kg",
    "thrust_takeoff_static_n", "thrust_max_climb_cruise_n", "gradient_second_segment",
    "gradient_approach_climb", "gradient_landing_climb", "takeoff_field_length_m",
    "landing_field_length_m", "approach_speed_mps", "thrust_ceiling_ratio",
    "buffet_margin_ratio", "fuel_volume_ratio", "landing_weight_ratio",
)
N_STARTS: int = 10
SEED: int = 0
G4_OBJECTIVE_SPREAD: float = 0.005  # (max / min - 1) of the start objectives
G4_BPR_SPREAD: float = 0.01         # max - min of the start BPRs
ENVELOPE_TOL: float = 0.01          # |multiplier / central difference - 1|
ENVELOPE_MIN_POINTS: int = 3
FPR_ORACLE: tuple[float, float] = (1.45, 1.65)  # Guynn et al. 2013 p. 10, direct drive 1.5-1.6


@dataclass(frozen=True)
class Q2Point:
    h_min_m: float          # nan for points without the clearance constraint
    bpr: float
    thrust_toc_n: float     # per engine
    trip_fuel_kg: float
    converged: bool         # OptResult.converged; True for a plain MDA point
    kkt_residual: float     # nan for a plain MDA point
    active: tuple[str, ...]  # OptResult.active (row and bound labels)
    sensitivities: Mapping[str, float]  # per active label: d(trip fuel*)/d(limit), see below
    outputs: Mapping[str, float]        # REPORTED_OUTPUTS at the point, SI
    message: str            # OptResult.message ("" for a plain MDA point)


@dataclass(frozen=True)
class Q2Run:
    h_min_m: float
    starts: tuple[Q2Point, ...]   # multistart order; length = number of starts returned
    best: Q2Point                 # lowest trip fuel among converged starts
    fd_step: float                # the step of the run (fraction of each variable range)


@dataclass(frozen=True)
class NeoReference:
    as_built: Q2Point   # BPR 11.0, TOC thrust toc_thrust_n("leap_1a26"), plain MDA (h_min_m nan)
    required: Q2Point   # BPR 11.0 fixed, thrust optimised under Q2_CONSTRAINTS at H_MIN_BASE_M


@dataclass(frozen=True)
class EnvelopeCheck:
    h_min_m: float
    multiplier_kg_per_m: float   # sensitivities["nacelle_clearance_m:lower"] at h_min_m
    difference_kg_per_m: float   # (f*(h + 0.01) - f*(h - 0.01)) / (0.02 m), neighbours of the sweep
    relative_error: float        # multiplier / difference - 1


def takeoff_field_length_limit_m(
    knobs: ModelKnobs, reference_dir: str | os.PathLike[str] = "config/reference"
) -> float:
    """TOFL of solve_aircraft(build_aircraft("neo", "fixed", "A", knobs=knobs)), m (2 008.6)."""


def question2_problem(
    knobs: ModelKnobs,
    h_min_m: float = H_MIN_BASE_M,
    mission: Mission | None = None,
    bpr: float | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Problem:
    """build_aircraft("neo", "fixed", "design", ...) with the mission (default
    decomposition_mission()), thrust_toc_bounds_n = THRUST_TOC_BOUNDS x toc_thrust_n("leap_1a26", reference_dir) (the
    function has no default directory),
    limits {nacelle_clearance: h_min_m, takeoff_field_length: takeoff_field_length_limit_m(knobs)}.
    bpr None: design variables ("bpr", "thrust_toc_n"), constraints Q2_CONSTRAINTS.
    bpr given: design variable "thrust_toc_n" only, fixed_values {"bpr": bpr}, constraints
    Q2_CONSTRAINTS without "nacelle_clearance" and without its limit (h_min_m ignored;
    constraints() raises ValueError for a limit of a constraint that is not requested).
    Raises ValueError for a non-finite or non-positive h_min_m, or a bpr outside [5.7, 12.0]."""


def point_from_result(result: OptResult, problem: Problem, h_min_m: float) -> Q2Point:
    """Q2Point of an MDF result. Sensitivity of each ACTIVE label (multipliers of the scaled
    problem, 2.11-question2.md *Multipliers as sensitivities*), with ref_f = problem.objective.ref:
    row "<y>:lower": +lambda ref_f / ref_g; row "<y>:upper": -lambda ref_f / ref_g (ref_g = ref of
    the Constraint named <y>); bound "<dv>:lb": +nu ref_f / ref_x; bound "<dv>:ub": -nu ref_f / ref_x
    (ref_x = the DesignVariable ref, or its Variable ref when None). kg per SI unit. A failed result (multipliers {}, kkt_residual inf) gives sensitivities {}."""


def optimise(
    knobs: ModelKnobs,
    h_min_m: float = H_MIN_BASE_M,
    mission: Mission | None = None,
    n_starts: int = N_STARTS,
    seed: int = SEED,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Q2Run:
    """multistart(MDF(problem, GaussSeidel(problem, tol=1e-8, max_iter=100), DriverOptions()),
    n_starts, seed) on question2_problem(...). Raises ValueError if no start converged."""


def resolve(
    knobs: ModelKnobs,
    h_min_m: float,
    x0: Mapping[str, float],
    fd_step: float,
    mission: Mission | None = None,
    bpr: float | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Q2Point:
    """One MDF run of question2_problem(..., bpr) from x0, DriverOptions(fd_step=fd_step)."""


def neo_reference(
    knobs: ModelKnobs,
    fd_step: float,
    mission: Mission | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> NeoReference:
    """``required`` = resolve(..., bpr=NEO_BPR, x0={"thrust_toc_n": toc_thrust_n}) except that the
    clearance constraint at H_MIN_BASE_M IS kept (question2_problem with bpr drops it: build the
    problem with build_aircraft directly)."""


def clearance_sweep(
    knobs: ModelKnobs,
    base: Q2Run,
    h_values: Sequence[float] = H_MIN_SWEEP_M,
    mission: Mission | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> tuple[Q2Point, ...]:
    """resolve(..., h, x0 = (base.best.bpr, base.best.thrust_toc_n), fd_step = base.fd_step) per h."""


def envelope_checks(sweep: Sequence[Q2Point]) -> tuple[EnvelopeCheck, ...]:
    """At each interior point i (sweep sorted by h_min_m, neighbours 0.01 m apart within 1e-12):
    a check only if "nacelle_clearance_m:lower" is active at i and the three points i-1, i, i+1
    have the same ``active`` tuple."""


def bpr_sweep(
    knobs: ModelKnobs,
    fd_step: float,
    bprs: Sequence[float] = SWEEP_BPRS,
    mission: Mission | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> tuple[Q2Point, ...]:
    """Rubber engine at each fixed BPR: resolve(..., bpr=b, x0={"thrust_toc_n": toc_thrust_n}).
    A grid point whose MDA raises MDANotConverged (MDF.run evaluates x0 outside its try,
    drivers.py:382) is recorded as a Q2Point with converged False, nan numbers, active (),
    sensitivities {} and message str(error); the sweep goes on."""


def fixed_thrust_sweep(
    knobs: ModelKnobs,
    bprs: Sequence[float] = SWEEP_BPRS,
    mission: Mission | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> tuple[Q2Point, ...]:
    """Plain MDA at each BPR with the TOC thrust of the LEAP (no optimisation): converged True,
    kkt_residual nan, active (), sensitivities {}, message "", h_min_m nan. A BPR whose MDA
    raises MDANotConverged gives converged False, nan numbers and message str(error)."""


def gate_g4_failures(run: Q2Run, checks: Sequence[EnvelopeCheck]) -> list[str]:
    """Failure names, in this order: "start_<i>_not_converged" and "start_<i>_multipliers_differ"
    (message contains "multipliers differ from SLSQP") for each start i (0-based position in run.starts; multistart skips a start whose MDA fails at
    its start point, so i is then not the hypercube index); "starts_missing"
    if len(run.starts) < N_STARTS; "objective_spread" if max/min - 1 > G4_OBJECTIVE_SPREAD over all
    starts; "bpr_spread" if max - min > G4_BPR_SPREAD; "envelope_<h:.2f>" for each check with
    |relative_error| > ENVELOPE_TOL; "envelope_points" if len(checks) < ENVELOPE_MIN_POINTS;
    "fpr_oracle" if run.best.outputs["fpr_cruise"] is outside FPR_ORACLE."""
```

Study: `studies/q2_bpr/run.py [--out DIR] [--only {optimum,bpr,sensitivities,all}]`, inputs and
names in `studies/q2_bpr/study.yaml` (`reference_dir`, `calibration`, `neo_calibration`, `outputs`):

| Part | Computes | Writes |
|---|---|---|
| `optimum` | `optimise` (base), `neo_reference`, `clearance_sweep`, `envelope_checks`, gate | `optimum.json`, `clearance_sweep.json`, `clearance_value.png`; prints `Gate G4: met` or `Gate G4: not met (<failures>)` |
| `bpr` | `bpr_sweep`, `fixed_thrust_sweep` (needs the base `fd_step`: runs `fd_step_study` through `optimise(..., n_starts=1)`) | `bpr_sweep.json`, `bpr_trade.png` |
| `sensitivities` | `optimise` on 800 and 2 500 NM (payload of `decomposition_mission()`), and on JFK–DEN with stage-1 knobs (`load_knobs(calibration)`) | `sensitivities.json` |

JSON (sorted keys, indent 2, trailing newline, as `q1_validation/run.py`): every file has
`commit`, `config_hash` (reference YAML, `ceo.yaml`, `neo.yaml`), and a `Q2Point` is written as a
mapping of its fields (`active` as list, NaN as `null`). `optimum.json` also: `knobs`,
`mission` {payload_kg, range_m}, `takeoff_field_length_limit_m`, `h_min_m`, `fd_step`, `starts`,
`best`, `neo_as_built`, `neo_required`, `gain_vs_neo_required_points` = 100 (best / required − 1),
`clearance_at_best_m`, `clearance_kg_per_cm` and `clearance_points_per_cm` (from the sweep point
with the smallest h_min_m at which the clearance is active: kg/m / 100 and 100 × (kg/cm) /
trip fuel), `gate_g4_failures`, `gate_g4_met`. `clearance_sweep.json`: `points`, `envelope_checks`.
`bpr_sweep.json`: `rubber`, `fixed_thrust`. `sensitivities.json`: `stage_lengths` {"800", "2500"}
→ best point, `stage1` → best point.

Figures (150 dpi): `bpr_trade.png` — two panels sharing BPR: (top) trip fuel of the rubber engine
and of the fixed-thrust engine, base optimum and both neo points marked; (bottom) nacelle clearance
of the rubber engine with horizontal lines at 0.457 m and the A320neo AC value 0.465 m.
`clearance_value.png` — against h_min: optimum BPR (left axis) and clearance sensitivity in kg/cm
(right axis).

### Data contracts
None: no data file is read directly. Inputs come through `load_knobs`, `decomposition_mission`
(Lido JFK–DEN, A320-214: 1 608 NM ESAD = 2 978 016 m, 16 031.31513291 kg; read in the design
session) and `build_aircraft`.

### Run
- Command: `python studies/q2_bpr/run.py` (all parts).
- Duration: expected 3 min, maximum 15 min (design session: base multistart 18 s, h_min sweep 10 s).
- Mini-run first: `--only optimum` (the smoke), which contains every case of the gate.
- Gate: G4 as `gate_g4_failures` · Fallback: none to tune — if not met, PR with the failures and the
  per-start table.
- Committed: `results/q2_bpr/` (six files), from a clean tree (commit of 40 characters).
- Data facts accepted without blocking: grid points of `bpr_sweep` that do not converge (recorded
  with `converged` false, drawn as gaps); stage-length optima on a bound.

### Measurement
- Reference: the prototype of the design session (`2.11-question2.md` *Design-session prototype*),
  on `main` at f33953d with the same algorithm (MDF, Gauss–Seidel 1e-8, SLSQP, `DriverOptions()`
  for the multistart, the multistart's step for the single runs).
- Comparison key: `h_min_m` for the sweep; start index for the multistart; BPR for the sweeps.
- Conditions that must match: `ceo.yaml`, `neo.yaml` and `config/reference/` unchanged
  (`git diff --stat main -- config/` empty); clean tree for the committed run.
- Premises:
  1. Base optimum BPR 10.790 ± 0.01, thrust 1.0078 ± 0.0005 × LEAP TOC, trip fuel 7 380.35 ± 0.5 kg,
     active exactly `("thrust_ceiling_ratio:lower",)`; check: P1 test; if violated: block.
  2. The clearance is active at h_min ≥ 0.51 m and inactive at ≤ 0.50 m; check: P3 test; if
     violated: report-only (the gate needs only three envelope points).
  3. Every rubber-engine grid point converges within the thrust bounds (not verified below BPR 8);
     check: P4; if violated: continue (data fact above).
- Near-limit rule: a gate quantity within 20 % of its limit (KKT residual > 2e-7, envelope error
  > 0.8 %, FPR within 0.02 of a bound, fewer than 4 envelope points) is listed as near the limit in
  the PR; the runs are deterministic, so nothing is re-run.
- Recalibration: none — no knob is fitted.
- Comparable subsets: None.
- Gate: G4 (see `gate_g4_failures`). Margins in the design session: KKT residual up to 5.8e-8 (limit 1e-6), BPR
  spread 1e-5 (0.01), objective spread < 1e-7 (0.005), envelope errors 0.03 % (1 %), FPR 1.568
  inside [1.45, 1.65]. · Noise band: None — deterministic runs with no time criterion; the number of envelope
  points changes only if the active set changes, which premise 2 checks. · if not met: PR with the failures, no tuning.
- Generalisation: None.
- Excluded from the gate: the secondary studies (stage lengths, stage 1, BPR sweeps) — reported.

## Files
- Modify: `src/mdo/aircraft/model.py` — `thrust_toc_bounds_n`, `fixed_values`
- Modify: `docs/knowledge/spec/2.10-model.md` — the two arguments
- Create: `src/mdo/aircraft/question2.py`
- Create: `studies/q2_bpr/run.py`, `studies/q2_bpr/study.yaml`
- Create: `results/q2_bpr/optimum.json`, `clearance_sweep.json`, `clearance_value.png`,
  `bpr_sweep.json`, `bpr_trade.png`, `sensitivities.json`
- Modify: `docs/knowledge/spec/2.11-question2.md` — add *Results of #36* (base optimum, neo points,
  gate, sweep table, sensitivities, figures) and *Findings*; nothing above it changes
- Modify: `SPECIFICATIONS.md` §Studies (one sentence on the question-2 study script and its outputs),
  `STRATEGY.md` (#35 row: done)
- Tests: `tests/aircraft/test_model.py`, `tests/aircraft/test_question2.py`, `tests/studies/test_q2_run.py`
- Must not change: `config/` (calibration and reference data, blueprint freeze from G4),
  `src/mdo/core/` (the gate tests the core as it is), `src/mdo/aircraft/question1.py`

## Plan steps

### P1 — Tracer: thrust as a design variable and one optimum of question 2
- **What:** the two `build_aircraft` arguments; `takeoff_field_length_limit_m`, `question2_problem`,
  `point_from_result`, `resolve`; `run.py --only optimum` writing a first `optimum.json` with
  `best` = one `resolve` from x0 = (11.0, LEAP TOC) at H_MIN_BASE_M with `fd_step` 1e-6 (replaced by
  the multistart in P2), and `study.yaml`.
- **Acceptance criterion:** defaults build today's problem; the base point matches premise 1;
  sensitivities follow the conversion of *Interfaces* (hand value: ceiling 0.0831 × 1.5e4 / 1.0 =
  1 247 kg per unit ratio ± 1 %).
- **Tests:** `test_model.py::test_build_defaults_unchanged`,
  `test_model.py::test_thrust_toc_design_variable`, `test_model.py::test_fixed_values`,
  `test_model.py::test_new_argument_errors`, `test_question2.py::test_takeoff_field_length_limit`,
  `test_question2.py::test_problem_structure`, `test_question2.py::test_problem_errors`,
  `test_question2.py::test_base_point_prototype`, `test_question2.py::test_sensitivity_conversion`
- **Still failing after this step:** P2–P4 tests.

### P2 — Multistart, neo points and gate (without the envelope)
- **What:** `optimise`, `neo_reference`, `gate_g4_failures`; `optimum.json` complete except the
  envelope fields (the gate is computed with the checks of P3 there; until then `checks` = ()).
- **Acceptance criterion:** 10 starts converged at the base point; `neo_reference.required` =
  7 380.68 ± 0.5 kg at thrust 1.0099 ± 0.0005 × LEAP TOC, active ceiling; `as_built` trip fuel
  7 370.05 ± 0.5 kg with ceiling ratio 0.9916 ± 0.0005; every failure name fires on its negative
  control.
- **Tests:** `test_question2.py::test_multistart_base`, `test_question2.py::test_neo_reference`,
  `test_question2.py::test_gate_negative_controls`
- **Still failing after this step:** P3–P4 tests.

### P3 — h_min sweep, envelope check, gate G4 complete
- **What:** `clearance_sweep`, `envelope_checks`; `clearance_sweep.json`, `clearance_value.png`;
  `optimum.json` with the clearance fields and the full gate; `Gate G4:` line printed.
- **Acceptance criterion:** sweep at 0.52 m: BPR 10.192 ± 0.01, sensitivity 1 659 ± 10 kg/m; at
  0.56 m: BPR 8.895 ± 0.01; premise 2 checked and, if violated, listed in the PR (report-only:
  the test does not fail on it); ≥ 3 envelope checks within 1 %; gate met.
- **Tests:** `test_question2.py::test_clearance_sweep_prototype`,
  `test_question2.py::test_envelope_checks`, `test_question2.py::test_envelope_negative_control`,
  `test_q2_run.py::test_optimum_outputs`
- **Still failing after this step:** P4 tests.

### P4 — BPR sweeps, secondary studies, committed results and documents
- **What:** `bpr_sweep`, `fixed_thrust_sweep`, `--only bpr` and `--only sensitivities`, both figures,
  committed `results/q2_bpr/` from a clean tree, *Results of #36* and *Findings* in
  `2.11-question2.md`, SPECIFICATIONS and STRATEGY lines.
- **Acceptance criterion:** the rubber sweep minimum lies within one grid step (0.3) of the base
  optimum BPR; the fixed-thrust sweep called with `bprs=(11.0,)` (SWEEP_BPRS goes from 10.8 to 11.1 and
  does not contain 11.0) reproduces the neo as built (trip fuel equal to `neo_as_built` within 1e-6 relative); committed JSON equal to a fresh
  run within 1e-6 relative, commit apart.
- **Tests:** `test_question2.py::test_bpr_sweeps`, `test_q2_run.py::test_all_outputs`,
  `test_q2_run.py::test_committed_reproducible`
- **Still failing after this step:** None.

## Decisions
- Formulation, constraints, limits, h_min base and sweep, knobs and gate exactly as
  `2.11-question2.md` — because #35 fixed them with AH (options 1a–6a, 18 Dec 2026). (AH)
- Thrust enters through `build_aircraft(thrust_toc_bounds_n=...)` and not as an eighth entry of
  `DESIGN_VARIABLES` — because `DesignBox.point`, the G2 grid and question 3 index the seven class-B
  variables by position. (AH, design session)
- Single runs (sweeps, neo reference) reuse the multistart's FD step and start from the base optimum
  or the LEAP point — because the step study at every point costs 12 Jacobians and the design session
  showed the base plateau (1e-4 … 1e-7) is wide. (AH, design session)
- Forward differences (`DriverOptions()` default) — because the KKT residual already reaches 5.8e-8
  with them; the pending "central differences for the KKT report" question of #71 is not needed
  here. (AH, design session)
- The clearance sensitivity reported in `optimum.json` is the one of the first h_min of the sweep at
  which the clearance is active (at the base h_min it is inactive, multiplier 0) — because the
  question asks what the gear is worth where it limits. (AH, design session)
- Serial runs, no multiprocessing — because the whole study takes minutes and `load()` objects are
  not picklable (pending core item). (AH, design session)
- Free: private helper names, figure styling beyond *Interfaces*, the order of fields inside JSON
  objects (keys are sorted anyway).

## Out of scope
- Cruise Mach or altitude as variables, wing variables — question 3 (#39).
- Gear or pylon weight as a function of h_min — hypothesis of `2.11-question2.md`.
- Any change in `src/mdo/core/` (KKT differencing, picklability) — later design session.
- Geared fans, noise, a different OPR or T_t4 — not in the project.
- Re-fitting any knob — G4 freeze (blueprint).

## Validation
- Design-session prototype (same algorithm, `2.11-question2.md`): premise 1; neo required 7 380.68
  ± 0.5 kg; sweep 0.52 m BPR 10.192, 1 659 kg/m; 0.56 m BPR 8.895, 2 163 kg/m.
- Independent oracle: fuel-optimum FPR of a direct-drive fan 1.5–1.6 for an A320-class aircraft —
  source: Guynn et al., AIAA 2013-4330, p. 10 (Fig. 9); tolerance [1.45, 1.65].
- Envelope theorem (primer §8, UPM-TOC: df*/dc = −λ): clearance multiplier vs central difference of
  the sweep within 1 %.
- Limit case: at h_min ≤ 0.50 m the clearance multiplier is 0 and the optimum equals the base one
  (within 1e-6 relative in trip fuel).
- Negative controls (`gate_g4_failures`): a `Q2Run` copy with one start `converged` False → 
  `start_<i>_not_converged`; a message with "multipliers differ from SLSQP by 1e-2" →
  `start_<i>_multipliers_differ`; nine starts → `starts_missing`; one objective × 1.01 →
  `objective_spread`; one BPR + 0.02 → `bpr_spread`; a check with relative error 0.02 →
  `envelope_<h>`; two checks → `envelope_points`; best FPR 1.70 → `fpr_oracle`; the unaltered run →
  []. `envelope_checks`: a sweep with one active tuple changed at a neighbour → that point is not
  checked.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
- P4: in progress
