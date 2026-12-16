# 10 — Broyden and Newton MDA, analytic partials and convergence diagnostics

Implementation: S1 · Issue: #10 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.core import Problem, GaussSeidel, Newton, Broyden; from mdo.core.examples.sellar import SELLAR_YAML; p = Problem.from_yaml(SELLAR_YAML); x = {'z': [5.0, 2.0], 'x': 1.0}; print([type(m).__name__ + ' ' + str(m.solve(x).iterations) for m in (GaussSeidel(p), Newton(p), Broyden(p))])"`
Status: queued

## Goal
Add the two derivative-based MDA solvers of 2.2, `Newton` and `Broyden`, on the blocks that #9
defined, with analytic partials for Sellar and `Affine` and a finite-difference fallback for
disciplines without them. They exist because Gauss-Seidel slows down when a loop is weakly
contractive. The stiff `Affine` pair shows it: Gauss-Seidel needs ~306 iterations, Newton 2.
Consumer: #29 (aircraft MDA on a 5-level grid of the design box). It also sets the check of
analytic against FD partials required by SPECIFICATIONS §7.

## Done when
`.venv\Scripts\python -m pytest tests/core` passes: at Sellar z = (5, 2), x = 1, `Newton` (4
iterations) and `Broyden` (5) reach the reference values in fewer iterations than `GaussSeidel`
(7); on the stiff `Affine` pair (k = 0.975) `GaussSeidel(max_iter=100)` raises `MDANotConverged`
while `Newton` and `Broyden` converge in 2 iterations; Sellar and `Affine` analytic partials match
forward FD within 1e-6.

## Context to read
- `docs/knowledge/spec/2.2-mdo-core.md` §*Disciplines* (partials format) and §*Multidisciplinary analysis* (as updated by #9: blocks, residual, values from the last call)
- `src/mdo/core/mda.py` (whole file: `MDA`, blocks, `GaussSeidel`, `Jacobi`)
- `src/mdo/core/discipline.py` (`compute_partials`, `evaluate`)
- `src/mdo/core/examples/sellar.py`, `src/mdo/core/examples/toys.py`
- `tests/core/test_mda.py`, `tests/core/test_sellar.py` (existing tests are frozen; add new ones)
- `docs/primer/primer.tex` lines 640–647 (Newton, Broyden, N2 in the primer)

## Interfaces
```python
# src/mdo/core/mda.py
class Newton(MDA): ...    # signature of MDA.__init__ (2.2); exported from mdo.core
class Broyden(MDA): ...   # idem

FD_PARTIALS_REL_STEP: float = 1e-7   # forward FD step for partials: h = 1e-7 * max(|u_i|, ref)


# src/mdo/core/examples/sellar.py and toys.py: compute_partials implemented
# SellarDis1: d y1/d z = [[2 z0, 1]], d y1/d x = [[1]], d y1/d y2 = [[-0.2]]
# SellarDis2: d y2/d z = [[1, 1]], d y2/d y1 = [[sign(y1) * 0.5 / sqrt(|y1|)]]
# SellarObjective: d f/d z = [[0, 1]], d f/d x = [[2 x]], d f/d y1 = [[1]], d f/d y2 = [[-exp(-y2)]],
#                  d g1/d y1 = [[-1]], d g2/d y2 = [[1]]  (other pairs omitted = zero)
# Affine: d y/d u_i = [[c_i]]
```

Solver semantics (on an iterated block; one-discipline blocks are evaluated once, as in #9):
- Unknowns: the block's internal couplings flattened into one vector `y` (couplings in
  `Problem.couplings` order, arrays in C order). `F(y)` = outputs of a Jacobi-style evaluation of
  every block discipline at `y`; `r(y) = y - F(y)`; Jacobian `J = I - dF/dy`, assembled from each
  discipline's partials with respect to its internal-coupling inputs (missing pairs zero).
- Partials of a discipline: `compute_partials(inputs)`; if it returns `None`, forward FD on the
  internal-coupling inputs only, step `FD_PARTIALS_REL_STEP * max(|u_i|, ref)`, each perturbed call
  through `evaluate` (so it counts in `n_evaluations`). A returned array with the wrong shape raises
  `DisciplineEvaluationError`.
- `Newton`, iteration k: evaluate `F(y_k)` and `J(y_k)`, solve `J s = -r(y_k)`, `y_{k+1} = y_k + s`;
  residual (2.2 formula) between `y_k` and `y_{k+1}`. Evaluations per iteration: one per block
  discipline (+ FD calls).
- `Broyden` (Broyden 1965, "good" update; Martins & Ning 2022, ch. 3): before iterating, evaluate `F(y_0)`
  and `B_0 = J(y_0)` (the Newton Jacobian at the guess). Iteration k: solve `B_k s = -r(y_k)`,
  `y_{k+1} = y_k + s`, evaluate `F(y_{k+1})`, compute the residual between `y_k` and `y_{k+1}` and
  check convergence **before** updating B; only if not converged update
  `B_{k+1} = B_k + ((Δr - B_k s) s^T) / (s^T s)` with `Δr = r(y_{k+1}) - r(y_k)`. Evaluations:
  iterations + 1. (On the stiff pair the 2nd step is exactly s = 0, so `s^T s = 0` would put NaN in B
  if the update ran first; verified with a prototype: Newton 4, Broyden 5, GS 7 iterations.)
- `MDAResult.values` follows #9's rule (every output from the last call of its discipline): for
  Newton the outputs evaluated at the last `y_k`, not the extrapolated `y_{k+1}`.
- A singular `J` or `B` (`numpy.linalg.LinAlgError`) raises `MDANotConverged` whose message
  contains `"singular"`, with the state at that iteration.
- `MDANotConverged` message (all four solvers; #9 already writes it for GS and Jacobi): solver
  class, block disciplines, iterations, last residual, coupling with the largest residual element.

### Data contracts
None.

### Run
None.

### Measurement
None.

## Files
- Modify: `src/mdo/core/mda.py` — `Newton`, `Broyden`, `FD_PARTIALS_REL_STEP`, partial assembly
- Modify: `src/mdo/core/__init__.py` — export `Newton`, `Broyden`
- Modify: `src/mdo/core/examples/sellar.py`, `src/mdo/core/examples/toys.py` — `compute_partials`
- Modify: `docs/knowledge/spec/2.2-mdo-core.md` — the solver semantics above under *Multidisciplinary analysis*, and `FD_PARTIALS_REL_STEP`
- Tests: `tests/core/test_mda.py`, `tests/core/test_sellar.py` (new test functions only)
- Must not change: `src/mdo/core/problem.py`, `variables.py`, `errors.py`; `GaussSeidel` and `Jacobi` behaviour

## Plan steps

### P1 — Analytic partials and Newton (tracer bullet)
- **What:** `compute_partials` of the three Sellar disciplines and `Affine`; the FD fallback;
  `Newton`. Sellar at z = (5, 2), x = 1 converges in 4 iterations to the reference.
- **Acceptance criterion:** partials vs forward FD within 1e-6 (absolute, at the *Validation*
  points); Newton matches the Sellar reference within 1e-6 relative in fewer iterations than
  Gauss-Seidel; stiff pair in 2 iterations; a discipline without partials (test subclass of
  `Affine` whose `compute_partials` returns `None`) gives the same Newton iterations and the same values
  (1e-9 relative tolerance), with more `n_evaluations`.
- **Tests:** `tests/core/test_sellar.py::test_partials_match_fd`,
  `tests/core/test_sellar.py::test_newton_reference`,
  `tests/core/test_mda.py::test_newton_stiff_pair`,
  `tests/core/test_mda.py::test_newton_fd_fallback`,
  `tests/core/test_mda.py::test_newton_singular_raises` (pair with k = 1.0: `I - dF/dy` singular)
- **Still failing after this step (owned by later steps):** `test_broyden_reference`,
  `test_broyden_stiff_pair` (P2). (`test_gauss_seidel_rate_diagnostic` already passes with #9.)

### P2 — Broyden and convergence diagnostics
- **What:** `Broyden`; the GS convergence-rate check through `residual_history`.
- **Acceptance criterion:** Broyden reaches the Sellar reference in 5 iterations (fewer than GS),
  stiff pair in 2; on the stiff pair `GaussSeidel(max_iter=1000)` converges and the ratio
  `residual_history[-1] / residual_history[-2]` equals k² = 0.950625 within 1e-3, and
  `GaussSeidel(max_iter=100)` raises with a message naming `"GaussSeidel"`, `"da"`, `"db"` and the
  coupling with the largest residual.
- **Tests:** `tests/core/test_sellar.py::test_broyden_reference`,
  `tests/core/test_mda.py::test_broyden_stiff_pair`,
  `tests/core/test_mda.py::test_gauss_seidel_rate_diagnostic` (already passes with #9),
  `tests/core/test_mda.py::test_not_converged_message` (GS message already passes with #9; also
  checks Newton and Broyden with `max_iter=1`)
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Partials: `compute_partials` when the discipline gives them, forward FD otherwise, because
  SPECIFICATIONS §7 asks to check analytic against FD partials and aircraft disciplines may come
  without them at first (AH, design session 15 Dec 2026).
- Broyden starts from the exact Jacobian at the guess (`B_0 = J(y_0)`), not the identity, because
  with `B_0 = I` the first step is a Jacobi step and Broyden loses its advantage (Sellar 6 vs 5
  iterations; at z = (-10, 0), x = 0 it needs 7 against GS 6) (AH).
- The "fewer iterations than Gauss-Seidel" criterion holds at the Sellar reference point only, and
  the stiff `Affine` pair is the case that shows the difference, because Sellar's loop is strongly
  contractive (dy1/dy2 · dy2/dy1 ≈ -0.02), so GS is already near-optimal on it (AH).
- No line search or damping in Newton/Broyden, because the project's loops are smooth and a
  failure must be visible as `MDANotConverged`, not hidden (AH).
- Free: how partials are assembled (dense matrix is fine: blocks have < 50 unknowns); private helpers.

## Out of scope
- Coupled derivatives of the whole MDA for the optimiser (direct/adjoint) — not planned; drivers use FD (#11).
- Complex step.
- Automatic choice of solver, relaxation, line search, warm starts.

## Validation
- Sellar, z = (5, 2), x = 1, guess = ones, tol 1e-8: reference y1 = 25.58830237, y2 = 12.05848815
  (1e-6 relative, 2.2). Iterations (design-session prototype): GS 7, Newton 4, Broyden 5.
- Partials checked at z = (5, 2), x = 1, y1 = 25.58830237, y2 = 12.05848815 and at
  z = (-1.71714, 0.13846), x = 0.11276, y1 = 3.16, y2 = 0.19895 (the second local optimum of #11),
  against forward FD with step 1e-7: 1e-6 absolute.
- Stiff pair (k = 0.975, #9 *Validation*): a = 59.74683544, b = 60.25316456 (exact linear
  solution). Newton and Broyden: 2 iterations, 1e-9 relative. GaussSeidel(max_iter=1000):
  converges in 306 ± 3 iterations; the error against the exact solution is ~1.9e-7 relative, so
  the check uses 1e-6. (The change-based stopping test underestimates the error by about
  ρ/(1 − ρ) ≈ 19: a lesson worth keeping in the test's comment.) The tail ratio of
  `residual_history` is k² = 0.950625 ± 1e-3 (spectral radius of the GS iteration on a linear
  2-cycle).
- Negative controls: pair with k = 1.0 → Newton raises `MDANotConverged` with `"singular"`;
  `GaussSeidel(max_iter=100)` on the stiff pair → `MDANotConverged`; a partials array of shape
  (2, 1) where (1, 1) is declared → `DisciplineEvaluationError`; a partial with flipped sign must
  make the comparison with FD fail (the partials check rejects a wrong analytic partial).

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
