# 44 — OpenMDAO check: Sellar and the aircraft MDF rebuilt with the same disciplines

Implementation: S9 · Issue: #44 · Branch: created by the queue
Type: measurement
Smoke: python studies/x_openmdao/run.py --out {run} --only sellar
Status: queued

## Goal
Rebuild our MDF problems in OpenMDAO with the same discipline functions and see whether it reaches the
same optimum. It replaces the three numerical parts of our result: the solver of the couplings, the total
derivatives (OpenMDAO solves the coupled linear system; we difference the converged MDA) and the
optimiser (COBYLA, without gradients, beside SLSQP). It does not test the physics: the disciplines are
the same functions. Closes the OpenMDAO half of gate G5; the report (#49) uses the table.

## Done when
`python studies/x_openmdao/run.py` writes `comparison.json` and prints `Gate: met`; the committed file is
reproduced by the slow test, which runs in the CI job of the studies; without OpenMDAO installed, the
test suite and the strict docs build are green.

## Context to read
- `docs/knowledge/spec/2.2-mdo-core.md` §Problem, §Drivers and result
- `src/mdo/core/problem.py` (`Problem`, `row_labels`), `src/mdo/core/drivers.py` (`MDF`, `DriverOptions`),
  `src/mdo/core/result.py` (`OptResult`), `src/mdo/core/discipline.py`, `src/mdo/core/variables.py`
- `src/mdo/core/mda.py` (`GaussSeidel`), `src/mdo/core/examples/sellar.yaml`
- `src/mdo/aircraft/question3.py` (`question3_problem`, `default_settings`)
- from #41: `open_mission_problem`; from #40 and #41: their studies and committed results
- `docs/sphinx/conf.py` (`autodoc_mock_imports`), `.github/workflows/ci.yml` (job `studies`)
- `studies/q3_margin/run.py`, `study.yaml` (pattern: knobs, mix, provenance)

## Interfaces
```python
# src/mdo/omdao/component.py
class DisciplineComponent(om.ExplicitComponent):
    """One core discipline. Option ``discipline``. Inputs and outputs by their core names, start value
    and output ``ref`` = Variable.ref. ``compute`` calls ``discipline.evaluate``. Partials: those of
    ``compute_partials`` when it returns them at the start values, else central differences with an
    absolute step FD_STEP * Variable.ref."""


# src/mdo/omdao/mdf.py
FD_STEP: float = 1e-6
SLSQP_TOL: float = 1e-9
COBYLA_TOL: float = 1e-8
COBYLA_RHOBEG: float = 0.02
SOLVER_TOL: float = 1e-10
Optimizer = Literal["SLSQP", "COBYLA"]


@dataclass(frozen=True)
class OpenMDAORun:
    """One optimisation in OpenMDAO, SI values."""

    optimizer: str
    objective: float
    design: Mapping[str, Value]
    success: bool
    max_violation: float  # largest scaled violation of a row or bound, >= 0
    evaluations: Mapping[str, int]  # calls per discipline
    wall_time_s: float


def to_openmdao(problem: Problem, optimizer: Optimizer = "SLSQP") -> om.Problem:
    """Set-up OpenMDAO problem at the initial design: one component per discipline in order, every
    name promoted, NonlinearBlockGS (SOLVER_TOL relative and absolute, 100 iterations, error if not
    converged), DirectSolver, the design variables, objective and rows with their ``ref``.
    ValueError: an optimizer outside ``Optimizer``, an objective with sense "max" or a constraint with
    ``equals`` (no problem of this step has them, and COBYLA takes no equalities in OpenMDAO)."""


def run_openmdao(problem: Problem, optimizer: Optimizer = "SLSQP") -> OpenMDAORun:
    """Optimise from the initial design of ``problem``. ValueError as ``to_openmdao``. An error of a
    discipline or a coupling loop that does not converge propagates; an optimiser that stops without
    success returns ``success=False``."""


def derivative_difference(problem: Problem, x: Mapping[str, Value]) -> float:
    """Largest |OpenMDAO - ours| over d(objective, row outputs)/d(design variables) at ``x``, scaled by
    range(design variable) / ref(row). OpenMDAO: ``compute_totals``. Ours: central differences, step
    1e-4 of the range, through GaussSeidel(tol=1e-12, max_iter=200)."""


def multipliers_openmdao(problem: Problem, x: Mapping[str, Value]) -> dict[str, float]:
    """Scaled Lagrange multipliers of ``compute_lagrange_multipliers`` at ``x``, as positive numbers
    under the core labels ("<output>:upper", "<output>[1]:lower", "<variable>:lb", ...)."""


# src/mdo/omdao/comparison.py
@dataclass(frozen=True)
class Comparison:
    name: str
    ours: OptResult
    ours_wall_time_s: float
    runs: Mapping[str, OpenMDAORun]  # by optimizer
    objective_difference: Mapping[str, float]  # by optimizer: OpenMDAO / ours - 1
    derivative_difference: float  # at our optimum
    multiplier_difference: float  # largest |difference| over the labels of either, scaled


def compare(name: str, problem: Problem) -> Comparison:
    """Our MDF (GaussSeidel, DriverOptions(fd_step=1e-6)) and both optimisers, all from the initial
    design of ``problem``."""


def gate_failures(comparison: Comparison, tolerance: float) -> list[str]:
    """Reasons why it is not met: ours not converged; a run without success, with
    |objective_difference| > tolerance or with max_violation > 1e-6."""
```
OpenMDAO facts (3.45.2, checked in the design session):
- `om.Problem(reports=False)` and `iprint=-1`: no report folder and no solver output.
- `declare_partials(..., method="fd", form="central", step=..., step_calc="abs")`.
- COBYLA: `driver.opt_settings["rhobeg"] = COBYLA_RHOBEG`, `maxiter` 5 000 (SLSQP 200). With 0.05 or the
  default its first steps leave the validity range of the aerodynamics and the discipline raises.
- `driver.compute_lagrange_multipliers(driver_scaling=True)` returns two mappings (active design variables,
  active rows) after `run_model`; the sign of a lower bound or row is negative; `active_bounds` holds −1
  (lower) or 1 (upper).
- Scalars are arrays of shape (1,): give the disciplines a `float`.
- It warns that the whole model enters the iteration: expected, silenced in `run_openmdao` only.

CLI: `run.py [--out DIR] [--only {sellar,open_mission,question3,all}]`. `comparison.json`: `commit`,
`config_hash` (inputs of `studies/q3_margin/run.py` and `sellar.yaml`), `openmdao_version`, `problems` (name →
the `Comparison`: objective, design, KKT residual, active set, multipliers, evaluations and time of ours; the
runs; the differences; `committed_objective` and `committed_difference` for the two aircraft ones),
`gate` (`met`, `failures`). With `--only` other than `all`, `problems` holds only what was run, `gate` is null, and
the run prints the failures of those problems, if any, and `Gate: not evaluated`.

### Data contracts
- `committed_objective`: from #40: `results/q3_remodelled/optimum.json`, fuel of the best start; from #41:
  `results/q3_mdf_idf/comparison.json`, `aircraft`, `mdf_gauss_seidel`, best objective. Key names: those files' own.
- The knobs, mix and settings are built as in the runs of #40 and #41.

### Run
- Command (as in COMMANDS.md): `PY studies/x_openmdao/run.py`
- Duration: expected 3 min on the Windows laptop, maximum 10 min
- Mini-run first: `--only sellar`
- Gate: `gate_failures` empty with 1e-3 on Sellar and 5e-3 on both aircraft problems (gate G5) · Fallback: PR
  with the breakdown; no tuning
- Committed: `results/x_openmdao/comparison.json` · Data facts accepted without blocking: evaluations and times

### Measurement
- Reference: our MDF in the same run, and the committed optima of #40 and #41
- Comparison key: problem name, optimizer
- Conditions that must match: clean tree; CI on Linux reproduces objectives at 1e-6 relative; evaluations,
  times, designs and the size of the differences are reported, not compared across platforms
- Calibration: None — no criterion on the time.
- Re-run rule: None.
- Near-limit rule: None.
- Premises: our run equals the committed optimum within 1e-5 relative, `check:` P2 `test_open_mission` and P3 run, `if violated:` block
- Recalibration: none — because the calibration is frozen since G4
- Comparable subsets: None.
- Gate: as in *Run*; the prototype is six orders below it · Noise band: None.
- Generalisation: None.
- Excluded from the gate: derivative and multiplier differences, evaluations, times (reported).
- Baseline: None — first result of this artifact

## Files
- Create: `src/mdo/omdao/__init__.py` (docstring only, no import of openmdao), `src/mdo/omdao/component.py`,
  `src/mdo/omdao/mdf.py`, `src/mdo/omdao/comparison.py`
- Create: `conftest.py` — ignores `src/mdo/omdao/*` when openmdao is not installed
- Create: `studies/x_openmdao/run.py`, `studies/x_openmdao/study.yaml`, `results/x_openmdao/comparison.json`
- Create: `docs/knowledge/spec/2.12-openmdao.md` — method, table, reading
- Modify: `docs/sphinx/conf.py` — `autodoc_mock_imports = ["openmdao"]`
- Modify: `SPECIFICATIONS.md` — §2.12 (status, CLI, files outside the package), §5 (note of the extra)
- Modify: `COMMANDS.md`, `STRATEGY.md` — their rows
- Tests: `tests/omdao/test_mdf.py`, `tests/omdao/test_comparison.py`, `tests/studies/test_x_openmdao_run.py`;
  each starts with `pytest.importorskip("openmdao")` and `pytestmark = pytest.mark.slow`
- Must not change: `src/mdo/core/`, `src/mdo/aircraft/`, `src/mdo/common/`, `config/`, other `results/` — the check
  must not alter what it checks; `.github/` and `pyproject.toml` — already changed in PR #135

## Plan steps
### P1 — Sellar end to end
- **What:** the component, `to_openmdao`, `run_openmdao`, the root `conftest.py`, the mock of the docs.
- **Acceptance criterion:** both optimisers reach the Sellar optimum of *Validation*; without openmdao,
  `pytest` collects without errors and the strict docs build is green (judged by the CI jobs `checks` and `docs` of
  the PR, which do not install openmdao; the `.venv` has it).
- **Tests:** `test_mdf.py::test_sellar_optimum`, `::test_sellar_mda` (the MDA reference of contract 2.2),
  `::test_partials_analytic_and_fd`, `::test_undeclared_optimizer` (ValueError),
  `::test_only_omdao_imports_openmdao` (no other file of `src/` imports it)
- **Still failing after this step (owned by later steps):** `test_mdf.py::test_derivatives`, `::test_multipliers`,
  `test_comparison.py` (P2), `test_x_openmdao_run.py` (P3)

### P2 — Derivatives, multipliers, comparison
- **What:** `derivative_difference`, `multipliers_openmdao`, `compare`, `gate_failures`, on Sellar and the open mission.
- **Acceptance criterion:** the *Validation* bounds; the negative controls are caught.
- **Tests:** `test_mdf.py::test_derivatives`, `::test_multipliers`, `test_comparison.py::test_open_mission` (slow),
  `::test_missing_row_is_caught` (slow), `::test_wrong_partial_is_caught`, `::test_gate_failures`
- **Still failing after this step (owned by later steps):** `test_x_openmdao_run.py` (P3)

### P3 — Question 3, full run, CI and text
- **What:** the study, the committed file, `2.12-openmdao.md` (what each problem tests, the
  table, what the check does not say, what OpenMDAO does better) and the documents of *Files*.
- **Acceptance criterion:** *Done when*.
- **Tests:** `test_x_openmdao_run.py::test_committed_reproducible` (slow), `::test_gate`, `::test_keys`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Two aircraft problems: the open mission of #41 and the full question 3 — because in question 3
  `MissionSet` closes every loop inside a discipline, so only the open mission tests the couplings, and only
  question 3 tests the final result. (AH)
- SLSQP and COBYLA — because the SLSQP of OpenMDAO is the scipy code we use, so agreeing with it says little
  about the optimiser; COBYLA uses no gradients. (AH)
- Gate of G5 kept (0.1 % and 0.5 %); differences of optimum, derivatives and multipliers published; tests at
  1e-6 on the optimum. (AH)
- OpenMDAO installed in the CI job of the studies only; elsewhere its tests are skipped — because the check
  must stay alive if the model changes, and it stays an optional extra. (AH)
- The CI change is done apart, in PR #135 (`.[dev,moo,omdao]` in the job `studies`) — because `.github/` is closed to
  the builder. If `main` lacks it when the step starts, block. (AH)
- Every test module of this step is marked `slow`, also the quick ones — because only the job `studies` installs
  OpenMDAO and it runs `-m slow`: unmarked, they would run in no CI job. Run them with
  `PY -m pytest -m slow tests/omdao tests/studies/test_x_openmdao_run.py`.
- Same initial design for the three optimisations — because the comparison is of methods; the ten starts are #40's.
- Root `conftest.py` and docs mock — because `--doctest-modules` and autosummary import every module of `src/`:
  without them both fail when openmdao is missing (checked in the design session, and that they pass with them).
- The study lives in `studies/x_openmdao/` like the A321 one; it does not import openmdao, only `mdo.omdao`.
- `study.yaml` holds only input paths and output names; tolerances and optimiser settings are the constants of
  *Interfaces* — because `study.yaml` is not in `config_hash`. (AH, preflight)
- Free: private helpers, layout of the table, key names of `study.yaml`.

## Out of scope
- Any change of our core to match OpenMDAO; IDF in OpenMDAO; Newton or trust-constr runs (trust-constr
  fails on Sellar); multistart; analytic derivatives of the aircraft; opening the seven missions.

## Validation
Independent of our code:
- Sellar: f* = 3.18339 at z = (1.9776, 0), x = 0 — OpenMDAO Sellar documentation (± 1e-5); y1 = 25.58830237,
  y2 = 12.05848815 at z = (5, 2), x = 1 (contract 2.2, ± 1e-6).
- OpenMDAO itself is the oracle of the aircraft problems.

Prototype of the design session (`main` at 229d096, openmdao 3.45.2, numpy 2.5.5, scipy 1.18.1):

| Problem | Ours | SLSQP, relative | COBYLA, relative | Derivatives | Multipliers |
|---|---|---|---|---|---|
| Sellar | 3.183393952 | 2.9e-11 | 2.7e-12 | 2.5e-6 | 9.7e-6 |
| Open mission | 6 778.156049 kg | 1.4e-10 | 1.4e-10 | 3.2e-8 | 5.7e-7 |
| Question 3 | 3 260.569696 kg | 2.9e-13 | 3.3e-12 | 8.5e-8 | 5.0e-7 |

- Bounds of the tests: optimum 1e-6 relative with both optimisers; derivatives 1e-5; multipliers 1e-4.
- Calls and seconds (reported): open mission SLSQP 1 818 and 0.6 s, COBYLA 6 223 and 2.4 s; question 3
  SLSQP 346 and 8 s, COBYLA 630 and 16 s.
- Negative controls: the open mission without its span row gives 6 429.83 kg in OpenMDAO (−5.1 %) and
  `gate_failures` names it; a test component whose analytic partial has the wrong sign gives
  `derivative_difference` above 1e-2; a run with `success=False` or violation 1e-3 fails.
- Negative controls of `test_committed_reproducible`: an objective of the fresh run multiplied by 1 + 2e-6 and a changed
  `config_hash` are both reported as differences.
- Windows check of the preflight (22 Dec 2026, throw-away script, same versions): both optimisers succeed on the three
  problems; relative differences at most 5.6e-9 (Sellar), 1.5e-10 (open mission) and 3.5e-12 (question 3); question 3 took
  42 s with SLSQP and 78 s with COBYLA. The CI job `studies` judges Linux.

## Pre-approved
Pre-approved: packages: openmdao>=3.45.2,<3.46 (extra `[omdao]`, in the `.venv` and in the CI job of the studies); downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
