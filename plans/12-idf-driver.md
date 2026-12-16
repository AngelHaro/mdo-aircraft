# 12 — IDF formulation with Sellar IDF optimum equal to MDF

Implementation: S1 · Issue: #12 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.core import Problem, IDF; from mdo.core.examples.sellar import SELLAR_YAML; p = Problem.from_yaml(SELLAR_YAML); r = IDF(p).run(); print(r.converged, r.objective, r.x, r.h, r.n_evaluations)"`
Status: queued

## Goal
The second architecture: IDF. The optimiser also sees copies ŷ of every coupling and closes the
loop with consistency constraints ŷ − y(x, ŷ) = 0, so each discipline is evaluated once per point
and no MDA runs. It reuses #11's gradient, step-study, report and multistart machinery, and
completes S1 (gate G1: Sellar MDF = IDF = 3.18339). Consumers: #41 (MDF vs IDF: evaluations,
robustness, time), #44 (OpenMDAO check).

## Done when
`.venv\Scripts\python -m pytest tests/core` passes: Sellar IDF from the YAML start (copies = 1)
reaches the MDF optimum within 1e-4 relative on f* and 1e-3 on the design, `converged`, consistency
rows ≤ 1e-6, the same active set and inequality multipliers as MDF (± 1e-3), `n_mda_iterations == 0`
and per-discipline evaluation counts reported; the early-stopped IDF is not `converged`.

## Context to read
- `docs/knowledge/spec/2.2-mdo-core.md` §*Problem* (couplings, scaling) and §*Drivers and result* (as updated by #11)
- `src/mdo/core/drivers.py` (whole file: `MDF`, gradients, report, `fd_step_study`, `multistart`), `src/mdo/core/result.py`
- `src/mdo/core/problem.py` (`couplings`, `evaluate_functions`, `row_labels`), `src/mdo/core/discipline.py` (`evaluate`)
- `tests/core/test_sellar.py` (MDF tests: frozen; the IDF tests compare against them)
- `docs/primer/primer.tex` lines 649–654 (MDF and IDF)

## Interfaces
```python
# src/mdo/core/drivers.py (exported from mdo.core)
class IDF:
    def __init__(self, problem: Problem, options: DriverOptions = DriverOptions()) -> None
    step_study: StepStudy | None          # same rule as MDF
    def run(self, x0: Mapping[str, Value] | None = None) -> OptResult
```

Behaviour (everything not listed is exactly #11's MDF behaviour: FD gradients and the contiguity
trap, step study and its reuse, active set, NNLS multipliers, KKT residual, `converged` with
feasibility, SLSQP multiplier cross-check with the equality sign flip, memo, counts):
- **Optimiser vector** `w = [u, ŷ]`: `u` as in MDF; then one copy per name in `Problem.couplings`
  (that order, arrays in C order), scaled by its `Variable.ref`. Copy bounds: the `Variable`'s
  `lower`/`upper` scaled, `None` when absent. Copy bounds are treated like design-variable bounds: labels `"<name>:lb"`/`"<name>:ub"` (scalar) and `"<name>[<i>]:lb"`/`"<name>[<i>]:ub"` (array elements), counted in the active set, the NNLS multipliers, the KKT residual and `multipliers` (inactive = 0.0).
- **Initial copies:** `x0[name]` when `x0` holds a coupling name, otherwise `ref * ones(shape)`;
  no MDA is ever run. `x0` keys must be design variables or couplings (others raise
  `ProblemDefinitionError`).
- **Function evaluation at `w`:** each discipline is evaluated **once**, in the given order, with
  its inputs taken from the design variables, the parameters and the copies (never from another
  discipline's fresh output). `problem.evaluate_functions` receives the design variables, the
  parameters and every discipline output (all computed from the copies); the copies themselves feed
  only the disciplines and the consistency rows. For Sellar, `SellarObjective` reads ŷ1, ŷ2, as in
  the textbook IDF.
- **Consistency rows** appended after the problem's equality rows: `(ŷ − y(w)) / ref`, labels
  `"<name>:cons"` (scalar) and `"<name>[<i>]:cons"` (array elements). `OptResult.h` = problem `h`
  rows then consistency rows; `multipliers` holds them too (free sign).
- **FD step for a copy without two finite bounds (one or both `None`):** its range is taken as `ref`, i.e. the scaled step
  equals `fd_step`.
- **`OptResult`:** `formulation="IDF"`, `x` = design variables only, `outputs` = every discipline
  output at `w*`, `n_mda_iterations = 0`, `n_evaluations` = discipline calls of the whole run
  (step study included).
- `multistart(idf, …)`: the hypercube covers the design variables; copies start at `ref * ones`.
- `fd_step_study(idf, x, steps)`: rows `[f, g…, problem h…, consistency…]`, columns the whole vector `w` (design variables, then copies), so `StepStudy.derivatives` has shape `(n_steps, n_rows, n_w)`; `x` follows `run`'s `x0` rule (design variables and couplings; missing copies at `ref * ones`). `test_idf_vector_and_labels` checks the vector order through these columns and the labels through `OptResult.h`/`multipliers`.
- Refactor of `drivers.py` to share code between MDF and IDF is allowed; MDF's observable behaviour
  must not change (its tests are frozen).

### Data contracts
None.

### Run
None.

### Measurement
None.

## Files
- Modify: `src/mdo/core/drivers.py` — `IDF` and the shared machinery
- Modify: `src/mdo/core/__init__.py` — export `IDF`
- Modify: `docs/knowledge/spec/2.2-mdo-core.md` — §*Drivers and result*: the IDF behaviour above (vector, copies, consistency labels, step for unbounded copies, `x` and `outputs` content)
- Tests: `tests/core/test_sellar.py`, `tests/core/test_drivers.py` (new test functions only)
- Must not change: `src/mdo/core/mda.py`, `problem.py`, `result.py`, `examples/`

## Plan steps

### P1 — IDF run on Sellar (tracer bullet)
- **What:** `IDF` with the behaviour above; the 2.2 update.
- **Acceptance criterion:** the *Validation* optimum, consistency, active set and multipliers;
  `ruff format --check docs/knowledge/spec/2.2-mdo-core.md` passes.
- **Tests:** `tests/core/test_sellar.py::test_idf_matches_mdf`,
  `tests/core/test_sellar.py::test_idf_consistency_and_multipliers`,
  `tests/core/test_drivers.py::test_idf_vector_and_labels`,
  `tests/core/test_drivers.py::test_idf_early_stop_not_converged`,
  `tests/core/test_drivers.py::test_idf_success_but_infeasible_not_converged`
- **Still failing after this step (owned by later steps):** `test_idf_interior_optimum`,
  `test_idf_multistart`, `test_mdf_idf_evaluation_report` (P2)

### P2 — Interior optimum, multistart and the MDF vs IDF report
- **What:** the second local optimum through IDF; `multistart` with IDF; a test that prints and
  checks the evaluation counts of both architectures from the YAML start.
- **Acceptance criterion:** the *Validation* interior optimum and multistart; the report test
  passes.
- **Tests:** `tests/core/test_sellar.py::test_idf_interior_optimum`,
  `tests/core/test_sellar.py::test_idf_multistart`,
  `tests/core/test_sellar.py::test_mdf_idf_evaluation_report`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Copies start at `ref * ones` without an MDA, because IDF's point is to avoid the MDA and #41
  compares the robustness of both architectures honestly (AH, design session 15 Dec 2026).
- Copies for **every** coupling in `Problem.couplings` (feed-forward ones too), because that is
  the textbook IDF (each discipline independent of the others within an evaluation) and keeps the
  evaluation count at exactly one call per discipline per point (AH).
- A copy without finite bounds uses `ref` as its range for the FD step, because "fraction of the
  range" (#11) is otherwise undefined and `ref` is the variable's declared scale (AH).
- The equality multipliers of the consistency rows are reported with their sign, which has no
  physical meaning (primer §8, KKT); the tests check only their existence and the inequality ones (AH).
- Free: how MDF and IDF share code; private helpers.
- Copy bounds enter the active set, the NNLS and `multipliers` with the design-variable label format, because a bound passed to SLSQP but left out of the KKT system gives a wrong residual and wrong multipliers whenever it is active (AH, preflight).

## Out of scope
- MDF vs IDF comparison on the aircraft, robustness statistics, timing studies — #41.
- Other architectures (CO, BLISS, SAND).
- Running IDF disciplines in parallel.

## Validation
Design-session prototype (numpy 2.5.3, scipy 1.18.1), Sellar from 2.2:
- **YAML start** z = (5, 2), x = 1, ŷ = (1, 1), defaults: step study plateau (1e-5, 1e-10), chosen
  1e-7; f* = 3.18339395 (1e-4 relative against the MDF result of the same test session, and
  against 3.18339), z = (1.97764, 0), x = 0 (1e-3 absolute), ŷ = (3.16, 3.75528);
  `max(abs(h)) <= 1e-6`; active = {"g1:upper", "z[1]:lb", "x:lb"}; multipliers g1:upper 0.98684,
  z[1]:lb 0.98159, x:lb 0.00623 (± 1e-3, ± 1e-3, ± 5e-4: the same as MDF, as they must be: they
  are sensitivities of the same optimum); consistency multipliers exist under "y1:cons" and
  "y2:cons" (prototype −0.00623 and 0.02464, not asserted); `converged`; `n_mda_iterations == 0`.
- **Interior optimum**, start z = (-6.251, 1.577), x = 8.352: f = 4.1307589 ± 1e-6,
  z = (-1.71714, 0.13846), x = 0.11276, ŷ = (3.16, 0.19895); active {"g1:upper"}, multiplier
  1.00767 ± 1e-3; `kkt_residual <= 1e-6` (prototype 6.7e-8).
- **Multistart** `multistart(IDF(p), 10, seed=0)`: every result `converged` with objective
  3.1833939516 or 4.1307589 (1e-6).
- **Evaluation report** (learning output for #41; asserted only as stated): from the YAML start,
  IDF calls each discipline once per point (prototype: 138 calls of `dis1` for the whole run,
  step study excluded) and MDF calls `dis1` once per Gauss-Seidel sweep (prototype: 507 sweeps).
  Assert `idf.n_evaluations["dis1"] < mdf.n_evaluations["dis1"]` and
  `idf.n_evaluations["dis1"] == idf.n_evaluations["SellarDis2"] == idf.n_evaluations["SellarObjective"]`;
  print both dictionaries.
- **Negative control (early stop; SLSQP reports failure here, so the feasibility clause is isolated by the `ftol=10.0` control below):** `IDF(p, DriverOptions(maxiter=1))` from
  the YAML start stops with `kkt_residual` ~ 1e-15 (square KKT system again) but consistency
  violation `max(abs(h)) ≈ 4.3`: assert `converged is False` and `max(abs(result.h)) > 1e-3`.
- **Negative control (feasibility clause of `converged`):** `IDF(p, DriverOptions(ftol=10.0))` from the YAML start. Premise: SLSQP's stop test uses `acc = ftol` both for the change in f and for the constraint violation, so it reports success while the consistency rows are still violated (not verified; check: P1, first run of the test, read `res.success` through the result's message). Assert SLSQP reported success, `max(abs(result.h)) > 1e-3` and `converged is False`. If violated: try `ftol=100.0`; if SLSQP still does not report success, keep the test asserting only `converged is False` and `max(abs(result.h)) > 1e-3`, and name the gap in the PR's Follow-ups (AH, preflight).

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
