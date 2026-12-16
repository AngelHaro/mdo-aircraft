# 11 — MDF driver on SLSQP with scaling, FD step study, multistart, KKT residual and multipliers

Implementation: S1 · Issue: #11 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.core import Problem, GaussSeidel, MDF; from mdo.core.examples.sellar import SELLAR_YAML; p = Problem.from_yaml(SELLAR_YAML); r = MDF(p, GaussSeidel(p)).run(); print(r.converged, r.objective, r.x, r.active, r.kkt_residual, r.fd_step)"`
Status: queued

## Goal
The first optimiser of the project: MDF on `scipy.optimize.minimize(method="SLSQP")` with the
scaling of 2.2, finite-difference gradients whose step comes from a step study (primer §8,
Starship lesson), Latin-hypercube multistart, and an optimality report: active set, multipliers by
NNLS, KKT residual. Consumers: #12 (IDF reuses the gradient, KKT and result machinery), #36
(question 2: BPR sweep, multistart, multiplier of the ground clearance), #40/#41.

## Done when
`.venv\Scripts\python -m pytest tests/core` passes: Sellar MDF from the YAML start reaches
f* = 3.18339 at z = (1.9776, 0), x = 0 (1e-4 relative on f*, 1e-3 absolute on the design) with
`converged`, active set {g1:upper, z[1]:lb, x:lb}, multipliers 0.98684 / 0.98159 / 0.00623,
`kkt_residual <= 1e-6` and `fd_step == 1e-8` from the step study; the interior local optimum
f = 4.1307589 is found from its start with only g1 active and `kkt_residual <= 1e-6`; every
negative control of *Validation* gives its verdict.

## Context to read
- `docs/knowledge/spec/2.2-mdo-core.md` §*Problem* (scaling and sign convention, `row_labels`) and §*Drivers and result*
- `src/mdo/core/problem.py` (`Problem`, `evaluate_functions`, `row_labels`), `src/mdo/core/mda.py` (`MDA.solve`, `MDAResult`, `MDANotConverged`)
- `src/mdo/core/examples/sellar.py`, `src/mdo/core/examples/sellar.yaml`
- `docs/primer/primer.tex` lines 656–711 (derivatives, SQP, KKT and multipliers, multistart, Starship lessons)
- `SPECIFICATIONS.md` §4 (FD step and KKT rules) and §7 (Sellar and G4 checks)

## Interfaces
Names and fields of 2.2 §*Drivers and result*, with these values and additions (P3 writes them into 2.2):

```python
# src/mdo/core/drivers.py
@dataclass(frozen=True)
class DriverOptions:
    ftol: float = 1e-10                    # changed from 1e-9 (see Decisions)
    maxiter: int = 200
    fd_step: float | None = None           # FRACTION OF THE DESIGN-VARIABLE RANGE; None: step study
    fd_scheme: Literal["forward", "central"] = "forward"
    active_tol: float = 1e-6

KKT_TOL: float = 1e-6                      # converged requires kkt_residual <= KKT_TOL
DEFAULT_FD_STEP: float = 1e-6              # SPECIFICATIONS §6, used when the study finds no plateau
PLATEAU_TOL: float = 1e-4
DEFAULT_STUDY_STEPS: tuple[float, ...] = tuple(10.0**-k for k in range(1, 13))   # 1e-1 … 1e-12


@dataclass(frozen=True)
class StepStudy:
    steps: tuple[float, ...]               # fractions of the range, decreasing
    derivatives: numpy.ndarray             # shape (n_steps, n_rows, n_u): scaled d(row)/d(u)
    plateau: tuple[float, float] | None    # (largest, smallest) step of the plateau
    chosen: float


class MDF:
    def __init__(self, problem: Problem, mda: MDA, options: DriverOptions = DriverOptions()) -> None
    step_study: StepStudy | None           # set by the first run when options.fd_step is None
    def run(self, x0: Mapping[str, Value] | None = None) -> OptResult

def multistart(driver: "MDF | IDF", n_starts: int = 10, seed: int = 0) -> list[OptResult]
def fd_step_study(driver: "MDF | IDF", x: Mapping[str, Value],
                  steps: Sequence[float] | None = None) -> StepStudy

# src/mdo/core/result.py: OptResult exactly as 2.2
```
`mdo.core` re-exports `DriverOptions`, `MDF`, `multistart`, `fd_step_study`, `StepStudy`, `OptResult`.

Behaviour:
- **Scaled vector** `u`: design variables in `Problem.design_variables` order, flattened (C order),
  divided by `ref` (`DesignVariable.ref`, or the `Variable.ref` when `None`). Bounds scaled the same way.
- **Function evaluation at `u`**: unscale → `mda.solve(x)` with **no guess** (cold start every
  time) → `problem.evaluate_functions(result.values)` → `(f, g, h)`. Every distinct `u` is solved
  once per run (memo); objective, constraints and their gradients at a point share that solve.
- **FD gradient** of all rows `[f, g…, h…]` together: component step (scaled units)
  `h_i = fd_step * (upper_i - lower_i) / ref_i`. Forward: `u + h e_i`, but `u - h e_i` when
  `u_i + h_i > upper_i` (the disciplines may be undefined outside the box). Central: both sides,
  falling back to the inward one-sided difference when one side leaves the box.
- **Trap (scipy 1.18.1, checked in the design session):** SLSQP misreads non-contiguous gradient
  arrays and returns wrong "successful" results with no warning (with a row view of a transposed
  Jacobian, 6 of 10 Sellar starts ended at non-stationary points). Every array handed to scipy
  goes through `numpy.ascontiguousarray(..., dtype=float)`.
- **SLSQP call:** `minimize(fun, u0, jac=…, method="SLSQP", bounds=Bounds(lb, ub),
  constraints=[{"type": "ineq", "fun": -g, "jac": -dg}, {"type": "eq", "fun": h, "jac": dh}]`
  (empty kinds omitted), `options={"ftol": ftol, "maxiter": maxiter}`.
- **Step:** `options.fd_step` if given; else the first `run` calls `fd_step_study(self, x0)`, stores
  it in `step_study` and every later run of this driver reuses `step_study.chosen`.
  `OptResult.fd_step` = the fraction used.
- **Optimality report at the final `u*`:** rows and gradients recomputed by FD with the chosen
  step. Active: inequality rows with `g >= -active_tol`, bounds with scaled distance `<= active_tol`.
  Bound labels: `"<dv>:lb"`/`"<dv>:ub"` for scalars, `"<dv>[<i>]:lb"` for array elements.
  Multipliers: `scipy.optimize.nnls` on `∇f + Σ λ_a ∇g_a − Σ ν_lb e_i + Σ ν_ub e_i + Σ (μ⁺ − μ⁻) ∇h = 0`
  (unknowns ≥ 0; equality multiplier = μ⁺ − μ⁻). `kkt_residual` = inf-norm of that left side.
  `multipliers` has every g row, h row and bound label; inactive = 0.0.
  `converged = res.success and kkt_residual <= KKT_TOL and max(g, default=-inf) <= active_tol
  and max(|h|, default=0) <= active_tol` (scaled rows: stationarity alone does not prove
  feasibility). Cross-check: SLSQP's `res.multipliers` come equalities first, then inequalities;
  scipy's Lagrangian is f − λᵀc, so for inequalities (we pass c = −g) λ_scipy equals ours, and
  for equalities (c = h) ours = −λ_scipy. If they differ by more than 1e-3 on any row, `message`
  gets `"; multipliers differ from SLSQP by <max>"`.
- **MDA failure during a run:** `MDANotConverged` at a trial point ends the run. The result is built
  at the last iterate SLSQP accepted (its `callback`), or at `x0` if none, with
  `converged=False`, `kkt_residual=math.inf`, `multipliers={}`, active set from `g` and the bounds,
  and `message = "MDANotConverged at <x>: <original message>"`. If the MDA fails at `x0` itself,
  `run` raises `MDANotConverged` (there is no consistent point to report).
- **Counts:** `n_evaluations` per discipline and `n_mda_iterations` summed over the whole run,
  step study included; `wall_time_s` with `time.perf_counter`.
- **`fd_step_study(driver, x, steps)`:** for each step (default `DEFAULT_STUDY_STEPS`), the scaled
  FD Jacobian at `x` with the driver's scheme. `change_k = numpy.max(numpy.abs(D[k + 1] - D[k]) / numpy.maximum(numpy.abs(D[k]), 1.0))`
  (elementwise, all rows and columns). Plateau = the longest run of consecutive `k` with
  `change_k <= PLATEAU_TOL`, covering steps `i…j` (ties: the run with the larger steps);
  `chosen = steps[(i + j) // 2]`, where a run `k = a…b` covers steps `i = a`, `j = b + 1` (`change_k` compares steps k and k + 1; Sellar: k = 4…9, steps 1e-5…1e-11, chosen 1e-8). No `k` passes → `plateau=None`, `chosen=DEFAULT_FD_STEP`.
- **`multistart(driver, n_starts, seed)`:** `scipy.stats.qmc.LatinHypercube(d=n_u, rng=numpy.random.default_rng(seed))`,
  if the driver has no `step_study` and its options have `fd_step=None`, it first sets `driver.step_study = fd_step_study(driver, <problem initial design>)`, so the step never depends on the seed; then `n_starts` points scaled to the design box (`qmc.scale`), each run with `driver.run(x0=…)`;
  results in start order; a start whose `run` raises `MDANotConverged` (failure at `x0`) is skipped,
  so the list can be shorter than `n_starts`. For `IDF` the hypercube covers the design variables only.

### Data contracts
None.

### Run
None.

### Measurement
None.

## Files
- Create: `src/mdo/core/drivers.py`, `src/mdo/core/result.py`
- Modify: `src/mdo/core/__init__.py` — exports above
- Modify: `docs/knowledge/spec/2.2-mdo-core.md` — §*Drivers and result*: `ftol` default 1e-10, the `converged` rule with feasibility, the multiplier sign rule against scipy, `fd_step` as a fraction of the range, the four constants, `StepStudy` fields, `MDF.step_study`, bound labels for scalars, the MDA-failure rule, the multistart skip rule, the contiguity trap
- Tests: `tests/core/test_drivers.py`, `tests/core/test_sellar.py` (new test functions only)
- Must not change: `src/mdo/core/mda.py`, `problem.py`, `variables.py`, `discipline.py`, `errors.py`, `examples/`

## Plan steps

### P1 — MDF run with a fixed FD step (tracer bullet)
- **What:** `DriverOptions`, `OptResult`, `MDF.run` with `fd_step` given, the optimality report
  (active set, NNLS multipliers, KKT residual, SLSQP comparison), counts and timing.
- **Acceptance criterion:** with `DriverOptions(fd_step=1e-8)`, Sellar from the YAML start meets the
  *Validation* optimum, active set and multipliers.
- **Tests:** `tests/core/test_sellar.py::test_mdf_optimum`,
  `tests/core/test_sellar.py::test_mdf_multipliers_and_active_set`,
  `tests/core/test_drivers.py::test_early_stop_is_not_converged`,
  `tests/core/test_drivers.py::test_counts_and_labels`,
  `tests/core/test_drivers.py::test_analytic_multipliers`
- **Still failing after this step (owned by later steps):** `test_mdf_interior_local_optimum`,
  `test_step_study_sellar`, `test_step_study_no_plateau`, `test_default_step_from_study` (P2);
  `test_multistart_sellar`, `test_mda_failure_ends_run`, `test_mda_failure_at_start` (P3)

### P2 — Step study and the interior optimum
- **What:** `StepStudy`, `fd_step_study`, the constants, `fd_step=None` path and `MDF.step_study`.
- **Acceptance criterion:** the Sellar study at the YAML start gives plateau (1e-5, 1e-11) and
  chosen 1e-8; a default `MDF` run uses it; the interior local optimum is reported converged with
  `kkt_residual <= 1e-6`.
- **Tests:** `tests/core/test_drivers.py::test_step_study_sellar`,
  `tests/core/test_drivers.py::test_step_study_no_plateau` (a test discipline
  `y = x + 1e-3 * numpy.random.default_rng(int.from_bytes(numpy.float64(x).tobytes(), "little")).random()`,
  x ∈ [0, 1]: deterministic per point, uncorrelated between points, so neighbouring derivatives
  never agree (design session at x = 0.3: every change between 1e-2 and 9e1) → `plateau is None`,
  `chosen == 1e-6`),
  `tests/core/test_drivers.py::test_default_step_from_study`,
  `tests/core/test_sellar.py::test_mdf_interior_local_optimum`
- **Still failing after this step (owned by later steps):** `test_multistart_sellar`,
  `test_mda_failure_ends_run`, `test_mda_failure_at_start` (P3)

### P3 — Multistart, MDA failures and contract update
- **What:** `multistart`; the MDA-failure behaviour; P3's additions to 2.2.
- **Acceptance criterion:** the multistart and failure cases of *Validation*; `ruff format --check
  docs/knowledge/spec/2.2-mdo-core.md` passes.
- **Tests:** `tests/core/test_sellar.py::test_multistart_sellar`,
  `tests/core/test_drivers.py::test_mda_failure_ends_run`,
  `tests/core/test_drivers.py::test_mda_failure_at_start`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- FD step expressed as a fraction of the design-variable range, because SPECIFICATIONS §6 ("1e-6 of
  the variable range") and the Starship plateau (1e-7 to 1e-3 of the range) are stated that way (AH,
  design session 15 Dec 2026).
- Multipliers and KKT residual from our own NNLS on the active set, with SLSQP's multipliers only as
  a cross-check in `message`, because SLSQP (scipy 1.18) gives no bound multipliers and uses the
  c ≥ 0 convention; one computation gives one sign convention for every row (AH).
- An `MDANotConverged` inside a run ends it cleanly at the last accepted iterate with
  `converged=False`; no penalty value is returned to SLSQP, because a penalty breaks the smoothness
  SQP needs (primer §8) and a partial result must never look valid (AH).
- `ftol` default 1e-10 instead of 2.2's 1e-9 (AH, design session 15 Dec 2026): with 1e-9 SLSQP stops at the interior optimum with KKT 6.8e-6 (it stops on the change
  in f, not on stationarity); with 1e-12 and step 1e-8 it fails with "Positive directional
  derivative in linesearch" from the YAML start (f is only that precise through a 1e-8 MDA); 1e-10
  and 1e-11 converge with KKT ≤ 1e-6 in all 11 Sellar runs. 1e-10 keeps a decade of margin
  from the failing value.
- `converged` also requires feasibility of the scaled rows (`g <= active_tol`, `|h| <= active_tol`),
  a refinement of 2.2's rule, because the KKT residual measures stationarity only: an IDF stopped
  after one iteration has residual 7e-16 and consistency violation 4.3 (AH).
- Cold-start MDA at every point, because a warm start makes f depend on the history of the
  optimiser and turns the FD step study meaningless (AH).
- Blocked by #10, not only #9, so the queue stacks the four steps in one line (#9 → #10 → #11 →
  #12): #10 and #11 both edit `src/mdo/core/__init__.py`, `tests/core/test_sellar.py` and 2.2,
  and as siblings on #9 their PRs would conflict at merge (lesson from #16, which stacked on the
  wrong sibling) (AH-agent, 16 Dec 2026).
- Free: memo structure; private helpers and how the result is assembled; how the SLSQP run is
  aborted from inside a callback (a private exception is fine).
- `multistart` runs the step study once at the problem's initial design before the starts (when the driver has none and `fd_step` is None), and the interior-optimum test fixes `fd_step=1e-8`, because a study at the first Latin-hypercube point would make the step depend on the seed and the validated values were obtained with step 1e-8 (AH, preflight)

## Out of scope
- `IDF` — #12 (but `multistart` and `fd_step_study` already accept `"MDF | IDF"` in their annotations).
- Analytic or coupled derivatives for the optimiser, complex step.
- Other optimisers (trust-constr, IPOPT), heuristics, DoE ranking (#40), KS aggregation (later steps).
- Writing results to `results/` — studies do that.

## Validation
All values from the design-session prototype (numpy 2.5.3, scipy 1.18.1), Sellar from 2.2.
- **Global optimum (vertex)**, YAML start z = (5, 2), x = 1, defaults (GaussSeidel tol 1e-8, forward,
  step from the study): f* = 3.1833939516 (1e-4 relative; 2.2 gives 3.18339), z = (1.97764, 0),
  x = 0 (1e-3 absolute). Active = {"g1:upper", "z[1]:lb", "x:lb"} (as a set). Multipliers:
  g1:upper = 0.98684 ± 1e-3, z[1]:lb = 0.98159 ± 1e-3, x:lb = 0.00623 ± 5e-4 (FD-sensitive: 0.00720
  with step 1e-4), all others 0.0. `converged`, `kkt_residual <= 1e-6`. Note for the test comment:
  3 active constraints in 3 variables make the KKT system square, so the residual is ~1e-15 here
  whatever the gradient error; the error goes into the multipliers instead.
- **Interior local optimum** (non-vertex: this is where the KKT residual means something), start
  z = (-6.251, 1.577), x = 8.352, `DriverOptions(fd_step=1e-8)`: f = 4.1307589 ± 1e-6, z = (-1.71714, 0.13846), x = 0.11276
  (1e-3 absolute), active = {"g1:upper"}, multiplier 1.00767 ± 1e-3, `converged`, `kkt_residual <= 1e-6`.
- **Step study** at z = (5, 2), x = 1, forward: `plateau == (1e-5, 1e-11)`, `chosen == 1e-8`.
- **Multistart** `multistart(MDF(p, GaussSeidel(p)), n_starts=10, seed=0)`: 10 results, all
  `converged`, each objective equal to 3.1833939516 or 4.1307589 within 1e-6; at least one at
  f*. (Prototype: 6 global, 4 local; the test asserts the two-value set, not the split.)
- **Negative controls:**
  - early stop `DriverOptions(maxiter=1)` from the YAML start: `converged is False`,
    `kkt_residual > 1e-2` (prototype: 5.3);
  - feasibility rule: in every result of the tests above, `converged` implies
    `max(result.g) <= active_tol` and `max(abs(result.h), default=0) <= active_tol` (a property
    asserted in `test_counts_and_labels` and `test_multistart_sellar`; the case with
    success-like stationarity and violated rows is #12's early-stopped IDF);
  - MDA failure mid-run: test problem `a = 1 + x b`, `b = 2 + x a`, `f = (x − 2)² + 1e-3 a`,
    x ∈ [0, 1.5], x0 = 0.5, `GaussSeidel(max_iter=100)`, `DriverOptions(fd_step=1e-8)`
    (contraction x²: converges at x = 0.881, fails at x = 0.948): SLSQP's first line-search point
    x = 1.5 fails before any accepted iterate → `converged is False`, `"MDANotConverged"` in
    `message`, `result.x["x"] == 0.5`, `kkt_residual == math.inf`, `multipliers == {}`;
  - MDA failure at the start: same problem with x0 = 1.2 → `run` raises `MDANotConverged`;
    `multistart(driver, 10, seed=0)` → 6 results, all `converged is False` (starts 0.948, 1.103,
    1.209 and 1.491 skipped; the other 6 fail at x = 1.5 in their first line search);
  - no plateau: `test_step_study_no_plateau` above.
- **Analytic multipliers (independent oracle, KKT by hand)** in `test_analytic_multipliers`: a test discipline with design variables `a`, `b` (refs 1) and outputs `f = a² + b²`, `c = a + b`; start a = b = 1.5, `DriverOptions(fd_step=1e-8)`; all `converged`, `kkt_residual <= 1e-6`, values within 1e-4:
  - `c >= 1` (lower), a, b ∈ [−2, 2]: a = b = 0.5, f = 0.5, active {"c:lower"}, multiplier `c:lower` = 1.0;
  - `c == 1` (equals), same box: a = b = 0.5, multiplier `c:eq` = −1.0 (∇f + μ∇h = 0), and `message` does not contain "multipliers differ" (checks ours = −λ_scipy for equalities);
  - `c >= 1`, a ∈ [0.75, 2], b ∈ [−2, 2]: a = 0.75, b = 0.25, active {"c:lower", "a:lb"}, multipliers `c:lower` = 0.5, `a:lb` = 1.0.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
