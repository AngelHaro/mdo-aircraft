"""MDF against IDF on question 3 (SPECIFICATIONS §2.11, #41).

:class:`~mdo.aircraft.mission_set.MissionSet` closes the loop of every mission inside a discipline,
so question 3 has nothing to decouple outside. :func:`open_mission_problem` opens one mission: the
1 500 NM requirement mission with its seven disciplines exposed. :func:`compare` solves a problem
with MDF on Gauss-Seidel, MDF on Newton and IDF, from the same starts, and counts the discipline
calls of each. :func:`coupled_pair_problem` is a pair of affine disciplines with a known optimum
whose coupling strength can be chosen. Contract: ``docs/knowledge/spec/2.11-question3.md``,
*MDF against IDF (#41)*.
"""

from __future__ import annotations

import math
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

import numpy
from scipy.stats import qmc

from mdo.aircraft.constraints import CONSTRAINT_SPECS
from mdo.aircraft.mission_set import MissionMix
from mdo.aircraft.model import (
    DESIGN_VARIABLES,
    ModelKnobs,
    RemodelSettings,
    build_aircraft,
    solve_aircraft,
)
from mdo.aircraft.question2 import BEST_TIE_REL, H_MIN_BASE_M
from mdo.aircraft.question3 import (
    NEAR_TROPOPAUSE_M,
    TROPOPAUSE_LABEL,
    _neo_design,
    _side_of_tropopause,
    _thrust_bounds_n,
    neo_limits,
)
from mdo.common.atmosphere import H_TROPOPAUSE_M
from mdo.core.discipline import Discipline
from mdo.core.drivers import IDF, MDF, DriverOptions
from mdo.core.errors import DisciplineEvaluationError, MDANotConverged
from mdo.core.examples.toys import Affine
from mdo.core.mda import MDA, GaussSeidel, MDAResult, Newton
from mdo.core.problem import DesignVariable, Objective, Problem
from mdo.core.result import OptResult
from mdo.core.variables import Value, Variable

COUPLING_STRENGTHS: tuple[float, ...] = (0.0, 0.1, 0.3, 0.5, 0.7, 0.9, 0.975)
"""Coupling coefficients k of the analytical pair; Gauss-Seidel contracts it by k**2."""

ARCHITECTURES: tuple[str, ...] = ("mdf_gauss_seidel", "mdf_newton", "idf")
"""The architectures compared, in this order."""

OPEN_MISSION_CONSTRAINTS: tuple[str, ...] = tuple(
    key for key in CONSTRAINT_SPECS if key != "mtow_band"
)
"""Keys of the constraint registry in the open mission: all but the MTOW band (constant MTOW)."""

_MDA_OF_ARCHITECTURE: Mapping[str, type[MDA]] = {
    "mdf_gauss_seidel": GaussSeidel,
    "mdf_newton": Newton,
}
_Y1_CONSTANT = 0.5  # of the analytical pair, step spec #41
_Y2_CONSTANT = 0.3
_MDA_TOL = 1e-8  # relative, SPECIFICATIONS §6
_ALTITUDE = "altitude_cruise_m"
_RUN_ERRORS = (MDANotConverged, DisciplineEvaluationError, ValueError)


@dataclass(frozen=True)
class ArchitectureRun:
    """One architecture from every start; the tuples are in start order.

    ``objective`` in the unit of the problem's objective (NaN when the run raised);
    ``kkt_residual`` scaled (inf when the run raised); ``evaluations`` the ``evaluate`` calls of
    each discipline, the finite differences of the driver included and analytic partials not;
    ``mda_iterations`` the iterations of every MDA (0 for IDF); ``wall_time_s`` in s; ``design``
    of the best converged start, SI (empty when none converged). A start judged from both sides of
    the tropopause includes the cost of the two side runs.
    """

    architecture: str
    objective: tuple[float, ...]  # per start
    converged: tuple[bool, ...]
    kkt_residual: tuple[float, ...]
    evaluations: tuple[Mapping[str, int], ...]  # discipline calls per start
    mda_iterations: tuple[int, ...]
    wall_time_s: tuple[float, ...]
    design: Mapping[str, float]  # of the best converged start


def open_mission_problem(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Problem:
    """Return the 1 500 NM requirement mission, its disciplines exposed; minimum trip fuel.

    The anchored A320neo of question 3 on the requirement mission of ``mix`` (the one that sizes
    the ceiling), with the seven ``DESIGN_VARIABLES`` (bounds of
    :class:`~mdo.aircraft.model.DesignBox`) and the TOC thrust free, from the neo. Constraints:
    :data:`OPEN_MISSION_CONSTRAINTS`, with the take-off and landing lengths of
    :func:`~mdo.aircraft.question3.neo_limits`, the nacelle clearance 0.457 m and the block time
    of the neo on this mission. Without the balance rows, the mix and the design range, its
    optimum is not the one of question 3.

    Parameters
    ----------
    knobs : ModelKnobs
        Calibrated knobs (``load_knobs`` with the neo file).
    mix : MissionMix
        Its requirement mission gives payload (kg) and range (m).
    settings : RemodelSettings
        Options of the model (:func:`~mdo.aircraft.question3.default_settings`).
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    Problem

    Raises
    ------
    MDANotConverged
        The MDA fails at the neo (the limits); propagates unchanged.
    """

    def mission(**constraints: object) -> Problem:
        return build_aircraft(
            "neo",
            "anchored",
            "design",
            reference_dir,
            knobs,
            design_variables=DESIGN_VARIABLES,
            design_payload_kg=mix.requirement_payload_kg,
            design_range_m=mix.requirement_range_m,
            thrust_toc_bounds_n=_thrust_bounds_n(reference_dir),
            settings=settings,
            **constraints,
        )

    limits = neo_limits(knobs, mix, settings, reference_dir)
    neo = solve_aircraft(mission(), _neo_design(reference_dir)).values
    return mission(
        constraint_names=OPEN_MISSION_CONSTRAINTS,
        constraint_limits={
            "takeoff_field_length": limits.takeoff_field_length_m,
            "landing_field_length": limits.landing_field_length_m,
            "nacelle_clearance": H_MIN_BASE_M,
            "block_time": float(neo["block_time_s"]),
        },
    )


class QuadraticObjective(Discipline):
    """``f = (x - 1)**2 + y1**2 + y2**2``; inputs ``x``, ``y1``, ``y2``; output ``f``."""

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """The design variable and the two coupled outputs."""
        return (Variable("x", "1"), Variable("y1", "1"), Variable("y2", "1"))

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """The objective."""
        return (Variable("f", "1"),)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{"f": (x - 1)**2 + y1**2 + y2**2}``."""
        return {"f": (inputs["x"] - 1.0) ** 2 + inputs["y1"] ** 2 + inputs["y2"] ** 2}


def _check_coupling(k: float) -> None:
    if not 0.0 <= k < 1.0:
        raise ValueError(f"the coupling strength k must be in [0, 1), got {k!r}")


def coupled_pair_problem(k: float) -> Problem:
    """Return the analytical pair: ``y1 = 0.5 + x + k y2``, ``y2 = 0.3 + k y1``.

    Two :class:`~mdo.core.examples.toys.Affine` disciplines and :class:`QuadraticObjective`,
    minimised over x in [-5, 5] from 3. One Gauss-Seidel iteration multiplies the error by
    ``k**2``. The optimum is :func:`coupled_pair_optimum`.

    Parameters
    ----------
    k : float
        Coupling strength, in [0, 1).

    Returns
    -------
    Problem

    Raises
    ------
    ValueError
        ``k`` outside [0, 1).
    """
    _check_coupling(k)
    return Problem(
        [
            Affine("y1", {"x": 1.0, "y2": k}, _Y1_CONSTANT, name="pair_1"),
            Affine("y2", {"y1": k}, _Y2_CONSTANT, name="pair_2"),
            QuadraticObjective("objective"),
        ],
        [DesignVariable("x", -5.0, 5.0, initial=3.0)],
        Objective("f"),
        name=f"coupled_pair_{k:g}",
    )


def coupled_pair_optimum(k: float) -> tuple[float, float]:
    """Return the exact ``(x, f)`` of :func:`coupled_pair_problem`, by hand.

    With ``d = 1 - k**2`` the coupled outputs are ``y1 = (0.5 + 0.3 k + x)/d = b1 + a1 x`` and
    ``y2 = 0.3 + k y1 = b2 + a2 x``, so f is a parabola in x and ``df/dx = 0`` gives
    ``x = (1 - a1 b1 - a2 b2)/(1 + a1**2 + a2**2)``, inside [-5, 5] for every k in [0, 1).

    Parameters
    ----------
    k : float
        Coupling strength, in [0, 1).

    Returns
    -------
    tuple[float, float]

    Raises
    ------
    ValueError
        ``k`` outside [0, 1).

    Examples
    --------
    >>> coupled_pair_optimum(0.0)
    (0.25, 1.215)
    """
    _check_coupling(k)
    a1 = 1.0 / (1.0 - k**2)
    b1 = (_Y1_CONSTANT + _Y2_CONSTANT * k) * a1
    a2, b2 = k * a1, _Y2_CONSTANT + k * b1
    x = (1.0 - a1 * b1 - a2 * b2) / (1.0 + a1**2 + a2**2)
    return x, (x - 1.0) ** 2 + (b1 + a1 * x) ** 2 + (b2 + a2 * x) ** 2


class _CountedMDA:
    """An MDA that adds up its iterations, those of a solve that does not converge included.

    The driver's own count is lost when its run raises. The iterations of a solve stopped by an
    error of a discipline are not known and not counted.
    """

    def __init__(self, mda: MDA) -> None:
        self._mda = mda
        self.iterations = 0

    def solve(self, x: Mapping[str, Value], guess: Mapping[str, Value] | None = None) -> MDAResult:
        """Solve as the wrapped MDA and count."""
        try:
            result = self._mda.solve(x, guess)
        except MDANotConverged as error:
            self.iterations += error.result.iterations
            raise
        self.iterations += result.iterations
        return result


class _Architecture:
    """Builds the drivers of one architecture and adds up the MDA iterations of all of them."""

    def __init__(self, name: str, options: DriverOptions, mda_max_iter: int) -> None:
        self.name = name
        self.options = options
        self.mda_max_iter = mda_max_iter
        self._mdas: list[_CountedMDA] = []

    @property
    def mda_iterations(self) -> int:
        return sum(mda.iterations for mda in self._mdas)

    def driver(self, problem: Problem) -> MDF | IDF:
        """Return the driver of this architecture on ``problem``."""
        if self.name == "idf":
            return IDF(problem, self.options)
        solver = _MDA_OF_ARCHITECTURE[self.name]
        mda = _CountedMDA(solver(problem, tol=_MDA_TOL, max_iter=self.mda_max_iter))
        self._mdas.append(mda)
        return MDF(problem, mda, self.options)  # type: ignore[arg-type]


def _near_tropopause(problem: Problem, result: OptResult) -> bool:
    """Whether an unconverged run stopped at the tropopause with the altitude free around it."""
    if result.converged:
        return False
    bounds = {dv.name: (dv.lower, dv.upper) for dv in problem.design_variables}
    if _ALTITUDE not in bounds or not bounds[_ALTITUDE][0] < H_TROPOPAUSE_M < bounds[_ALTITUDE][1]:
        return False
    return abs(result.x[_ALTITUDE] - H_TROPOPAUSE_M) <= NEAR_TROPOPAUSE_M


def _judge_both_sides(
    problem: Problem, stopped: OptResult, driver_of: Callable[[Problem], MDF | IDF]
) -> OptResult | None:
    """Judge a run stopped at the tropopause by solving each side of it with its own driver.

    The rule of :func:`~mdo.aircraft.question3.tropopause_optimum` (D-AH-20261221-1500-1), which
    is fixed to MDF with Gauss-Seidel: both sides must converge; an optimum away from 11 000 m is
    kept (the better one); two held at 11 000 m with one objective are one optimum, with the
    larger KKT residual. IDF starts its copies at the outputs where the run stopped. None when the
    point is not accepted.
    """
    x0: dict[str, Value] = {**stopped.x, _ALTITUDE: H_TROPOPAUSE_M}
    held: list[OptResult] = []
    away: list[OptResult] = []
    for below in (True, False):
        driver = driver_of(_side_of_tropopause(problem, below))
        if isinstance(driver, IDF):
            x0 |= {name: stopped.outputs[name] for name in problem.couplings}
        result = driver.run(x0)
        if not result.converged:
            return None
        label = f"{_ALTITUDE}:{'ub' if below else 'lb'}"
        (held if label in result.active else away).append(result)
    if away:
        return min(away, key=lambda result: result.objective)
    lower, upper = held
    if not math.isclose(lower.objective, upper.objective, rel_tol=BEST_TIE_REL):
        return None
    return replace(
        lower,
        active=tuple(TROPOPAUSE_LABEL if a == f"{_ALTITUDE}:ub" else a for a in lower.active),
        kkt_residual=max(lower.kkt_residual, upper.kkt_residual),
        message="Optimum at the tropopause, from both sides",
    )


@dataclass(frozen=True)
class _Start:
    """One start of one architecture (see :class:`ArchitectureRun`)."""

    objective: float
    converged: bool
    kkt_residual: float
    evaluations: Mapping[str, int]
    mda_iterations: int
    wall_time_s: float
    design: Mapping[str, float]


def _run_start(
    problem: Problem,
    architecture: _Architecture,
    driver: MDF | IDF,
    x0: Mapping[str, float] | None,
) -> _Start:
    """Run ``driver`` from ``x0``; a run that raises is kept, unconverged, with its cost."""
    calls_before = {d.name: d.n_evaluations for d in problem.disciplines}
    iterations_before = architecture.mda_iterations
    clock_start_s = time.perf_counter()
    result: OptResult | None = None
    try:
        result = driver.run(x0)
        if _near_tropopause(problem, result):
            judged = _judge_both_sides(problem, result, architecture.driver)
            result = result if judged is None else judged
    except _RUN_ERRORS:
        pass  # of the run: result is None; of a side: the point is not accepted, the run stands
    return _Start(
        objective=math.nan if result is None else float(result.objective),
        converged=result is not None and result.converged,
        kkt_residual=math.inf if result is None else float(result.kkt_residual),
        evaluations={d.name: d.n_evaluations - calls_before[d.name] for d in problem.disciplines},
        mda_iterations=architecture.mda_iterations - iterations_before,
        wall_time_s=time.perf_counter() - clock_start_s,
        design={} if result is None else {name: float(v) for name, v in result.x.items()},
    )


def _hypercube_starts(problem: Problem, n: int, seed: int) -> list[dict[str, float]]:
    """Return the ``n`` starts of :func:`~mdo.core.drivers.multistart` with ``seed``."""
    if n == 0:
        return []
    variables = problem.design_variables
    lower = [float(dv.lower) for dv in variables]
    upper = [float(dv.upper) for dv in variables]
    sampler = qmc.LatinHypercube(d=len(variables), rng=numpy.random.default_rng(seed))
    points = qmc.scale(sampler.random(n), lower, upper)
    return [
        {dv.name: float(value) for dv, value in zip(variables, point, strict=True)}
        for point in points
    ]


def _best_design(starts: list[_Start]) -> Mapping[str, float]:
    """Return the design of the best converged start, by the rule of ``question3.best_q3``."""
    converged = [start for start in starts if start.converged]
    if not converged:
        return {}
    lowest = min(start.objective for start in converged)
    tied = [s for s in converged if s.objective - lowest <= BEST_TIE_REL * abs(lowest)]
    return min(tied, key=lambda start: start.kkt_residual).design


def compare(
    problem: Problem,
    options: DriverOptions,
    n_starts: int,
    seed: int = 0,
    mda_max_iter: int = 100,
) -> dict[str, ArchitectureRun]:
    """Solve ``problem`` with every architecture of :data:`ARCHITECTURES` from the same starts.

    The initial design first, then the ``n_starts - 1`` Latin-hypercube starts of
    :func:`~mdo.core.drivers.multistart` with ``seed``. The MDAs have a tolerance of 1e-8. A start
    whose run raises (``MDANotConverged``, ``DisciplineEvaluationError``, ``ValueError``) stays at
    its index, unconverged, with objective NaN, KKT residual inf and the calls made so far. A start
    that stops unconverged within ``NEAR_TROPOPAUSE_M`` of the tropopause is judged from both sides
    of it with the same architecture (D-AH-20261221-1500-1), and pays for the side runs.

    Parameters
    ----------
    problem : Problem
        Scalar design variables, minimised objective.
    options : DriverOptions
        The same for every architecture.
    n_starts : int
        Number of starts, >= 1.
    seed : int
        Seed of the hypercube.
    mda_max_iter : int
        Iteration limit of the MDAs.

    Returns
    -------
    dict[str, ArchitectureRun]
        By architecture, in the order of :data:`ARCHITECTURES`.

    Raises
    ------
    ValueError
        ``n_starts < 1``.
    """
    if n_starts < 1:
        raise ValueError(f"n_starts must be >= 1, got {n_starts!r}")
    x0s = [None, *_hypercube_starts(problem, n_starts - 1, seed)]
    runs = {}
    for name in ARCHITECTURES:
        architecture = _Architecture(name, options, mda_max_iter)
        driver = architecture.driver(problem)
        starts = [_run_start(problem, architecture, driver, x0) for x0 in x0s]
        runs[name] = ArchitectureRun(
            architecture=name,
            objective=tuple(start.objective for start in starts),
            converged=tuple(start.converged for start in starts),
            kkt_residual=tuple(start.kkt_residual for start in starts),
            evaluations=tuple(start.evaluations for start in starts),
            mda_iterations=tuple(start.mda_iterations for start in starts),
            wall_time_s=tuple(start.wall_time_s for start in starts),
            design=_best_design(starts),
        )
    return runs
