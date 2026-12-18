"""Question 2: optimum bypass ratio of the re-engined A320 (SPECIFICATIONS §2.11).

The A320neo with LEAP-1A26 technology and a rubber engine: the bypass ratio and the TOC thrust are
free, the trip fuel on Lido JFK-DEN is minimised under the CS-25, ceiling, take-off and nacelle
clearance constraints. Contract: ``docs/knowledge/spec/2.11-question2.md`` (#35); study:
``studies/q2_bpr/run.py``.
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy

from mdo.aircraft.model import ModelKnobs, build_aircraft, solve_aircraft, toc_thrust_n
from mdo.aircraft.question1 import Mission, decomposition_mission
from mdo.common.data import load
from mdo.core.drivers import MDF, DriverOptions, multistart
from mdo.core.errors import MDANotConverged
from mdo.core.mda import GaussSeidel
from mdo.core.problem import Problem
from mdo.core.result import OptResult

H_MIN_BASE_M: float = 0.457
"""Base nacelle ground clearance, 18 in: Guynn et al. 2013 (AIAA 2013-4330) p. 11."""

H_MIN_SWEEP_M: tuple[float, ...] = (
    0.44,
    0.45,
    0.46,
    0.47,
    0.48,
    0.49,
    0.50,
    0.51,
    0.52,
    0.53,
    0.54,
    0.55,
    0.56,
)
"""Clearance limits of the sweep, m (2.11-question2.md, *Nacelle ground clearance*)."""

THRUST_TOC_BOUNDS: tuple[float, float] = (0.85, 1.25)
"""Bounds of the TOC thrust, as fractions of ``toc_thrust_n("leap_1a26")``."""

BPR_BOUNDS: tuple[float, float] = (5.7, 12.0)
"""Class-B bounds of the bypass ratio (``a320_identity.yaml`` ``class_b.bpr.bounds_nd``)."""

SWEEP_BPRS: tuple[float, ...] = tuple(round(5.7 + 0.3 * i, 1) for i in range(22))
"""Bypass ratios of the sweeps: 5.7, 6.0, ..., 12.0."""

STAGE_LENGTHS_NM: tuple[float, ...] = (800.0, 2500.0)
"""Stage lengths of the secondary study, NM."""

NEO_BPR: float = 11.0
"""Bypass ratio of the LEAP-1A26 (``a320_identity.yaml`` ``class_b.bpr.neo_nd``)."""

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

N_STARTS: int = 10
"""Latin-hypercube starts of the base problem (gate G4)."""

SEED: int = 0
"""Seed of the hypercube."""

BEST_TIE_REL: float = 1e-9
"""Relative trip-fuel band inside which converged starts are one optimum (see :func:`best_start`).

Ten starts of one case land 1e-11 apart in trip fuel, so the lowest is chosen by the last digits
of the platform's arithmetic; 1e-9 is a hundred times that noise and far below any physical
difference (7 microgrammes on 7 t)."""

G4_OBJECTIVE_SPREAD: float = 0.005
"""Largest max / min - 1 of the trip fuels of the starts."""

G4_BPR_SPREAD: float = 0.01
"""Largest max - min of the bypass ratios of the starts."""

ENVELOPE_TOL: float = 0.01
"""Largest absolute value of ``relative_error`` of an :class:`EnvelopeCheck`."""

ENVELOPE_MIN_POINTS: int = 3
"""Fewest envelope checks gate G4 accepts."""

FPR_ORACLE: tuple[float, float] = (1.45, 1.65)
"""FPR range of the fuel optimum of a direct-drive fan: Guynn et al. 2013 p. 10, 1.5-1.6."""

CLEARANCE_LABEL: str = "nacelle_clearance_m:lower"
"""Row label of the clearance constraint in ``active`` and ``sensitivities``."""

_SWEEP_STEP_M = 0.01  # distance between neighbours of the clearance sweep
_SWEEP_STEP_TOL_M = 1e-12  # round-off of the decimal limits
_MULTIPLIERS_DIFFER = "multipliers differ from SLSQP"  # in OptResult.message, mdo.core.drivers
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


@dataclass(frozen=True)
class Q2Run:
    """Multistart of question 2 at one clearance limit.

    ``starts`` in multistart order (a start whose MDA fails at the start point is skipped);
    ``best`` the converged start chosen by :func:`best_start`; ``fd_step`` the finite-difference
    step of the run, as a fraction of each variable range.
    """

    h_min_m: float
    starts: tuple[Q2Point, ...]
    best: Q2Point
    fd_step: float


@dataclass(frozen=True)
class NeoReference:
    """The modelled A320neo at BPR 11.0.

    ``as_built``: the TOC thrust of the LEAP-1A26, plain MDA. ``required``: the thrust optimised
    under :data:`Q2_CONSTRAINTS` at :data:`H_MIN_BASE_M`.
    """

    as_built: Q2Point
    required: Q2Point


@dataclass(frozen=True)
class EnvelopeCheck:
    """Clearance multiplier against the slope of the optimum trip fuel (envelope theorem).

    ``multiplier_kg_per_m`` is the sensitivity of ``nacelle_clearance_m:lower`` at ``h_min_m``;
    ``difference_kg_per_m`` the central difference over the two neighbours of the sweep;
    ``relative_error`` their ratio minus 1.
    """

    h_min_m: float
    multiplier_kg_per_m: float
    difference_kg_per_m: float
    relative_error: float


def takeoff_field_length_limit_m(
    knobs: ModelKnobs, reference_dir: str | os.PathLike[str] = "config/reference"
) -> float:
    """Take-off field length of the modelled A320neo at MTOW, m: "no worse than the neo".

    The limit of ``takeoff_field_length`` in question 2 (2.11-question2.md, *Constraints*),
    computed at the neo's own bypass ratio and TOC thrust.
    """
    neo = build_aircraft("neo", "fixed", "A", reference_dir=reference_dir, knobs=knobs)
    return float(solve_aircraft(neo).values["takeoff_field_length_m"])


def neo_clearance_m(reference_dir: str | os.PathLike[str] = "config/reference") -> float:
    """Nacelle ground clearance of the real A320neo, m: mean over the CG range at MRW.

    Airbus AC §2-3-0 (``a320_airbus_ac.yaml`` ``nacelle_ground_clearance.neo_leap_1a``); the
    modelled neo clears more (2.11-question2.md, *Model offset*).
    """
    airbus_ac = load(Path(reference_dir) / "a320_airbus_ac.yaml")
    neo = airbus_ac.nacelle_ground_clearance.neo_leap_1a
    return (float(neo.mrw_fwd_cg_m) + float(neo.mrw_aft_cg_m)) / 2.0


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


def optimise(
    knobs: ModelKnobs,
    h_min_m: float = H_MIN_BASE_M,
    mission: Mission | None = None,
    n_starts: int = N_STARTS,
    seed: int = SEED,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Q2Run:
    """Multistart of :func:`question2_problem` with the step of the finite-difference study.

    Parameters
    ----------
    knobs, h_min_m, mission, reference_dir
        As :func:`question2_problem`.
    n_starts, seed : int
        Latin-hypercube starts over the design box, and its seed.

    Returns
    -------
    Q2Run

    Raises
    ------
    ValueError
        No start converged.
    """
    problem = question2_problem(knobs, h_min_m, mission, reference_dir=reference_dir)
    driver = _driver(problem, DriverOptions())
    results = multistart(driver, n_starts, seed)
    starts = tuple(point_from_result(result, problem, h_min_m) for result in results)
    converged = [point for point in starts if point.converged]
    if not converged:
        raise ValueError(f"no start of {n_starts} converged at h_min_m = {h_min_m}")
    assert driver.step_study is not None  # multistart runs the study first
    return Q2Run(
        h_min_m=h_min_m,
        starts=starts,
        best=best_start(converged),
        fd_step=driver.step_study.chosen,
    )


def best_start(converged: Sequence[Q2Point]) -> Q2Point:
    """Return the best of the converged starts of one multistart.

    The starts whose trip fuel is within :data:`BEST_TIE_REL` (relative) of the lowest are the
    same optimum; among them the one with the smallest KKT residual is kept, the first on a tie.
    Its multipliers, and so its sensitivities, are the most accurate: across the ten starts of
    the stage-1 case the ceiling sensitivity spreads 4e-6 between starts with residuals near
    5e-7 but 1e-7 between those below 1e-8. Picking the lowest fuel alone made the choice, and
    the committed sensitivity, depend on the platform (CI on Linux against Windows).

    Parameters
    ----------
    converged : Sequence[Q2Point]
        Converged starts, in multistart order; not empty.

    Returns
    -------
    Q2Point

    Raises
    ------
    ValueError
        ``converged`` is empty.
    """
    if not converged:
        raise ValueError("best_start needs at least one converged start")
    lowest_kg = min(point.trip_fuel_kg for point in converged)
    tied = [point for point in converged if point.trip_fuel_kg <= lowest_kg * (1.0 + BEST_TIE_REL)]
    return min(tied, key=lambda point: point.kkt_residual)


def _analysis(problem: Problem, bpr: float, thrust_toc_n: float) -> Q2Point:
    """Plain MDA of a question-2 problem with both design variables free."""
    x = {"bpr": bpr, "thrust_toc_n": thrust_toc_n}
    values = solve_aircraft(problem, x, tol=_MDA_TOL, max_iter=_MDA_MAX_ITER).values
    return Q2Point(
        h_min_m=math.nan,
        bpr=bpr,
        thrust_toc_n=thrust_toc_n,
        trip_fuel_kg=float(values["trip_fuel_kg"]),
        converged=True,
        kkt_residual=math.nan,
        active=(),
        sensitivities={},
        outputs={name: float(values[name]) for name in REPORTED_OUTPUTS},
        message="",
    )


def neo_reference(
    knobs: ModelKnobs,
    fd_step: float,
    mission: Mission | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> NeoReference:
    """Return the modelled A320neo as built and with the thrust the requirements ask for.

    ``required`` keeps the clearance constraint at :data:`H_MIN_BASE_M`, unlike the fixed-BPR
    problems of :func:`question2_problem`.

    Parameters
    ----------
    knobs, mission, reference_dir
        As :func:`question2_problem`.
    fd_step : float
        Finite-difference step of the thrust optimisation, as a fraction of its range.
    """
    leap_n = toc_thrust_n("leap_1a26", reference_dir)
    free = question2_problem(knobs, H_MIN_BASE_M, mission, reference_dir=reference_dir)
    problem = _problem(knobs, mission, reference_dir, NEO_BPR, H_MIN_BASE_M)
    result = _driver(problem, DriverOptions(fd_step=fd_step)).run({"thrust_toc_n": leap_n})
    return NeoReference(
        as_built=_analysis(free, NEO_BPR, leap_n),
        required=point_from_result(result, problem, H_MIN_BASE_M),
    )


def clearance_sweep(
    knobs: ModelKnobs,
    base: Q2Run,
    h_values: Sequence[float] = H_MIN_SWEEP_M,
    mission: Mission | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> tuple[Q2Point, ...]:
    """Return the optimum at each clearance limit (m), from the best point and step of ``base``."""
    x0 = {"bpr": base.best.bpr, "thrust_toc_n": base.best.thrust_toc_n}
    return tuple(
        resolve(knobs, h_min_m, x0, base.fd_step, mission, reference_dir=reference_dir)
        for h_min_m in h_values
    )


def envelope_checks(sweep: Sequence[Q2Point]) -> tuple[EnvelopeCheck, ...]:
    """Compare the clearance multiplier with the slope of the optimum trip fuel.

    Envelope theorem (primer §8, df*/dc = -lambda). A point of the sweep, sorted by ``h_min_m``,
    is checked only if the clearance is active there, its two neighbours are 0.01 m away, the
    three converged (the theorem holds at optima) and the three share the same ``active`` tuple:
    across a change of active set the slope has a kink.

    Parameters
    ----------
    sweep : Sequence[Q2Point]
        Optima of :func:`clearance_sweep`, in any order.

    Returns
    -------
    tuple[EnvelopeCheck, ...]
        By increasing ``h_min_m``. Too few of them fail the gate (``envelope_points``), and so
        does a point without its multiplier, whose error is nan.
    """
    points = sorted(sweep, key=lambda point: point.h_min_m)
    checks = []
    for before, point, after in zip(points, points[1:], points[2:], strict=False):
        gaps_m = (point.h_min_m - before.h_min_m, after.h_min_m - point.h_min_m)
        neighbours = all(abs(gap - _SWEEP_STEP_M) <= _SWEEP_STEP_TOL_M for gap in gaps_m)
        converged = before.converged and point.converged and after.converged
        same_active_set = before.active == point.active == after.active
        comparable = neighbours and converged and same_active_set
        if not (comparable and CLEARANCE_LABEL in point.active):
            continue
        multiplier = point.sensitivities.get(CLEARANCE_LABEL, math.nan)
        difference = (after.trip_fuel_kg - before.trip_fuel_kg) / (2.0 * _SWEEP_STEP_M)
        checks.append(
            EnvelopeCheck(
                h_min_m=point.h_min_m,
                multiplier_kg_per_m=multiplier,
                difference_kg_per_m=difference,
                relative_error=multiplier / difference - 1.0 if difference else math.inf,
            )
        )
    return tuple(checks)


def _failed_point(bpr: float, error: MDANotConverged) -> Q2Point:
    """Record a bypass ratio whose MDA does not converge: every number nan but the BPR."""
    return Q2Point(
        h_min_m=math.nan,
        bpr=bpr,
        thrust_toc_n=math.nan,
        trip_fuel_kg=math.nan,
        converged=False,
        kkt_residual=math.nan,
        active=(),
        sensitivities={},
        outputs=dict.fromkeys(REPORTED_OUTPUTS, math.nan),
        message=str(error),
    )


def bpr_sweep(
    knobs: ModelKnobs,
    fd_step: float,
    bprs: Sequence[float] = SWEEP_BPRS,
    mission: Mission | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> tuple[Q2Point, ...]:
    """Return the rubber engine at each fixed bypass ratio: only its TOC thrust is optimised.

    The clearance is not constrained, only reported. A bypass ratio whose MDA fails at the LEAP
    thrust is recorded with ``converged`` False, nan numbers and the error as ``message``.

    Parameters
    ----------
    knobs, mission, reference_dir
        As :func:`question2_problem`.
    fd_step : float
        Finite-difference step, as a fraction of the thrust range.
    bprs : Sequence[float]
        Bypass ratios, inside :data:`BPR_BOUNDS`.
    """
    x0 = {"thrust_toc_n": toc_thrust_n("leap_1a26", reference_dir)}
    points = []
    for bpr in bprs:
        try:
            point = resolve(knobs, math.nan, x0, fd_step, mission, bpr, reference_dir)
        except MDANotConverged as error:  # at x0; a failure inside the run is a result
            point = _failed_point(bpr, error)
        points.append(point)
    return tuple(points)


def fixed_thrust_sweep(
    knobs: ModelKnobs,
    bprs: Sequence[float] = SWEEP_BPRS,
    mission: Mission | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> tuple[Q2Point, ...]:
    """Return the engine with the TOC thrust of the LEAP at each bypass ratio (plain MDA).

    No constraint is imposed: the outputs show which ones the engine misses. An MDA that does not
    converge is recorded as in :func:`bpr_sweep`. Parameters as :func:`bpr_sweep`.
    """
    problem = question2_problem(knobs, mission=mission, reference_dir=reference_dir)
    leap_n = toc_thrust_n("leap_1a26", reference_dir)
    points = []
    for bpr in bprs:
        try:
            point = _analysis(problem, bpr, leap_n)
        except MDANotConverged as error:
            point = _failed_point(bpr, error)
        points.append(point)
    return tuple(points)


def gate_g4_failures(run: Q2Run, checks: Sequence[EnvelopeCheck]) -> list[str]:
    """Return what keeps ``run`` and the envelope checks from meeting gate G4; empty when met.

    Names, in order: ``start_<i>_not_converged`` and ``start_<i>_multipliers_differ`` per start
    (``i`` is the position in ``run.starts``), ``starts_missing``, ``objective_spread``,
    ``bpr_spread``, ``envelope_<h_min_m>`` per check, ``envelope_points`` and ``fpr_oracle``
    (2.11-question2.md, *Gate G4*). A value that is not finite fails its criterion.
    """
    failures: list[str] = []
    for i, start in enumerate(run.starts):
        if not start.converged:
            failures.append(f"start_{i}_not_converged")
        if _MULTIPLIERS_DIFFER in start.message:
            failures.append(f"start_{i}_multipliers_differ")
    if len(run.starts) < N_STARTS:
        failures.append("starts_missing")
    fuels_kg = [start.trip_fuel_kg for start in run.starts]
    bprs = [start.bpr for start in run.starts]
    # numpy propagates a nan of any start (max and min can skip it); "not within" makes it fail.
    if not numpy.max(fuels_kg) / numpy.min(fuels_kg) - 1.0 <= G4_OBJECTIVE_SPREAD:
        failures.append("objective_spread")
    if not numpy.max(bprs) - numpy.min(bprs) <= G4_BPR_SPREAD:
        failures.append("bpr_spread")
    for check in checks:
        if not abs(check.relative_error) <= ENVELOPE_TOL:
            failures.append(f"envelope_{check.h_min_m:.2f}")
    if len(checks) < ENVELOPE_MIN_POINTS:
        failures.append("envelope_points")
    if not FPR_ORACLE[0] <= run.best.outputs["fpr_cruise"] <= FPR_ORACLE[1]:
        failures.append("fpr_oracle")
    return failures
