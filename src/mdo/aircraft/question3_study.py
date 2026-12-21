"""Question 3: exploration of the design variables and what the gain is made of.

A Latin hypercube of the eight variables of :mod:`mdo.aircraft.question3` is evaluated with one
MDA per point (no optimisation) and the weighted trip fuel is regressed on the standardised
variables. The gain of the full optimum is split among four groups of variables (engine, planform,
thickness, cruise point) with the optima of their 15 subsets. Contract:
``docs/knowledge/spec/2.11-question3.md``, *Exploration and optimum*.
"""

from __future__ import annotations

import dataclasses
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import combinations

import numpy
from scipy.stats import qmc

from mdo.aircraft.mission_set import MissionMix
from mdo.aircraft.model import DESIGN_VARIABLES, DesignBox, ModelKnobs, RemodelSettings
from mdo.aircraft.question2_mix import MIX_BPR_BOUNDS
from mdo.aircraft.question3 import (
    Q3_VARIABLES,
    Q3Point,
    best_q3,
    question3_problem,
    solve_starts,
)
from mdo.aircraft.question3_margin import RETRY_STARTS
from mdo.core.errors import MDANotConverged
from mdo.core.mda import GaussSeidel
from mdo.core.problem import Problem

N_SAMPLES: int = 500
"""Points of each Latin hypercube."""

SEEDS: tuple[int, int] = (0, 1)
"""Seeds of the two hypercubes; the ranking must be the same in both."""

N_STARTS: int = 10
"""Starts of the final optimum (the rule of question 2, AH)."""

Q2_MIN: float = 0.95
"""Smallest leave-one-out Q² of the quadratic model for a valid ranking (AH, 21 Dec 2026)."""

RANK_TIE: float = 0.05
"""Two coefficients closer than this in absolute value in both seeds have no order to compare."""

GROUPS: Mapping[str, tuple[str, ...]] = {
    "engine": ("bpr", "thrust_toc_n"),
    "planform": ("wing_area_m2", "aspect_ratio", "sweep_c4_rad"),
    "thickness": ("thickness_mean",),
    "cruise": ("mach_cruise", "altitude_cruise_m"),
}
"""Groups of the split of the gain; t/c apart because it stops at a validity limit (AH)."""

MDA_TOL: float = 1e-8
"""Relative tolerance of the MDA of each point (SPECIFICATIONS §6, as question 3)."""

MDA_MAX_ITER: int = 100
"""Iteration limit of the MDA of each point (as question 3)."""

VIOLATION_TOL: float = 1e-6
"""A scaled constraint row above this is violated (the feasibility tolerance of the driver)."""


@dataclass(frozen=True)
class Exploration:
    """One hypercube: the points whose MDA converged, their fuel and the constraints they violate.

    ``designs`` has the columns of :data:`~mdo.aircraft.question3.Q3_VARIABLES` in SI (thrust per
    engine, N); ``violated_share`` the share (0 to 1) of those points that violates each
    constraint row, NaN if no point converged.
    """

    seed: int
    designs: numpy.ndarray  # (n_ok, 8), Q3_VARIABLES order, SI
    fuel_kg: numpy.ndarray  # (n_ok,)
    violated_share: Mapping[str, float]  # row label -> share of points with scaled g > 1e-6
    n_feasible: int
    n_failed: int  # MDANotConverged or ValueError


@dataclass(frozen=True)
class Regression:
    """Least-squares fit of the fuel on the standardised variables.

    ``q2_*`` are the leave-one-out Q² of the linear and of the full quadratic model, NaN when a
    point alone determines a term, so that it cannot be left out.
    """

    coefficients: Mapping[str, float]  # standardised linear regression, Q3_VARIABLES
    r2_linear: float
    q2_linear: float
    q2_quadratic: float


@dataclass(frozen=True)
class GainSplit:
    """Optimum of every subset of :data:`GROUPS` and the share of each group in the gain.

    Gains are fractions of the engine-only fuel, negative when fuel is saved. Keys of ``gains`` and
    ``points``: the groups that are free, in the order of :data:`GROUPS`, joined by ``"+"``.
    """

    gains: Mapping[str, float]  # "engine+planform" -> fuel / engine-only optimum - 1; "" -> 0
    points: Mapping[str, Q3Point]  # same keys but ""
    shapley: Mapping[str, float]
    first: Mapping[str, float]  # the group alone
    last: Mapping[str, float]  # the group added to the other three


def sample_designs(
    box: DesignBox,
    thrust_bounds_n: tuple[float, float],
    n: int = N_SAMPLES,
    seed: int = 0,
) -> numpy.ndarray:
    """Return the Latin hypercube of question 3, one row per point.

    ``scipy.stats.qmc.LatinHypercube(d=8, rng=numpy.random.default_rng(seed))``: the first seven
    fractions through :meth:`~mdo.aircraft.model.DesignBox.point`, with the BPR bounds of the mix
    (``MIX_BPR_BOUNDS``) instead of those of the box, the eighth scaled to the thrust bounds. The
    aspect ratio is sampled up to ``wing_span_max_m**2 / S``, so it is correlated with the area.

    Parameters
    ----------
    box : DesignBox
        Class-B bounds.
    thrust_bounds_n : tuple[float, float]
        Bounds of the TOC thrust per engine, N.
    n : int
        Number of points, >= 1.
    seed : int
        Seed of the hypercube.

    Returns
    -------
    numpy.ndarray
        Shape (n, 8), :data:`~mdo.aircraft.question3.Q3_VARIABLES` order, SI.

    Raises
    ------
    ValueError
        ``n < 1``.
    """
    if n < 1:
        raise ValueError(f"n must be >= 1, got {n!r}")
    mix_box = dataclasses.replace(box, bpr=MIX_BPR_BOUNDS)
    fractions = qmc.LatinHypercube(d=len(Q3_VARIABLES), rng=numpy.random.default_rng(seed)).random(
        n
    )
    low_n, high_n = thrust_bounds_n
    rows = []
    for u in fractions:
        point = mix_box.point(u[: len(DESIGN_VARIABLES)])
        point["thrust_toc_n"] = low_n + float(u[-1]) * (high_n - low_n)
        rows.append([point[name] for name in Q3_VARIABLES])
    return numpy.array(rows)


def explore(
    problem: Problem,
    box: DesignBox,
    thrust_bounds_n: tuple[float, float],
    n: int = N_SAMPLES,
    seed: int = 0,
) -> Exploration:
    """Latin hypercube of n points; one MDA per point, no optimisation.

    Parameters
    ----------
    problem : Problem
        :func:`~mdo.aircraft.question3.question3_problem` with the eight variables free.
    box, thrust_bounds_n, n, seed
        As :func:`sample_designs`; the thrust bounds are those of ``problem``.

    Returns
    -------
    Exploration
        A point whose MDA does not converge or whose model refuses it (``ValueError``) is counted
        in ``n_failed`` and left out of the rest.

    Raises
    ------
    ValueError
        ``n < 1``, or the design variables of ``problem`` are not the eight of question 3.
    """
    free = [dv.name for dv in problem.design_variables]
    if sorted(free) != sorted(Q3_VARIABLES):
        raise ValueError(f"explore needs the design variables {Q3_VARIABLES}, got {free}")
    mda = GaussSeidel(problem, tol=MDA_TOL, max_iter=MDA_MAX_ITER)
    designs, fuel_kg, violated = [], [], []
    n_failed = n_feasible = 0
    for row in sample_designs(box, thrust_bounds_n, n, seed):
        x = {name: float(value) for name, value in zip(Q3_VARIABLES, row, strict=True)}
        try:
            values = mda.solve(x).values
        except (MDANotConverged, ValueError):
            n_failed += 1
            continue
        _, g, h = problem.evaluate_functions(values)
        designs.append(row)
        fuel_kg.append(float(values[problem.objective.name]))
        violated.append(g > VIOLATION_TOL)
        n_feasible += not (violated[-1].any() or (numpy.abs(h) > VIOLATION_TOL).any())
    labels = problem.row_labels()[0]
    shares = numpy.mean(violated, axis=0) if violated else numpy.full(len(labels), math.nan)
    return Exploration(
        seed=seed,
        designs=numpy.reshape(designs, (-1, len(Q3_VARIABLES))),
        fuel_kg=numpy.array(fuel_kg),
        violated_share={label: float(share) for label, share in zip(labels, shares, strict=True)},
        n_feasible=n_feasible,
        n_failed=n_failed,
    )


def _standardised(values: numpy.ndarray, what: str) -> numpy.ndarray:
    """Return the columns minus their mean over their population standard deviation."""
    if (numpy.ptp(values, axis=0) == 0.0).any():
        raise ValueError(f"{what}: a constant column cannot be standardised")
    return (values - values.mean(axis=0)) / values.std(axis=0)


def _linear_terms(z: numpy.ndarray) -> numpy.ndarray:
    """Constant and the columns of ``z``."""
    return numpy.column_stack([numpy.ones(len(z)), z])


def _quadratic_terms(z: numpy.ndarray) -> numpy.ndarray:
    """Constant, the columns of ``z`` and their products z_i z_j, i <= j."""
    d = z.shape[1]
    products = [z[:, i] * z[:, j] for i in range(d) for j in range(i, d)]
    return numpy.column_stack([_linear_terms(z), *products])


def _loo_residuals(terms: numpy.ndarray, y: numpy.ndarray) -> numpy.ndarray:
    """Leave-one-out residuals r / (1 - h) of the least-squares fit of ``y`` on ``terms``.

    ``h`` are the leverages, the diagonal of the hat matrix. Removing point i changes the
    coefficients by -(XᵀX)⁻¹ x_i r_i / (1 - h_i) (Wikipedia, *Leverage (statistics)*, section on
    influence functions), so its residual becomes r_i + h_i r_i / (1 - h_i) = r_i / (1 - h_i). NaN
    where h = 1: that point alone fixes a term and the fit without it does not exist.
    """
    u, s, _ = numpy.linalg.svd(terms, full_matrices=False)
    basis = u[:, s > s[0] * max(terms.shape) * numpy.finfo(float).eps]
    leverage = numpy.sum(basis**2, axis=1)
    residuals = y - basis @ (basis.T @ y)
    left = 1.0 - leverage
    determined = left < 1e-10  # round-off of a leverage of 1
    return numpy.where(determined, math.nan, residuals / numpy.where(determined, 1.0, left))


def _q2(terms: numpy.ndarray, y: numpy.ndarray) -> float:
    """Q² = 1 - mean(e²) / var(y), e the leave-one-out residuals."""
    return float(1.0 - numpy.mean(_loo_residuals(terms, y) ** 2) / numpy.var(y))


def regress(designs: numpy.ndarray, fuel_kg: numpy.ndarray) -> Regression:
    """Least squares on standardised inputs and output (population standard deviation).

    Linear model: constant and the eight variables; quadratic model: also the 36 products
    z_i z_j (i <= j). The sample is correlated (area and aspect ratio), so the coefficients rank
    the variables; they are not shares of the variance.

    Parameters
    ----------
    designs : numpy.ndarray
        Shape (n, 8), :data:`~mdo.aircraft.question3.Q3_VARIABLES` order.
    fuel_kg : numpy.ndarray
        Shape (n,), kg.

    Returns
    -------
    Regression

    Raises
    ------
    ValueError
        Another shape, fewer points than terms of the quadratic model (45), a constant column
        (the fuel included).
    """
    x = numpy.asarray(designs, dtype=float)
    fuel = numpy.asarray(fuel_kg, dtype=float)
    d = len(Q3_VARIABLES)
    if x.ndim != 2 or x.shape[1] != d or fuel.shape != (len(x),):
        raise ValueError(f"expected designs (n, {d}) and fuel (n,), got {x.shape}, {fuel.shape}")
    n_terms = 1 + d + d * (d + 1) // 2
    if len(x) < n_terms:
        raise ValueError(f"the quadratic model needs {n_terms} points, got {len(x)}")
    z = _standardised(x, "designs")
    y = _standardised(fuel, "fuel_kg")
    linear = _linear_terms(z)
    solution = numpy.linalg.lstsq(linear, y, rcond=None)[0]
    return Regression(
        coefficients={
            name: float(value) for name, value in zip(Q3_VARIABLES, solution[1:], strict=True)
        },
        r2_linear=float(1.0 - numpy.mean((y - linear @ solution) ** 2)),  # var(y) = 1
        q2_linear=_q2(linear, y),
        q2_quadratic=_q2(_quadratic_terms(z), y),
    )


def ranking_failures(a: Regression, b: Regression) -> list[str]:
    """Reasons why the ranking is not valid; empty when it is.

    The quadratic model must reach :data:`Q2_MIN` in both seeds, and every pair of variables must
    have the same order of absolute coefficients in both, unless the two differ by less than
    :data:`RANK_TIE` in both.

    Parameters
    ----------
    a, b : Regression
        The regressions of the two seeds, in the order of :data:`SEEDS`.

    Returns
    -------
    list[str]
    """
    failures = [
        f"Q2 of the quadratic model {fit.q2_quadratic:.3f} below {Q2_MIN} in sample {number}"
        for number, fit in enumerate((a, b), start=1)
        if not fit.q2_quadratic >= Q2_MIN  # NaN fails
    ]
    for one, other in combinations(a.coefficients, 2):
        gap_a, gap_b = (abs(fit.coefficients[one]) - abs(fit.coefficients[other]) for fit in (a, b))
        tied = abs(gap_a) < RANK_TIE and abs(gap_b) < RANK_TIE
        if gap_a * gap_b < 0.0 and not tied:
            failures.append(f"{one} and {other} change order between the samples")
    return failures


def neo_start_optimum(problem: Problem) -> Q3Point:
    """Return the optimum of a problem of question 3 from the neo, as in the margin check.

    One start of :func:`~mdo.aircraft.question3.solve_starts`, completed to ``RETRY_STARTS`` if it
    does not converge, then :func:`~mdo.aircraft.question3.best_q3`; the first point, with
    ``converged`` False, when none converges.

    Raises
    ------
    MDANotConverged
        The MDA fails at the initial design.
    """
    points = solve_starts(problem, 1, retry_starts=RETRY_STARTS)
    if not any(point.converged for point in points):
        return points[0]
    return best_q3(points)


def shapley(gains: Mapping[frozenset[str], float]) -> dict[str, float]:
    """Shapley values of a set function given on every subset.

    By definition, the mean of what a player adds over every order of the n players. The players
    before it form the subset S in |S|! (n - |S| - 1)! of the n! orders, so v(S + i) - v(S) weighs
    1 / (n C(n - 1, |S|)). The values sum to v(all) - v(empty).

    Parameters
    ----------
    gains : Mapping[frozenset[str], float]
        Value of every subset of the players, the empty one included.

    Returns
    -------
    dict[str, float]
        Value of each player, in alphabetical order.

    Raises
    ------
    ValueError
        A subset missing.
    """
    players = sorted(frozenset().union(*gains))
    n = len(players)
    subsets = [frozenset(s) for size in range(n + 1) for s in combinations(players, size)]
    missing = [sorted(subset) for subset in subsets if subset not in gains]
    if missing:
        raise ValueError(f"the set function has no value for {missing}")
    return {
        player: math.fsum(
            (gains[subset | {player}] - gains[subset]) / (n * math.comb(n - 1, len(subset)))
            for subset in subsets
            if player not in subset
        )
        for player in players
    }


def split_gain(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> GainSplit:
    """Return the 15 optima of the subsets of GROUPS and the share of each group in the gain.

    One start each with the retry of the margin check; an unconverged subset is kept with
    ``converged`` False (the gate lists it), no ValueError.
    The variables of the groups of a subset are free. Without ``engine``, BPR and thrust are held
    at the engine-only optimum, the reference of the gains; the rest is held at the neo.

    Parameters
    ----------
    knobs, mix, settings, reference_dir
        As :func:`~mdo.aircraft.question3.question3_problem`.

    Returns
    -------
    GainSplit

    Raises
    ------
    MDANotConverged
        The MDA fails at the start of a subset.
    """

    def solve(groups: tuple[str, ...], fixed: Mapping[str, float] | None) -> Q3Point:
        free = [name for group in groups for name in GROUPS[group]]
        problem = question3_problem(knobs, mix, settings, free, fixed, reference_dir)
        return neo_start_optimum(problem)

    reference = solve(("engine",), None)
    engine = {name: reference.design[name] for name in GROUPS["engine"]}
    points = {"engine": reference}
    gains = {frozenset(): 0.0, frozenset({"engine"}): 0.0}
    for size in range(1, len(GROUPS) + 1):
        for groups in combinations(GROUPS, size):
            if groups == ("engine",):
                continue
            point = solve(groups, None if "engine" in groups else engine)
            points["+".join(groups)] = point
            fuel_ratio = point.weighted_trip_fuel_kg / reference.weighted_trip_fuel_kg
            gains[frozenset(groups)] = fuel_ratio - 1.0
    everything = frozenset(GROUPS)
    shares = shapley(gains)
    return GainSplit(
        gains={
            "+".join(group for group in GROUPS if group in subset): gain
            for subset, gain in gains.items()
        },
        points=points,
        shapley={group: shares[group] for group in GROUPS},
        first={group: gains[frozenset({group})] for group in GROUPS},
        last={group: gains[everything] - gains[everything - {group}] for group in GROUPS},
    )
