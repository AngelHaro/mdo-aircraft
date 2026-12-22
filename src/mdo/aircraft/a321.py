"""Cross-check of the A320 calibration on the A321ceo and A321neo (SPECIFICATIONS §2.11, #46).

The model of :mod:`mdo.aircraft.model` predicts the Airbus payload-range points and the Lido fuel
of the A321 with every knob as it was fitted on the A320. One number of the model changes, the
fuselage length; weights and points are those Airbus publishes (``config/a321/a321.yaml``).
Contract, results and limits: ``docs/knowledge/spec/2.11-a321.md``.
"""

from __future__ import annotations

import math
import os
import shutil
import tempfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

import yaml

from mdo.aircraft.calibration import sharklet_ratio
from mdo.aircraft.model import ModelKnobs, Variant, build_aircraft, solve_aircraft
from mdo.aircraft.weights import CertificateWeights
from mdo.common.data import load
from mdo.common.units import KG_PER_T, M_PER_FL
from mdo.core.variables import Value

FLIGHT_LEVELS_M: tuple[float, ...] = tuple(fl * M_PER_FL for fl in (350, 330, 310, 290))
"""Initial cruise altitudes the altitude rule tries, highest first."""

_IDENTITY_FILE = "a320_identity.yaml"
_VARIANTS: tuple[Variant, ...] = ("ceo", "neo")
_CHART_MTOWS_T: tuple[float, ...] = (89.0, 93.5)
_CHART_POINTS: tuple[str, ...] = ("A", "B", "C")
# Chart whose point B gives the one empty weight of each variant (step spec #46, Decisions).
_OEW_CHART_MTOW_T: Mapping[Variant, float] = {"ceo": 89.0, "neo": 93.5}
_LIDO_MTOW_KG = 93_500.0  # certificate weight of the Lido states; it enters no fuel or range


@dataclass(frozen=True)
class ChartPoint:
    """One point of an Airbus payload-range chart, kg and m."""

    name: str  # "ceo_89_A", "ceo_93.5_C", ...
    variant: Variant
    tow_kg: float  # min(MTOW, ZFW + MFW)
    zfw_kg: float  # OEW of the variant + payload
    payload_kg: float
    range_m: float  # Airbus


@dataclass(frozen=True)
class PointResult:
    """The model at one chart point and one initial cruise altitude."""

    altitude_m: float
    range_m: float
    error: float  # model / Airbus - 1
    cl_cruise: float
    lift_to_drag: float
    buffet_margin_ratio: float
    thrust_ceiling_ratio: float


@dataclass(frozen=True)
class RouteResult:
    """The model on one Lido route."""

    altitude_m: float
    trip_fuel_kg: float
    block_fuel_lido_kg: float
    buffet_margin_ratio: float


@dataclass(frozen=True)
class CrossCheck:
    """All the comparisons at one wing area."""

    wing_area_m2: float
    charts: Mapping[str, PointResult]  # buffet rule, by ChartPoint.name
    charts_fl350: Mapping[str, PointResult]
    rms_error: float  # of charts
    rms_error_fl350: float
    lido: Mapping[str, Mapping[str, RouteResult]]  # variant -> route
    lido_ratio_error: Mapping[str, float]  # by route: (neo/ceo model) / (neo/ceo Lido) - 1
    lido_difference_error: Mapping[str, Mapping[str, float]]  # variant -> route except JFK-ORD


@contextmanager
def a321_reference_dir(
    fuselage_length_m: float, base_dir: str | os.PathLike[str] = "config/reference"
) -> Iterator[Path]:
    """Temporary copy of the reference folder with another fuselage length.

    ``class_a.fuselage.length_m`` of ``a320_identity.yaml`` becomes ``fuselage_length_m``; no
    other value changes. The folder is new and unique at every call, because the model caches the
    reference data by folder path, and it is deleted on exit, also after an exception.

    Parameters
    ----------
    fuselage_length_m : float
    base_dir : str or os.PathLike
        Directory of the reference YAML files.

    Yields
    ------
    Path
        The temporary folder.

    Raises
    ------
    ValueError
        Length not positive and finite.
    """
    length_m = float(fuselage_length_m)
    if not (math.isfinite(length_m) and length_m > 0.0):
        raise ValueError(f"fuselage_length_m must be positive and finite, got {length_m!r}")
    with tempfile.TemporaryDirectory(prefix="mdo_a321_") as name:
        folder = Path(name)
        for file in sorted(Path(base_dir).glob("*.yaml")):
            shutil.copyfile(file, folder / file.name)
        identity_file = folder / _IDENTITY_FILE
        load(identity_file)  # refuses a malformed base file, repeated keys included
        identity = yaml.safe_load(identity_file.read_text(encoding="utf-8"))
        identity["class_a"]["fuselage"]["length_m"] = length_m
        identity_file.write_text(
            yaml.safe_dump(identity, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )
        yield folder


def _chart(data: Any, variant: Variant, mtow_t: float) -> Any:
    return getattr(getattr(data.payload_range, variant), f"mtow_{mtow_t * KG_PER_T:.0f}")


def _max_fuel_kg(data: Any, variant: Variant) -> float:
    """MFW: usable fuel without additional centre tanks x fuel density."""
    return float(getattr(data.fuel, variant).usable_fuel_m3 * data.fuel.density_kg_m3)


def _empty_weight_kg(data: Any, variant: Variant) -> float:
    """OEW = MTOW - MFW - payload_B of the variant's chart in ``_OEW_CHART_MTOW_T``."""
    mtow_t = _OEW_CHART_MTOW_T[variant]
    payload_b_kg = float(_chart(data, variant, mtow_t).B.payload_kg)
    return mtow_t * KG_PER_T - _max_fuel_kg(data, variant) - payload_b_kg


def chart_points(data: Any) -> tuple[ChartPoint, ...]:
    """Points of the Airbus payload-range charts, with the weights they were drawn at.

    MFW = usable fuel x density; one OEW per variant, MTOW - MFW - payload_B (ceo from the 89 t
    chart, neo from the 93.5 t one); ZFW = OEW + payload; TOW = min(MTOW, ZFW + MFW).

    Parameters
    ----------
    data : Any
        The tree of ``config/a321/a321.yaml`` from :func:`mdo.common.data.load`.

    Returns
    -------
    tuple[ChartPoint, ...]
        The nine points in file order: ceo then neo, 89 t then 93.5 t; a point the chart does not
        have is left out.
    """
    points = []
    for variant in _VARIANTS:
        mfw_kg = _max_fuel_kg(data, variant)
        oew_kg = _empty_weight_kg(data, variant)
        for mtow_t in _CHART_MTOWS_T:
            chart = _chart(data, variant, mtow_t)
            for letter in _CHART_POINTS:
                if not hasattr(chart, letter):
                    continue
                point = getattr(chart, letter)
                payload_kg = float(point.payload_kg)
                zfw_kg = oew_kg + payload_kg
                points.append(
                    ChartPoint(
                        name=f"{variant}_{mtow_t:g}_{letter}",
                        variant=variant,
                        tow_kg=min(mtow_t * KG_PER_T, zfw_kg + mfw_kg),
                        zfw_kg=zfw_kg,
                        payload_kg=payload_kg,
                        range_m=float(point.range_m),
                    )
                )
    return tuple(points)


def highest_feasible(
    evaluate: Callable[[float], Mapping[str, Value]],
) -> tuple[float, Mapping[str, Value]]:
    """Highest initial cruise altitude that keeps the 1.3 g buffet margin.

    Parameters
    ----------
    evaluate : Callable[[float], Mapping[str, Value]]
        State of the aircraft, with ``buffet_margin_ratio``, at an altitude in m.

    Returns
    -------
    tuple[float, Mapping[str, Value]]
        Altitude in m and state of the first of ``FLIGHT_LEVELS_M`` with
        ``buffet_margin_ratio`` >= 1.

    Raises
    ------
    ValueError
        No level has it; the message gives the ratio of each.
    """
    ratios = []
    for altitude_m in FLIGHT_LEVELS_M:
        state = evaluate(altitude_m)
        ratio = float(state["buffet_margin_ratio"])
        if ratio >= 1.0:
            return altitude_m, state
        ratios.append(f"FL{altitude_m / M_PER_FL:.0f}: {ratio:.4f}")
    raise ValueError(f"no flight level keeps the buffet margin ({', '.join(ratios)})")


def _fixed_values(
    altitude_m: float, wing_area_m2: float | None, reference_dir: str | os.PathLike[str]
) -> dict[str, float]:
    """Class-B values that differ from the A320: altitude, and the wing area at the A320 span."""
    values = {"altitude_cruise_m": altitude_m}
    if wing_area_m2 is not None:
        wing = load(Path(reference_dir) / _IDENTITY_FILE).wing
        values["wing_area_m2"] = wing_area_m2
        # AR = b**2 / S, with b**2 = AR S of the A320 wing
        values["aspect_ratio"] = float(wing.aspect_ratio_nd * wing.area_m2) / wing_area_m2
    return values


def chart_state(
    variant: Variant,
    tow_kg: float,
    zfw_kg: float,
    altitude_m: float,
    knobs: ModelKnobs,
    reference_dir: str | os.PathLike[str],
    wing_area_m2: float | None = None,
) -> Mapping[str, Value]:
    """Converged fixed-mode state at point "A" with MTOW = TOW and MZFW = ZFW.

    Parameters
    ----------
    variant : {"ceo", "neo"}
    tow_kg, zfw_kg : float
        Take-off and zero-fuel weight; the MLW, which does not enter the range, is set to the ZFW.
    altitude_m : float
        Initial cruise altitude.
    knobs : ModelKnobs
    reference_dir : str or os.PathLike
        Reference folder, normally from :func:`a321_reference_dir`.
    wing_area_m2 : float or None
        None: the A320 wing; else this area at the A320 span.

    Returns
    -------
    Mapping[str, Value]
        Values of every variable, SI.

    Raises
    ------
    MDANotConverged
        The MDA does not converge.
    """
    problem = build_aircraft(
        variant,
        "fixed",
        "A",
        reference_dir=reference_dir,
        knobs=knobs,
        weights=CertificateWeights(mtow_kg=tow_kg, mlw_kg=zfw_kg, mzfw_kg=zfw_kg),
        fixed_values=_fixed_values(altitude_m, wing_area_m2, reference_dir),
    )
    return solve_aircraft(problem).values


def _point_result(point: ChartPoint, altitude_m: float, state: Mapping[str, Value]) -> PointResult:
    range_m = float(state["range_m"])
    return PointResult(
        altitude_m=altitude_m,
        range_m=range_m,
        error=range_m / point.range_m - 1.0,
        cl_cruise=float(state["cl_cruise"]),
        lift_to_drag=float(state["lift_to_drag"]),
        buffet_margin_ratio=float(state["buffet_margin_ratio"]),
        thrust_ceiling_ratio=float(state["thrust_ceiling_ratio"]),
    )


def _rms_error(results: Mapping[str, PointResult]) -> float:
    return math.sqrt(sum(result.error**2 for result in results.values()) / len(results))


def _chart_results(
    points: tuple[ChartPoint, ...],
    knobs: ModelKnobs,
    reference_dir: Path,
    wing_area_m2: float | None,
) -> tuple[dict[str, PointResult], dict[str, PointResult]]:
    """Every chart point by the altitude rule, and at FL350."""
    by_rule, at_fl350 = {}, {}
    for point in points:
        states: dict[float, Mapping[str, Value]] = {}

        def evaluate(
            altitude_m: float,
            point: ChartPoint = point,
            states: dict[float, Mapping[str, Value]] = states,
        ) -> Mapping[str, Value]:
            states[altitude_m] = chart_state(
                point.variant,
                point.tow_kg,
                point.zfw_kg,
                altitude_m,
                knobs,
                reference_dir,
                wing_area_m2,
            )
            return states[altitude_m]

        by_rule[point.name] = _point_result(point, *highest_feasible(evaluate))
        fl350_m = FLIGHT_LEVELS_M[0]  # the rule always evaluates it first
        at_fl350[point.name] = _point_result(point, fl350_m, states[fl350_m])
    return by_rule, at_fl350


def _lido_results(
    data: Any,
    variant: Variant,
    knobs: ModelKnobs,
    reference_dir: Path,
    wing_area_m2: float | None,
) -> dict[str, RouteResult]:
    """Trip fuel of the variant on every Lido route, at Lido's zero-fuel weight and ESAD."""
    plans = data.lido_flight_plans
    lido = getattr(plans, variant)
    results = {}
    for route, distance_m, payload_kg, block_fuel_kg in zip(
        plans.routes, lido.esad_m, lido.payload_kg, lido.block_fuel_kg, strict=True
    ):
        zfw_kg = float(lido.oew_kg + payload_kg)
        state = chart_state(
            variant,
            _LIDO_MTOW_KG,
            zfw_kg,
            FLIGHT_LEVELS_M[0],
            knobs,
            reference_dir,
            wing_area_m2,
        )
        design_payload_kg = zfw_kg - float(state["oew_kg"])

        def evaluate(
            altitude_m: float,
            zfw_kg: float = zfw_kg,
            design_payload_kg: float = design_payload_kg,
            distance_m: float = distance_m,
        ) -> Mapping[str, Value]:
            problem = build_aircraft(
                variant,
                "fixed",
                "design",
                reference_dir=reference_dir,
                knobs=knobs,
                design_payload_kg=design_payload_kg,
                design_range_m=distance_m,
                weights=CertificateWeights(mtow_kg=_LIDO_MTOW_KG, mlw_kg=zfw_kg, mzfw_kg=zfw_kg),
                fixed_values=_fixed_values(altitude_m, wing_area_m2, reference_dir),
            )
            return solve_aircraft(problem).values

        altitude_m, flown = highest_feasible(evaluate)
        results[route] = RouteResult(
            altitude_m=altitude_m,
            trip_fuel_kg=float(flown["trip_fuel_kg"]),
            block_fuel_lido_kg=float(block_fuel_kg),
            buffet_margin_ratio=float(flown["buffet_margin_ratio"]),
        )
    return results


def _ratio_errors(lido: Mapping[str, Mapping[str, RouteResult]]) -> dict[str, float]:
    """By route: (neo / ceo trip fuel of the model) / (neo / ceo block fuel of Lido) - 1."""
    errors = {}
    for route, ceo in lido["ceo"].items():
        neo = lido["neo"][route]
        model = neo.trip_fuel_kg / ceo.trip_fuel_kg
        errors[route] = model / (neo.block_fuel_lido_kg / ceo.block_fuel_lido_kg) - 1.0
    return errors


def _difference_errors(routes: Mapping[str, RouteResult]) -> dict[str, float]:
    """Fuel above the first route, model over Lido, minus 1: the taxi fuel of Lido cancels."""
    first_name, *others = routes
    first = routes[first_name]
    return {
        name: (routes[name].trip_fuel_kg - first.trip_fuel_kg)
        / (routes[name].block_fuel_lido_kg - first.block_fuel_lido_kg)
        - 1.0
        for name in others
    }


def cross_check(
    data: Any,
    knobs: ModelKnobs,
    wing_area_m2: float,
    base_dir: str | os.PathLike[str] = "config/reference",
) -> CrossCheck:
    """Compare the model with the nine Airbus chart points and the four Lido routes.

    A variant that Lido flies with wingtip fences (``sharklets: false``) has ``k_tsfc`` times
    :func:`mdo.aircraft.calibration.sharklet_ratio`: only (L/D) / TSFC enters the fuel, so this
    equals dividing L/D by that ratio.

    Parameters
    ----------
    data : Any
        The tree of ``config/a321/a321.yaml`` from :func:`mdo.common.data.load`.
    knobs : ModelKnobs
        Knobs fitted on the A320.
    wing_area_m2 : float
        Wing area; the span stays the A320's.
    base_dir : str or os.PathLike
        Directory of the A320 reference YAML files.

    Returns
    -------
    CrossCheck

    Raises
    ------
    ValueError
        A case without a feasible flight level.
    MDANotConverged
        An MDA does not converge: there is no partial result.
    """
    a320_area_m2 = float(load(Path(base_dir) / _IDENTITY_FILE).wing.area_m2)
    area_m2 = None if wing_area_m2 == a320_area_m2 else wing_area_m2
    fence_knobs = replace(knobs, k_tsfc=knobs.k_tsfc * sharklet_ratio(base_dir))
    with a321_reference_dir(data.fuselage.length_m, base_dir) as folder:
        charts, charts_fl350 = _chart_results(chart_points(data), knobs, folder, area_m2)
        lido = {}
        for variant in _VARIANTS:
            sharklets = getattr(data.lido_flight_plans, variant).sharklets
            lido_knobs = knobs if sharklets else fence_knobs
            lido[variant] = MappingProxyType(
                _lido_results(data, variant, lido_knobs, folder, area_m2)
            )
    return CrossCheck(
        wing_area_m2=wing_area_m2,
        charts=MappingProxyType(charts),
        charts_fl350=MappingProxyType(charts_fl350),
        rms_error=_rms_error(charts),
        rms_error_fl350=_rms_error(charts_fl350),
        lido=MappingProxyType(lido),
        lido_ratio_error=MappingProxyType(_ratio_errors(lido)),
        lido_difference_error=MappingProxyType(
            {
                variant: MappingProxyType(_difference_errors(routes))
                for variant, routes in lido.items()
            }
        ),
    )
