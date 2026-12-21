"""Margin check of question 3: the gain of a new wing against the uncertainty of the model.

The engine-only, full and t/c-fixed optima of question 3 (:mod:`mdo.aircraft.question3`, with the
balance rows) are solved again with the uncertain parameters of the model perturbed: Korn's
``kappa``, the factor on the wing-weight change and the factor on the climb thrust, one at a time,
at the eight corners of their box and in a Latin hypercube. Contract:
``docs/knowledge/spec/2.11-question3.md``, *Margin check*; the ranges are those of its table.
"""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import product

import numpy
from scipy.stats import qmc

from mdo.aircraft.mission_set import MissionMix
from mdo.aircraft.model import ModelKnobs, RemodelSettings
from mdo.aircraft.question3 import (
    _MDA_MAX_ITER,
    _MDA_TOL,
    ENGINE_VARIABLES,
    Q3_VARIABLES,
    NeoLimits,
    Q3Point,
    _point,
    best_q3,
    neo_limits,
    question3_problem,
    tropopause_optimum,
)
from mdo.common.atmosphere import H_TROPOPAUSE_M
from mdo.core.drivers import MDF, DriverOptions, multistart
from mdo.core.mda import GaussSeidel

GAIN_THRESHOLD: float = 0.01
"""Smallest saving (fraction of the engine-only fuel) that states question 3 as joint design."""

KAPPA_DELTA: float = 0.01
"""Half range of Korn's ``kappa`` around its nominal value (about +/- 0.011 in M_DD)."""

WING_WEIGHT_RANGE: tuple[float, float] = (0.8, 1.2)
"""Factor on the wing-weight change: Sforza's two Torenbeek factors (2.7-weights.md)."""

CLIMB_THRUST_RANGE: tuple[float, float] = (0.95, 1.05)
"""Factor on the climb thrust of the ceiling at fixed take-off thrust (D-AH-20261219-0100-1)."""

FIXED_THICKNESS: float = 0.119
"""Mean t/c of the A320 wing (``a320_identity.yaml``), held in the t/c-fixed problem."""

RETRY_STARTS: int = 3
"""Starts of an optimisation that did not converge from the neo, and of the near-limit rule."""

NEAR_LIMIT: float = 0.0005
"""A gain within this distance (0.05 points) of ``-GAIN_THRESHOLD`` is solved again."""

NEAR_TROPOPAUSE_M: float = 1.0
"""An unconverged start that stops this close to the tropopause is judged from both sides."""

TORENBEEK: str = "torenbeek"
"""The case with Torenbeek's drag divergence (kappa None): reported, outside gate and verdict."""

_ENDS = ("lo", "hi")


@dataclass(frozen=True)
class MarginCase:
    """One perturbed model: its name and its :class:`~mdo.aircraft.model.RemodelSettings`."""

    name: str
    settings: RemodelSettings


@dataclass(frozen=True)
class MarginResult:
    """The three optima of one case and its gains (fractions, negative when the wing saves fuel).

    ``gain`` = full / engine_only - 1; ``gain_fixed_thickness`` = fixed_thickness / engine_only - 1.
    """

    case: MarginCase
    neo: NeoLimits
    engine_only: Q3Point
    full: Q3Point
    fixed_thickness: Q3Point  # t/c 0.119
    gain: float  # full / engine_only - 1, negative when it saves fuel
    gain_fixed_thickness: float


def margin_cases(
    nominal: RemodelSettings, n_combined: int = 32, seed: int = 0
) -> tuple[MarginCase, ...]:
    """Return the cases of the margin check, in run order.

    ``nominal``; the six one-at-a-time ends ``kappa_plus``, ``kappa_minus``, ``wing_weight_low``,
    ``wing_weight_high``, ``climb_thrust_low``, ``climb_thrust_high``; the eight corners of the box
    ``corner_<kappa>_<wing>_<thrust>`` (each ``lo``/``hi``); ``torenbeek`` (kappa None); then
    ``lhs_00`` ... : ``scipy.stats.qmc.LatinHypercube(d=3, rng=numpy.random.default_rng(seed))``
    scaled uniformly to kappa +/- :data:`KAPPA_DELTA`, :data:`WING_WEIGHT_RANGE` and
    :data:`CLIMB_THRUST_RANGE` (the generator of :func:`mdo.core.drivers.multistart`).

    Parameters
    ----------
    nominal : RemodelSettings
        Settings of question 3 (:func:`~mdo.aircraft.question3.default_settings`); its
        ``k_wing_weight`` and ``k_climb_thrust`` are replaced in every perturbed case.
    n_combined : int
        Number of hypercube points, >= 0.
    seed : int
        Seed of the hypercube.

    Returns
    -------
    tuple[MarginCase, ...]

    Raises
    ------
    ValueError
        ``nominal.kappa`` is None or ``n_combined < 0``.
    """
    if nominal.kappa is None:
        raise ValueError("the nominal settings need a Korn kappa, got None")
    if n_combined < 0:
        raise ValueError(f"n_combined must be >= 0, got {n_combined!r}")
    kappa = nominal.kappa
    ranges = (
        (kappa - KAPPA_DELTA, kappa + KAPPA_DELTA),
        WING_WEIGHT_RANGE,
        CLIMB_THRUST_RANGE,
    )

    def case(name: str, k: float | None, wing: float, thrust: float) -> MarginCase:
        settings = dataclasses.replace(nominal, kappa=k, k_wing_weight=wing, k_climb_thrust=thrust)
        return MarginCase(name, settings)

    wing_0, thrust_0 = nominal.k_wing_weight, nominal.k_climb_thrust
    cases = [
        MarginCase("nominal", nominal),
        case("kappa_plus", ranges[0][1], wing_0, thrust_0),
        case("kappa_minus", ranges[0][0], wing_0, thrust_0),
        case("wing_weight_low", kappa, ranges[1][0], thrust_0),
        case("wing_weight_high", kappa, ranges[1][1], thrust_0),
        case("climb_thrust_low", kappa, wing_0, ranges[2][0]),
        case("climb_thrust_high", kappa, wing_0, ranges[2][1]),
    ]
    for ends in product((0, 1), repeat=3):
        values = [bounds[end] for bounds, end in zip(ranges, ends, strict=True)]
        cases.append(case("corner_" + "_".join(_ENDS[end] for end in ends), *values))
    cases.append(case(TORENBEEK, None, wing_0, thrust_0))
    if n_combined:
        sampler = qmc.LatinHypercube(d=3, rng=numpy.random.default_rng(seed))
        lower, upper = zip(*ranges, strict=True)
        points = qmc.scale(sampler.random(n_combined), lower, upper)
        width = max(2, len(str(n_combined - 1)))
        for i, (k, wing, thrust) in enumerate(points):
            cases.append(case(f"lhs_{i:0{width}d}", float(k), float(wing), float(thrust)))
    return tuple(cases)


def _optimum(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    free: Sequence[str],
    fixed_values: Mapping[str, float] | None,
    n_starts: int,
    reference_dir: str | os.PathLike[str],
) -> Q3Point:
    """Return the best of ``n_starts`` (``optimise_q3`` and ``best_q3``, balance rows included).

    A neo start that does not converge is completed to :data:`RETRY_STARTS` starts. The first
    unconverged start within :data:`NEAR_TROPOPAUSE_M` of the tropopause, where the model has a
    kink, is judged by :func:`~mdo.aircraft.question3.tropopause_optimum` and its result joins the
    starts. If none converges the neo start is returned unconverged, for :func:`verdict` and the
    gate to see.
    """
    problem = question3_problem(knobs, mix, settings, free, fixed_values, reference_dir)
    driver = MDF(
        problem,
        GaussSeidel(problem, tol=_MDA_TOL, max_iter=_MDA_MAX_ITER),
        DriverOptions(fd_step=None),
    )
    results = [driver.run()]
    starts = n_starts if results[0].converged else max(n_starts, RETRY_STARTS)
    if starts > 1:
        results.extend(multistart(driver, starts - 1, 0))
    at_kink = [
        result
        for result in results
        if not result.converged
        and abs(result.x.get("altitude_cruise_m", 0.0) - H_TROPOPAUSE_M) <= NEAR_TROPOPAUSE_M
    ]
    if at_kink:
        judged = tropopause_optimum(problem, at_kink[0].x)
        if judged is not None:
            results.append(judged)
    points = [_point(result, problem) for result in results]
    if not any(point.converged for point in points):
        return points[0]
    return best_q3(points)


def _gain(point: Q3Point, reference: Q3Point) -> float:
    """Relative change of the weighted trip fuel of ``point`` against ``reference``."""
    return point.weighted_trip_fuel_kg / reference.weighted_trip_fuel_kg - 1.0


def solve_case(
    knobs: ModelKnobs,
    mix: MissionMix,
    case: MarginCase,
    n_starts: int = 1,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> MarginResult:
    """Solve one case: the neo limits, then the engine-only, full and t/c-fixed optima.

    Each optimum is :func:`~mdo.aircraft.question3.optimise_q3` with the balance rows of #117
    and :func:`~mdo.aircraft.question3.best_q3` of ``n_starts`` under ``case.settings``; one that
    does not converge from the neo is solved again from :data:`RETRY_STARTS` starts, and from both
    sides of the tropopause if it stops there. A gain
    within :data:`NEAR_LIMIT` of ``-GAIN_THRESHOLD`` gets its engine-only and full problems
    solved again from :data:`RETRY_STARTS` starts (``2.11-question3.md``, *Margin check*).

    Parameters
    ----------
    knobs : ModelKnobs
        Calibrated knobs (``load_knobs`` with the neo file).
    mix : MissionMix
        Missions of the objective.
    case : MarginCase
        The perturbed settings.
    n_starts : int
        Starts of each optimisation, >= 1.
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    MarginResult

    Raises
    ------
    ValueError
        ``n_starts < 1``.
    MDANotConverged
        The MDA fails at the neo; propagates unchanged.
    """
    if n_starts < 1:
        raise ValueError(f"n_starts must be >= 1, got {n_starts!r}")
    settings = case.settings
    neo = neo_limits(knobs, mix, settings, reference_dir)
    thin_free = tuple(name for name in Q3_VARIABLES if name != "thickness_mean")

    def solve(starts: int) -> tuple[Q3Point, Q3Point]:
        engine = _optimum(knobs, mix, settings, ENGINE_VARIABLES, None, starts, reference_dir)
        full = _optimum(knobs, mix, settings, Q3_VARIABLES, None, starts, reference_dir)
        return engine, full

    engine_only, full = solve(n_starts)
    if n_starts < RETRY_STARTS and abs(_gain(full, engine_only) + GAIN_THRESHOLD) <= NEAR_LIMIT:
        engine_only, full = solve(RETRY_STARTS)
    fixed = _optimum(
        knobs,
        mix,
        settings,
        thin_free,
        {"thickness_mean": FIXED_THICKNESS},
        n_starts,
        reference_dir,
    )
    return MarginResult(
        case=case,
        neo=neo,
        engine_only=engine_only,
        full=full,
        fixed_thickness=fixed,
        gain=_gain(full, engine_only),
        gain_fixed_thickness=_gain(fixed, engine_only),
    )


def unconverged(results: Sequence[MarginResult]) -> list[str]:
    """Return ``"<case>/<problem>"`` for each optimum that did not converge, torenbeek apart."""
    return [
        f"{result.case.name}/{label}"
        for result in results
        if result.case.name != TORENBEEK
        for label in ("engine_only", "full", "fixed_thickness")
        if not getattr(result, label).converged
    ]


def verdict(results: Sequence[MarginResult]) -> str:
    """Return how question 3 is stated (``2.11-question3.md``, *Margin check*, rule).

    ``"simultaneous_design"`` if every case but ``torenbeek`` has ``gain <= -GAIN_THRESHOLD``,
    else ``"distance_to_optimum"``.

    Raises
    ------
    ValueError
        A case but ``torenbeek`` has an optimum that did not converge (after the three-start
        retry), or no case but ``torenbeek``.
    """
    failed = unconverged(results)
    if failed:
        raise ValueError(f"optima not converged: {failed}")
    gains = [result.gain for result in results if result.case.name != TORENBEEK]
    if not gains:
        raise ValueError("the verdict needs at least one case other than torenbeek")
    if all(gain <= -GAIN_THRESHOLD for gain in gains):
        return "simultaneous_design"
    return "distance_to_optimum"


def smallest_gain(results: Sequence[MarginResult]) -> tuple[float, str]:
    """Return the gain closest to zero (the largest) among the cases but torenbeek, and its case."""
    candidates = [result for result in results if result.case.name != TORENBEEK]
    if not candidates:
        raise ValueError("no case other than torenbeek")
    worst = max(candidates, key=lambda result: result.gain)
    return worst.gain, worst.case.name
