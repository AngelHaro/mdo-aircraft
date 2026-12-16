# 9 — Variables, disciplines, Gauss-Seidel and Jacobi MDA with N2 feedback report

Implementation: S1 · Issue: #9 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.core import Problem, GaussSeidel, n2_report; from mdo.core.examples.sellar import SELLAR_YAML; p = Problem.from_yaml(SELLAR_YAML); r = GaussSeidel(p).solve({'z': [5.0, 2.0], 'x': 1.0}); print(r.iterations, r.values['y1'], r.values['y2'], n2_report(p))"`
Status: queued

## Goal
Create the generic part of `mdo.core` that every later piece stands on: variables with units,
disciplines, the `Problem` (in code and from YAML), the block structure of the coupling graph and
the two fixed-point MDA solvers, plus the N2 feedback report. Sellar is the reference case. Consumers:
#10 (Newton, Broyden on the same blocks), #11/#12 (drivers call `MDA.solve` and
`Problem.evaluate_functions`), #20 onwards (aircraft disciplines subclass `Discipline`).

## Done when
`.venv\Scripts\python -m pytest tests/core` passes: Sellar MDA at z = (5, 2), x = 1 gives
y1 = 25.58830237, y2 = 12.05848815 (1e-6 relative) with `GaussSeidel` and `Jacobi`; `n2_report`
gives 1 → 1 feedbacks on Sellar and 2 → 0 on the reversed `Affine` chain; a unit mismatch raises
`UnitMismatchError` when the `Problem` is built.

## Context to read
- `docs/knowledge/spec/2.2-mdo-core.md` (whole file: the contract; every public name below is spelled there)
- `SPECIFICATIONS.md` §2.2 *MDO core* (lines 181–207) and §4 *Module rules* (lines 422–454)
- `.jaro/conventions.md` (Python blocks inside `docs/knowledge/spec/*.md` must pass `ruff format --check`)
- `src/mdo/__init__.py` (package docstring style)
- `pyproject.toml` (`[tool.setuptools.*]` and `[tool.pytest.ini_options]`: doctests run on `src`)

## Interfaces
Every name of 2.2 §*Errors*, §*Values and variables*, §*Disciplines*, §*Problem* (with its YAML
schema) and §*Multidisciplinary analysis* except `Broyden` and `Newton` (#10), with the exact
signatures written there. `src/mdo/core/__init__.py` re-exports: `MDOError`,
`ProblemDefinitionError`, `UnitMismatchError`, `DisciplineEvaluationError`, `MDANotConverged`,
`Value`, `Variable`, `Discipline`, `DesignVariable`, `Objective`, `Constraint`, `Problem`, `MDA`,
`MDAResult`, `N2Report`, `n2_report`, `GaussSeidel`, `Jacobi`.

New names (this step adds them to 2.2, see P3):

```python
# src/mdo/core/examples/toys.py
class Affine(Discipline):
    """y = constant + sum(c_i * u_i). Scalar inputs named by the keys of `coefficients`
    (in key order), one scalar output; all variables have unit `unit`, ref 1.0."""
    def __init__(self, output: str, coefficients: Mapping[str, float], constant: float = 0.0,
                 name: str | None = None, unit: str = "1") -> None

# src/mdo/core/examples/sellar.py
SELLAR_YAML: pathlib.Path    # = pathlib.Path(__file__).with_name("sellar.yaml")
class SellarDis1(Discipline): ...       # equations, bounds and trap: 2.2 §Sellar reference
class SellarDis2(Discipline): ...       # uses sqrt(abs(y1))
class SellarObjective(Discipline): ...  # outputs f, g1, g2

# src/mdo/core/mda.py
N2_EXHAUSTIVE_MAX: int = 8   # n2_report searches all permutations up to this many disciplines
```

Sellar variables: `z` shape `(2,)`, `x`, `y1`, `y2`, `f`, `g1`, `g2`; all unit `"1"`, `ref = 1.0`,
`lower`/`upper` `None` (the bounds live in the YAML design variables). `sellar.yaml` is the YAML
block of 2.2 §*YAML schema* verbatim, so the discipline names are `dis1`, `SellarDis2`,
`SellarObjective`.

Precisions of the contract (traps the contract does not spell out):
- `Problem` construction adds two rules to 2.2's list, each raising `ProblemDefinitionError`: design-variable names are unique (an item repeated in the `design_variables` list is not a YAML duplicate key, so the loader cannot catch it), and a discipline whose input is one of its own
  outputs raises `ProblemDefinitionError`.
- `Problem.couplings`: names that are an output of one discipline and an input of another, in order
  of first appearance as an output when walking the disciplines in the given order.
- Value types: a `DesignVariable`/parameter/YAML number for a scalar variable becomes a Python
  `float`; for an array variable a `float64` ndarray of the declared shape (`numpy.asarray(v, dtype=float)`).
  A shape that does not match raises `UnitMismatchError` (2.2: "same name, different unit or shape").
- `Problem.from_yaml`: a `class` string not of the form `"<module>:<Class>"`, a module or attribute
  that cannot be imported, or a class that is not a `Discipline` subclass raises
  `ProblemDefinitionError` naming the string. `kwargs` are passed as keyword arguments; `name`, if
  given, is passed as `name=`. The file is read with a `yaml.SafeLoader` subclass that refuses a
  key repeated in one mapping (`ProblemDefinitionError` naming the key and line): plain
  `safe_load` keeps the last duplicate silently, so a repeated key (e.g. `objective`, or `lower` inside one design variable) would drop the
  first one. Same rule as `mdo.common.data`'s private loader, which `mdo.core` must not import
  (2.2 layering: numpy, scipy and PyYAML only).
- Docstrings: ruff `D` (numpy convention) is enforced on `src` and on tests except `D103`; test
  modules need a module docstring and test-local helper classes a class docstring (as in
  `tests/test_environment.py`).
- `Problem.evaluate_functions(values)` and `Problem.row_labels()` exactly as 2.2 §*Scaling and sign
  convention*. A missing name in `values` raises `KeyError` naming it. Scalar labels have no index
  (`"g1:upper"`); array elements are `"<name>[<i>]:upper"` in C order.
- `Discipline.evaluate`: the inputs passed to `compute` are a new `dict` with exactly the declared
  input names; a missing input raises `KeyError` naming it. A returned scalar may be any real
  number type (`numpy.float64`, `int`); `evaluate` returns it as `float`. Returned arrays are
  copied as `float64`.

MDA semantics (the contract leaves the execution order implicit; this is the binding version):
- **Blocks.** Graph: node = discipline, edge d → e when an output of d is an input of e. Blocks =
  strongly connected components. Block order: a topological order of the condensed graph; when
  several blocks are ready, the one holding the smallest given index goes first. Inside a block,
  disciplines keep the given order.
- A block of one discipline is evaluated once, when reached. A block of two or more is solved by
  the MDA's iteration. Its unknowns are its **internal couplings**: outputs of a block discipline
  that are inputs of a block discipline, initial value `guess[name]` or `ref * ones(shape)`.
- `GaussSeidel`: one iteration evaluates the block disciplines in order, each with the newest
  values. `Jacobi`: every block discipline is evaluated with the values from the start of the
  iteration; the new outputs are written only after all of them have run.
- Residual of an iteration and convergence: 2.2 formula over the internal couplings of the block,
  old = values at the start of the iteration, new = after it. Converged when `<= tol` (that
  iteration counts).
- `MDAResult`: `values` holds the design variables, the parameters and every discipline output from
  the **last** call of its discipline; `iterations` and `residual_history` are summed and
  concatenated over the iterated blocks in block order (a problem without cycles: `0` and `()`);
  `n_evaluations` has every discipline name, counting only this solve.
- `max_iter` is per block. Exceeding it raises `MDANotConverged` (`result.converged == False`,
  `values` = state at the last iteration). The message names the solver class, the block's
  disciplines, the iteration count, the last residual and the coupling holding the largest
  residual element.
- `MDA.__init__`: `tol <= 0` or `max_iter < 1` raises `ValueError`. `solve`: `x` must hold exactly
  the design-variable names (a missing or extra name raises `ProblemDefinitionError` naming it);
  keys of `guess` must be couplings; values are converted as above.
- `n2_report`: feedbacks = number of **coupling names** whose producer comes after at least one
  of its consumers in the order. `reordered`: for `<= N2_EXHAUSTIVE_MAX` disciplines, the
  permutation with the fewest feedbacks, ties broken by the first permutation in
  `itertools.permutations(given order)`, so an optimal given order is returned unchanged. For more
  disciplines: the block order above, with every block's disciplines in the given order.

### Data contracts
None.

### Run
None.

### Measurement
None.

## Files
- Create: `src/mdo/core/__init__.py`, `src/mdo/core/errors.py`, `src/mdo/core/variables.py`, `src/mdo/core/discipline.py`, `src/mdo/core/problem.py`, `src/mdo/core/mda.py`
- Create: `src/mdo/core/examples/__init__.py`, `src/mdo/core/examples/sellar.py`, `src/mdo/core/examples/sellar.yaml`, `src/mdo/core/examples/toys.py`
- Modify: `pyproject.toml` — add `[tool.setuptools.package-data]` with `"mdo.core.examples" = ["*.yaml"]` and nothing else
- Modify: `docs/knowledge/spec/2.2-mdo-core.md` — the additions listed in P3
- Tests: `tests/core/test_variables.py`, `tests/core/test_problem.py`, `tests/core/test_mda.py`, `tests/core/test_sellar.py`, YAML fixtures `tests/core/data/*.yaml`
- Must not change: `src/mdo/common/` (#14), `src/mdo/__init__.py`

## Plan steps

### P1 — Variables, disciplines, Problem in code, Gauss-Seidel on Sellar (tracer bullet)
- **What:** `errors.py`, `variables.py`, `discipline.py`, `problem.py` (construction in code, rules,
  `evaluate_functions`, `row_labels`; no YAML yet), `mda.py` with `MDAResult`, `MDA`, the block
  structure and `GaussSeidel`; `examples/sellar.py` without `SELLAR_YAML`; `examples/toys.py`.
  Sellar from z = (5, 2), x = 1, default guess: converges in 7 iterations, `n_evaluations ==
  {"dis1": 7, "SellarDis2": 7, "SellarObjective": 1}` (built with `SellarDis1(name="dis1")`).
- **Acceptance criterion:** the Sellar reference values of *Validation* within 1e-6 relative; every
  construction error of *Validation* raises the named class.
- **Tests:** `tests/core/test_sellar.py::test_gauss_seidel_reference`,
  `tests/core/test_variables.py::test_variable_validation`,
  `tests/core/test_problem.py::test_construction_errors` (parametrised over the negative controls),
  `tests/core/test_problem.py::test_couplings_and_labels`,
  `tests/core/test_problem.py::test_evaluate_functions_scaling`,
  `tests/core/test_mda.py::test_discipline_output_errors`,
  `tests/core/test_mda.py::test_feed_forward_evaluated_once`,
  `tests/core/test_mda.py::test_max_iter_raises` (stiff `Affine` pair of *Validation*,
  `GaussSeidel(max_iter=100)`)
- **Still failing after this step (owned by later steps):** `test_jacobi_reference`,
  `test_n2_report_sellar`, `test_n2_report_reordering` (P2); `test_from_yaml_sellar`,
  `test_yaml_errors` (P3)

### P2 — Jacobi and the N2 report
- **What:** `Jacobi` (11 iterations on Sellar from the same point); `N2Report`, `n2_report`,
  `N2_EXHAUSTIVE_MAX`.
- **Acceptance criterion:** Jacobi reaches the same Sellar values; the N2 cases of *Validation*.
- **Tests:** `tests/core/test_sellar.py::test_jacobi_reference`,
  `tests/core/test_mda.py::test_jacobi_uses_previous_iterate` (on the `Affine` pair with
  `max_iter=1`: the iteration-1 state equals the analytic Jacobi update),
  `tests/core/test_mda.py::test_n2_report_sellar`, `tests/core/test_mda.py::test_n2_report_reordering`
- **Still failing after this step (owned by later steps):** `test_from_yaml_sellar`, `test_yaml_errors` (P3)

### P3 — YAML problems, Sellar file and contract update
- **What:** `Problem.from_yaml`, `sellar.yaml`, `SELLAR_YAML`, package data; 2.2 gains: the
  `toys.py` line in *Package layout* and the `Affine` signature, `SELLAR_YAML`, the unique design-variable name rule, the self-loop
  construction rule, the duplicate-key rule of the YAML reader, the *MDA semantics* bullets of this spec (blocks, Jacobi update, values from
  the last call, per-block `max_iter`) and the `n2_report` tie rule with `N2_EXHAUSTIVE_MAX`.
- **Acceptance criterion:** the YAML Sellar gives the same `MDAResult.values` as the code-built
  one; every YAML negative fixture raises `ProblemDefinitionError`; `ruff format --check
  docs/knowledge/spec/2.2-mdo-core.md` passes.
- **Tests:** `tests/core/test_problem.py::test_from_yaml_sellar`,
  `tests/core/test_problem.py::test_yaml_errors` (parametrised over `tests/core/data/bad_*.yaml`)
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Only the cycles are iterated (strongly connected components, Tarjan or equivalent); disciplines
  outside a cycle are evaluated once in block order, because recomputing feed-forward disciplines
  (geometry, constraints) every sweep wastes evaluations and would bias the MDF vs IDF evaluation
  comparison of #41; it is how OpenMDAO groups its solvers (AH, design session 15 Dec 2026).
- The N2 reordering is a report only: the MDA runs the given order (inside each block), because
  the discipline order is a visible decision in the YAML; the user applies it (AH).
- `n2_report` searches exhaustively up to 8 disciplines (8! = 40,320 orders), because the aircraft
  has 6–7 disciplines and an exact answer is cheap at that size (AH).
- Default guess `ref * ones`, residual and `MDANotConverged` exactly as 2.2, because #8 fixed them (AH).
- `Affine` lives in `mdo.core.examples` and not in the tests, because #10 (stiff pair, partials),
  #11 and the docs reuse it (AH).
- Free: Tarjan vs another SCC algorithm; private helpers; how values are stored during iteration;
  fixture file names.
- Design-variable names must be unique when a `Problem` is built, because `design_variables` is a YAML list and the duplicate-key loader only sees repeated keys inside one mapping; without the rule a repeated name would build silently. (AH, preflight)

## Out of scope
- `Broyden`, `Newton`, `compute_partials` of Sellar and `Affine`, finite-difference partials — #10.
- Drivers, `OptResult`, scaling of the design vector — #11.
- Applying the N2 reordering inside the MDA; relaxation (under-relaxed Gauss-Seidel); warm starts.
- Unit conversion of any kind (2.2: exact strings only).

## Validation
- Sellar MDA at z = (5, 2), x = 1, guess = ones: y1 = 25.58830237, y2 = 12.05848815, 1e-6
  relative (OpenMDAO Sellar documentation, 2.2 §Sellar reference); both values also satisfy the
  two Sellar equations within 1e-7 absolute. Iterations from the design-session prototype
  (scipy-free, tol 1e-8): Gauss-Seidel 7, Jacobi 11; `SellarObjective` evaluated once:
  f = 1 + 2 + y1 + exp(-y2) = 28.58831, g1 = 3.16 - y1, g2 = y2 - 24 (1e-6 relative).
- Stiff `Affine` pair: `Affine("a", {"b": 0.975}, 1.0, name="da")`, `Affine("b", {"a": 0.975}, 2.0, name="db")`,
  objective `Affine("f", {"a": 1.0}, name="obj")`, no design variables;
  exact solution a = (1 + 2k)/(1 - k²) = 59.74683544, b = (2 + k)/(1 - k²) = 60.25316456 (k = 0.975).
  Gauss-Seidel contracts by k² = 0.950625 per iteration and needs ~306 iterations at tol 1e-8, so
  `max_iter=100` must raise `MDANotConverged` with `result.converged == False` and `iterations == 100`.
  (A problem with no design variable is valid; `solve({})`.)
- N2: Sellar in the YAML order → `feedbacks == 1`, `reordered == ("dis1", "SellarDis2", "SellarObjective")`,
  `feedbacks_reordered == 1` (a 2-cycle keeps one feedback in any order). Reversed chain
  `[Affine("c", {"b": 1.0}, name="dc"), Affine("b", {"a": 1.0}, name="db"), Affine("a", {"x": 1.0}, name="da")]`
  with design variable `x` and objective `c` → `feedbacks == 2`, `reordered == ("da", "db", "dc")`,
  `feedbacks_reordered == 0`; its MDA has `iterations == 0` and every discipline evaluated once.
- Negative controls (each must raise the named error, message naming the variable or discipline):
  `UnitMismatchError` — `Affine("b", {"a": 1.0}, unit="m")` feeding a consumer whose `b` is `"1"`;
  array vs scalar of the same name. `ProblemDefinitionError` — two disciplines producing the same
  output; duplicate discipline names; the same design-variable name twice; an input that is neither output, design variable nor
  parameter; a discipline consuming its own output; objective that is not an output; array
  objective; constraint with neither bound; constraint with `equals` and `upper`; design-variable
  bounds of the wrong shape; `lower >= upper` in any element. `ValueError` — `Variable` name
  `"2x"`, `ref = 0`, `lower > upper`; `GaussSeidel(p, tol=0)`. `DisciplineEvaluationError` —
  a test discipline returning a missing key, an extra key, a wrong shape, NaN, inf.
  YAML (`ProblemDefinitionError`): unknown top-level key, unknown key inside a design variable,
  `class: "mdo.core.examples.sellar.SellarDis1"` (no colon), `class: "mdo.core.examples.sellar:Nope"`,
  a class that is not a `Discipline`, the same design-variable name twice under `design_variables` (construction rule), a key repeated inside one mapping, e.g. `objective:` twice at top level (duplicate-key loader; message names the key and line).

## Pre-approved
Pre-approved: packages: none (numpy, scipy, pyyaml arrive with #6); downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
