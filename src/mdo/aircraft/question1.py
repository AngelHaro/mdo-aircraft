"""Question 1: the A320neo predicted with the knobs of the A320ceo (SPECIFICATIONS §1, gate G3).

Contract: ``docs/knowledge/spec/2.11-question1.md`` (#32, #33, #97). Only what Airbus and EASA
publish for the neo changes (engine, weights, usable fuel, the MZFW of each neo chart). Stage 1
fits no knob. Stage 2 (#97) fits one, ``k_tsfc_leap``, on the Lido neo / ceo fuel ratios only
(:func:`fit_leap_tsfc`); the Airbus charts stay out of the fit. :func:`predict_neo` compares the
neo with Airbus; :func:`decompose_gain` splits its fuel gain by source on one mission and
:func:`weighted_gain` averages it over a stage-length mix (#106).
"""

from __future__ import annotations

import argparse
import datetime
import itertools
import math
import os
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType

import yaml

from mdo.aircraft.calibration import (
    CHARTS,
    _converged,
    _reference,
    _tabulated,
    _takeoff_weight_residual,
    chart_apparent_k_m,
    chart_range_m,
    chart_weights,
    load_knobs,
)
from mdo.aircraft.mission import MissionDiscipline
from mdo.aircraft.mission_set import MissionMix
from mdo.aircraft.model import ModelKnobs, Variant, build_aircraft, solve_aircraft
from mdo.aircraft.performance import (
    APPROACH_FACTOR,
    landing_field_length_m,
    stall_speed_mps,
    takeoff_field_length_m,
)
from mdo.aircraft.propulsion.discipline import PropulsionDiscipline
from mdo.common.provenance import git_commit
from mdo.common.units import KG_PER_T, M_PER_FT, M_PER_NM
from mdo.core.discipline import Discipline
from mdo.core.problem import Problem
from mdo.core.variables import Value, Variable

NEO_CHART_POINTS: tuple[tuple[float, str], ...] = (
    (79.0, "A"),
    (79.0, "B"),
    (79.0, "C"),
    (73.5, "A"),
    (73.5, "B"),
)
"""(MTOW in t, point) of the Airbus neo payload-range charts, all under gate G3."""

GATE_G3_RANGE_TOLERANCE: float = 0.05  # SPECIFICATIONS §6, gate G3
GATE_G3_K_RATIO_POINTS: float = 3.0  # percentage points; SPECIFICATIONS §6, gate G3
LIDO_ROUTES: tuple[str, ...] = ("JFK-ORD", "JFK-MCI", "JFK-DEN", "JFK-LAX")
"""Routes of the Lido flight plans; the first is the reference of the fuel differences."""

FACTORS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "tsfc": ("tsfc_cruise_kg_ns",),
        "nacelle_drag": ("fan_diameter_m",),
        "propulsion_weight": ("engine_weight_kg", "nacelle_weight_kg", "pylon_weight_kg"),
    }
)
"""Sources of the gain: the ``PropulsionDiscipline`` outputs swapped from the ceo to the neo."""

DECOMPOSITION_ROUTE: str = "JFK-DEN"  # Lido route: ESAD 1 608 NM
BREGUET_GATE_POINTS: float = 0.5  # log points; gate of step spec #33 (SPECIFICATIONS §7, G3)

LEAP_FIT_BRACKET: tuple[float, float] = (0.85, 1.15)
"""Search interval of ``k_tsfc_leap`` (#97)."""
LEAP_FIT_TOL: float = 1e-10
"""Width of the final bisection bracket of ``k_tsfc_leap`` (#97)."""

_CLOSURE_TOLERANCE_POINTS = 1e-9  # the Shapley split is exact: round-off only
_K_RATIO_MTOW_T = 73.5  # the MTOW both variants have a chart at (2.10-calibration.md)
_LIDO_PLANS: Mapping[Variant, str] = MappingProxyType({"ceo": "a320_214", "neo": "a320_251n"})
_TAKEOFF_RUNWAYS_FT = (5000.0, 6000.0, 7000.0)  # field-limited part of the AC curve
_LANDING_WEIGHTS_T = (62.5, 65.0, 67.4)  # all the points of the AC neo curve at sea level
_N_ENGINES = 2  # A320


@dataclass(frozen=True)
class NeoPrediction:
    """The predicted neo against its published data (names in ``2.11-question1.md``)."""

    knobs: ModelKnobs  # exactly those of the ceo calibration
    chart_residuals: Mapping[str, float]  # "chart_neo_79_A" ...: model / Airbus - 1
    chart_ranges_nm: Mapping[str, tuple[float, float]]  # name -> (model, Airbus), NM; ceo too
    k_app_m: Mapping[str, float]  # "model_ceo", "model_neo", "airbus_ceo", "airbus_neo"
    k_ratio_error_points: float  # 100 (K_neo/K_ceo of the model - that of Airbus)
    oew_model_kg: float  # neo OEW of the model
    oew_implied_kg: Mapping[float, float]  # OEW of each neo chart, by MTOW in t
    lido: Mapping[str, float]  # relative, by route
    checks: Mapping[str, float]  # relative, by check name
    gate_g3_failures: tuple[str, ...]


def gate_g3_failures(
    chart_residuals: Mapping[str, float],
    k_ratio_error_points: float,
    range_tolerance: float = GATE_G3_RANGE_TOLERANCE,
    k_ratio_points: float = GATE_G3_K_RATIO_POINTS,
) -> tuple[str, ...]:
    """Quantities outside the tolerances of the prediction half of gate G3.

    Parameters
    ----------
    chart_residuals : Mapping[str, float]
        Relative range residuals by point name; names other than the neo ones are ignored.
    k_ratio_error_points : float
        Model minus Airbus K_neo/K_ceo, in percentage points.
    range_tolerance : float
        Limit of each ``|residual|``.
    k_ratio_points : float
        Limit of ``|k_ratio_error_points|``.

    Returns
    -------
    tuple of str
        Chart names in the order of ``NEO_CHART_POINTS``, then ``"k_ratio"``; empty when the
        gate holds. A NaN is a failure.

    Raises
    ------
    KeyError
        A neo chart point missing from ``chart_residuals``.
    """
    names = [_chart_name("neo", mtow_t, point) for mtow_t, point in NEO_CHART_POINTS]
    failures = [name for name in names if not abs(chart_residuals[name]) <= range_tolerance]
    if not abs(k_ratio_error_points) <= k_ratio_points:
        failures.append("k_ratio")
    return tuple(failures)


def _chart_name(variant: Variant, mtow_t: float, point: str) -> str:
    return f"chart_{variant}_{mtow_t:g}_{point}"


def _chart_ranges_nm(
    knobs: ModelKnobs, reference_dir: str | os.PathLike[str]
) -> dict[str, tuple[float, float]]:
    """(model, Airbus) range at every point of the ceo and neo charts, in NM."""
    ranges_nm = {}
    for variant, mtow_t in CHARTS:
        for point, airbus_m in chart_weights(variant, mtow_t, reference_dir).range_m.items():
            model_m = chart_range_m(variant, mtow_t, point, knobs, reference_dir)
            ranges_nm[_chart_name(variant, mtow_t, point)] = (
                model_m / M_PER_NM,
                airbus_m / M_PER_NM,
            )
    return ranges_nm


def _apparent_k_m(
    ranges_nm: Mapping[str, tuple[float, float]], reference_dir: str | os.PathLike[str]
) -> dict[str, float]:
    """Apparent K of the A-B segment at 73.5 t (primer eq. 38), model and Airbus ranges."""
    k_app_m = {}
    for i, source in enumerate(("model", "airbus")):
        for variant in ("ceo", "neo"):
            range_a_m, range_b_m = (
                ranges_nm[_chart_name(variant, _K_RATIO_MTOW_T, point)][i] * M_PER_NM
                for point in ("A", "B")
            )
            chart = chart_weights(variant, _K_RATIO_MTOW_T, reference_dir)
            k_app_m[f"{source}_{variant}"] = chart_apparent_k_m(chart, range_a_m, range_b_m)
    return k_app_m


def _lido_fuel_kg(
    variant: Variant, knobs: ModelKnobs, reference_dir: str | os.PathLike[str]
) -> dict[str, tuple[float, float]]:
    """(model trip fuel, Lido block fuel) of each route, in kg.

    The model flies Lido's zero-fuel weight over its equivalent still-air distance.
    """
    design_data = _reference(reference_dir, "a320_design_data.yaml")
    plans = getattr(design_data.lido_flight_plans, _LIDO_PLANS[variant])
    oew_kg = float(getattr(design_data.operating_empty_weight, _LIDO_PLANS[variant]).oew_kg)
    model_oew_kg = float(_converged(variant, "A", knobs, reference_dir)[1]["oew_kg"])
    fuel_kg = {}
    for route in LIDO_ROUTES:
        i = list(design_data.lido_flight_plans.routes).index(route)
        problem = build_aircraft(
            variant,
            "fixed",
            "design",
            reference_dir=reference_dir,
            knobs=knobs,
            design_payload_kg=oew_kg + plans.payload_kg[i] - model_oew_kg,
            design_range_m=plans.esad_m[i],
        )
        trip_fuel_kg = float(solve_aircraft(problem).values["trip_fuel_kg"])
        fuel_kg[route] = (trip_fuel_kg, float(plans.block_fuel_kg[i]))
    return fuel_kg


def _lido(knobs: ModelKnobs, reference_dir: str | os.PathLike[str]) -> dict[str, float]:
    """Neo fuel differences between routes (taxi cancels) and neo/ceo ratios per route."""
    ceo = _lido_fuel_kg("ceo", knobs, reference_dir)
    neo = _lido_fuel_kg("neo", knobs, reference_dir)
    first_model_kg, first_lido_kg = neo[LIDO_ROUTES[0]]
    residuals = {
        f"lido_neo_{route}": (neo[route][0] - first_model_kg) / (neo[route][1] - first_lido_kg)
        - 1.0
        for route in LIDO_ROUTES[1:]
    }
    for route in LIDO_ROUTES:
        model_ratio = neo[route][0] / ceo[route][0]
        lido_ratio = neo[route][1] / ceo[route][1]
        residuals[f"lido_ratio_{route}"] = model_ratio / lido_ratio - 1.0
    return residuals


def _checks(
    knobs: ModelKnobs,
    oew_implied_kg: Mapping[float, float],
    reference_dir: str | os.PathLike[str],
) -> dict[str, float]:
    """Constraints at point A and the neo data outside the gate: field, approach speed, OEW."""
    airbus_ac = _reference(reference_dir, "a320_airbus_ac.yaml")
    state = _converged("neo", "A", knobs, reference_dir)[1]
    area_m2 = float(state["wing_area_m2"])
    cl_max_landing = float(state["cl_max_landing"])
    checks = {
        "ceiling_neo_point_A": float(state["thrust_ceiling_ratio"]) - 1.0,
        "buffet_neo_point_A": float(state["buffet_margin_ratio"]) - 1.0,
    }
    takeoff = airbus_ac.field_performance.takeoff_isa_neo_leap1a.alt_0kft
    for runway_ft in _TAKEOFF_RUNWAYS_FT:
        runway_m = runway_ft * M_PER_FT
        unit_length_m = takeoff_field_length_m(
            _tabulated(takeoff, "runway_length_m", "takeoff_weight_kg", runway_m),
            area_m2,
            float(state["cl_max_takeoff"]),
            _N_ENGINES * float(state["thrust_takeoff_static_n"]),
            1.0,
        )
        checks[f"takeoff_neo_sl_{runway_ft:.0f}ft"] = _takeoff_weight_residual(
            runway_m / unit_length_m, knobs.k_takeoff
        )
    landing = airbus_ac.field_performance.landing_isa_neo_leap1a.alt_0kft
    for weight_t in _LANDING_WEIGHTS_T:
        weight_kg = weight_t * KG_PER_T
        length_m = landing_field_length_m(weight_kg, area_m2, cl_max_landing, knobs.k_landing)
        airbus_m = _tabulated(landing, "landing_weight_kg", "field_length_m", weight_kg)
        checks[f"landing_neo_sl_{weight_t:g}t"] = length_m / airbus_m - 1.0
    # The AC speed is at its own MLW (67.4 t), not at the 68.4 t of weights_max that the state has.
    approach = airbus_ac.final_approach_speed.neo
    vapp_mps = APPROACH_FACTOR * stall_speed_mps(float(approach.mlw_kg), area_m2, cl_max_landing)
    checks["vapp_neo"] = vapp_mps / float(approach.vapp_mps) - 1.0
    for mtow_t, implied_kg in oew_implied_kg.items():
        checks[f"oew_neo_vs_{mtow_t:g}t"] = float(state["oew_kg"]) / implied_kg - 1.0
    return checks


def predict_neo(
    knobs: ModelKnobs | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> NeoPrediction:
    """Predict the neo at the chart weights, with the knobs of the ceo. About 20 MDAs.

    Parameters
    ----------
    knobs : ModelKnobs or None
        Default: :func:`~mdo.aircraft.calibration.load_knobs`.
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    NeoPrediction

    Raises
    ------
    MDANotConverged
        An MDA does not converge; no partial result is returned.
    """
    knobs = load_knobs() if knobs is None else knobs
    ranges_nm = _chart_ranges_nm(knobs, reference_dir)
    residuals = {}
    for mtow_t, point in NEO_CHART_POINTS:
        name = _chart_name("neo", mtow_t, point)
        model_nm, airbus_nm = ranges_nm[name]
        residuals[name] = model_nm / airbus_nm - 1.0
    k_app_m = _apparent_k_m(ranges_nm, reference_dir)
    k_ratio_error_points = 100.0 * (
        k_app_m["model_neo"] / k_app_m["model_ceo"] - k_app_m["airbus_neo"] / k_app_m["airbus_ceo"]
    )
    oew_implied_kg = {
        mtow_t: chart_weights("neo", mtow_t, reference_dir).oew_kg for mtow_t in (73.5, 79.0)
    }
    return NeoPrediction(
        knobs=knobs,
        chart_residuals=MappingProxyType(residuals),
        chart_ranges_nm=MappingProxyType(ranges_nm),
        k_app_m=MappingProxyType(k_app_m),
        k_ratio_error_points=k_ratio_error_points,
        oew_model_kg=float(_converged("neo", "A", knobs, reference_dir)[1]["oew_kg"]),
        oew_implied_kg=MappingProxyType(oew_implied_kg),
        lido=MappingProxyType(_lido(knobs, reference_dir)),
        checks=MappingProxyType(_checks(knobs, oew_implied_kg, reference_dir)),
        gate_g3_failures=gate_g3_failures(residuals, k_ratio_error_points),
    )


class OverriddenOutputs(Discipline):
    """A discipline with some of its outputs replaced by fixed values.

    Same name, inputs and outputs as the wrapped discipline; its partials are left to finite
    differences in the core.

    Parameters
    ----------
    wrapped : Discipline
    overrides : Mapping[str, float]
        Value by output name, in the units of the output.

    Raises
    ------
    ValueError
        An override name that is not an output of ``wrapped``.
    """

    def __init__(self, wrapped: Discipline, overrides: Mapping[str, float]) -> None:
        super().__init__(wrapped.name)
        outputs = {variable.name for variable in wrapped.outputs}
        unknown = sorted(set(overrides) - outputs)
        if unknown:
            raise ValueError(f"overrides {unknown} are not outputs of {wrapped.name!r}")
        self.wrapped = wrapped
        self.overrides: dict[str, float] = dict(overrides)

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Inputs of the wrapped discipline."""
        return self.wrapped.inputs

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """Outputs of the wrapped discipline."""
        return self.wrapped.outputs

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return the outputs of the wrapped discipline, with the overrides in place."""
        return {**self.wrapped.compute(inputs), **self.overrides}


@dataclass(frozen=True)
class Mission:
    """A mission of given payload and still-air distance."""

    payload_kg: float
    range_m: float


def _route_mission(route: str, reference_dir: str | os.PathLike[str]) -> Mission:
    """Distance and payload of the A320-214 (ceo) on a Lido route."""
    flight_plans = _reference(reference_dir, "a320_design_data.yaml").lido_flight_plans
    plan = getattr(flight_plans, _LIDO_PLANS["ceo"])
    i = list(flight_plans.routes).index(route)
    return Mission(payload_kg=float(plan.payload_kg[i]), range_m=float(plan.esad_m[i]))


def decomposition_mission(reference_dir: str | os.PathLike[str] = "config/reference") -> Mission:
    """Lido JFK-DEN as the A320-214 flies it, for **both** variants.

    1 608 NM and 35 343 lb = 16 031.3 kg (Aircraft Commerce no. 123, 2019, p. 34). The payload is
    the same for the two, so the gain is per mission, not per seat.
    """
    return _route_mission(DECOMPOSITION_ROUTE, reference_dir)


_STATE_NAMES = (
    "tsfc_cruise_kg_ns",
    "lift_to_drag",
    "range_parameter_m",
    "oew_kg",
    "takeoff_weight_kg",
    "landing_weight_kg",
    "cl_cruise",
)
_FUEL_NAMES = ("trip_fuel_kg", "reserve_fuel_kg")


def _mission_problem(
    variant: Variant, mission: Mission, knobs: ModelKnobs, reference_dir: str | os.PathLike[str]
) -> Problem:
    """Fixed-mode problem of the variant on ``mission``."""
    return build_aircraft(
        variant,
        "fixed",
        "design",
        reference_dir=reference_dir,
        knobs=knobs,
        design_payload_kg=mission.payload_kg,
        design_range_m=mission.range_m,
    )


def _solved(problem: Problem) -> dict[str, float]:
    """Converged scalar outputs the decomposition uses, by model name."""
    swapped = [name for names in FACTORS.values() for name in names]
    values = solve_aircraft(problem).values
    return {name: float(values[name]) for name in {*_STATE_NAMES, *_FUEL_NAMES, *swapped}}


def _with_engine_outputs(problem: Problem, overrides: Mapping[str, float]) -> Problem:
    """Copy of ``problem`` whose propulsion returns ``overrides``."""
    return Problem(
        [
            OverriddenOutputs(d, overrides) if isinstance(d, PropulsionDiscipline) else d
            for d in problem.disciplines
        ],
        problem.design_variables,
        problem.objective,
        problem.constraints,
        problem.parameters,
        name=f"{problem.name}_hybrid",
    )


def _solved_hybrid(
    ceo_problem: Problem, neo: Mapping[str, float], factors: Collection[str]
) -> dict[str, float]:
    """Converged ceo with the outputs of ``factors`` taken from the solved ``neo``."""
    overrides = {name: neo[name] for factor in factors for name in FACTORS[factor]}
    return _solved(_with_engine_outputs(ceo_problem, overrides))


def _subset_key(factors: Collection[str]) -> str:
    return "+".join(sorted(factors))


def hybrid_state(
    factors: Collection[str],
    knobs: ModelKnobs | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> dict[str, float]:
    """Converged ceo on :func:`decomposition_mission` with the neo outputs of ``factors``.

    Parameters
    ----------
    factors : Collection[str]
        Names of :data:`FACTORS`; empty is the ceo.
    knobs : ModelKnobs or None
        Default: :func:`~mdo.aircraft.calibration.load_knobs`.
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    dict[str, float]
        The keys of ``GainDecomposition.states`` plus ``trip_fuel_kg`` and ``reserve_fuel_kg``.

    Raises
    ------
    ValueError
        A name not in :data:`FACTORS`.
    MDANotConverged
        An MDA does not converge.
    """
    unknown = sorted(set(factors) - set(FACTORS))
    if unknown:
        raise ValueError(f"factors {unknown} are not in {tuple(FACTORS)}")
    knobs = load_knobs() if knobs is None else knobs
    mission = decomposition_mission(reference_dir)
    neo = _solved(_mission_problem("neo", mission, knobs, reference_dir)) if factors else {}
    state = _solved_hybrid(_mission_problem("ceo", mission, knobs, reference_dir), neo, factors)
    return {name: state[name] for name in (*_STATE_NAMES, *_FUEL_NAMES)}


def shapley_points(trip_by_subset: Mapping[str, float], factors: Sequence[str]) -> dict[str, float]:
    """Shapley value of each factor, in points of ``trip_by_subset[""]``.

    100/f("") times the mean, over the ``len(factors)!`` orders, of the change of f when the factor
    is added (L. S. Shapley, "A value for n-person games", 1953). The values sum to
    100 (f(all) - f("")) / f("").

    Parameters
    ----------
    trip_by_subset : Mapping[str, float]
        f by subset, key ``"+".join(sorted subset)``; every subset of ``factors``.
    factors : Sequence[str]
        Factor names.

    Returns
    -------
    dict[str, float]
        Points by factor.

    Raises
    ------
    KeyError
        A subset missing from ``trip_by_subset``.

    Examples
    --------
    >>> shapley_points({"": 100.0, "a": 90.0, "b": 110.0, "a+b": 98.0}, ("a", "b"))
    {'a': -11.0, 'b': 9.0}
    """
    orders = list(itertools.permutations(factors))
    change = dict.fromkeys(factors, 0.0)
    for order in orders:
        for i, factor in enumerate(order):
            before, after = _subset_key(order[:i]), _subset_key(order[: i + 1])
            change[factor] += trip_by_subset[after] - trip_by_subset[before]
    return {f: 100.0 * change[f] / (len(orders) * trip_by_subset[""]) for f in factors}


def breguet_split(
    base: Mapping[str, float],
    other: Mapping[str, float],
    mission: Mission,
    trip_fraction: float,
) -> dict[str, float]:
    """Breguet log split of the trip-fuel change from ``base`` to ``other``, in log points.

    From R = K ln(F TOW / LW) with K = V (L/D) / (g0 TSFC) (primer eq. 2; ``2.8-mission.md``,
    *Closed form*), trip fuel = LW (e^{R/K}/F - 1). At equal R, V and F its log change is, to first
    order, s (dln TSFC - dln(L/D)) + dln LW, with s = (R/K) (e^{R/K}/F) / (e^{R/K}/F - 1) at
    ``base``.

    Parameters
    ----------
    base, other : Mapping[str, float]
        Converged states: the keys of ``GainDecomposition.states`` plus ``trip_fuel_kg``.
    mission : Mission
        The mission both fly.
    trip_fraction : float
        F, product of the weight fractions of the short segments of the trip.

    Returns
    -------
    dict[str, float]
        ``"tsfc"``, ``"lift_to_drag"``, ``"weight"`` and ``"sum_error"``, their sum minus
        100 ln(trip fuel other / base).

    Raises
    ------
    KeyError
        A state key missing.
    """

    def log_points(name: str) -> float:
        return 100.0 * math.log(other[name] / base[name])

    range_over_k = mission.range_m / base["range_parameter_m"]
    weight_ratio = math.exp(range_over_k) / trip_fraction  # TOW / LW
    sensitivity = range_over_k * weight_ratio / (weight_ratio - 1.0)
    points = {
        "tsfc": sensitivity * log_points("tsfc_cruise_kg_ns"),
        "lift_to_drag": -sensitivity * log_points("lift_to_drag"),
        "weight": log_points("landing_weight_kg"),
    }
    return {**points, "sum_error": sum(points.values()) - log_points("trip_fuel_kg")}


@dataclass(frozen=True)
class GainDecomposition:
    """The neo's trip-fuel gain on one mission, split by source (names in ``2.11-question1.md``).

    Points are percent of the ceo trip fuel, except the Breguet ones: log points, 100 dln.
    """

    mission: Mission
    trip_fuel_kg: Mapping[str, float]  # "ceo", "neo", "hybrid_all" and "+".join(sorted subset)
    total_points: float  # 100 (neo / ceo - 1)
    shapley_points: Mapping[str, float]  # by factor, mean over the 6 orders
    one_at_a_time_points: Mapping[str, float]  # each factor alone on the ceo
    nacelle_proportions_points: float  # 100 (neo - hybrid_all) / ceo: nacelle shape of the engine
    breguet_points: Mapping[str, float]  # "tsfc", "lift_to_drag", "weight"; linearised at the ceo
    breguet_sum_error_points: float  # sum of breguet_points - total_log_points
    total_log_points: float  # 100 ln(neo / ceo)
    states: Mapping[str, Mapping[str, float]]  # "ceo", "neo": converged model outputs by name
    totals_by_route_points: Mapping[str, float]  # total_points on each route of LIDO_ROUTES


def _route_total_points(
    route: str, knobs: ModelKnobs, reference_dir: str | os.PathLike[str]
) -> float:
    """100 (neo / ceo - 1) of the trip fuel, both at the ceo distance and payload of the route."""
    mission = _route_mission(route, reference_dir)
    ceo_kg, neo_kg = (
        _solved(_mission_problem(variant, mission, knobs, reference_dir))["trip_fuel_kg"]
        for variant in ("ceo", "neo")
    )
    return 100.0 * (neo_kg / ceo_kg - 1.0)


def decomposition_gate_failures(
    breguet_sum_error_points: float, closure_error_points: float
) -> tuple[str, ...]:
    """Agreements of the decomposition outside the gate of step spec #33.

    Parameters
    ----------
    breguet_sum_error_points : float
        Breguet terms minus the log total; limit :data:`BREGUET_GATE_POINTS`.
    closure_error_points : float
        Shapley terms plus nacelle proportions minus the total; limit 1e-9 (round-off).

    Returns
    -------
    tuple of str
        ``"breguet_sum"``, ``"closure"``; empty when the gate holds. A NaN is a failure.
    """
    failures = []
    if not abs(breguet_sum_error_points) <= BREGUET_GATE_POINTS:
        failures.append("breguet_sum")
    if not abs(closure_error_points) <= _CLOSURE_TOLERANCE_POINTS:
        failures.append("closure")
    return tuple(failures)


def decompose_gain(
    knobs: ModelKnobs | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
    mission: Mission | None = None,
) -> GainDecomposition:
    """Split the neo's trip-fuel gain on ``mission`` by source.

    Every subset of :data:`FACTORS` is swapped from the ceo to the neo inside the coupled model, so
    lift coefficient, weights and reserves respond to it.

    Parameters
    ----------
    knobs : ModelKnobs or None
        Default: :func:`~mdo.aircraft.calibration.load_knobs`.
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.
    mission : Mission or None
        The mission both variants fly; default: :func:`decomposition_mission`.
        ``totals_by_route_points`` stays on the four Lido routes.

    Returns
    -------
    GainDecomposition

    Raises
    ------
    MDANotConverged
        An MDA does not converge; no partial result is returned.
    """
    knobs = load_knobs() if knobs is None else knobs
    mission = decomposition_mission(reference_dir) if mission is None else mission
    neo = _solved(_mission_problem("neo", mission, knobs, reference_dir))
    ceo_problem = _mission_problem("ceo", mission, knobs, reference_dir)
    hybrids = {
        _subset_key(subset): _solved_hybrid(ceo_problem, neo, subset)
        for size in range(len(FACTORS) + 1)
        for subset in itertools.combinations(FACTORS, size)
    }
    ceo = hybrids[""]
    trip_fuel_kg = {key: state["trip_fuel_kg"] for key, state in hybrids.items()}
    trip_fuel_kg |= {
        "ceo": ceo["trip_fuel_kg"],
        "neo": neo["trip_fuel_kg"],
        "hybrid_all": trip_fuel_kg[_subset_key(FACTORS)],
    }
    ceo_kg = ceo["trip_fuel_kg"]
    trip_fraction = next(
        d.fractions.trip for d in ceo_problem.disciplines if isinstance(d, MissionDiscipline)
    )
    breguet = breguet_split(ceo, neo, mission, trip_fraction)
    breguet_sum_error = breguet.pop("sum_error")
    return GainDecomposition(
        mission=mission,
        trip_fuel_kg=MappingProxyType(trip_fuel_kg),
        total_points=100.0 * (trip_fuel_kg["neo"] / ceo_kg - 1.0),
        shapley_points=MappingProxyType(shapley_points(trip_fuel_kg, tuple(FACTORS))),
        one_at_a_time_points=MappingProxyType(
            {factor: 100.0 * (trip_fuel_kg[factor] / ceo_kg - 1.0) for factor in FACTORS}
        ),
        nacelle_proportions_points=100.0
        * (trip_fuel_kg["neo"] - trip_fuel_kg["hybrid_all"])
        / ceo_kg,
        breguet_points=MappingProxyType(breguet),
        breguet_sum_error_points=breguet_sum_error,
        total_log_points=100.0 * math.log(trip_fuel_kg["neo"] / ceo_kg),
        states=MappingProxyType(
            {
                variant: MappingProxyType({name: state[name] for name in _STATE_NAMES})
                for variant, state in (("ceo", ceo), ("neo", neo))
            }
        ),
        totals_by_route_points=MappingProxyType(
            {route: _route_total_points(route, knobs, reference_dir) for route in LIDO_ROUTES}
        ),
    )


@dataclass(frozen=True)
class WeightedGain:
    """The neo's gain averaged over a mission mix (points: % of the weighted ceo trip fuel)."""

    mix: MissionMix
    by_mission: tuple[GainDecomposition, ...]  # in mix order
    trip_fuel_kg: Mapping[str, float]  # departure-weighted, keys of GainDecomposition.trip_fuel_kg
    total_points: float  # 100 (neo / ceo - 1)
    shapley_points: Mapping[str, float]  # by factor, on the weighted trip fuels
    nacelle_proportions_points: float  # 100 (neo - hybrid_all) / ceo
    closure_error_points: float  # Shapley terms + nacelle proportions - total


def weighted_gain(
    mix: MissionMix,
    knobs: ModelKnobs | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> WeightedGain:
    """Split the neo's trip-fuel gain averaged over the departures of ``mix`` by source.

    :func:`decompose_gain` on every mission, the trip fuels averaged with the mission weights. The
    Shapley value is linear in the characteristic function (L. S. Shapley, "A value for n-person
    games", 1953), so the split of the averaged fuels is the sum of the splits of the missions,
    each weighted by its share of the ceo fuel.

    Parameters
    ----------
    mix : MissionMix
        Its ``missions``; the requirement and design missions are not flown.
    knobs : ModelKnobs or None
        Default: :func:`~mdo.aircraft.calibration.load_knobs`.
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    WeightedGain

    Raises
    ------
    ValueError
        ``mix`` has no missions.
    MDANotConverged
        An MDA does not converge; no partial result is returned.
    """
    if not mix.missions:
        raise ValueError("the mix has no missions")
    knobs = load_knobs() if knobs is None else knobs
    by_mission = tuple(
        decompose_gain(
            knobs, reference_dir, Mission(payload_kg=item.payload_kg, range_m=item.range_m)
        )
        for item in mix.missions
    )
    trip_fuel_kg = {
        key: math.fsum(
            item.weight * gain.trip_fuel_kg[key]
            for item, gain in zip(mix.missions, by_mission, strict=True)
        )
        for key in by_mission[0].trip_fuel_kg
    }
    ceo_kg, neo_kg = trip_fuel_kg["ceo"], trip_fuel_kg["neo"]
    total = 100.0 * (neo_kg / ceo_kg - 1.0)
    split = shapley_points(trip_fuel_kg, tuple(FACTORS))
    nacelle_proportions = 100.0 * (neo_kg - trip_fuel_kg["hybrid_all"]) / ceo_kg
    return WeightedGain(
        mix=mix,
        by_mission=by_mission,
        trip_fuel_kg=MappingProxyType(trip_fuel_kg),
        total_points=total,
        shapley_points=MappingProxyType(split),
        nacelle_proportions_points=nacelle_proportions,
        closure_error_points=math.fsum((*split.values(), nacelle_proportions, -total)),
    )


@dataclass(frozen=True)
class LeapTsfcFit:
    """``k_tsfc_leap`` fitted on the Lido neo / ceo fuel ratios (#97, stage 2 of question 1)."""

    k_tsfc_leap: float
    lido_ratio_residuals: Mapping[str, float]  # "lido_ratio_<route>" at the fitted value
    mean_residual: float  # mean of the four residuals: zero by construction
    cruise_tsfc_ratio: float  # installed cruise TSFC neo / ceo on the decomposition mission


def _lido_ratio_residuals(
    ceo: Mapping[str, tuple[float, float]],
    knobs: ModelKnobs,
    reference_dir: str | os.PathLike[str],
) -> dict[str, float]:
    """``lido_ratio_<route>`` of :func:`_lido` with the ceo side already solved."""
    neo = _lido_fuel_kg("neo", knobs, reference_dir)
    return {
        f"lido_ratio_{route}": (neo[route][0] / ceo[route][0]) / (neo[route][1] / ceo[route][1])
        - 1.0
        for route in LIDO_ROUTES
    }


def fit_leap_tsfc(
    knobs: ModelKnobs, reference_dir: str | os.PathLike[str] = "config/reference"
) -> LeapTsfcFit:
    """Fit ``k_tsfc_leap`` so that the mean of the four Lido neo / ceo ratio residuals is zero.

    Bisection on :data:`LEAP_FIT_BRACKET` to :data:`LEAP_FIT_TOL`; the mean residual increases with
    the knob (more neo fuel). The ceo is solved once at ``knobs`` (it does not depend on the knob);
    the Airbus charts are not used (decision of AH, option B of
    ``decisions/D-AH-20261218-1400-1-g3-gap-location.md``).

    Parameters
    ----------
    knobs : ModelKnobs
        The ceo calibration; its ``k_tsfc_leap`` is ignored.
    reference_dir : str or os.PathLike

    Returns
    -------
    LeapTsfcFit

    Raises
    ------
    ValueError
        The root is not bracketed.
    MDANotConverged
        From the model.
    """
    ceo = _lido_fuel_kg("ceo", knobs, reference_dir)

    def mean_residual(value: float) -> float:
        residuals = _lido_ratio_residuals(ceo, replace(knobs, k_tsfc_leap=value), reference_dir)
        return sum(residuals.values()) / len(residuals)

    lo, hi = LEAP_FIT_BRACKET
    r_lo, r_hi = mean_residual(lo), mean_residual(hi)
    if not r_lo < 0.0 < r_hi:
        raise ValueError(
            f"k_tsfc_leap not bracketed in {LEAP_FIT_BRACKET}: residuals {r_lo:.3e}, {r_hi:.3e}"
        )
    while hi - lo > LEAP_FIT_TOL:
        mid = 0.5 * (lo + hi)
        if mean_residual(mid) < 0.0:
            lo = mid
        else:
            hi = mid
    fitted = replace(knobs, k_tsfc_leap=0.5 * (lo + hi))
    residuals = _lido_ratio_residuals(ceo, fitted, reference_dir)
    mission = decomposition_mission(reference_dir)
    tsfc = {
        variant: _solved(_mission_problem(variant, mission, fitted, reference_dir))[
            "tsfc_cruise_kg_ns"
        ]
        for variant in ("ceo", "neo")
    }
    return LeapTsfcFit(
        k_tsfc_leap=fitted.k_tsfc_leap,
        lido_ratio_residuals=MappingProxyType(residuals),
        mean_residual=sum(residuals.values()) / len(residuals),
        cruise_tsfc_ratio=tsfc["neo"] / tsfc["ceo"],
    )


def write_neo_calibration(
    fit: LeapTsfcFit,
    path: str | os.PathLike[str] = "config/calibration/neo.yaml",
    commit: str = "unknown",
) -> None:
    """Write the stage-2 knob of question 1 as YAML, read by ``load_knobs(neo_path=...)``.

    Parameters
    ----------
    fit : LeapTsfcFit
    path : str or os.PathLike
        The file; its directory is created if missing.
    commit : str
        Git SHA of the tree that produced ``fit``.
    """
    tree = {
        "source": {
            "document": "mdo.aircraft.question1.fit_leap_tsfc() "
            "(design: plans/97-q1-stage2-leap-tsfc.md, "
            "decisions/D-AH-20261218-1400-1-g3-gap-location.md option B)",
            "commit": commit,
            "read_on": datetime.date.today(),
        },
        "knobs": {"k_tsfc_leap": fit.k_tsfc_leap},
        "lido_ratio_residuals": dict(fit.lido_ratio_residuals),
        "mean_residual": fit.mean_residual,
        "cruise_tsfc_ratio": fit.cruise_tsfc_ratio,
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="\n") as stream:
        yaml.safe_dump(tree, stream, sort_keys=False, width=100)


_REPO_DIR = Path(__file__).resolve().parents[3]  # src/mdo/aircraft/question1.py -> repository


def _main(argv: Sequence[str] | None = None) -> None:
    """``python -m mdo.aircraft.question1 --fit-leap-tsfc``: write ``neo.yaml`` (#97).

    Paths default to the repository of this file, so the command works from any directory. The
    commit gets "-dirty" if tracked files changed: the committed file needs a clean tree.
    """
    parser = argparse.ArgumentParser(
        description="Question 1 stage 2: fit k_tsfc_leap on Lido (#97)"
    )
    parser.add_argument("--fit-leap-tsfc", action="store_true", required=True)
    parser.add_argument("--out", type=Path, default=_REPO_DIR / "config/calibration/neo.yaml")
    parser.add_argument(
        "--calibration", type=Path, default=_REPO_DIR / "config/calibration/ceo.yaml"
    )
    parser.add_argument("--reference", type=Path, default=_REPO_DIR / "config/reference")
    arguments = parser.parse_args(argv)
    commit = git_commit(_REPO_DIR)
    fit = fit_leap_tsfc(load_knobs(arguments.calibration), arguments.reference)
    write_neo_calibration(fit, arguments.out, commit=commit)
    print(
        f"k_tsfc_leap {fit.k_tsfc_leap:.10f}, mean Lido residual {fit.mean_residual:.2e}, "
        f"cruise TSFC neo / ceo {fit.cruise_tsfc_ratio:.5f}"
    )


if __name__ == "__main__":
    _main()
