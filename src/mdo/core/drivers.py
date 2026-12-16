"""Optimisation drivers: MDF on SLSQP with finite-difference gradients and an optimality report.

The optimiser sees the scaled problem of contract 2.2 §Problem: design vector ``x / ref``, scaled
objective and rows. Gradients are forward (or central) finite differences of every row together,
with a step given as a fraction of each design-variable range. At the final point the driver
recomputes the gradients and reports the active set, the Lagrange multipliers (non-negative least
squares on the KKT stationarity condition, primer §8 "Condiciones de optimalidad y
multiplicadores") and the KKT residual.
"""

from __future__ import annotations

import itertools
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy
from scipy import optimize
from scipy.stats import qmc

from mdo.core.errors import MDANotConverged, ProblemDefinitionError
from mdo.core.mda import MDA
from mdo.core.problem import Problem
from mdo.core.result import OptResult
from mdo.core.variables import Value, _coerce

KKT_TOL: float = 1e-6
"""``converged`` requires ``kkt_residual <= KKT_TOL``."""

DEFAULT_FD_STEP: float = 1e-6
"""Step (fraction of the range) when the study finds no plateau: SPECIFICATIONS §6."""

PLATEAU_TOL: float = 1e-4
"""Largest relative change between the derivatives of consecutive steps inside a plateau."""

DEFAULT_STUDY_STEPS: tuple[float, ...] = tuple(10.0**-k for k in range(1, 13))
"""Steps of :func:`fd_step_study`, fractions of the range: 1e-1 … 1e-12."""

_MULTIPLIER_CHECK_TOL = 1e-3  # largest |ours - SLSQP's| multiplier before ``message`` says so


@dataclass(frozen=True)
class StepStudy:
    """Finite-difference derivatives against the step, and the step chosen on their plateau.

    Parameters
    ----------
    steps : tuple[float, ...]
        Steps, fractions of each design-variable range, decreasing.
    derivatives : numpy.ndarray
        Shape ``(n_steps, n_rows, n_u)``: scaled ``d(row)/d(u)`` of the rows ``[f, g..., h...]``.
    plateau : tuple[float, float] or None
        ``(largest, smallest)`` step of the plateau; ``None`` if no consecutive pair agrees.
    chosen : float
        Middle step of the plateau, or ``DEFAULT_FD_STEP`` without one.
    """

    steps: tuple[float, ...]
    derivatives: numpy.ndarray
    plateau: tuple[float, float] | None
    chosen: float


@dataclass(frozen=True)
class DriverOptions:
    """Options of a driver run.

    Parameters
    ----------
    ftol : float
        SLSQP ``ftol`` on the scaled problem.
    maxiter : int
        SLSQP iteration limit.
    fd_step : float or None
        Finite-difference step as a fraction of each design-variable range; ``None``: chosen by
        :func:`fd_step_study` on the plateau.
    fd_scheme : {"forward", "central"}
        Finite-difference scheme.
    active_tol : float
        Scaled ``g`` (``g >= -active_tol``) or scaled bound distance counted as active.
    """

    ftol: float = 1e-10
    maxiter: int = 200
    fd_step: float | None = None
    fd_scheme: Literal["forward", "central"] = "forward"
    active_tol: float = 1e-6


class _Layout:
    """Flattening and scaling of the design variables (contract 2.2 §Problem, scaling).

    ``u = x / ref`` with the design variables in ``Problem.design_variables`` order, arrays in C
    order; bounds scaled the same way.
    """

    def __init__(self, problem: Problem) -> None:
        self.problem = problem
        self.names: list[str] = []
        self.shapes: list[tuple[int, ...]] = []
        self.slices: list[slice] = []
        refs: list[numpy.ndarray] = []
        lower: list[numpy.ndarray] = []
        upper: list[numpy.ndarray] = []
        self.bound_labels: list[tuple[str, str]] = []
        start = 0
        for dv in problem.design_variables:
            shape = problem.variables[dv.name].shape
            ref = dv.ref if dv.ref is not None else problem.variables[dv.name].ref
            size = math.prod(shape)
            self.names.append(dv.name)
            self.shapes.append(shape)
            self.slices.append(slice(start, start + size))
            start += size
            refs.append(numpy.full(size, float(ref)))
            lower.append(numpy.ravel(dv.lower).astype(float))
            upper.append(numpy.ravel(dv.upper).astype(float))
            elements = [dv.name] if shape == () else [f"{dv.name}[{i}]" for i in range(size)]
            self.bound_labels += [(f"{e}:lb", f"{e}:ub") for e in elements]
        self.ref = numpy.concatenate(refs)
        self.lower_x = numpy.concatenate(lower)
        self.upper_x = numpy.concatenate(upper)
        self.lower = self.lower_x / self.ref
        self.upper = self.upper_x / self.ref
        self.size = start

    def pack(self, x: Mapping[str, Value]) -> numpy.ndarray:
        """Scaled vector ``u`` of the design ``x`` (unscaled, every design-variable name)."""
        unknown = sorted(set(x) - set(self.names))
        if unknown:
            raise ProblemDefinitionError(f"{unknown} in x0 are not design variables")
        flat = [numpy.ravel(numpy.asarray(x[name], dtype=float)) for name in self.names]
        return numpy.concatenate(flat) / self.ref

    def unpack(self, u: numpy.ndarray) -> dict[str, Value]:
        """Unscaled design of the scaled vector ``u``."""
        return self.design(numpy.asarray(u, dtype=float) * self.ref)

    def design(self, x: numpy.ndarray) -> dict[str, Value]:
        """Unscaled design of the flat unscaled vector ``x``."""
        return {
            name: _coerce(x[part].reshape(shape) if shape else float(x[part][0]), shape)
            for name, shape, part in zip(self.names, self.shapes, self.slices, strict=True)
        }

    def initial(self) -> dict[str, Value]:
        """Return the problem's initial design."""
        return {dv.name: dv.initial for dv in self.problem.design_variables}


@dataclass
class _Point:
    """Rows ``[f, g..., h...]`` (scaled) and the full MDA state at one scaled point."""

    rows: numpy.ndarray
    values: dict[str, Value]


class _Evaluator:
    """Memoised evaluation of the scaled rows; counts evaluations and MDA iterations.

    Every distinct ``u`` is solved once, with a cold-start MDA (no guess), so the functions do not
    depend on the optimiser's history.
    """

    def __init__(self, problem: Problem, mda: MDA, layout: _Layout) -> None:
        self.problem = problem
        self.mda = mda
        self.layout = layout
        self.n_g = len(problem.row_labels()[0])
        self.counts = {discipline.name: 0 for discipline in problem.disciplines}
        self.mda_iterations = 0
        self._points: dict[bytes, _Point] = {}
        self._jacobians: dict[tuple[bytes, float, str], numpy.ndarray] = {}

    def point(self, u: numpy.ndarray) -> _Point:
        """Rows and state at ``u`` (solved once per distinct ``u``)."""
        u = numpy.ascontiguousarray(u, dtype=float)
        key = u.tobytes()
        cached = self._points.get(key)
        if cached is not None:
            return cached
        try:
            result = self.mda.solve(self.layout.unpack(u))
        except MDANotConverged as error:
            failed = error.result
            self._add_counts(failed.n_evaluations, failed.iterations)
            raise
        self._add_counts(result.n_evaluations, result.iterations)
        f, g, h = self.problem.evaluate_functions(result.values)
        point = _Point(numpy.concatenate(([f], g, h)), result.values)
        self._points[key] = point
        return point

    def _add_counts(self, n_evaluations: Mapping[str, int], iterations: int) -> None:
        for name, count in n_evaluations.items():
            self.counts[name] += count
        self.mda_iterations += iterations

    def jacobian(self, u: numpy.ndarray, step: float, scheme: str) -> numpy.ndarray:
        """Finite-difference Jacobian of every row with respect to ``u``, shape (rows, n_u).

        Component step (scaled units) ``h_i = step * (upper_i - lower_i)``, i.e. ``step`` times
        the range divided by ``ref``. Forward: ``u + h e_i``, or ``u - h e_i`` when the forward
        point leaves the box (the disciplines may be undefined outside it). Central: both sides,
        or the inward one-sided difference when one side leaves the box. Primer §8 "Derivadas":
        truncation error O(h) forward, O(h**2) central.
        """
        u = numpy.ascontiguousarray(u, dtype=float)
        key = (u.tobytes(), step, scheme)
        cached = self._jacobians.get(key)
        if cached is not None:
            return cached
        base = self.point(u).rows
        lower, upper = self.layout.lower, self.layout.upper
        jacobian = numpy.empty((base.size, u.size))
        for i in range(u.size):
            h = step * (upper[i] - lower[i])
            forward = u[i] + h <= upper[i]
            backward = u[i] - h >= lower[i]
            if scheme == "central" and forward and backward:
                plus, minus = self._moved(u, i, h), self._moved(u, i, -h)
                jacobian[:, i] = (plus - minus) / (2.0 * h)
            elif forward:
                jacobian[:, i] = (self._moved(u, i, h) - base) / h
            else:
                jacobian[:, i] = (base - self._moved(u, i, -h)) / h
        self._jacobians[key] = jacobian
        return jacobian

    def _moved(self, u: numpy.ndarray, i: int, h: float) -> numpy.ndarray:
        moved = u.copy()
        moved[i] += h
        return self.point(moved).rows


class MDF:
    """Multidisciplinary feasible architecture on SLSQP (primer §8, MDF).

    Every function evaluation solves the full MDA, cold-started, at the unscaled design.

    Parameters
    ----------
    problem : Problem
        The problem.
    mda : MDA
        The MDA solver of ``problem``.
    options : DriverOptions
        Optimiser options.

    Attributes
    ----------
    step_study : StepStudy or None
        Set by the first run when ``options.fd_step`` is ``None``; later runs reuse its step.
    """

    formulation: Literal["MDF"] = "MDF"

    def __init__(
        self, problem: Problem, mda: MDA, options: DriverOptions = DriverOptions()
    ) -> None:
        self.problem = problem
        self.mda = mda
        self.options = options
        self.step_study: StepStudy | None = None
        self._layout = _Layout(problem)

    def _evaluator(self) -> _Evaluator:
        return _Evaluator(self.problem, self.mda, self._layout)

    def run(self, x0: Mapping[str, Value] | None = None) -> OptResult:
        """Minimise the scaled objective from ``x0``.

        Parameters
        ----------
        x0 : Mapping[str, Value] or None
            Start design, unscaled; missing names take the problem's initial value; ``None``: the
            problem's initial design.

        Returns
        -------
        OptResult
            Optimum and optimality report at the last SLSQP iterate.
        """
        start = time.perf_counter()
        layout = self._layout
        evaluator = self._evaluator()
        u0 = layout.pack({**layout.initial(), **(x0 or {})})
        evaluator.point(u0)
        try:
            step = self._step(evaluator, u0)
        except MDANotConverged as error:  # at a point of the step study, not at x0
            wall_time_s = time.perf_counter() - start
            return self._failure(evaluator, u0, _Abort(error), math.nan, wall_time_s)
        scheme = self.options.fd_scheme
        n_g = evaluator.n_g

        accepted: list[numpy.ndarray] = []  # last iterate SLSQP accepted (callback)

        def rows(u: numpy.ndarray) -> numpy.ndarray:
            try:
                return evaluator.point(u).rows
            except MDANotConverged as error:
                raise _Abort(error) from error

        def jac(u: numpy.ndarray) -> numpy.ndarray:
            try:
                return evaluator.jacobian(u, step, scheme)
            except MDANotConverged as error:
                raise _Abort(error) from error

        def callback(xk: numpy.ndarray) -> None:
            accepted[:] = [numpy.array(xk, dtype=float)]

        # Trap (scipy 1.18.1): SLSQP misreads non-contiguous gradient arrays and returns wrong
        # "successful" results; every array handed to scipy is made contiguous.
        constraints = []
        if n_g:
            constraints.append(
                {
                    "type": "ineq",
                    "fun": lambda u: numpy.ascontiguousarray(-rows(u)[1 : 1 + n_g], dtype=float),
                    "jac": lambda u: numpy.ascontiguousarray(-jac(u)[1 : 1 + n_g], dtype=float),
                }
            )
        if rows(u0).size > 1 + n_g:
            constraints.append(
                {
                    "type": "eq",
                    "fun": lambda u: numpy.ascontiguousarray(rows(u)[1 + n_g :], dtype=float),
                    "jac": lambda u: numpy.ascontiguousarray(jac(u)[1 + n_g :], dtype=float),
                }
            )
        try:
            res = optimize.minimize(
                lambda u: float(rows(u)[0]),
                u0,
                jac=lambda u: numpy.ascontiguousarray(jac(u)[0], dtype=float),
                method="SLSQP",
                bounds=optimize.Bounds(layout.lower, layout.upper),
                constraints=constraints,
                options={"ftol": self.options.ftol, "maxiter": self.options.maxiter},
                callback=callback,
            )
        except _Abort as abort:
            u_last = accepted[0] if accepted else u0
            return self._failure(evaluator, u_last, abort, step, time.perf_counter() - start)
        u_final = numpy.ascontiguousarray(res.x, dtype=float)
        try:
            report = _optimality(evaluator, u_final, step, scheme, self.options.active_tol)
        except MDANotConverged as error:
            abort = _Abort(error)
            return self._failure(evaluator, u_final, abort, step, time.perf_counter() - start)
        message = str(res.message)
        difference = _slsqp_difference(res, report.multipliers, self.problem.row_labels())
        if difference is not None and difference > _MULTIPLIER_CHECK_TOL:
            message += f"; multipliers differ from SLSQP by {difference:.3e}"
        tol = self.options.active_tol
        point = evaluator.point(u_final)
        g, h = _split(point.rows, n_g)
        converged = bool(
            res.success
            and report.kkt_residual <= KKT_TOL
            and max(g, default=-math.inf) <= tol
            and max(numpy.abs(h), default=0.0) <= tol
        )
        return self._result(
            evaluator, u_final, report, converged, message, step, time.perf_counter() - start
        )

    def _step(self, evaluator: _Evaluator, u0: numpy.ndarray) -> float:
        """Return the finite-difference step of this run (fraction of the range).

        ``options.fd_step`` if given; otherwise the first run studies the step at its start
        (its evaluations count in that run) and every later run reuses ``step_study.chosen``.
        """
        if self.options.fd_step is not None:
            return float(self.options.fd_step)
        if self.step_study is None:
            self.step_study = _study(evaluator, u0, None, self.options.fd_scheme)
        return self.step_study.chosen

    def _failure(
        self,
        evaluator: _Evaluator,
        u: numpy.ndarray,
        abort: _Abort,
        step: float,
        wall_time_s: float,
    ) -> OptResult:
        """Build the result at ``u`` after an MDA failure: not converged, no multipliers, KKT inf.

        ``u`` is the last iterate SLSQP accepted (or the start); the active set comes from its
        ``g`` and the bounds. No penalty is returned to SLSQP: a penalty breaks the smoothness SQP
        needs and a partial result must never look valid (spec #11 Decisions).
        """
        error = abort.error
        failing = {name: _plain(error.result.values[name]) for name in self._layout.names}
        rows, lower, upper = _active_set(evaluator, u, self.options.active_tol)
        report = _Report(_active_labels(evaluator, rows, lower, upper), {}, math.inf)
        message = f"MDANotConverged at {failing}: {error}"
        return self._result(evaluator, u, report, False, message, step, wall_time_s)

    def _result(
        self,
        evaluator: _Evaluator,
        u: numpy.ndarray,
        report: _Report,
        converged: bool,
        message: str,
        step: float,
        wall_time_s: float,
    ) -> OptResult:
        """Assemble the ``OptResult`` at the scaled point ``u``."""
        point = evaluator.point(u)
        g, h = _split(point.rows, evaluator.n_g)
        outputs = {
            variable.name: point.values[variable.name]
            for discipline in self.problem.disciplines
            for variable in discipline.outputs
        }
        return OptResult(
            formulation="MDF",
            x=self._layout.unpack(u),
            objective=float(point.values[self.problem.objective.name]),
            outputs=outputs,
            g=g,
            h=h,
            active=report.active,
            multipliers=report.multipliers,
            kkt_residual=report.kkt_residual,
            converged=converged,
            message=message,
            n_evaluations=dict(evaluator.counts),
            n_mda_iterations=evaluator.mda_iterations,
            wall_time_s=wall_time_s,
            fd_step=step,
        )


def fd_step_study(
    driver: MDF | IDF,  # noqa: F821 - IDF is added by #12
    x: Mapping[str, Value],
    steps: Sequence[float] | None = None,
) -> StepStudy:
    """Finite-difference step study at the design ``x`` (primer §8, Starship lesson).

    For each step, the scaled Jacobian of every row with the driver's scheme. Between consecutive
    steps ``k`` and ``k + 1``, ``change_k = max(|D[k+1] - D[k]| / max(|D[k]|, 1))`` elementwise.
    The plateau is the longest run of consecutive ``k`` with ``change_k <= PLATEAU_TOL`` (ties: the
    run with the larger steps); a run ``k = a…b`` covers steps ``a…b+1`` and the chosen step is
    ``steps[(a + b + 1) // 2]``. Without a plateau the chosen step is ``DEFAULT_FD_STEP``.

    Parameters
    ----------
    driver : MDF or IDF
        The driver whose functions, scaling and scheme are studied.
    x : Mapping[str, Value]
        Design, unscaled; missing names take the problem's initial value.
    steps : Sequence[float] or None
        Steps as fractions of each design-variable range, positive and decreasing; default
        ``DEFAULT_STUDY_STEPS``.

    Returns
    -------
    StepStudy
        Derivatives against the step, plateau and chosen step.

    Raises
    ------
    ValueError
        If ``steps`` is empty, not positive or not strictly decreasing.
    """
    layout = driver._layout
    u = layout.pack({**layout.initial(), **x})
    return _study(driver._evaluator(), u, steps, driver.options.fd_scheme)


def _study(
    evaluator: _Evaluator, u: numpy.ndarray, steps: Sequence[float] | None, scheme: str
) -> StepStudy:
    """Run the step study of :func:`fd_step_study` with ``evaluator`` at the scaled ``u``."""
    steps = tuple(float(s) for s in (DEFAULT_STUDY_STEPS if steps is None else steps))
    if not steps or min(steps) <= 0 or any(b >= a for a, b in itertools.pairwise(steps)):
        raise ValueError(f"steps must be positive and strictly decreasing, got {steps}")
    derivatives = numpy.stack([evaluator.jacobian(u, step, scheme) for step in steps])
    changes = [
        float(numpy.max(numpy.abs(later - earlier) / numpy.maximum(numpy.abs(earlier), 1.0)))
        for earlier, later in itertools.pairwise(derivatives)
    ]
    best: tuple[int, int] | None = None  # (a, b) of the longest run of passing k
    k = 0
    while k < len(changes):
        if changes[k] > PLATEAU_TOL:
            k += 1
            continue
        a = k
        while k + 1 < len(changes) and changes[k + 1] <= PLATEAU_TOL:
            k += 1
        if best is None or k - a > best[1] - best[0]:
            best = (a, k)
        k += 1
    if best is None:
        return StepStudy(steps, derivatives, None, DEFAULT_FD_STEP)
    i, j = best[0], best[1] + 1
    return StepStudy(steps, derivatives, (steps[i], steps[j]), steps[(i + j) // 2])


def multistart(
    driver: MDF | IDF,  # noqa: F821 - IDF is added by #12
    n_starts: int = 10,
    seed: int = 0,
) -> list[OptResult]:
    """Run ``driver`` from Latin-hypercube starts over the design box (primer §8, multistart).

    If the driver has no step study and its ``fd_step`` is ``None``, the study is first run at
    the problem's initial design, so the step never depends on the seed. The starts are
    ``scipy.stats.qmc.LatinHypercube(d=n_u, rng=numpy.random.default_rng(seed))`` points scaled
    to the design-variable bounds (design variables only, also for IDF).

    Parameters
    ----------
    driver : MDF or IDF
        The driver; every start calls ``driver.run(x0=...)``.
    n_starts : int
        Number of starts.
    seed : int
        Seed of the hypercube.

    Returns
    -------
    list[OptResult]
        Results in start order; a start whose MDA fails at the start point itself
        (``MDANotConverged`` from ``run``) is skipped, so the list can be shorter than
        ``n_starts``.

    Raises
    ------
    MDANotConverged
        If the MDA fails at a point of the step study at the initial design: no step can be
        chosen for the starts (give ``DriverOptions.fd_step`` instead).
    """
    layout = driver._layout
    if driver.step_study is None and driver.options.fd_step is None:
        driver.step_study = fd_step_study(driver, layout.initial())
    sampler = qmc.LatinHypercube(d=layout.size, rng=numpy.random.default_rng(seed))
    starts = qmc.scale(sampler.random(n_starts), layout.lower_x, layout.upper_x)
    results = []
    for start in starts:
        try:
            results.append(driver.run(x0=layout.design(start)))
        except MDANotConverged:
            continue
    return results


class _Abort(Exception):  # noqa: N818 - control flow, not an error of the caller
    """Ends an SLSQP run from inside its functions when the MDA fails at a trial point."""

    def __init__(self, error: MDANotConverged) -> None:
        super().__init__(str(error))
        self.error = error


def _plain(value: Value) -> float | list:
    """Return a design value for a message: ``float`` or nested list."""
    return float(value) if numpy.ndim(value) == 0 else numpy.asarray(value).tolist()


@dataclass(frozen=True)
class _Report:
    active: tuple[str, ...]
    multipliers: dict[str, float]
    kkt_residual: float


def _split(rows: numpy.ndarray, n_g: int) -> tuple[numpy.ndarray, numpy.ndarray]:
    """``g`` and ``h`` parts of ``[f, g..., h...]``."""
    return rows[1 : 1 + n_g].copy(), rows[1 + n_g :].copy()


def _active_set(
    evaluator: _Evaluator, u: numpy.ndarray, active_tol: float
) -> tuple[list[int], list[int], list[int]]:
    """Return the indices of the active g rows, lower bounds and upper bounds at ``u``."""
    layout = evaluator.layout
    g, _ = _split(evaluator.point(u).rows, evaluator.n_g)
    rows = [j for j in range(g.size) if g[j] >= -active_tol]
    lower = [i for i in range(u.size) if u[i] - layout.lower[i] <= active_tol]
    upper = [i for i in range(u.size) if layout.upper[i] - u[i] <= active_tol]
    return rows, lower, upper


def _active_labels(
    evaluator: _Evaluator, rows: list[int], lower: list[int], upper: list[int]
) -> tuple[str, ...]:
    g_labels = evaluator.problem.row_labels()[0]
    bounds = evaluator.layout.bound_labels
    return (
        *(g_labels[j] for j in rows),
        *(bounds[i][0] for i in lower),
        *(bounds[i][1] for i in upper),
    )


def _optimality(
    evaluator: _Evaluator, u: numpy.ndarray, step: float, scheme: str, active_tol: float
) -> _Report:
    """Active set, multipliers and KKT residual at ``u`` (primer §8, KKT conditions).

    Stationarity ``∇f + Σ λ_a ∇g_a − Σ ν_lb e_i + Σ ν_ub e_i + Σ (μ⁺ − μ⁻) ∇h = 0`` solved for
    non-negative unknowns by ``scipy.optimize.nnls``; equality multiplier ``μ = μ⁺ − μ⁻``; the
    residual is the infinity norm of the left side.
    """
    n_g = evaluator.n_g
    jacobian = evaluator.jacobian(u, step, scheme)
    grad_f = jacobian[0]
    grad_g = jacobian[1 : 1 + n_g]
    grad_h = jacobian[1 + n_g :]
    rows, lower, upper = _active_set(evaluator, u, active_tol)
    identity = numpy.eye(u.size)
    columns = [
        *(grad_g[j] for j in rows),
        *(-identity[i] for i in lower),
        *(identity[i] for i in upper),
        *grad_h,
        *(-grad_h),
    ]
    if columns:
        matrix = numpy.ascontiguousarray(numpy.column_stack(columns), dtype=float)
        solution, _ = optimize.nnls(matrix, -grad_f)
        residual = float(numpy.max(numpy.abs(grad_f + matrix @ solution)))
    else:
        solution = numpy.zeros(0)
        residual = float(numpy.max(numpy.abs(grad_f), initial=0.0))
    g_labels, h_labels = evaluator.problem.row_labels()
    multipliers = dict.fromkeys(g_labels, 0.0)
    multipliers |= dict.fromkeys(h_labels, 0.0)
    for lb, ub in evaluator.layout.bound_labels:
        multipliers[lb] = multipliers[ub] = 0.0
    bounds = evaluator.layout.bound_labels
    k = 0
    for j in rows:
        multipliers[g_labels[j]] = float(solution[k])
        k += 1
    for i in lower:
        multipliers[bounds[i][0]] = float(solution[k])
        k += 1
    for i in upper:
        multipliers[bounds[i][1]] = float(solution[k])
        k += 1
    n_h = len(h_labels)
    for m, label in enumerate(h_labels):
        multipliers[label] = float(solution[k + m] - solution[k + n_h + m])
    return _Report(_active_labels(evaluator, rows, lower, upper), multipliers, residual)


def _slsqp_difference(
    res: optimize.OptimizeResult,
    multipliers: Mapping[str, float],
    labels: tuple[tuple[str, ...], tuple[str, ...]],
) -> float | None:
    """Largest difference between our row multipliers and SLSQP's, or ``None`` if not given.

    SLSQP returns equalities first, then inequalities, for its Lagrangian ``f - λᵀc``: with
    ``c = -g`` its inequality multipliers equal ours; with ``c = h`` ours are ``-λ_scipy``.
    """
    g_labels, h_labels = labels
    theirs = getattr(res, "multipliers", None)
    if theirs is None or len(theirs) != len(g_labels) + len(h_labels):
        return None
    ours = [-multipliers[label] for label in h_labels] + [multipliers[label] for label in g_labels]
    return float(numpy.max(numpy.abs(numpy.asarray(ours) - numpy.asarray(theirs)), initial=0.0))
