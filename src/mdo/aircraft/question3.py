"""Question 3: the remodelled A320, engine and wing chosen together (SPECIFICATIONS §2.11).

The A320neo airframe with LEAP-1A26 technology minimises the trip fuel averaged over the
stage-length mix of question 2, with the bypass ratio, the TOC thrust, the wing planform, its mean
thickness and the cruise point free, under the requirements the modelled neo meets. The weights
are *anchored* on the neo certificate, the drag divergence follows Korn's law and the landing lift
is set by the neo's approach speed (:class:`~mdo.aircraft.model.RemodelSettings`). Contract:
``docs/knowledge/spec/2.11-question3.md``; the balance rows (static margin and trim no worse
than the neo) come from :mod:`mdo.aircraft.balance`.
"""

from __future__ import annotations

import dataclasses
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from mdo.aircraft.aero.discipline import AeroDiscipline
from mdo.aircraft.aero.drag import korn_kappa
from mdo.aircraft.aero.highlift import APPROACH_FACTOR, cl_max
from mdo.aircraft.balance import (
    BALANCE_FILE,
    BALANCE_OUTPUTS,
    BalanceDiscipline,
    BalanceReference,
    forward_tolerance,
)
from mdo.aircraft.constraints import constraints
from mdo.aircraft.geometry import wing
from mdo.aircraft.mission_set import (
    PER_MISSION_OUTPUTS,
    SHARED_OUTPUTS,
    MissionMix,
    MissionSet,
)
from mdo.aircraft.model import (
    DESIGN_VARIABLES,
    ModelKnobs,
    RemodelSettings,
    _reference_values,
    toc_thrust_n,
)
from mdo.aircraft.performance import stall_speed_mps
from mdo.aircraft.question2 import BEST_TIE_REL, H_MIN_BASE_M, NEO_BPR, THRUST_TOC_BOUNDS
from mdo.aircraft.question2_mix import MIX_BPR_BOUNDS, MIX_OBJECTIVE_REF_KG
from mdo.common.atmosphere import H_TROPOPAUSE_M
from mdo.common.data import load
from mdo.core.discipline import Discipline
from mdo.core.drivers import MDF, DriverOptions, multistart
from mdo.core.mda import GaussSeidel
from mdo.core.problem import Constraint, DesignVariable, Objective, Problem
from mdo.core.result import OptResult
from mdo.core.variables import Value

Q3_VARIABLES: tuple[str, ...] = (*DESIGN_VARIABLES, "thrust_toc_n")
"""The design variables of question 3, in this order."""

ENGINE_VARIABLES: tuple[str, ...] = ("bpr", "thrust_toc_n")
"""The design variables of the reference problem: the engine alone on the A320 wing."""

EXTRA_OUTPUTS: tuple[str, ...] = (
    "block_time_s",
    "span_total_m",
    "wing_weight_kg",
    "mzfw_kg",
    "mlw_kg",
    "cl_max_landing",
)
"""Outputs of the design-range mission added to those of question 2."""

REGISTRY_CONSTRAINTS: tuple[str, ...] = (
    "second_segment",
    "approach_climb",
    "landing_climb",
    "takeoff_field_length",
    "landing_field_length",
    "approach_speed",
    "nacelle_clearance",
    "span",
    "block_time",
)
"""Keys of the constraint registry in the problem, in this order (``2.11-question3.md``)."""

TROPOPAUSE_LABEL: str = "altitude_cruise_m:tropopause"
"""Label in ``active`` of an optimum held at the tropopause by :func:`tropopause_optimum`."""

NEAR_TROPOPAUSE_M: float = 1.0
"""An unconverged start that stops this close to the tropopause is judged from both sides."""

_ALTITUDE = "altitude_cruise_m"
_MDA_TOL = 1e-8  # relative, SPECIFICATIONS §6
_MDA_MAX_ITER = 100


@dataclass(frozen=True)
class NeoLimits:
    """The modelled neo (BPR 11, LEAP thrust, A320 wing, M 0.78, FL350) under the settings.

    Lengths in m; ``block_time_s`` of the design-range mission; ``weighted_trip_fuel_kg`` the
    objective at the neo.
    """

    takeoff_field_length_m: float
    landing_field_length_m: float
    block_time_s: float  # of the design-range mission
    weighted_trip_fuel_kg: float


@dataclass(frozen=True)
class Q3Point:
    """One run of question 3: the design, its weighted trip fuel and its optimality report.

    ``design`` has every name of :data:`Q3_VARIABLES` (SI, thrust per engine); ``active`` the
    labels of the driver (constraint outputs and bounds, as ``Q2Point.active``); ``outputs`` the
    scalar outputs of the mission set, each element of the per-mission ones as
    ``"<name>[<i>]"``, and :data:`EXTRA_OUTPUTS`.
    """

    design: Mapping[str, float]
    weighted_trip_fuel_kg: float
    converged: bool
    kkt_residual: float
    active: tuple[str, ...]
    outputs: Mapping[str, float]
    message: str


def _neo_design(reference_dir: str | os.PathLike[str]) -> dict[str, float]:
    """Return the neo of question 3: BPR 11, LEAP TOC thrust, A320 wing, M 0.78, FL350 (SI)."""
    a320 = _reference_values(str(Path(reference_dir).resolve()))[1]
    return {
        "bpr": NEO_BPR,
        **{name: a320[name] for name in DESIGN_VARIABLES if name != "bpr"},
        "thrust_toc_n": toc_thrust_n("leap_1a26", reference_dir),
    }


def _thrust_bounds_n(reference_dir: str | os.PathLike[str]) -> tuple[float, float]:
    """TOC thrust bounds per engine, N: those of question 2 around the LEAP-1A26."""
    leap_n = toc_thrust_n("leap_1a26", reference_dir)
    return (THRUST_TOC_BOUNDS[0] * leap_n, THRUST_TOC_BOUNDS[1] * leap_n)


def _mission_set(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    reference_dir: str | os.PathLike[str],
) -> MissionSet:
    """Return the mix in the anchored mode with every variable of :data:`Q3_VARIABLES` an input."""
    return MissionSet(
        mix,
        knobs,
        _thrust_bounds_n(reference_dir),
        reference_dir,
        inner_tol=_MDA_TOL,
        inner_max_iter=_MDA_MAX_ITER,
        mode="anchored",
        design_variables=DESIGN_VARIABLES,
        settings=settings,
        extra_outputs=EXTRA_OUTPUTS,
    )


def default_settings(
    knobs: ModelKnobs, reference_dir: str | os.PathLike[str] = "config/reference"
) -> RemodelSettings:
    """Return the settings of question 3 (``2.11-question3.md``, *Formulation*).

    ``kappa`` from :func:`~mdo.aircraft.aero.drag.korn_kappa` at the ``drag_divergence`` datum of
    ``a320_design_data.yaml`` (M_DD 0.82 at C_L 0.46) on the A320 wing of ``a320_identity.yaml``:
    the datum that calibrated M*, so no new datum enters. ``k_cl_max_landing`` = (V_REF of the
    model / V_REF of the AC)**2 at the weight of ``final_approach_speed.neo`` of
    ``a320_airbus_ac.yaml``, with V_REF = 1.23 VS1g (CS 25.125(b)(2)(i)) on the landing C_L,max of
    the A320 wing: the factor that puts the modelled neo at the published approach speed. The
    other factors are 1.

    Parameters
    ----------
    knobs : ModelKnobs
        Calibrated knobs (``m_star`` of the aerodynamics built for the landing C_L,max).
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    RemodelSettings
    """
    directory = Path(reference_dir)
    datum = load(directory / "a320_design_data.yaml").drag_divergence
    w = load(directory / "a320_identity.yaml").wing
    kappa = korn_kappa(
        float(datum.mach_nd), float(w.thickness_mean_nd), float(datum.cl_nd), float(w.sweep_c4_rad)
    )
    aero = AeroDiscipline("leap_1a26", directory, m_star=knobs.m_star, k_cd0=knobs.k_cd0)
    a320 = wing(w.area_m2, w.aspect_ratio_nd, w.sweep_c4_rad, w.thickness_mean_nd, aero.identity)
    approach = load(directory / "a320_airbus_ac.yaml").final_approach_speed.neo
    model_mps = APPROACH_FACTOR * stall_speed_mps(
        float(approach.mlw_kg), a320.area_m2, cl_max(aero.high_lift, a320, aero.landing_config)
    )
    return RemodelSettings(
        kappa=kappa, k_cl_max_landing=(model_mps / float(approach.vapp_mps)) ** 2
    )


def neo_limits(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> NeoLimits:
    """Return the limits "no worse than the neo" of question 3: the neo under ``settings``.

    Parameters
    ----------
    knobs : ModelKnobs
        Calibrated knobs (``load_knobs`` with the neo file).
    mix : MissionMix
        Missions of the objective, requirement and design-range missions.
    settings : RemodelSettings
        Options of the model (:func:`default_settings`).
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    NeoLimits

    Raises
    ------
    MDANotConverged
        The MDA of a mission fails at the neo; propagates unchanged.
    """
    return _limits(neo_values(knobs, mix, settings, reference_dir))


def neo_values(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> dict[str, Value]:
    """Return the outputs of the mission set at the neo under ``settings``.

    Parameters
    ----------
    knobs, mix, settings, reference_dir
        As :func:`neo_limits`.

    Returns
    -------
    dict[str, Value]
        Every output of the :class:`~mdo.aircraft.mission_set.MissionSet`, SI (``fan_diameter_m``,
        ``wing_weight_kg``, ``weighted_trip_fuel_kg``...).

    Raises
    ------
    MDANotConverged
        The MDA of a mission fails at the neo; propagates unchanged.
    """
    return _mission_set(knobs, mix, settings, reference_dir).compute(_neo_design(reference_dir))


def _limits(values: Mapping[str, Value]) -> NeoLimits:
    """Return the :class:`NeoLimits` of the mission-set outputs at the neo."""
    return NeoLimits(
        takeoff_field_length_m=float(values["takeoff_field_length_m"]),
        landing_field_length_m=float(values["landing_field_length_m"]),
        block_time_s=float(values["block_time_s"]),
        weighted_trip_fuel_kg=float(values["weighted_trip_fuel_kg"]),
    )


def _bounds(name: str, reference_dir: str | os.PathLike[str]) -> tuple[float, float]:
    """Bounds of a variable: MIX_BPR_BOUNDS, the thrust of question 2, else DesignBox."""
    if name == "bpr":
        return MIX_BPR_BOUNDS
    if name == "thrust_toc_n":
        return _thrust_bounds_n(reference_dir)
    return _reference_values(str(Path(reference_dir).resolve()))[2].bounds(name)


def _checked_free(
    free: Sequence[str], fixed_values: Mapping[str, float]
) -> tuple[tuple[str, ...], dict[str, float]]:
    """Return the free names and the fixed values as floats, or raise ``ValueError``."""
    chosen = tuple(free)
    unknown = [name for name in (*chosen, *fixed_values) if name not in Q3_VARIABLES]
    if unknown:
        raise ValueError(f"names {unknown} are not in {Q3_VARIABLES}")
    if len(set(chosen)) != len(chosen):
        raise ValueError(f"free variables repeated in {list(chosen)}")
    if not chosen:
        raise ValueError("question 3 needs at least one free variable")
    both = [name for name in fixed_values if name in chosen]
    if both:
        raise ValueError(f"fixed_values {both} are free variables")
    fixed = {name: float(value) for name, value in fixed_values.items()}
    not_finite = [name for name, value in fixed.items() if not math.isfinite(value)]
    if not_finite:
        raise ValueError(f"fixed_values {not_finite} must be finite")
    return chosen, fixed


def question3_problem(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    free: Sequence[str] = Q3_VARIABLES,
    fixed_values: Mapping[str, float] | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
    balance: bool = True,
) -> Problem:
    """Return question 3: minimum weighted trip fuel.

    The anchored :class:`~mdo.aircraft.mission_set.MissionSet` with every name of
    :data:`Q3_VARIABLES` an input, then, with ``balance``, the
    :class:`~mdo.aircraft.balance.BalanceDiscipline` whose neo is the neo point of this problem
    (its wing and propulsion weights and landing C_L,max under ``settings``) and whose data file
    is ``question3/a320_balance.yaml`` next to ``reference_dir``. The free ones are design
    variables, starting at the neo,
    with bounds ``MIX_BPR_BOUNDS`` (BPR), 0.85-1.25 x LEAP (TOC thrust) and :class:`DesignBox`
    (the rest); the others are parameters at ``fixed_values`` or at the neo value. Constraints,
    in order: :data:`REGISTRY_CONSTRAINTS` (take-off and landing lengths and block time no worse
    than :func:`neo_limits`, nacelle clearance 0.457 m), the ceiling of the requirement mission,
    buffet margin, fuel volume and landing weight of every mission of the mix, the design
    range and, with ``balance``, the static margin changes at Mach 0.2 and 0.78 >= -0.005 and
    the tail load ratio <= 1 + :func:`~mdo.aircraft.balance.forward_tolerance` of the neo
    (``2.11-question3.md``, *Constraints* and *Balance*).

    Parameters
    ----------
    knobs, mix, settings, reference_dir
        As :func:`neo_limits`.
    free : Sequence[str]
        Names of :data:`Q3_VARIABLES` that are design variables; :data:`ENGINE_VARIABLES` for the
        reference problem.
    fixed_values : Mapping[str, float] or None
        Values (SI) of names that are not free, replacing their neo value.
    balance : bool
        Add the balance discipline and its three rows.

    Returns
    -------
    Problem

    Raises
    ------
    ValueError
        An unknown or repeated name, a fixed value of a free variable or not finite, no free
        variable.
    MDANotConverged
        The MDA fails at the neo (the limits); propagates unchanged.
    """
    chosen, fixed = _checked_free(free, fixed_values or {})
    neo_outputs = neo_values(knobs, mix, settings, reference_dir)
    limits = _limits(neo_outputs)
    neo = _neo_design(reference_dir)
    n = len(mix.missions)
    rows = [
        *constraints(
            REGISTRY_CONSTRAINTS,
            {
                "takeoff_field_length": limits.takeoff_field_length_m,
                "landing_field_length": limits.landing_field_length_m,
                "nacelle_clearance": H_MIN_BASE_M,
                "block_time": limits.block_time_s,
            },
        ),
        Constraint(
            "thrust_ceiling_ratio_requirement",
            lower=1.0,
            source="Airbus GtG §G.2.1.3 (300 ft/min) at the edge of the ceiling coverage",
        ),
        *(
            Constraint(f"{name}_missions", source=source, **{side: [1.0] * n})
            for name, side, source in (
                ("buffet_margin_ratio", "lower", "1.3 g margin, primer Table tab:crucero"),
                ("fuel_volume_ratio", "upper", "primer §7 fuel volume"),
                ("landing_weight_ratio", "upper", "MLW, AAF tema 8 (MLW >= LW)"),
            )
        ),
        Constraint("design_range_tow_ratio", upper=1.0, source="Airbus AC, A320neo point A"),
    ]
    disciplines: list[Discipline] = [_mission_set(knobs, mix, settings, reference_dir)]
    if balance:
        reference = BalanceReference.from_reference(
            Path(reference_dir).parent / "question3" / Path(BALANCE_FILE).name,
            reference_dir,
            neo_wing_weight_kg=float(neo_outputs["wing_weight_kg"]),
            neo_propulsion_weight_kg=float(neo_outputs["propulsion_weight_kg"]),
            neo_cl_max_landing=float(neo_outputs["cl_max_landing"]),
        )
        disciplines.append(BalanceDiscipline(reference))
        margin_source = "no worse than the neo within 0.5 % MAC, 2.11-question3.md Balance"
        rows += [
            Constraint(
                "static_margin_change_low",
                lower=-reference.document_tolerance,
                ref=0.01,
                source=margin_source,
            ),
            Constraint(
                "static_margin_change_cruise",
                lower=-reference.document_tolerance,
                ref=0.01,
                source=margin_source,
            ),
            Constraint(
                "tail_load_ratio",
                upper=1.0 + forward_tolerance(reference, reference.neo_cl_max_landing),
                ref=0.05,
                source="trim at the certified forward CG, 2.11-question3.md Balance",
            ),
        ]
    variables = [
        DesignVariable(name, *_bounds(name, reference_dir), initial=neo[name])
        for name in Q3_VARIABLES
        if name in chosen
    ]
    parameters: dict[str, Value] = {
        name: fixed.get(name, neo[name]) for name in Q3_VARIABLES if name not in chosen
    }
    return Problem(
        disciplines,
        variables,
        Objective("weighted_trip_fuel_kg", ref=MIX_OBJECTIVE_REF_KG),
        rows,
        parameters or None,
        name="question3",
    )


def _reported(values: Mapping[str, Value]) -> dict[str, float]:
    """Flatten the outputs of a :class:`Q3Point`: one float per scalar and per mission."""
    scalars = (
        "weighted_trip_fuel_kg",
        "thrust_ceiling_ratio_requirement",
        "design_range_tow_ratio",
        *SHARED_OUTPUTS,
        *EXTRA_OUTPUTS,
    )
    reported = {name: float(values[name]) for name in scalars}
    reported |= {name: float(values[name]) for name in BALANCE_OUTPUTS if name in values}
    for base in PER_MISSION_OUTPUTS:
        name = f"{base}_missions"
        reported |= {f"{name}[{i}]": float(value) for i, value in enumerate(values[name])}
    return reported


def _point(result: OptResult, problem: Problem) -> Q3Point:
    """Return the :class:`Q3Point` of a driver result of ``problem``."""
    design = {**problem.parameters, **result.x}
    return Q3Point(
        design={name: float(design[name]) for name in Q3_VARIABLES},
        weighted_trip_fuel_kg=float(result.objective),
        converged=result.converged,
        kkt_residual=result.kkt_residual,
        active=result.active,
        outputs=_reported(result.outputs),
        message=result.message,
    )


def optimise_q3(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    free: Sequence[str] = Q3_VARIABLES,
    fixed_values: Mapping[str, float] | None = None,
    n_starts: int = 1,
    seed: int = 0,
    fd_step: float | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
    balance: bool = True,
    retry_starts: int = 0,
) -> tuple[Q3Point, ...]:
    """Run MDF on :func:`question3_problem` through :func:`solve_starts`.

    Parameters
    ----------
    knobs, mix, settings, free, fixed_values, reference_dir, balance
        As :func:`question3_problem`.
    n_starts, seed, fd_step, retry_starts
        As :func:`solve_starts`.

    Returns
    -------
    tuple[Q3Point, ...]
        The points of :func:`solve_starts`; the caller takes the best with :func:`best_q3`.

    Raises
    ------
    ValueError
        ``n_starts < 1``, no point converged, or an argument refused by
        :func:`question3_problem`.
    MDANotConverged
        The MDA fails at the neo.
    """
    if n_starts < 1:
        raise ValueError(f"n_starts must be >= 1, got {n_starts!r}")
    problem = question3_problem(knobs, mix, settings, free, fixed_values, reference_dir, balance)
    points = solve_starts(problem, n_starts, seed, fd_step, retry_starts)
    if not any(point.converged for point in points):
        raise ValueError(f"no start of {max(n_starts, retry_starts)} converged")
    return points


def solve_starts(
    problem: Problem,
    n_starts: int = 1,
    seed: int = 0,
    fd_step: float | None = None,
    retry_starts: int = 0,
) -> tuple[Q3Point, ...]:
    """Run MDF on a problem of question 3 from several starts, the tropopause judged apart.

    The problem's initial design first, then ``n_starts - 1`` Latin-hypercube starts of
    :func:`~mdo.core.drivers.multistart` with ``seed``. If the first run does not converge, at
    least ``retry_starts`` starts are run. The first unconverged run that stops within
    :data:`NEAR_TROPOPAUSE_M` of the tropopause, where the model has a kink, is judged by
    :func:`tropopause_optimum` (D-AH-20261221-1500-1); its result, if any, is appended as one
    more point.

    Parameters
    ----------
    problem : Problem
        A problem of :func:`question3_problem`.
    n_starts : int
        Number of starts, >= 1.
    seed : int
        Seed of the hypercube.
    fd_step : float or None
        Finite-difference step as a fraction of each range; None: the step study of
        ``multistart``, at the problem's initial design.
    retry_starts : int
        Smallest number of starts when the first run does not converge.

    Returns
    -------
    tuple[Q3Point, ...]
        The runs in order (a hypercube start whose MDA fails at the start is skipped), then the
        tropopause point; unconverged points included.

    Raises
    ------
    ValueError
        ``n_starts < 1``.
    MDANotConverged
        The MDA fails at the initial design.
    """
    if n_starts < 1:
        raise ValueError(f"n_starts must be >= 1, got {n_starts!r}")
    driver = MDF(
        problem,
        GaussSeidel(problem, tol=_MDA_TOL, max_iter=_MDA_MAX_ITER),
        DriverOptions(fd_step=fd_step),
    )
    results = [driver.run()]
    starts = n_starts if results[0].converged else max(n_starts, retry_starts)
    if starts > 1:
        results.extend(multistart(driver, starts - 1, seed))
    at_kink = [
        result
        for result in results
        if not result.converged
        and abs(result.x.get(_ALTITUDE, 0.0) - H_TROPOPAUSE_M) <= NEAR_TROPOPAUSE_M
    ]
    if at_kink:
        judged = tropopause_optimum(problem, at_kink[0].x, fd_step)
        if judged is not None:
            results.append(judged)
    return tuple(_point(result, problem) for result in results)


def best_q3(points: Sequence[Q3Point]) -> Q3Point:
    """Return the best converged point, by the rule of :func:`~mdo.aircraft.question2.best_start`.

    The converged points within ``BEST_TIE_REL`` (relative) of the lowest weighted trip fuel are
    the same optimum; among them the smallest KKT residual is kept, the first on a tie.

    Raises
    ------
    ValueError
        No converged point.
    """
    converged = [point for point in points if point.converged]
    if not converged:
        raise ValueError("best_q3 needs at least one converged point")
    lowest_kg = min(point.weighted_trip_fuel_kg for point in converged)
    tied = [
        point
        for point in converged
        if point.weighted_trip_fuel_kg <= lowest_kg * (1.0 + BEST_TIE_REL)
    ]
    return min(tied, key=lambda point: point.kkt_residual)


def _side_of_tropopause(problem: Problem, below: bool) -> Problem:
    """Return ``problem`` with the cruise altitude kept on one side of the tropopause."""
    variables = [
        dataclasses.replace(
            dv,
            initial=H_TROPOPAUSE_M,
            **{"upper" if below else "lower": H_TROPOPAUSE_M},
        )
        if dv.name == _ALTITUDE
        else dv
        for dv in problem.design_variables
    ]
    return Problem(
        problem.disciplines,
        variables,
        problem.objective,
        problem.constraints,
        problem.parameters or None,
        name=problem.name,
    )


def tropopause_optimum(
    problem: Problem, start: Mapping[str, Value], fd_step: float | None = None
) -> OptResult | None:
    """Judge an optimum at the tropopause by solving the problem on each side of it.

    The slope of the ISA temperature jumps at 11 000 m, so the functions of question 3 have a kink
    there and one gradient, hence one KKT residual, does not exist. Each side is smooth: the
    problem is solved with the altitude <= 11 000 m and with the altitude >= 11 000 m, from
    ``start`` moved to 11 000 m, under the driver's own test (KKT residual <= 1e-6, feasible).

    - Both sides stop at 11 000 m with the same objective: no feasible direction improves it to
      first order on either side, so the design is a stationary point of the whole problem.
      Returned with the larger of the two residuals and :data:`TROPOPAUSE_LABEL` in ``active``.
    - A side goes on to an optimum away from 11 000 m: that one is an ordinary optimum of the
      whole problem; the better one is returned as the driver gives it.

    Parameters
    ----------
    problem : Problem
        A problem of :func:`question3_problem`.
    start : Mapping[str, Value]
        Design (SI) from which both sides start, e.g. where the driver stopped.
    fd_step : float or None
        As :func:`optimise_q3`.

    Returns
    -------
    OptResult or None
        None when the altitude is not free on both sides of the tropopause, a side does not
        converge, or both stop at 11 000 m with objectives further apart than ``BEST_TIE_REL``.
    """
    bounds = {dv.name: (dv.lower, dv.upper) for dv in problem.design_variables}
    if _ALTITUDE not in bounds or not bounds[_ALTITUDE][0] < H_TROPOPAUSE_M < bounds[_ALTITUDE][1]:
        return None
    x0 = {**{name: start[name] for name in bounds}, _ALTITUDE: H_TROPOPAUSE_M}
    held: list[OptResult] = []  # stopped at the tropopause
    away: list[OptResult] = []
    for below in (True, False):
        side = _side_of_tropopause(problem, below)
        mda = GaussSeidel(side, tol=_MDA_TOL, max_iter=_MDA_MAX_ITER)
        result = MDF(side, mda, DriverOptions(fd_step=fd_step)).run(x0)
        if not result.converged:
            return None
        label = f"{_ALTITUDE}:{'ub' if below else 'lb'}"
        (held if label in result.active else away).append(result)
    if away:
        return min(away, key=lambda result: result.objective)
    lower, upper = held
    if not math.isclose(lower.objective, upper.objective, rel_tol=BEST_TIE_REL):
        return None
    multipliers = (lower.multipliers[f"{_ALTITUDE}:ub"], upper.multipliers[f"{_ALTITUDE}:lb"])
    return dataclasses.replace(
        lower,
        active=tuple(TROPOPAUSE_LABEL if a == f"{_ALTITUDE}:ub" else a for a in lower.active),
        kkt_residual=max(lower.kkt_residual, upper.kkt_residual),
        message=(
            "Optimum at the tropopause, from both sides; multipliers of the altitude limit "
            f"{multipliers[0]:.3e} (below) and {multipliers[1]:.3e} (above)"
        ),
    )
