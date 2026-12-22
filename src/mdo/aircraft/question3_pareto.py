"""Question 3: weighted trip fuel against block time, and the cost index each trade implies.

The epsilon-constraint front of the remodelled A320: the problem of
:mod:`mdo.aircraft.question3` solved again with the block-time limit moved around the neo's. The
multiplier of that row is minus the slope of the front (primer §8, *Condiciones de optimalidad y
multiplicadores*: df*/dc = -lambda), so it gives the cost index of each point. Contract:
``docs/knowledge/spec/2.11-question3.md``, *Fuel-time front (#42)*.
"""

from __future__ import annotations

import dataclasses
import itertools
import math
import os
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

import numpy

from mdo.aircraft.mission_set import MissionMix, MissionSet
from mdo.aircraft.model import DESIGN_VARIABLES, ModelKnobs, RemodelSettings
from mdo.aircraft.question3 import (
    _ALTITUDE,
    _MDA_MAX_ITER,
    _MDA_TOL,
    ENGINE_VARIABLES,
    EXTRA_OUTPUTS,
    NEAR_TROPOPAUSE_M,
    Q3_VARIABLES,
    Q3Point,
    _point,
    _thrust_bounds_n,
    best_q3,
    question3_problem,
    tropopause_optimum,
)
from mdo.common.atmosphere import H_TROPOPAUSE_M
from mdo.core.drivers import KKT_TOL, MDF, DriverOptions, multistart
from mdo.core.errors import MDANotConverged
from mdo.core.mda import GaussSeidel
from mdo.core.problem import Problem
from mdo.core.result import OptResult
from mdo.core.variables import Value

TIME_FACTORS: tuple[float, ...] = tuple(round(0.970 + 0.005 * i, 3) for i in range(13))
"""Limits of the block time over the neo's: 0.970, 0.975, ..., 1.030."""

POPULATION: int = 80
"""Individuals of the genetic algorithm."""

GENERATIONS: int = 100
"""Generations of the genetic algorithm."""

N_POLISHED: int = 10
"""Individuals polished with gradients."""

RETRY_STARTS: int = 3
"""Starts of an optimisation whose first run does not converge."""

SLOPE_FACTORS: tuple[float, ...] = (0.985, 1.000, 1.015)
"""Time factors where the cost index is checked against the slope of the front."""

SLOPE_HALF_STEP: float = 5e-4
"""Half step, in time factor, of the central difference of that check."""

MACH_HALF_STEP: float = 1e-4
"""Half step in cruise Mach of the central difference of :func:`mach_cost_index`."""

OPERATION_VARIABLES: tuple[str, ...] = ("mach_cruise", _ALTITUDE)
"""The variables an operator chooses on a given aircraft."""

_TIME = "block_time_s"
_TIME_ROW = f"{_TIME}:upper"
_FD_STEP = 1e-6  # fraction of each range, step spec #42
_S_PER_MIN = 60.0
_FAILED_FUEL_KG = 1e6  # finite objectives and rows of an individual whose MDA fails
_FAILED_TIME_FACTOR = 10.0
_FAILED_ROW = 1e3
_POLISH_REL = 1e-5  # gate of step spec #42, Run
_BELOW_FRONT_REL = 1e-3
_SLOPE_REL = 1e-2
_ECON_MDA_TOL = 1e-10  # relative, below the fuel difference of MACH_HALF_STEP (about 1e-4)
_ECON_MDA_MAX_ITER = 200


@dataclass(frozen=True)
class FrontPoint:
    """One point of a front: the least fuel with the block time limited.

    ``cost_index_kg_per_min`` is not a number when the point did not converge.
    """

    time_factor: float  # limit of block_time_s over the neo's
    mean_time_min: float  # weighted mean over the departures
    point: Q3Point
    cost_index_kg_per_min: float


@dataclass(frozen=True)
class Individual:
    """One feasible design of the genetic algorithm; ``design`` in SI, by design variable."""

    design: Mapping[str, float]
    weighted_trip_fuel_kg: float
    time_factor: float


def _time_limit_s(problem: Problem) -> float:
    """Return the upper limit of ``block_time_s``, s, or raise ``ValueError`` without one."""
    for constraint in problem.constraints:
        if constraint.name == _TIME and constraint.upper is not None:
            return float(constraint.upper)
    raise ValueError(f"the problem has no {_TIME_ROW} row")


def with_time_factor(problem: Problem, factor: float) -> Problem:
    """Return ``problem`` with the upper limit of ``block_time_s`` multiplied by ``factor``.

    Parameters
    ----------
    problem : Problem
        A problem with a ``block_time_s:upper`` row, e.g. of
        :func:`~mdo.aircraft.question3.question3_problem`; it is not changed.
    factor : float
        Finite and > 0.

    Returns
    -------
    Problem

    Raises
    ------
    ValueError
        ``factor <= 0`` or not finite, or no ``block_time_s`` upper row.
    """
    if not (math.isfinite(factor) and factor > 0.0):
        raise ValueError(f"the time factor must be finite and > 0, got {factor!r}")
    limit_s = _time_limit_s(problem) * factor
    rows = [
        dataclasses.replace(row, upper=limit_s)
        if row.name == _TIME and row.upper is not None
        else row
        for row in problem.constraints
    ]
    return Problem(
        problem.disciplines,
        problem.design_variables,
        problem.objective,
        rows,
        problem.parameters or None,
        name=problem.name,
    )


def _range_ratio(mix: MissionMix) -> float:
    """Return the departure-weighted mean range over the design range."""
    return sum(m.weight * m.range_m for m in mix.missions) / mix.design_range_m


def mean_time_min(mix: MissionMix, block_time_s: float) -> float:
    """Return the block time averaged over the departures, min.

    ``block_time_s`` x (weighted mean range / design range) / 60: every mission flies at the same
    true airspeed and the block time is distance over airspeed.

    Parameters
    ----------
    mix : MissionMix
        Missions of the objective and the design range.
    block_time_s : float
        Block time of the design-range mission, s.
    """
    return block_time_s * _range_ratio(mix) / _S_PER_MIN


def cost_index_kg_per_min(problem: Problem, result: OptResult, mix: MissionMix) -> float:
    """Return the cost index an optimum implies, kg of fuel per minute of mean block time.

    lambda x 60 x design range / weighted mean range, with lambda [kg/s] the multiplier of
    ``block_time_s:upper`` times the objective ``ref`` over the constraint ``ref``: the fuel saved
    per second of block time allowed (envelope theorem; primer §8, *Condiciones de optimalidad y
    multiplicadores*: df*/dc = -lambda).

    Parameters
    ----------
    problem : Problem
        The problem solved.
    result : OptResult
        Its optimum.
    mix : MissionMix
        Missions of the objective and the design range.

    Returns
    -------
    float
        Positive when a minute saved costs fuel, 0 when the row is inactive, not a number when
        the driver gave no multipliers (an MDA failure).

    Raises
    ------
    KeyError
        No ``block_time_s:upper`` row in ``problem``.
    """
    if _TIME_ROW not in problem.row_labels()[0]:
        raise KeyError(f"the problem has no {_TIME_ROW} row")
    ref_s = next(
        row.ref for row in problem.constraints if row.name == _TIME and row.upper is not None
    )
    slope_kg_s = result.multipliers.get(_TIME_ROW, math.nan) * problem.objective.ref / ref_s
    return slope_kg_s * _S_PER_MIN / _range_ratio(mix)


def _optimum(
    problem: Problem, x0: Mapping[str, Value] | None = None, retry_starts: int = RETRY_STARTS
) -> OptResult:
    """Return the best optimum of ``problem`` by the rules of ``question3.solve_starts``.

    That function returns points without multipliers, hence this one: a run from ``x0`` (the
    initial design if None); if it does not converge, hypercube starts (seed 0) up to
    ``retry_starts`` in all; then the first unconverged run at the tropopause judged from both
    sides. The best is that of ``best_q3``; without a converged run, the first one.
    """
    mda = GaussSeidel(problem, tol=_MDA_TOL, max_iter=_MDA_MAX_ITER)
    driver = MDF(problem, mda, DriverOptions(fd_step=_FD_STEP))
    results = [driver.run(x0)]
    if not results[0].converged and retry_starts > 1:
        results.extend(multistart(driver, retry_starts - 1, seed=0))
    at_kink = [
        result
        for result in results
        if not result.converged
        and abs(result.x.get(_ALTITUDE, 0.0) - H_TROPOPAUSE_M) <= NEAR_TROPOPAUSE_M
    ]
    if at_kink:
        judged = tropopause_optimum(problem, at_kink[0].x, _FD_STEP)
        if judged is not None:
            results.append(judged)
    if not any(result.converged for result in results):
        return results[0]
    points = [_point(result, problem) for result in results]
    return results[points.index(best_q3(points))]


def pareto_front(
    problem: Problem,
    mix: MissionMix,
    factors: Sequence[float] = TIME_FACTORS,
    retry_starts: int = RETRY_STARTS,
) -> tuple[FrontPoint, ...]:
    """Return the fuel-time front by the epsilon-constraint method.

    One optimisation per factor, from the problem's initial design, with the block-time limit
    multiplied by the factor (primer §8, epsilon-constraint; no continuation between points).
    Each follows the rules of :func:`~mdo.aircraft.question3.solve_starts`.

    Parameters
    ----------
    problem : Problem
        A problem of :func:`~mdo.aircraft.question3.question3_problem`, its block-time limit
        being the neo's.
    mix : MissionMix
        Missions of the objective.
    factors : Sequence[float]
        Time factors, > 0.
    retry_starts : int
        Starts in all when the first run does not converge.

    Returns
    -------
    tuple[FrontPoint, ...]
        In the order of ``factors``; a point that did not converge is returned as such.

    Raises
    ------
    ValueError
        As :func:`with_time_factor`.
    MDANotConverged
        The MDA fails at the initial design.
    """
    front = []
    for factor in factors:
        limited = with_time_factor(problem, factor)
        result = _optimum(limited, retry_starts=retry_starts)
        point = _point(result, limited)
        front.append(
            FrontPoint(
                time_factor=float(factor),
                mean_time_min=mean_time_min(mix, point.outputs[_TIME]),
                point=point,
                # Multipliers away from an optimum are not the slope of the front.
                cost_index_kg_per_min=(
                    cost_index_kg_per_min(limited, result, mix) if result.converged else math.nan
                ),
            )
        )
    return tuple(front)


def front_slopes(
    problem: Problem,
    mix: MissionMix,
    factors: Sequence[float] = SLOPE_FACTORS,
    half_step: float = SLOPE_HALF_STEP,
) -> dict[float, float]:
    """Return minus the slope of the front, kg/min, by central differences.

    The check of the cost index by the envelope theorem: two optimisations per factor, at
    ``factor -/+ half_step``, that use no multiplier.

    Parameters
    ----------
    problem, mix
        As :func:`pareto_front`.
    factors : Sequence[float]
        Time factors of the check.
    half_step : float
        Half step in time factor.

    Returns
    -------
    dict[float, float]
        By factor; not a number when one of its two optimisations did not converge.
    """
    slopes = {}
    for factor in factors:
        fast, slow = pareto_front(problem, mix, (factor - half_step, factor + half_step))
        drop_kg = fast.point.weighted_trip_fuel_kg - slow.point.weighted_trip_fuel_kg
        converged = fast.point.converged and slow.point.converged
        step_min = mean_time_min(mix, 2.0 * half_step * _time_limit_s(problem))
        slopes[float(factor)] = drop_kg / step_min if converged else math.nan
    return slopes


def engine_only_design(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> dict[str, float]:
    """Return the design (SI) of the engine-only optimum at the neo's block time.

    BPR and TOC thrust free on the A320 wing at M 0.78, FL350: the reference of the gains of
    question 3 (``2.11-question3.md``, *What the gain is measured against*).

    Raises
    ------
    ValueError
        The optimisation does not converge.
    MDANotConverged
        The MDA fails at the neo.
    """
    problem = question3_problem(knobs, mix, settings, ENGINE_VARIABLES, reference_dir=reference_dir)
    result = _optimum(problem)
    if not result.converged:
        raise ValueError(f"the engine-only optimum did not converge: {result.message}")
    return dict(_point(result, problem).design)


def reference_problem(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Problem:
    """Return question 3 on the engine-only optimum aircraft, only its cruise point free.

    The aircraft of :func:`engine_only_design`, fixed; :data:`OPERATION_VARIABLES` are the design
    variables. Raises as :func:`engine_only_design`.
    """
    design = engine_only_design(knobs, mix, settings, reference_dir)
    fixed = {name: design[name] for name in Q3_VARIABLES if name not in OPERATION_VARIABLES}
    return question3_problem(knobs, mix, settings, OPERATION_VARIABLES, fixed, reference_dir)


def reference_front(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    factors: Sequence[float] = TIME_FACTORS,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> tuple[FrontPoint, ...]:
    """Return the front of the reference aircraft flown at other speeds.

    The engine-only optimum aircraft (A320 wing) with only cruise Mach and altitude free: its
    distance to :func:`pareto_front` at each time is what the redesign gives.

    Parameters
    ----------
    knobs, mix, settings, reference_dir
        As :func:`~mdo.aircraft.question3.neo_limits`.
    factors : Sequence[float]
        Time factors, > 0.

    Returns
    -------
    tuple[FrontPoint, ...]
        In the order of ``factors``.

    Raises
    ------
    ValueError
        As :func:`with_time_factor`, or the engine-only optimum does not converge.
    MDANotConverged
        The MDA fails at the neo.
    """
    return pareto_front(reference_problem(knobs, mix, settings, reference_dir), mix, factors)


def mach_cost_index(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    machs: Sequence[float],
    altitude_cruise_m: float = 10668.0,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> tuple[float, ...]:
    """Return the cost index, kg/min, at which the reference aircraft flies each Mach.

    -d(weighted trip fuel) / d(mean block time) of the aircraft of :func:`engine_only_design` by
    central difference (Mach +/- :data:`MACH_HALF_STEP`) at a fixed altitude, with the analysis
    alone and no constraint: the ECON Mach of Airbus, *Getting to Grips with the Cost Index*
    (1998), Fig. 27, minimises fuel + cost index x time at a flight level.

    Parameters
    ----------
    knobs, mix, settings, reference_dir
        As :func:`reference_front`.
    machs : Sequence[float]
        Cruise Mach numbers.
    altitude_cruise_m : float
        Pressure altitude, m; FL350 by default.

    Returns
    -------
    tuple[float, ...]
        In the order of ``machs``.

    Raises
    ------
    ValueError
        The engine-only optimum does not converge.
    MDANotConverged
        The analysis fails at the neo or at a Mach.
    """
    design = engine_only_design(knobs, mix, settings, reference_dir)
    aircraft = MissionSet(
        mix,
        knobs,
        _thrust_bounds_n(reference_dir),
        reference_dir,
        inner_tol=_ECON_MDA_TOL,
        inner_max_iter=_ECON_MDA_MAX_ITER,
        mode="anchored",
        design_variables=DESIGN_VARIABLES,
        settings=settings,
        extra_outputs=EXTRA_OUTPUTS,
    )

    def fuel_and_time(mach: float) -> tuple[float, float]:
        values = aircraft.evaluate({**design, _ALTITUDE: altitude_cruise_m, "mach_cruise": mach})
        return (
            float(values["weighted_trip_fuel_kg"]),
            mean_time_min(mix, float(values[_TIME])),
        )

    indices = []
    for mach in machs:
        slow_kg, slow_min = fuel_and_time(mach - MACH_HALF_STEP)
        fast_kg, fast_min = fuel_and_time(mach + MACH_HALF_STEP)
        indices.append((fast_kg - slow_kg) / (slow_min - fast_min))
    return tuple(indices)


def operating_point(
    front: Sequence[FrontPoint], cost_index_kg_per_min: float
) -> dict[str, float] | None:
    """Return the point of a front an airline with that cost index chooses.

    Linear in the cost index between the first two neighbours that hold it.

    Parameters
    ----------
    front : Sequence[FrontPoint]
        By increasing time.
    cost_index_kg_per_min : float
        Cost of time over cost of fuel, kg/min.

    Returns
    -------
    dict[str, float] or None
        ``time_factor``, ``mean_time_min``, ``weighted_trip_fuel_kg`` and ``mach_cruise``; None
        outside the cost indices of the front.
    """

    def reported(p: FrontPoint) -> dict[str, float]:
        return {
            "time_factor": p.time_factor,
            "mean_time_min": p.mean_time_min,
            "weighted_trip_fuel_kg": p.point.weighted_trip_fuel_kg,
            "mach_cruise": p.point.design["mach_cruise"],
        }

    for first, second in itertools.pairwise(front):
        a, b = first.cost_index_kg_per_min, second.cost_index_kg_per_min
        if not min(a, b) <= cost_index_kg_per_min <= max(a, b):
            continue
        share = 0.0 if a == b else (cost_index_kg_per_min - a) / (b - a)
        after = reported(second)
        return {
            name: (1.0 - share) * v + share * after[name] for name, v in reported(first).items()
        }
    return None


def airline_cost_index(costs: Mapping[str, Sequence[float]]) -> dict[str, float]:
    """Return the lowest, base and highest cost index of an airline, kg/min.

    (crew + maintenance) / fuel price. Lowest: the low cost of time with the high fuel price;
    highest: the opposite.

    Parameters
    ----------
    costs : Mapping[str, Sequence[float]]
        ``crew_eur_per_min``, ``maintenance_eur_per_min`` and ``fuel_eur_per_kg``, each its low,
        base and high value (``beacon_2021`` of ``studies/q3_pareto/airline_cost_index.yaml``).

    Returns
    -------
    dict[str, float]
        ``low``, ``base`` and ``high``.
    """
    pairs = zip(costs["crew_eur_per_min"], costs["maintenance_eur_per_min"], strict=True)
    low, base, high = (crew + maintenance for crew, maintenance in pairs)
    cheap, middle, dear = costs["fuel_eur_per_kg"]
    return {"low": low / dear, "base": base / middle, "high": high / cheap}


def _objectives_and_rows(
    problem: Problem, design: Sequence[float]
) -> tuple[float, float, list[float], bool]:
    """Return fuel (kg), time factor, scaled rows without the time limit, and MDA success."""
    labels = problem.row_labels()[0]
    names = [dv.name for dv in problem.design_variables]
    x = {name: float(value) for name, value in zip(names, design, strict=True)}
    try:
        values = GaussSeidel(problem, tol=_MDA_TOL, max_iter=_MDA_MAX_ITER).solve(x).values
    except MDANotConverged:
        return _FAILED_FUEL_KG, _FAILED_TIME_FACTOR, [_FAILED_ROW] * (len(labels) - 1), False
    rows = problem.evaluate_functions(values)[1]
    return (
        float(values[problem.objective.name]),
        float(values[_TIME]) / _time_limit_s(problem),
        [float(row) for label, row in zip(labels, rows, strict=True) if label != _TIME_ROW],
        True,
    )


def nsga2_run(
    problem: Problem,
    population: int = POPULATION,
    generations: int = GENERATIONS,
    seed: int = 0,
    evaluate_map: Callable[[Callable, Iterable], Iterable] = map,
) -> tuple[tuple[Individual, ...], dict[str, int]]:
    """Run :func:`nsga2_front` and return its individuals and its counters.

    Parameters
    ----------
    problem, population, generations, seed
        As :func:`nsga2_front`.
    evaluate_map : Callable
        ``map`` or an equivalent that keeps the order, e.g. the ``map`` of a process pool: the
        individuals of a generation do not depend on each other, so the result is the same.

    Returns
    -------
    tuple[tuple[Individual, ...], dict[str, int]]
        The individuals, and ``evaluations``, ``mda_failures`` and ``feasible_last_generation``.

    Raises
    ------
    ImportError, ValueError
        As :func:`nsga2_front`.
    """
    _time_limit_s(problem)  # ValueError without the row
    if problem.row_labels()[1]:
        raise ValueError("the genetic algorithm takes no equality rows")
    try:
        import pymoo  # noqa: F401 - first: loaded submodules would hide that it is missing
        from pymoo.algorithms.moo.nsga2 import NSGA2
        from pymoo.config import Config
        from pymoo.core.problem import Problem as PymooProblem
        from pymoo.optimize import minimize
    except ImportError as error:
        raise ImportError("NSGA-II needs pymoo: pip install -e .[moo]") from error
    Config.warnings["not_compiled"] = False
    evaluate = partial(_objectives_and_rows, problem)
    counts = Counter(evaluations=0, mda_failures=0)

    class _Bridge(PymooProblem):
        def _evaluate(self, x: numpy.ndarray, out: dict[str, Any], *args: Any, **kwargs: Any):
            results = list(evaluate_map(evaluate, x.tolist()))
            out["F"] = numpy.array([[fuel_kg, factor] for fuel_kg, factor, _, _ in results])
            out["G"] = numpy.array([rows for _, _, rows, _ in results]).reshape(
                len(x), self.n_ieq_constr
            )
            counts["evaluations"] += len(results)
            counts["mda_failures"] += sum(not solved for *_, solved in results)

    bridge = _Bridge(
        n_var=len(problem.design_variables),
        n_obj=2,
        n_ieq_constr=len(problem.row_labels()[0]) - 1,
        xl=numpy.array([dv.lower for dv in problem.design_variables], dtype=float),
        xu=numpy.array([dv.upper for dv in problem.design_variables], dtype=float),
    )
    res = minimize(bridge, NSGA2(pop_size=population), ("n_gen", generations), seed=seed)
    feasible = int(numpy.sum(res.pop.get("CV") <= 0.0))
    stats = {**counts, "feasible_last_generation": feasible}
    if res.X is None:
        return (), stats
    names = [dv.name for dv in problem.design_variables]
    individuals = [
        Individual(dict(zip(names, x, strict=True)), fuel_kg, factor)
        for x, (fuel_kg, factor) in zip(res.X.tolist(), res.F.tolist(), strict=True)
    ]
    return tuple(sorted(individuals, key=lambda individual: individual.time_factor)), stats


def nsga2_front(
    problem: Problem,
    population: int = POPULATION,
    generations: int = GENERATIONS,
    seed: int = 0,
) -> tuple[Individual, ...]:
    """Return the fuel-time front by the genetic algorithm NSGA-II, without gradients.

    The two objectives are the weighted trip fuel and ``block_time_s`` over its limit in
    ``problem`` (the neo's); every other inequality row is a constraint. pymoo's NSGA-II (Deb et
    al., 2002) with its default operators. An individual whose MDA fails gets large finite
    objectives and rows, so it is never feasible.

    Parameters
    ----------
    problem : Problem
        A problem with scalar design variables, a ``block_time_s`` upper row and no equalities.
    population, generations, seed : int
        Size, length and seed of the run.

    Returns
    -------
    tuple[Individual, ...]
        Feasible non-dominated individuals of the last generation, by increasing time; empty when
        none is feasible.

    Raises
    ------
    ImportError
        pymoo (the extra ``[moo]``) is not installed.
    ValueError
        No ``block_time_s`` upper row, or an equality row.
    """
    return nsga2_run(problem, population, generations, seed)[0]


def polish(problem: Problem, individual: Individual) -> Q3Point:
    """Return the optimum reached with gradients from an individual, its time as the limit.

    Parameters
    ----------
    problem : Problem
        The problem given to :func:`nsga2_front`.
    individual : Individual
        Start of the run, by the rules of :func:`pareto_front`.

    Returns
    -------
    Q3Point
    """
    limited = with_time_factor(problem, individual.time_factor)
    return _point(_optimum(limited, individual.design), limited)


def polish_candidates(
    individuals: Sequence[Individual], count: int = N_POLISHED
) -> tuple[Individual, ...]:
    """Return ``count`` individuals evenly spaced in rank among those in the range of the front.

    The range is that of :data:`TIME_FACTORS`; all of them when there are fewer than ``count``.
    """
    inside = [i for i in individuals if TIME_FACTORS[0] <= i.time_factor <= TIME_FACTORS[-1]]
    if len(inside) <= count:
        return tuple(inside)
    ranks = numpy.linspace(0, len(inside) - 1, count).round().astype(int)
    return tuple(inside[rank] for rank in ranks)


def _front_failures(label: str, front: Sequence[FrontPoint]) -> list[str]:
    """Return the points of a front missing, not optimal, or not cheaper than the faster one."""
    failures = []
    if tuple(point.time_factor for point in front) != TIME_FACTORS:
        failures.append(f"{label}: its points are not the {len(TIME_FACTORS)} time factors")
    for p in front:
        # The driver's `converged` includes feasible within 1e-6 (scaled) and KKT <= KKT_TOL.
        if not (p.point.converged and p.point.kkt_residual <= KKT_TOL):
            failures.append(f"{label} {p.time_factor:.3f}: not converged")
    for fast, slow in itertools.pairwise(front):
        if not slow.point.weighted_trip_fuel_kg < fast.point.weighted_trip_fuel_kg:
            failures.append(f"{label} {slow.time_factor:.3f}: fuel does not decrease with time")
    return failures


def gate_failures(
    front: Sequence[FrontPoint],
    reference: Sequence[FrontPoint],
    individuals: Sequence[Individual],
    polished: Sequence[tuple[Q3Point, Q3Point]],
    slopes_kg_per_min: Mapping[float, float],
) -> list[str]:
    """Return the failing items of the gate of the study, empty when it is met.

    Both fronts: the 13 points of :data:`TIME_FACTORS` converged and the fuel strictly decreasing
    with time. Genetic algorithm: at least :data:`N_POLISHED` feasible individuals in that range,
    none below the front (linear in time) by more than 1e-3 relative; :data:`N_POLISHED` polished
    ones, each within 1e-5 relative in fuel of the optimum from the neo. Cost index within 1 % of
    the slope of the front at :data:`SLOPE_FACTORS`.

    Parameters
    ----------
    front, reference : Sequence[FrontPoint]
        Fronts of the redesigned and of the reference aircraft, by increasing time.
    individuals : Sequence[Individual]
        Of :func:`nsga2_front`.
    polished : Sequence[tuple[Q3Point, Q3Point]]
        Polished point and optimum from the neo at the same time.
    slopes_kg_per_min : Mapping[float, float]
        Of :func:`front_slopes`.
    """
    failures = [*_front_failures("front", front), *_front_failures("reference", reference)]
    inside = [i for i in individuals if TIME_FACTORS[0] <= i.time_factor <= TIME_FACTORS[-1]]
    if len(inside) < N_POLISHED:
        failures.append(f"nsga2: {len(inside)} feasible individuals, fewer than {N_POLISHED}")
    factors = [point.time_factor for point in front]
    fuels_kg = [point.point.weighted_trip_fuel_kg for point in front]
    for individual in inside if front else ():
        limit_kg = float(numpy.interp(individual.time_factor, factors, fuels_kg))
        if not individual.weighted_trip_fuel_kg >= limit_kg * (1.0 - _BELOW_FRONT_REL):
            failures.append(f"nsga2 {individual.time_factor:.4f}: below the front")
    if len(polished) < N_POLISHED:
        failures.append(f"polished: {len(polished)} points, fewer than {N_POLISHED}")
    for i, (point, optimum) in enumerate(polished):
        fuel_kg, optimum_kg = point.weighted_trip_fuel_kg, optimum.weighted_trip_fuel_kg
        if not (point.converged and optimum.converged):
            failures.append(f"polished {i}: not converged")
        elif not abs(fuel_kg / optimum_kg - 1.0) <= _POLISH_REL:
            failures.append(f"polished {i}: {fuel_kg:.3f} kg against {optimum_kg:.3f} kg")
    cost_index = {point.time_factor: point.cost_index_kg_per_min for point in front}
    for factor in SLOPE_FACTORS:
        slope = slopes_kg_per_min.get(factor, math.nan)
        if not abs(cost_index.get(factor, math.nan) - slope) <= _SLOPE_REL * abs(slope):
            failures.append(f"cost index {factor:.3f}: not the slope of the front")
    return failures
