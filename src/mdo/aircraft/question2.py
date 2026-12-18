"""Question 2: optimum bypass ratio of the re-engined A320 (SPECIFICATIONS §2.11).

The A320neo with LEAP-1A26 technology and a rubber engine: the bypass ratio and the TOC thrust are
free, the trip fuel on Lido JFK-DEN is minimised under the CS-25, ceiling, take-off and nacelle
clearance constraints. Contract: ``docs/knowledge/spec/2.11-question2.md`` (#35); study:
``studies/q2_bpr/run.py``.
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass

from mdo.aircraft.model import ModelKnobs, build_aircraft, solve_aircraft, toc_thrust_n
from mdo.aircraft.question1 import Mission, decomposition_mission
from mdo.core.drivers import MDF, DriverOptions
from mdo.core.mda import GaussSeidel
from mdo.core.problem import Problem
from mdo.core.result import OptResult

H_MIN_BASE_M: float = 0.457
"""Base nacelle ground clearance, 18 in: Guynn et al. 2013 (AIAA 2013-4330) p. 11."""

THRUST_TOC_BOUNDS: tuple[float, float] = (0.85, 1.25)
"""Bounds of the TOC thrust, as fractions of ``toc_thrust_n("leap_1a26")``."""

BPR_BOUNDS: tuple[float, float] = (5.7, 12.0)
"""Class-B bounds of the bypass ratio (``a320_identity.yaml`` ``class_b.bpr.bounds_nd``)."""

Q2_CONSTRAINTS: tuple[str, ...] = (
    "second_segment",
    "approach_climb",
    "landing_climb",
    "takeoff_field_length",
    "thrust_ceiling",
    "buffet_margin",
    "fuel_volume",
    "landing_weight",
    "nacelle_clearance",
)
"""Keys of the constraint registry active in question 2 (2.11-question2.md, *Constraints*)."""

REPORTED_OUTPUTS: tuple[str, ...] = (
    "fpr_cruise",
    "tsfc_cruise_kg_ns",
    "fan_diameter_m",
    "nacelle_clearance_m",
    "propulsion_weight_kg",
    "oew_kg",
    "lift_to_drag",
    "takeoff_weight_kg",
    "thrust_takeoff_static_n",
    "thrust_max_climb_cruise_n",
    "gradient_second_segment",
    "gradient_approach_climb",
    "gradient_landing_climb",
    "takeoff_field_length_m",
    "landing_field_length_m",
    "approach_speed_mps",
    "thrust_ceiling_ratio",
    "buffet_margin_ratio",
    "fuel_volume_ratio",
    "landing_weight_ratio",
)
"""Discipline outputs kept in every :class:`Q2Point`, SI."""

_MDA_TOL = 1e-8  # relative, SPECIFICATIONS §6
_MDA_MAX_ITER = 100


@dataclass(frozen=True)
class Q2Point:
    """One engine of question 2: the design, its trip fuel and its optimality report.

    ``h_min_m`` (m) is nan without the clearance constraint; ``thrust_toc_n`` is per engine (N);
    ``kkt_residual`` is nan for a plain MDA point. ``sensitivities`` gives, per active label,
    d(optimum trip fuel)/d(limit) in kg per SI unit of the limit (:func:`point_from_result`);
    ``outputs`` the :data:`REPORTED_OUTPUTS`, SI.
    """

    h_min_m: float
    bpr: float
    thrust_toc_n: float
    trip_fuel_kg: float
    converged: bool
    kkt_residual: float
    active: tuple[str, ...]
    sensitivities: Mapping[str, float]
    outputs: Mapping[str, float]
    message: str


def takeoff_field_length_limit_m(
    knobs: ModelKnobs, reference_dir: str | os.PathLike[str] = "config/reference"
) -> float:
    """Take-off field length of the modelled A320neo at MTOW, m: "no worse than the neo".

    The limit of ``takeoff_field_length`` in question 2 (2.11-question2.md, *Constraints*),
    computed at the neo's own bypass ratio and TOC thrust.
    """
    neo = build_aircraft("neo", "fixed", "A", reference_dir=reference_dir, knobs=knobs)
    return float(solve_aircraft(neo).values["takeoff_field_length_m"])


def _problem(
    knobs: ModelKnobs,
    mission: Mission | None,
    reference_dir: str | os.PathLike[str],
    bpr: float | None,
    h_min_m: float | None,
) -> Problem:
    """Build question 2 with the BPR free (``bpr`` None) or fixed, and the clearance or not."""
    mission = decomposition_mission(reference_dir) if mission is None else mission
    leap_n = toc_thrust_n("leap_1a26", reference_dir)
    limits = {"takeoff_field_length": takeoff_field_length_limit_m(knobs, reference_dir)}
    names = Q2_CONSTRAINTS
    if h_min_m is None:
        names = tuple(name for name in names if name != "nacelle_clearance")
    else:
        limits["nacelle_clearance"] = h_min_m
    return build_aircraft(
        "neo",
        "fixed",
        "design",
        reference_dir=reference_dir,
        knobs=knobs,
        design_variables=("bpr",) if bpr is None else (),
        design_payload_kg=mission.payload_kg,
        design_range_m=mission.range_m,
        constraint_names=names,
        constraint_limits=limits,
        thrust_toc_bounds_n=(THRUST_TOC_BOUNDS[0] * leap_n, THRUST_TOC_BOUNDS[1] * leap_n),
        fixed_values=None if bpr is None else {"bpr": bpr},
    )


def question2_problem(
    knobs: ModelKnobs,
    h_min_m: float = H_MIN_BASE_M,
    mission: Mission | None = None,
    bpr: float | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Problem:
    """Return the problem of question 2: minimum trip fuel of the rubber engine.

    Parameters
    ----------
    knobs : ModelKnobs
        Calibrated knobs (``load_knobs`` with the neo file).
    h_min_m : float
        Minimum nacelle ground clearance, m; ignored when ``bpr`` is given.
    mission : Mission or None
        Payload and range; default :func:`~mdo.aircraft.question1.decomposition_mission`.
    bpr : float or None
        None: design variables ``bpr`` and ``thrust_toc_n``, constraints
        :data:`Q2_CONSTRAINTS`. Given: the bypass ratio is fixed, only ``thrust_toc_n`` is free
        and the nacelle clearance is not constrained.
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    Problem

    Raises
    ------
    ValueError
        ``h_min_m`` not finite or not positive, or ``bpr`` outside :data:`BPR_BOUNDS`.
    """
    if bpr is not None:
        if not BPR_BOUNDS[0] <= bpr <= BPR_BOUNDS[1]:
            raise ValueError(f"bpr must be in {BPR_BOUNDS}, got {bpr!r}")
        return _problem(knobs, mission, reference_dir, bpr, None)
    if not (math.isfinite(h_min_m) and h_min_m > 0.0):
        raise ValueError(f"h_min_m must be finite and positive, got {h_min_m!r}")
    return _problem(knobs, mission, reference_dir, None, h_min_m)


def _sensitivity(label: str, multiplier: float, problem: Problem) -> float:
    """Return d(objective*)/d(limit) of an active row or bound, unscaled.

    Multipliers belong to the scaled problem, and df*/dc = -lambda for ``g <= c`` (primer §8,
    *Condiciones de optimalidad y multiplicadores*): raising a lower limit tightens it (+),
    raising an upper limit relaxes it (-).
    """
    name, side = label.rsplit(":", 1)
    if side in ("lb", "ub"):
        variable = next(dv for dv in problem.design_variables if dv.name == name)
        ref = problem.variables[name].ref if variable.ref is None else variable.ref
    else:
        ref = next(c for c in problem.constraints if c.name == name).ref
    sign = 1.0 if side in ("lower", "lb") else -1.0
    return sign * multiplier * problem.objective.ref / ref


def point_from_result(result: OptResult, problem: Problem, h_min_m: float) -> Q2Point:
    """Return the :class:`Q2Point` of a driver result of ``problem``.

    Parameters
    ----------
    result : OptResult
        Result of an MDF run.
    problem : Problem
        The problem of the run, from :func:`question2_problem`.
    h_min_m : float
        Clearance limit of the problem, m (nan without it).

    Returns
    -------
    Q2Point
        Sensitivities in kg per SI unit of each active limit; empty after an MDA failure.
    """
    design = {**problem.parameters, **result.x}
    return Q2Point(
        h_min_m=h_min_m,
        bpr=float(design["bpr"]),
        thrust_toc_n=float(design["thrust_toc_n"]),
        trip_fuel_kg=float(result.objective),
        converged=result.converged,
        kkt_residual=result.kkt_residual,
        active=result.active,
        sensitivities={
            label: _sensitivity(label, result.multipliers[label], problem)
            for label in result.active
            if label in result.multipliers
        },
        outputs={name: float(result.outputs[name]) for name in REPORTED_OUTPUTS},
        message=result.message,
    )


def _driver(problem: Problem, options: DriverOptions) -> MDF:
    return MDF(problem, GaussSeidel(problem, tol=_MDA_TOL, max_iter=_MDA_MAX_ITER), options)


def resolve(
    knobs: ModelKnobs,
    h_min_m: float,
    x0: Mapping[str, float],
    fd_step: float,
    mission: Mission | None = None,
    bpr: float | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Q2Point:
    """One optimisation of :func:`question2_problem` from ``x0`` with a given step.

    Parameters
    ----------
    knobs, h_min_m, mission, bpr, reference_dir
        As :func:`question2_problem`.
    x0 : Mapping[str, float]
        Start: ``bpr`` (only when it is free) and ``thrust_toc_n`` (N).
    fd_step : float
        Finite-difference step, as a fraction of each variable range.

    Returns
    -------
    Q2Point

    Raises
    ------
    MDANotConverged
        The MDA fails at ``x0``.
    """
    problem = question2_problem(knobs, h_min_m, mission, bpr, reference_dir)
    result = _driver(problem, DriverOptions(fd_step=fd_step)).run(x0)
    return point_from_result(result, problem, h_min_m if bpr is None else math.nan)
