"""Question 2 on the stage-length mix (SPECIFICATIONS §2.11, *Mission mix (#105)*).

The rubber engine of :mod:`mdo.aircraft.question2` (bypass ratio and TOC thrust free, LEAP-1A26
technology) minimises the trip fuel averaged over the departures of the A320 class instead of the
fuel of one route. The ceiling is required on a mission at the edge of the covered stage lengths
and the design range of the neo is kept. Contract: ``docs/knowledge/spec/2.11-question2.md``;
study: ``studies/q2_mission_mix/run.py``.
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping, Sequence

from mdo.aircraft.constraints import constraints
from mdo.aircraft.mission_set import (
    PER_MISSION_OUTPUTS,
    SHARED_OUTPUTS,
    MissionMix,
    MissionSet,
)
from mdo.aircraft.model import ModelKnobs, solve_aircraft, toc_thrust_n
from mdo.aircraft.question2 import (
    H_MIN_BASE_M,
    H_MIN_SWEEP_M,
    N_STARTS,
    NEO_BPR,
    SEED,
    THRUST_TOC_BOUNDS,
    NeoReference,
    Q2Point,
    Q2Run,
    best_start,
    takeoff_field_length_limit_m,
)
from mdo.core.drivers import MDF, DriverOptions, multistart
from mdo.core.errors import MDANotConverged
from mdo.core.mda import GaussSeidel
from mdo.core.problem import Constraint, DesignVariable, Objective, Problem
from mdo.core.result import OptResult
from mdo.core.variables import Value

MIX_BPR_BOUNDS: tuple[float, float] = (5.7, 15.0)
"""Bounds of the bypass ratio. Upper bound: model FPR 1.40 at BPR 15, the lowest direct-drive FPR
of Guynn et al. 2013 (AIAA 2013-4330) p. 7; a validity limit of the model, not a design limit."""

MIX_OBJECTIVE_REF_KG: float = 5.0e3
"""Scaling reference of the weighted trip fuel (about 3.3 t), kg."""

SWEEP_BPRS_MIX: tuple[float, ...] = tuple(9.0 + 0.25 * i for i in range(17))
"""Bypass ratios of the sweep: 9.0, 9.25, ..., 13.0."""

SHARED_CONSTRAINTS: tuple[str, ...] = (
    "second_segment",
    "approach_climb",
    "landing_climb",
    "takeoff_field_length",
    "nacelle_clearance",
)
"""Keys of the constraint registry evaluated once: they do not depend on the mission."""

REQUIREMENT_LABEL: str = "thrust_ceiling_ratio_requirement:lower"
"""Row label of the ceiling, the only one: no mission of the objective has a ceiling row."""

_MDA_TOL = 1e-8  # relative, SPECIFICATIONS §6
_MDA_MAX_ITER = 100


def _problem(
    knobs: ModelKnobs,
    mix: MissionMix,
    reference_dir: str | os.PathLike[str],
    bpr: float | None,
    h_min_m: float | None,
) -> Problem:
    """Build the mix problem with the BPR free (``bpr`` None) or fixed, and the clearance or not."""
    leap_n = toc_thrust_n("leap_1a26", reference_dir)
    thrust_bounds_n = (THRUST_TOC_BOUNDS[0] * leap_n, THRUST_TOC_BOUNDS[1] * leap_n)
    limits = {"takeoff_field_length": takeoff_field_length_limit_m(knobs, reference_dir)}
    names = SHARED_CONSTRAINTS
    if h_min_m is None:
        names = tuple(name for name in names if name != "nacelle_clearance")
    else:
        limits["nacelle_clearance"] = h_min_m
    rows = [
        *constraints(names, limits),
        Constraint(
            "thrust_ceiling_ratio_requirement",
            lower=1.0,
            source="Airbus GtG §G.2.1.3 (300 ft/min) at the edge of the ceiling coverage",
        ),
        *(
            Constraint(f"{name}_missions", source=source, **{side: [1.0] * len(mix.missions)})
            for name, side, source in (
                ("buffet_margin_ratio", "lower", "1.3 g margin, primer Table tab:crucero"),
                ("fuel_volume_ratio", "upper", "primer §7 fuel volume"),
                ("landing_weight_ratio", "upper", "MLW, AAF tema 8 (MLW >= LW)"),
            )
        ),
        Constraint("design_range_tow_ratio", upper=1.0, source="Airbus AC, A320neo point A"),
    ]
    variables = [DesignVariable("thrust_toc_n", *thrust_bounds_n, initial=leap_n)]
    if bpr is None:
        variables.insert(0, DesignVariable("bpr", *MIX_BPR_BOUNDS, initial=NEO_BPR))
    return Problem(
        [
            MissionSet(
                mix,
                knobs,
                thrust_bounds_n,
                reference_dir,
                inner_tol=_MDA_TOL,
                inner_max_iter=_MDA_MAX_ITER,
            )
        ],
        variables,
        Objective("weighted_trip_fuel_kg", ref=MIX_OBJECTIVE_REF_KG),
        rows,
        None if bpr is None else {"bpr": bpr},
        name="question2_mix",
    )


def mix_problem(
    knobs: ModelKnobs,
    mix: MissionMix,
    h_min_m: float = H_MIN_BASE_M,
    bpr: float | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Problem:
    """Return question 2 on the mix: minimum weighted trip fuel of the rubber engine.

    Parameters
    ----------
    knobs : ModelKnobs
        Calibrated knobs (``load_knobs`` with the neo file).
    mix : MissionMix
        Missions of the objective, requirement mission and design-range mission.
    h_min_m : float
        Minimum nacelle ground clearance, m; ignored when ``bpr`` is given.
    bpr : float or None
        None: ``bpr`` (in :data:`MIX_BPR_BOUNDS`) and ``thrust_toc_n`` are free. Given: the
        bypass ratio is a parameter and the nacelle clearance is not constrained.
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    Problem
        One discipline, :class:`~mdo.aircraft.mission_set.MissionSet`. Constraints, in order:
        :data:`SHARED_CONSTRAINTS`, the ceiling of the requirement mission, buffet margin, fuel
        volume and landing weight of every mission of the objective, and the design range.

    Raises
    ------
    ValueError
        ``h_min_m`` not finite or not positive, or ``bpr`` outside :data:`MIX_BPR_BOUNDS`.
    """
    if bpr is not None:
        if not MIX_BPR_BOUNDS[0] <= bpr <= MIX_BPR_BOUNDS[1]:
            raise ValueError(f"bpr must be in {MIX_BPR_BOUNDS}, got {bpr!r}")
        return _problem(knobs, mix, reference_dir, bpr, None)
    if not (math.isfinite(h_min_m) and h_min_m > 0.0):
        raise ValueError(f"h_min_m must be finite and positive, got {h_min_m!r}")
    return _problem(knobs, mix, reference_dir, None, h_min_m)


def _sensitivity(label: str, multiplier: float, problem: Problem) -> float:
    """Return d(objective*)/d(limit) of an active row or bound, unscaled.

    As ``question2``: df*/dc = -lambda for ``g <= c`` (primer §8, *Condiciones de optimalidad y
    multiplicadores*). An element label ``"<name>[<i>]:<side>"`` has the ``ref`` of ``<name>``.
    """
    element, side = label.rsplit(":", 1)
    name = element.split("[", 1)[0]
    if side in ("lb", "ub"):
        variable = next(dv for dv in problem.design_variables if dv.name == name)
        ref = problem.variables[name].ref if variable.ref is None else variable.ref
    else:
        ref = next(c for c in problem.constraints if c.name == name).ref
    sign = 1.0 if side in ("lower", "lb") else -1.0
    return sign * multiplier * problem.objective.ref / ref


def _reported(values: Mapping[str, Value]) -> dict[str, float]:
    """Flatten the outputs of a :class:`Q2Point`: one float per scalar and per mission."""
    scalars = (
        "weighted_trip_fuel_kg",
        "thrust_ceiling_ratio_requirement",
        "design_range_tow_ratio",
        *SHARED_OUTPUTS,
    )
    reported = {name: float(values[name]) for name in scalars}
    for base in PER_MISSION_OUTPUTS:
        name = f"{base}_missions"
        reported |= {f"{name}[{i}]": float(value) for i, value in enumerate(values[name])}
    return reported


def mix_point_from_result(result: OptResult, problem: Problem, h_min_m: float) -> Q2Point:
    """Return the :class:`~mdo.aircraft.question2.Q2Point` of a driver result of ``problem``.

    Parameters
    ----------
    result : OptResult
        Result of an MDF run.
    problem : Problem
        The problem of the run, from :func:`mix_problem`.
    h_min_m : float
        Clearance limit of the problem, m (nan without it).

    Returns
    -------
    Q2Point
        ``trip_fuel_kg`` is the weighted trip fuel. ``outputs`` has every scalar output of the
        ``MissionSet`` and each element of the vector ones as ``"<name>[<i>]"``.
        ``sensitivities`` in kg of weighted fuel per SI unit of each active limit.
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
        outputs=_reported(result.outputs),
        message=result.message,
    )


def _driver(problem: Problem, options: DriverOptions) -> MDF:
    return MDF(problem, GaussSeidel(problem, tol=_MDA_TOL, max_iter=_MDA_MAX_ITER), options)


def resolve_mix(
    knobs: ModelKnobs,
    mix: MissionMix,
    h_min_m: float,
    x0: Mapping[str, float],
    fd_step: float,
    bpr: float | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Q2Point:
    """One optimisation of :func:`mix_problem` from ``x0`` with a given step.

    Parameters
    ----------
    knobs, mix, h_min_m, bpr, reference_dir
        As :func:`mix_problem`.
    x0 : Mapping[str, float]
        Start: ``bpr`` (only when it is free) and ``thrust_toc_n`` (N).
    fd_step : float
        Finite-difference step, as a fraction of each variable range.

    Raises
    ------
    MDANotConverged
        The MDA of a mission fails at ``x0``.
    """
    problem = mix_problem(knobs, mix, h_min_m, bpr, reference_dir)
    result = _driver(problem, DriverOptions(fd_step=fd_step)).run(x0)
    return mix_point_from_result(result, problem, h_min_m if bpr is None else math.nan)


def optimise_mix(
    knobs: ModelKnobs,
    mix: MissionMix,
    h_min_m: float = H_MIN_BASE_M,
    n_starts: int = N_STARTS,
    seed: int = SEED,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Q2Run:
    """Multistart of :func:`mix_problem` with the step of the finite-difference study.

    Parameters
    ----------
    knobs, mix, h_min_m, reference_dir
        As :func:`mix_problem`.
    n_starts, seed : int
        Latin-hypercube starts over the design box, and its seed.

    Returns
    -------
    Q2Run
        ``best`` chosen by :func:`~mdo.aircraft.question2.best_start`.

    Raises
    ------
    ValueError
        No start converged.
    """
    problem = mix_problem(knobs, mix, h_min_m, reference_dir=reference_dir)
    driver = _driver(problem, DriverOptions())
    results = multistart(driver, n_starts, seed)
    starts = tuple(mix_point_from_result(result, problem, h_min_m) for result in results)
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


def neo_reference_mix(
    knobs: ModelKnobs,
    mix: MissionMix,
    fd_step: float,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> NeoReference:
    """Return the modelled A320neo on the mix, as built and with the thrust the limits ask for.

    ``as_built`` is the plain analysis at BPR 11.0 and the LEAP thrust; ``required`` optimises the
    thrust at that bypass ratio with the clearance kept at ``H_MIN_BASE_M``.

    Parameters
    ----------
    knobs, mix, reference_dir
        As :func:`mix_problem`.
    fd_step : float
        Finite-difference step of the thrust optimisation, as a fraction of its range.
    """
    leap_n = toc_thrust_n("leap_1a26", reference_dir)
    problem = _problem(knobs, mix, reference_dir, NEO_BPR, H_MIN_BASE_M)
    x0 = {"thrust_toc_n": leap_n}
    values = solve_aircraft(problem, x0, tol=_MDA_TOL, max_iter=_MDA_MAX_ITER).values
    as_built = Q2Point(
        h_min_m=math.nan,
        bpr=NEO_BPR,
        thrust_toc_n=leap_n,
        trip_fuel_kg=float(values["weighted_trip_fuel_kg"]),
        converged=True,
        kkt_residual=math.nan,
        active=(),
        sensitivities={},
        outputs=_reported(values),
        message="",
    )
    result = _driver(problem, DriverOptions(fd_step=fd_step)).run(x0)
    return NeoReference(
        as_built=as_built, required=mix_point_from_result(result, problem, H_MIN_BASE_M)
    )


def clearance_sweep_mix(
    knobs: ModelKnobs,
    mix: MissionMix,
    base: Q2Run,
    h_values: Sequence[float] = H_MIN_SWEEP_M,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> tuple[Q2Point, ...]:
    """Return the optimum at each clearance limit (m), from the best point and step of ``base``."""
    x0 = {"bpr": base.best.bpr, "thrust_toc_n": base.best.thrust_toc_n}
    return tuple(
        resolve_mix(knobs, mix, h_min_m, x0, base.fd_step, reference_dir=reference_dir)
        for h_min_m in h_values
    )


def _failed_point(bpr: float, n_missions: int, error: MDANotConverged) -> Q2Point:
    """Record a bypass ratio whose MDA does not converge: every number nan but the BPR."""
    nan_values: dict[str, Value] = dict.fromkeys(
        (
            "weighted_trip_fuel_kg",
            "thrust_ceiling_ratio_requirement",
            "design_range_tow_ratio",
            *SHARED_OUTPUTS,
        ),
        math.nan,
    )
    nan_values |= {f"{base}_missions": [math.nan] * n_missions for base in PER_MISSION_OUTPUTS}
    return Q2Point(
        h_min_m=math.nan,
        bpr=bpr,
        thrust_toc_n=math.nan,
        trip_fuel_kg=math.nan,
        converged=False,
        kkt_residual=math.nan,
        active=(),
        sensitivities={},
        outputs=_reported(nan_values),
        message=str(error),
    )


def bpr_sweep_mix(
    knobs: ModelKnobs,
    mix: MissionMix,
    fd_step: float,
    bprs: Sequence[float] = SWEEP_BPRS_MIX,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> tuple[Q2Point, ...]:
    """Return the rubber engine at each fixed bypass ratio: only its TOC thrust is optimised.

    The clearance is not constrained, only reported. A bypass ratio whose MDA fails at the LEAP
    thrust is recorded with ``converged`` False, nan numbers and the error as ``message``.

    Parameters
    ----------
    knobs, mix, reference_dir
        As :func:`mix_problem`.
    fd_step : float
        Finite-difference step, as a fraction of the thrust range.
    bprs : Sequence[float]
        Bypass ratios, inside :data:`MIX_BPR_BOUNDS`.
    """
    x0 = {"thrust_toc_n": toc_thrust_n("leap_1a26", reference_dir)}
    points = []
    for bpr in bprs:
        try:
            point = resolve_mix(knobs, mix, math.nan, x0, fd_step, bpr, reference_dir)
        except MDANotConverged as error:  # at x0; a failure inside the run is a result
            point = _failed_point(bpr, len(mix.missions), error)
        points.append(point)
    return tuple(points)
