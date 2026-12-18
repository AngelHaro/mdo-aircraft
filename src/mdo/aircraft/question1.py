"""Question 1: the A320neo predicted with the knobs of the A320ceo (SPECIFICATIONS §1, gate G3).

Contract: ``docs/knowledge/spec/2.11-question1.md`` (#32). Only what Airbus and EASA publish for
the neo changes (engine, weights, usable fuel, the MZFW of each neo chart); no knob is fitted here.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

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
from mdo.aircraft.model import ModelKnobs, Variant, build_aircraft, solve_aircraft
from mdo.aircraft.performance import (
    APPROACH_FACTOR,
    landing_field_length_m,
    stall_speed_mps,
    takeoff_field_length_m,
)
from mdo.common.units import KG_PER_T, M_PER_FT, M_PER_NM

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
