"""Calibration of the coupled model on the A320ceo (SPECIFICATIONS §2.10).

Contract and data roles: ``docs/knowledge/spec/2.10-calibration.md`` (#28). Each knob of
:class:`~mdo.aircraft.model.ModelKnobs` is identified from its own datum, one block at a time, so
the sensitivity matrix is block-triangular and nothing is iterated across blocks. The neo never
enters the fit.
"""

from __future__ import annotations

import argparse
import datetime
import functools
import math
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

import numpy
import yaml

from mdo.aircraft.aero.discipline import AeroDiscipline
from mdo.aircraft.aero.drag import drag_divergence_mach
from mdo.aircraft.mission import (
    cruise_lift_coefficient,
    fuel_capacity_kg,
    range_parameter_from_points,
    true_airspeed_mps,
)
from mdo.aircraft.model import (
    ModelKnobs,
    Variant,
    _usable_fuel_m3,
    build_aircraft,
    propulsion_group_weight_kg,
    solve_aircraft,
)
from mdo.aircraft.performance import (
    SpeedsDiscipline,
    buffet_margin_ratio,
    climb_gradient,
    landing_field_length_m,
    low_speed_drag_coefficient,
    takeoff_field_length_m,
    thrust_ceiling_ratio,
)
from mdo.aircraft.propulsion.discipline import PropulsionDiscipline
from mdo.aircraft.weights import CertificateWeights, WingWeightReference
from mdo.common.atmosphere import isa
from mdo.common.constants import G0_M_S2
from mdo.common.data import load
from mdo.common.provenance import git_commit
from mdo.common.units import KG_PER_T, M_PER_FL, M_PER_FT
from mdo.core.discipline import Discipline
from mdo.core.problem import Problem
from mdo.core.variables import Value

ChartKey = tuple[Variant, float]
"""(variant, MTOW in t) of an Airbus payload-range chart."""

REPRODUCED_REL_TOL: float = 1e-9  # knobs of a fresh calibration against the file (#30)

# Knobs of question 1 stage 2 (#97), kept out of the ceo calibration file.
NEO_KNOBS: tuple[str, ...] = ("k_tsfc_leap",)

CHARTS: Mapping[ChartKey, str] = MappingProxyType(
    {
        ("ceo", 78.0): "ceo_sharklet.mtow_78000",
        ("ceo", 73.5): "ceo_sharklet.mtow_73500",
        ("neo", 79.0): "neo.mtow_79000",
        ("neo", 73.5): "neo.mtow_73500",
    }
)
"""Path of each chart under ``payload_range`` of ``a320_airbus_ac.yaml``."""

FENCE_CHARTS: Mapping[float, str] = MappingProxyType(
    {78.0: "ceo_wingtip_fence.mtow_78000", 73.5: "ceo_wingtip_fence.mtow_73500"}
)
"""Charts of the ceo with wingtip fences, by MTOW in t."""

SECOND_SEGMENT_MIN: float = 0.024  # CS 25.121(b), twin
TAKEOFF_FIT_RUNWAYS_FT: tuple[float, ...] = (4000.0, 5000.0, 6000.0, 7000.0)
CLIMB_LIMITED_RUNWAY_FT: float = 10000.0  # 83.7 t on the AC curve (#28 block 4b)
LANDING_FIT_WEIGHTS_T: tuple[float, ...] = (55.0, 60.0, 62.5, 65.0, 67.4, 70.0)
GATE_G2_TOLERANCE: float = 0.03  # SPECIFICATIONS §7, gate G2

CHART_TARGETS_G2: tuple[str, ...] = (
    "chart_ceo_78_A",
    "chart_ceo_78_B",
    "chart_ceo_78_C",
    "chart_ceo_73.5_A",
    "chart_ceo_73.5_B",
)
"""Residuals under gate G2: the fit chart (78 t) and the hold-out chart (73.5 t)."""

_FITTED_KNOBS = (
    "m_star",
    "k_cd0",
    "k_tsfc",
    "k_short_segments",
    "k_takeoff",
    "v2_factor",
    "k_landing",
)
_JACOBIAN_STEP = 1e-3  # in ln(knob)
_V2_BRACKET = (1.13, 1.37)  # CS 25.107 minimum; C_L at V2 = 1.11, end of the flap correlation
_V2_RTOL = 1e-12
_V2_MAX_PASSES = 50
_VALIDATION_ALTITUDES_KFT = (2, 4, 6, 8)
_VALIDATION_RUNWAYS_FT = (5000.0, 6000.0)
_VALIDATION_LANDING_WEIGHTS_T = (60.0, 65.0)
_FT_PER_KFT = 1000.0
_FIT_CHART_MTOW_T = 78.0  # 2.10-calibration.md, Roles of the data
_HOLD_OUT_CHART_MTOW_T = 73.5
_M_STAR_BRACKET = (1.15, 1.40)  # step spec #30, Interfaces
_M_STAR_XTOL = 1e-12
_K_CD0_BRACKET = (0.80, 1.60)
_KNOB_XTOL = 1e-10  # k_cd0 and v2_factor
_K_SHORT_BRACKET = (0.0, 1.0)
_K_SHORT_XTOL = 1e-8
_K_SHORT_PARABOLA_STEP = 1e-4
_GOLDEN = (math.sqrt(5.0) - 1.0) / 2.0  # golden-section ratio, Press et al., NR 3rd ed., §10.2
_N_ENGINES = 2  # A320


@functools.lru_cache(maxsize=64)
def _load(path: str) -> Any:
    """Load a reference file once per resolved path (the trees are frozen)."""
    return load(path)


def _reference(reference_dir: str | os.PathLike[str], name: str) -> Any:
    return _load(str((Path(reference_dir) / name).resolve()))


@functools.lru_cache(maxsize=32)
def _converged_cached(
    variant: Variant,
    point: Literal["A", "B", "C"],
    knobs: ModelKnobs,
    weights: CertificateWeights | None,
    reference_dir: str,
) -> tuple[Problem, Mapping[str, Value]]:
    problem = build_aircraft(
        variant, "fixed", point, reference_dir=reference_dir, knobs=knobs, weights=weights
    )
    return problem, MappingProxyType(dict(solve_aircraft(problem).values))


def _converged(
    variant: Variant,
    point: Literal["A", "B", "C"],
    knobs: ModelKnobs,
    reference_dir: str | os.PathLike[str],
    weights: CertificateWeights | None = None,
) -> tuple[Problem, Mapping[str, Value]]:
    """Fixed-mode problem and its converged state; the last 32 are kept.

    One state serves every off-point evaluation at the same knobs (most of the cost of a state is
    reading the reference files).
    """
    return _converged_cached(variant, point, knobs, weights, str(Path(reference_dir).resolve()))


def _discipline(problem: Problem, kind: type[Discipline]) -> Discipline:
    """Return the discipline of type ``kind`` of the problem."""
    return next(d for d in problem.disciplines if isinstance(d, kind))


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def _bisect(
    function: Callable[[float], float], lower: float, upper: float, xtol: float, name: str
) -> float:
    """Root of ``function`` in [lower, upper] by bisection, to a bracket of ``xtol``.

    Raises
    ------
    ValueError
        No sign change over the bracket.
    """
    f_lower, f_upper = function(lower), function(upper)
    if not f_lower * f_upper <= 0.0:
        raise ValueError(
            f"{name}: root not bracketed in [{lower!r}, {upper!r}]: f = {f_lower!r}, {f_upper!r}"
        )
    rising = f_upper > f_lower
    while upper - lower > xtol:
        mid = 0.5 * (lower + upper)
        if mid in (lower, upper):  # float resolution reached
            break
        if (function(mid) < 0.0) == rising:
            lower = mid
        else:
            upper = mid
    return 0.5 * (lower + upper)


@dataclass(frozen=True)
class ChartWeights:
    """Weights an Airbus payload-range chart was drawn at, and its points, in kg and m."""

    variant: Variant
    mtow_kg: float
    mfw_kg: float  # model MFW: usable fuel of the variant x 785 kg/m3
    oew_kg: float  # MTOW - MFW - payload_B
    mzfw_kg: float  # oew_kg + payload_A
    payload_kg: Mapping[str, float]  # "A", "B" and "C" when the chart has it
    range_m: Mapping[str, float]


def _chart(airbus_ac: Any, path: str) -> Any:
    node = airbus_ac.payload_range
    for part in path.split("."):
        if not hasattr(node, part):
            raise KeyError(f"unknown chart {path!r}")
        node = getattr(node, part)
    return node


def chart_weights(
    variant: Variant,
    mtow_t: float,
    reference_dir: str | os.PathLike[str] = "config/reference",
    chart_path: str | None = None,
) -> ChartWeights:
    """Weights the chart was drawn at (``2.10-calibration.md``, *Weights of each Airbus chart*).

    ``OEW = MTOW - MFW - payload_B`` (B has MTOW and full tanks) and ``MZFW = OEW + payload_A``.

    Parameters
    ----------
    variant : {"ceo", "neo"}
    mtow_t : float
        MTOW of the chart in t.
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.
    chart_path : str or None
        Path under ``payload_range``; overrides ``CHARTS`` (used for ``FENCE_CHARTS``).

    Returns
    -------
    ChartWeights

    Raises
    ------
    KeyError
        Unknown chart.
    """
    if chart_path is None:
        if (variant, mtow_t) not in CHARTS:
            raise KeyError(f"unknown chart {(variant, mtow_t)!r}; known: {tuple(CHARTS)}")
        chart_path = CHARTS[(variant, mtow_t)]
    directory = Path(reference_dir)
    airbus_ac = _reference(directory, "a320_airbus_ac.yaml")
    chart = _chart(airbus_ac, chart_path)
    points = {name: getattr(chart, name) for name in ("A", "B", "C") if hasattr(chart, name)}
    payload_kg = {name: float(point.payload_kg) for name, point in points.items()}
    range_m = {name: float(point.range_m) for name, point in points.items()}
    mtow_kg = mtow_t * KG_PER_T
    mfw_kg = fuel_capacity_kg(
        _usable_fuel_m3(variant, directory), float(airbus_ac.fuel.density_kg_m3)
    )
    oew_kg = mtow_kg - mfw_kg - payload_kg["B"]
    return ChartWeights(
        variant=variant,
        mtow_kg=mtow_kg,
        mfw_kg=mfw_kg,
        oew_kg=oew_kg,
        mzfw_kg=oew_kg + payload_kg["A"],
        payload_kg=MappingProxyType(payload_kg),
        range_m=MappingProxyType(range_m),
    )


def chart_range_m(
    variant: Variant,
    mtow_t: float,
    point: Literal["A", "B", "C"],
    knobs: ModelKnobs,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> float:
    """Range of the fixed-mode MDA at the chart weights, in m.

    MTOW and MZFW are those of :func:`chart_weights`; MLW stays the variant's certificate one (it
    does not enter the range).

    Parameters
    ----------
    variant : {"ceo", "neo"}
    mtow_t : float
        MTOW of the chart in t, with ``variant`` a key of ``CHARTS``.
    point : {"A", "B", "C"}
    knobs : ModelKnobs
    reference_dir : str or os.PathLike

    Returns
    -------
    float

    Raises
    ------
    KeyError
        Unknown chart.
    MDANotConverged
        The MDA does not converge.
    """
    chart = chart_weights(variant, mtow_t, reference_dir)
    certificate = _reference(reference_dir, f"a320{variant}.yaml").weights_max
    weights = CertificateWeights(
        mtow_kg=chart.mtow_kg, mlw_kg=float(certificate.mlw_kg), mzfw_kg=chart.mzfw_kg
    )
    return float(_converged(variant, point, knobs, reference_dir, weights)[1]["range_m"])


def chart_apparent_k_m(chart: ChartWeights, range_a_m: float, range_b_m: float) -> float:
    """Apparent range parameter of the A-B segment, in m (primer eq. 38; AAF tema 10).

    Parameters
    ----------
    chart : ChartWeights
        Payloads of A and B and the OEW.
    range_a_m, range_b_m : float
        Ranges at A and B: the chart's own, or the model's.

    Returns
    -------
    float
    """
    return range_parameter_from_points(
        range_a_m, chart.payload_kg["A"], range_b_m, chart.payload_kg["B"], chart.oew_kg
    )


def sharklet_ratio(reference_dir: str | os.PathLike[str] = "config/reference") -> float:
    """Sharklet over fence apparent K, r_s: mean over the 78 t and 73.5 t Airbus charts.

    Each K is :func:`chart_apparent_k_m` of the chart's own ranges and weights
    (``2.10-calibration.md``, *Fence-to-sharklet ratio r_s*).

    Parameters
    ----------
    reference_dir : str or os.PathLike

    Returns
    -------
    float
    """
    ratios = []
    for mtow_t, fence_path in FENCE_CHARTS.items():
        sharklet = chart_weights("ceo", mtow_t, reference_dir)
        fence = chart_weights("ceo", mtow_t, reference_dir, chart_path=fence_path)
        k_sharklet, k_fence = (
            chart_apparent_k_m(chart, chart.range_m["A"], chart.range_m["B"])
            for chart in (sharklet, fence)
        )
        ratios.append(k_sharklet / k_fence)
    return _mean(ratios)


def m_star_for_mdd(reference_dir: str | os.PathLike[str] = "config/reference") -> float:
    """M* that gives the published A320 drag-divergence Mach (block 0).

    Bisection of ``drag_divergence_mach(t/c, C_L, sweep_c4, M*) = M_DD`` (Torenbeek eq. 7-38)
    with M_DD and C_L of ``a320_design_data.yaml`` ``drag_divergence`` (Ciornei 2005).

    Parameters
    ----------
    reference_dir : str or os.PathLike

    Returns
    -------
    float

    Raises
    ------
    ValueError
        No root in [1.15, 1.40].
    """
    wing = _reference(reference_dir, "a320_identity.yaml").wing
    datum = _reference(reference_dir, "a320_design_data.yaml").drag_divergence

    def residual(m_star: float) -> float:
        mach_dd = drag_divergence_mach(
            float(wing.thickness_mean_nd), float(datum.cl_nd), float(wing.sweep_c4_rad), m_star
        )
        return mach_dd - float(datum.mach_nd)

    return _bisect(residual, *_M_STAR_BRACKET, _M_STAR_XTOL, "m_star")


@dataclass(frozen=True)
class OffPoint:
    """Model state at a cruise point other than the mission ones."""

    weight_kg: float
    altitude_m: float
    mach: float
    cl: float
    lift_to_drag: float  # model (sharklet) L/D
    tsfc_kg_ns: float  # installed (k_tsfc applied)
    thrust_ceiling_ratio: float  # with L/D / drag_factor
    buffet_margin_ratio: float
    fuel_flow_per_engine_kg_s: float  # W g0 TSFC drag_factor / (2 L/D)


def cruise_off_point(
    knobs: ModelKnobs,
    weight_kg: float,
    altitude_m: float,
    mach: float = 0.78,
    drag_factor: float = 1.0,
    variant: Variant = "ceo",
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> OffPoint:
    """Cruise state at a weight and altitude (``2.10-calibration.md``, *Off-point evaluation*).

    Geometry, fan and ``mach_v2`` come from the converged fixed-mode state at point A (certificate
    weights); the propulsion and aerodynamic disciplines of that problem are evaluated again at
    (``mach``, ``altitude_m``) and the C_L of the weight.

    Parameters
    ----------
    knobs : ModelKnobs
    weight_kg, altitude_m, mach : float
        Cruise point, ISA.
    drag_factor : float
        Drag of the aircraft of the datum over the model's (r_s for the fence aircraft).
    variant : {"ceo", "neo"}
    reference_dir : str or os.PathLike

    Returns
    -------
    OffPoint

    Raises
    ------
    MDANotConverged
        The state at point A does not converge.
    """
    problem, state = _converged(variant, "A", knobs, reference_dir)
    cl = cruise_lift_coefficient(weight_kg, mach, altitude_m, float(state["wing_area_m2"]))
    x = {**state, "mach_cruise": mach, "altitude_cruise_m": altitude_m, "cl_cruise": cl}
    engine = _discipline(problem, PropulsionDiscipline).evaluate(x)
    aero = _discipline(problem, AeroDiscipline).evaluate(x)
    lift_to_drag = float(aero["lift_to_drag"])
    tsfc_kg_ns = float(engine["tsfc_cruise_kg_ns"])
    return OffPoint(
        weight_kg=weight_kg,
        altitude_m=altitude_m,
        mach=mach,
        cl=cl,
        lift_to_drag=lift_to_drag,
        tsfc_kg_ns=tsfc_kg_ns,
        thrust_ceiling_ratio=thrust_ceiling_ratio(
            _N_ENGINES * float(engine["thrust_max_climb_cruise_n"]),
            weight_kg,
            lift_to_drag / drag_factor,
            true_airspeed_mps(mach, altitude_m),
        ),
        buffet_margin_ratio=buffet_margin_ratio(float(aero["cl_buffet"]), cl),
        # Level cruise, thrust = drag = W g0 / E shared by the engines (AAF tema 6).
        fuel_flow_per_engine_kg_s=(
            weight_kg * G0_M_S2 * tsfc_kg_ns * drag_factor / (_N_ENGINES * lift_to_drag)
        ),
    )


def second_segment_gradient(
    knobs: ModelKnobs,
    weight_kg: float,
    v2_factor: float,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> float:
    """One-engine-out second-segment gradient of the ceo at a take-off weight, ISA sea level.

    From the converged state at point A, speeds and propulsion are alternated at ``weight_kg``
    until ``mach_v2`` is stationary; then ``climb_gradient`` with the drag of the take-off
    configuration, gear up (CS 25.121(b)).

    Parameters
    ----------
    knobs : ModelKnobs
    weight_kg : float
        Take-off weight.
    v2_factor : float
        V2 / VS1g; used instead of ``knobs.v2_factor``.
    reference_dir : str or os.PathLike

    Returns
    -------
    float
        Gradient as a fraction.

    Raises
    ------
    ValueError
        C_L at V2 below 1.1, outside the flap-drag correlation.
    RuntimeError
        ``mach_v2`` not stationary after 50 passes.
    """
    problem, state = _converged("ceo", "A", knobs, reference_dir)
    speeds = SpeedsDiscipline(v2_factor)
    propulsion = _discipline(problem, PropulsionDiscipline)
    x = {**state, "mtow_kg": weight_kg}
    for _ in range(_V2_MAX_PASSES):
        previous = float(x["mach_v2"])
        x.update(speeds.evaluate(x))
        x.update(propulsion.evaluate(x))
        if abs(float(x["mach_v2"]) - previous) < _V2_RTOL * previous:
            break
    else:
        raise RuntimeError(f"mach_v2 not stationary after {_V2_MAX_PASSES} passes")
    cl = float(x["cl_v2"])
    cd = low_speed_drag_coefficient(
        cl, float(x["cd0_low_speed"]), float(x["aspect_ratio"]), gear_down=False
    )
    return climb_gradient(float(x["thrust_v2_n"]), weight_kg, cl / cd)


@dataclass(frozen=True)
class CalibrationResult:
    """Calibrated knobs and the identifiability report of ``2.10-calibration.md``."""

    knobs: ModelKnobs
    estimates: Mapping[str, tuple[float, ...]]  # per-datum estimates, by knob name
    fit_residuals: Mapping[str, float]  # relative, by target name
    validation: Mapping[str, float]  # relative, by check name
    sharklet_ratio: float
    jacobian_targets: tuple[str, ...]
    jacobian_knobs: tuple[str, ...]
    jacobian: numpy.ndarray  # d(target residual) / d ln(knob)
    singular_values: tuple[float, ...]
    condition_number: float
    gate_g2: bool  # every gated chart residual within GATE_G2_TOLERANCE


def _flight_level(altitude_m: float) -> int:
    return round(altitude_m / M_PER_FL)


def _edge_points(reference_dir: str | os.PathLike[str]) -> dict[str, tuple[float, float]]:
    """(midpoint weight kg, altitude m) of each thrust-limited edge of the FCOM table."""
    fcom = _reference(reference_dir, "a320_design_data.yaml").fcom_cruise_m78
    edges = fcom.thrust_limited_edges
    return {
        f"fcom_edge_fl{_flight_level(altitude_m)}": (0.5 * (last_kg + missing_kg), altitude_m)
        for altitude_m, last_kg, missing_kg in zip(
            edges.altitude_m, edges.last_weight_kg, edges.first_missing_weight_kg, strict=True
        )
    }


def _fuel_flow_points(
    reference_dir: str | os.PathLike[str],
) -> dict[str, tuple[float, float, float]]:
    """(weight kg, altitude m, fuel flow per engine kg/s) of the FCOM table."""
    p = _reference(reference_dir, "a320_design_data.yaml").fcom_cruise_m78.fuel_flow_points
    return {
        f"fcom_ff_{weight_kg / KG_PER_T:.0f}t_fl{_flight_level(altitude_m)}": (
            weight_kg,
            altitude_m,
            flow_kg_s,
        )
        for weight_kg, altitude_m, flow_kg_s in zip(
            p.weight_kg, p.altitude_m, p.fuel_flow_per_engine_kg_s, strict=True
        )
    }


def _fcom_off_point(
    knobs: ModelKnobs,
    weight_kg: float,
    altitude_m: float,
    fence_drag: float,
    reference_dir: str | os.PathLike[str],
) -> OffPoint:
    """Off-point of the ceo at the Mach number of the FCOM table, with the fence drag."""
    mach = float(_reference(reference_dir, "a320_design_data.yaml").fcom_cruise_m78.mach_nd)
    return cruise_off_point(
        knobs, weight_kg, altitude_m, mach, drag_factor=fence_drag, reference_dir=reference_dir
    )


def _fit_k_cd0(
    knobs: ModelKnobs, fence_drag: float, reference_dir: str | os.PathLike[str]
) -> tuple[float, ...]:
    """Block 1: k_cd0 that puts the thrust ceiling at each edge of the FCOM table."""

    def ceiling_residual(k_cd0: float, weight_kg: float, altitude_m: float) -> float:
        trial = replace(knobs, k_cd0=k_cd0)
        point = _fcom_off_point(trial, weight_kg, altitude_m, fence_drag, reference_dir)
        return point.thrust_ceiling_ratio - 1.0

    return tuple(
        _bisect(
            functools.partial(ceiling_residual, weight_kg=weight_kg, altitude_m=altitude_m),
            *_K_CD0_BRACKET,
            _KNOB_XTOL,
            f"k_cd0 ({name})",
        )
        for name, (weight_kg, altitude_m) in _edge_points(reference_dir).items()
    )


def _fit_k_tsfc(
    knobs: ModelKnobs, fence_drag: float, reference_dir: str | os.PathLike[str]
) -> tuple[float, ...]:
    """Block 2: FCOM over model (k_tsfc = 1) fuel flow at each point of the table."""
    cycle = replace(knobs, k_tsfc=1.0)
    return tuple(
        flow_kg_s
        / _fcom_off_point(
            cycle, weight_kg, altitude_m, fence_drag, reference_dir
        ).fuel_flow_per_engine_kg_s
        for weight_kg, altitude_m, flow_kg_s in _fuel_flow_points(reference_dir).values()
    )


def _golden_section(
    function: Callable[[float], float], lower: float, upper: float, xtol: float
) -> float:
    """Minimum of a unimodal function by golden section (Press et al., NR 3rd ed., §10.2)."""
    x1 = upper - _GOLDEN * (upper - lower)
    x2 = lower + _GOLDEN * (upper - lower)
    f1, f2 = function(x1), function(x2)
    while upper - lower > xtol:
        if f1 < f2:
            upper, x2, f2 = x2, x1, f1
            x1 = upper - _GOLDEN * (upper - lower)
            f1 = function(x1)
        else:
            lower, x1, f1 = x1, x2, f2
            x2 = lower + _GOLDEN * (upper - lower)
            f2 = function(x2)
    return 0.5 * (lower + upper)


def _parabolic_step(
    function: Callable[[float], float], x: float, step: float, lower: float, upper: float
) -> float:
    """Vertex of the parabola through x and x +- step (Press et al., NR 3rd ed., §10.3)."""
    if x - step < lower or x + step > upper:
        return x  # minimum at a bound: no parabola inside the bracket
    f_minus, f_0, f_plus = function(x - step), function(x), function(x + step)
    return x - 0.5 * step * (f_plus - f_minus) / (f_plus - 2.0 * f_0 + f_minus)


def _chart_residuals(
    mtow_t: float, knobs: ModelKnobs, reference_dir: str | os.PathLike[str]
) -> dict[str, float]:
    """Model over chart range minus 1 at every point of the ceo chart."""
    chart = chart_weights("ceo", mtow_t, reference_dir)
    return {
        f"chart_ceo_{mtow_t:g}_{point}": chart_range_m("ceo", mtow_t, point, knobs, reference_dir)
        / range_m
        - 1.0
        for point, range_m in chart.range_m.items()
    }


def _fit_k_short_segments(knobs: ModelKnobs, reference_dir: str | os.PathLike[str]) -> float:
    """Block 3: least squares of the relative range residuals of the fit chart on [0, 1].

    Golden section resolves a minimum only to about the square root of round-off (NR §10.2). The
    parabolic step, whose differences are far above round-off, removes that noise, so the knob is
    the same on every platform.
    """

    def objective(k_short_segments: float) -> float:
        trial = replace(knobs, k_short_segments=k_short_segments)
        return sum(r**2 for r in _chart_residuals(_FIT_CHART_MTOW_T, trial, reference_dir).values())

    coarse = _golden_section(objective, *_K_SHORT_BRACKET, _K_SHORT_XTOL)
    return _parabolic_step(objective, coarse, _K_SHORT_PARABOLA_STEP, *_K_SHORT_BRACKET)


def _w_rest_kg(reference_dir: str | os.PathLike[str]) -> float:
    """OEW of the fit chart minus the reference wing and the CFM56 propulsion group."""
    reference_wing = WingWeightReference.from_reference(
        _reference(reference_dir, "a320_identity.yaml"), _reference(reference_dir, "a320ceo.yaml")
    )
    return (
        chart_weights("ceo", _FIT_CHART_MTOW_T, reference_dir).oew_kg
        - reference_wing.wing_weight_kg
        - propulsion_group_weight_kg("cfm56_5b4", reference_dir)
    )


def gate_g2_failures(
    residuals: Mapping[str, float], tolerance: float = GATE_G2_TOLERANCE
) -> tuple[str, ...]:
    """Gated chart targets outside the tolerance of gate G2, in the order of CHART_TARGETS_G2.

    Parameters
    ----------
    residuals : Mapping[str, float]
        Relative residuals by target name; other names are ignored.
    tolerance : float

    Returns
    -------
    tuple of str
        Empty when the gate holds. A NaN residual is a failure.

    Raises
    ------
    KeyError
        A gated name missing from ``residuals``.
    """
    return tuple(name for name in CHART_TARGETS_G2 if not abs(residuals[name]) <= tolerance)


def _tabulated(curve: Any, x_name: str, y_name: str, x: float) -> float:
    """Value of an AC curve at one of its tabulated points (no interpolation)."""
    for x_i, y_i in zip(getattr(curve, x_name), getattr(curve, y_name), strict=True):
        if math.isclose(x_i, x, rel_tol=1e-9):
            return float(y_i)
    raise KeyError(f"{x_name} = {x!r} is not in the curve")


def _density_ratio(altitude_kft: int) -> float:
    density_kg_m3 = isa(altitude_kft * _FT_PER_KFT * M_PER_FT).density_kg_m3
    return float(density_kg_m3 / isa(0.0).density_kg_m3)


def _takeoff_weight_kg(
    runway_ft: float, altitude_kft: int, reference_dir: str | os.PathLike[str]
) -> float:
    """AC take-off weight limit of the ceo (CFM56, ISA) at a runway length and altitude."""
    field = _reference(reference_dir, "a320_airbus_ac.yaml").field_performance
    curve = getattr(field.takeoff_isa_ceo_cfm56, f"alt_{altitude_kft}kft")
    return _tabulated(curve, "runway_length_m", "takeoff_weight_kg", runway_ft * M_PER_FT)


def _takeoff_k(
    state: Mapping[str, Value],
    runway_ft: float,
    altitude_kft: int,
    reference_dir: str | os.PathLike[str],
) -> float:
    """k_takeoff that gives the AC runway length at the AC weight (the length is linear in k)."""
    unit_length_m = takeoff_field_length_m(
        _takeoff_weight_kg(runway_ft, altitude_kft, reference_dir),
        float(state["wing_area_m2"]),
        float(state["cl_max_takeoff"]),
        _N_ENGINES * float(state["thrust_takeoff_static_n"]),
        1.0,
        _density_ratio(altitude_kft),
    )
    return runway_ft * M_PER_FT / unit_length_m


def _landing_k(
    state: Mapping[str, Value],
    weight_t: float,
    altitude_kft: int,
    reference_dir: str | os.PathLike[str],
) -> float:
    """k_landing that gives the AC landing field length at the AC weight."""
    field = _reference(reference_dir, "a320_airbus_ac.yaml").field_performance
    curve = getattr(field.landing_isa_ceo_cfm56, f"alt_{altitude_kft}kft")
    weight_kg = weight_t * KG_PER_T
    unit_length_m = landing_field_length_m(
        weight_kg,
        float(state["wing_area_m2"]),
        float(state["cl_max_landing"]),
        1.0,
        _density_ratio(altitude_kft),
    )
    return _tabulated(curve, "landing_weight_kg", "field_length_m", weight_kg) / unit_length_m


def _takeoff_weight_residual(k_datum: float, k_takeoff: float) -> float:
    """Model over AC weight at the same runway, minus 1: the length goes with k W**2."""
    return math.sqrt(k_datum / k_takeoff) - 1.0


def _relative_least_squares(estimates: Sequence[float]) -> float:
    """Return the k that minimises sum (k / k_i - 1)**2: sum(1/k_i) / sum(1/k_i**2)."""
    return sum(1.0 / k for k in estimates) / sum(1.0 / k**2 for k in estimates)


def _climb_limit_residual(
    knobs: ModelKnobs, v2_factor: float, reference_dir: str | os.PathLike[str]
) -> float:
    """Second-segment gradient at the climb-limited AC weight minus the CS 25.121(b) minimum."""
    weight_kg = _takeoff_weight_kg(CLIMB_LIMITED_RUNWAY_FT, 0, reference_dir)
    return second_segment_gradient(knobs, weight_kg, v2_factor, reference_dir) - SECOND_SEGMENT_MIN


def _fit_residuals(
    knobs: ModelKnobs, fence_drag: float, reference_dir: str | os.PathLike[str]
) -> dict[str, float]:
    """Residual of every fit target at ``knobs`` (relative; the climb gradient one, absolute)."""
    residuals = _chart_residuals(_FIT_CHART_MTOW_T, knobs, reference_dir)
    for name, (weight_kg, altitude_m) in _edge_points(reference_dir).items():
        point = _fcom_off_point(knobs, weight_kg, altitude_m, fence_drag, reference_dir)
        residuals[name] = point.thrust_ceiling_ratio - 1.0
    for name, (weight_kg, altitude_m, flow_kg_s) in _fuel_flow_points(reference_dir).items():
        point = _fcom_off_point(knobs, weight_kg, altitude_m, fence_drag, reference_dir)
        residuals[name] = point.fuel_flow_per_engine_kg_s / flow_kg_s - 1.0
    state = _converged("ceo", "A", knobs, reference_dir)[1]
    for runway_ft in TAKEOFF_FIT_RUNWAYS_FT:
        residuals[f"takeoff_sl_{runway_ft:.0f}ft"] = _takeoff_weight_residual(
            _takeoff_k(state, runway_ft, 0, reference_dir), knobs.k_takeoff
        )
    residuals[f"second_segment_{CLIMB_LIMITED_RUNWAY_FT:.0f}ft"] = _climb_limit_residual(
        knobs, knobs.v2_factor, reference_dir
    )
    for weight_t in LANDING_FIT_WEIGHTS_T:
        residuals[f"landing_sl_{weight_t:g}t"] = (
            knobs.k_landing / _landing_k(state, weight_t, 0, reference_dir) - 1.0
        )
    return residuals


def _lido_residuals(knobs: ModelKnobs, reference_dir: str | os.PathLike[str]) -> dict[str, float]:
    """Model trip-fuel over Lido block-fuel difference to the first route, minus 1.

    The difference between routes cancels the taxi fuel. The model flies Lido's zero-fuel weight
    over its equivalent still-air distance.
    """
    design_data = _reference(reference_dir, "a320_design_data.yaml")
    plans = design_data.lido_flight_plans
    lido = plans.a320_214
    lido_oew_kg = float(design_data.operating_empty_weight.a320_214.oew_kg)
    model_oew_kg = float(_converged("ceo", "A", knobs, reference_dir)[1]["oew_kg"])
    trip_fuel_kg = []
    for payload_kg, distance_m in zip(lido.payload_kg, lido.esad_m, strict=True):
        problem = build_aircraft(
            "ceo",
            "fixed",
            "design",
            reference_dir=reference_dir,
            knobs=knobs,
            design_payload_kg=lido_oew_kg + payload_kg - model_oew_kg,
            design_range_m=distance_m,
        )
        trip_fuel_kg.append(float(solve_aircraft(problem).values["trip_fuel_kg"]))
    return {
        f"lido_ceo_{plans.routes[i]}": (trip_fuel_kg[i] - trip_fuel_kg[0])
        / (lido.block_fuel_kg[i] - lido.block_fuel_kg[0])
        - 1.0
        for i in range(1, len(plans.routes))
    }


def _validation(
    knobs: ModelKnobs, fence_drag: float, reference_dir: str | os.PathLike[str]
) -> dict[str, float]:
    """Residual of every datum that no knob was fitted to."""
    checks = _chart_residuals(_HOLD_OUT_CHART_MTOW_T, knobs, reference_dir)
    checks.update(_lido_residuals(knobs, reference_dir))
    state = _converged("ceo", "A", knobs, reference_dir)[1]
    checks["ceiling_ceo_point_A"] = float(state["thrust_ceiling_ratio"]) - 1.0
    available = _reference(reference_dir, "a320_design_data.yaml").fcom_cruise_m78.available_point
    weight_kg, altitude_m = float(available.weight_kg), float(available.altitude_m)
    point = _fcom_off_point(knobs, weight_kg, altitude_m, fence_drag, reference_dir)
    checks[f"fcom_available_{weight_kg / KG_PER_T:.0f}t_fl{_flight_level(altitude_m)}"] = (
        point.thrust_ceiling_ratio - 1.0
    )
    for altitude_kft in _VALIDATION_ALTITUDES_KFT:
        for runway_ft in _VALIDATION_RUNWAYS_FT:
            checks[f"takeoff_{altitude_kft}kft_{runway_ft:.0f}ft"] = _takeoff_weight_residual(
                _takeoff_k(state, runway_ft, altitude_kft, reference_dir), knobs.k_takeoff
            )
    for altitude_kft in _VALIDATION_ALTITUDES_KFT:
        for weight_t in _VALIDATION_LANDING_WEIGHTS_T:
            checks[f"landing_{altitude_kft}kft_{weight_t:g}t"] = (
                knobs.k_landing / _landing_k(state, weight_t, altitude_kft, reference_dir) - 1.0
            )
    vapp_mps = _reference(reference_dir, "a320_airbus_ac.yaml").final_approach_speed.ceo.vapp_mps
    checks["vapp_ceo"] = float(state["approach_speed_mps"]) / float(vapp_mps) - 1.0
    return checks


def _jacobian(
    knobs: ModelKnobs, fence_drag: float, reference_dir: str | os.PathLike[str]
) -> numpy.ndarray:
    """d(fit residual) / d ln(knob) by central differences; no block is fitted again."""
    columns = []
    for name in _FITTED_KNOBS:
        sides = []
        for sign in (1.0, -1.0):
            value = getattr(knobs, name) * math.exp(sign * _JACOBIAN_STEP)
            moved = _fit_residuals(replace(knobs, **{name: value}), fence_drag, reference_dir)
            sides.append(numpy.array(list(moved.values())))
        columns.append((sides[0] - sides[1]) / (2.0 * _JACOBIAN_STEP))
    return numpy.column_stack(columns)


def calibrate(reference_dir: str | os.PathLike[str] = "config/reference") -> CalibrationResult:
    """Fix the knobs on the A320ceo, block by block in the order of ``2.10-calibration.md``.

    Each block uses only the knobs fixed before it. Then every fit and validation residual and the
    sensitivity matrix are evaluated at the final knobs. Takes a few minutes.

    Parameters
    ----------
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    CalibrationResult

    Raises
    ------
    ValueError
        The root of a block is outside its bracket.
    MDANotConverged
        A fixed-mode MDA does not converge.
    """
    fence_drag = sharklet_ratio(reference_dir)
    estimates: dict[str, tuple[float, ...]] = {}
    knobs = ModelKnobs(w_rest_kg=_w_rest_kg(reference_dir), k_reserve=1.0)

    estimates["m_star"] = (m_star_for_mdd(reference_dir),)
    knobs = replace(knobs, m_star=estimates["m_star"][0])
    estimates["k_cd0"] = _fit_k_cd0(knobs, fence_drag, reference_dir)
    knobs = replace(knobs, k_cd0=_mean(estimates["k_cd0"]))
    estimates["k_tsfc"] = _fit_k_tsfc(knobs, fence_drag, reference_dir)
    knobs = replace(knobs, k_tsfc=_mean(estimates["k_tsfc"]))
    estimates["k_short_segments"] = (_fit_k_short_segments(knobs, reference_dir),)
    knobs = replace(knobs, k_short_segments=estimates["k_short_segments"][0])
    state = _converged("ceo", "A", knobs, reference_dir)[1]
    estimates["k_takeoff"] = tuple(
        _takeoff_k(state, runway_ft, 0, reference_dir) for runway_ft in TAKEOFF_FIT_RUNWAYS_FT
    )
    knobs = replace(knobs, k_takeoff=_relative_least_squares(estimates["k_takeoff"]))
    climb_residual = functools.partial(_climb_limit_residual, knobs, reference_dir=reference_dir)
    estimates["v2_factor"] = (_bisect(climb_residual, *_V2_BRACKET, _KNOB_XTOL, "v2_factor"),)
    knobs = replace(knobs, v2_factor=estimates["v2_factor"][0])
    estimates["k_landing"] = tuple(
        _landing_k(state, weight_t, 0, reference_dir) for weight_t in LANDING_FIT_WEIGHTS_T
    )
    knobs = replace(knobs, k_landing=_relative_least_squares(estimates["k_landing"]))

    fit_residuals = _fit_residuals(knobs, fence_drag, reference_dir)
    validation = _validation(knobs, fence_drag, reference_dir)
    jacobian = _jacobian(knobs, fence_drag, reference_dir)
    singular_values = tuple(float(s) for s in numpy.linalg.svd(jacobian, compute_uv=False))
    return CalibrationResult(
        knobs=knobs,
        estimates=MappingProxyType(estimates),
        fit_residuals=MappingProxyType(fit_residuals),
        validation=MappingProxyType(validation),
        sharklet_ratio=fence_drag,
        jacobian_targets=tuple(fit_residuals),
        jacobian_knobs=_FITTED_KNOBS,
        jacobian=jacobian,
        singular_values=singular_values,
        condition_number=singular_values[0] / singular_values[-1],
        gate_g2=gate_g2_failures({**fit_residuals, **validation}) == (),
    )


def write_calibration(
    result: CalibrationResult,
    path: str | os.PathLike[str] = "config/calibration/ceo.yaml",
    commit: str = "unknown",
) -> None:
    """Write the calibration as YAML, with its source, commit and date.

    Parameters
    ----------
    result : CalibrationResult
    path : str or os.PathLike
        The file; its directory is created if missing.
    commit : str
        Git SHA of the tree that produced ``result``.
    """
    tree = {
        "source": {
            "document": "mdo.aircraft.calibration.calibrate() "
            "(design: docs/knowledge/spec/2.10-calibration.md, #28)",
            "commit": commit,
            "read_on": datetime.date.today(),
        },
        "knobs": {k: v for k, v in asdict(result.knobs).items() if k not in NEO_KNOBS},
        "estimates": {name: list(values) for name, values in result.estimates.items()},
        "sharklet_ratio": result.sharklet_ratio,
        "fit_residuals": dict(result.fit_residuals),
        "validation": dict(result.validation),
        "gate_g2": result.gate_g2,
        "sensitivity": {
            "targets": list(result.jacobian_targets),
            "knobs": list(result.jacobian_knobs),
            "jacobian": result.jacobian.tolist(),
            "singular_values": list(result.singular_values),
            "condition_number": result.condition_number,
        },
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="\n") as stream:
        yaml.safe_dump(tree, stream, sort_keys=False, width=100)


def _read_knobs(path: str | os.PathLike[str]) -> tuple[dict[str, Any], list[str]]:
    """Return the tree of a calibration file and its knob names as written, repeats included."""
    text = Path(path).read_text(encoding="utf-8")
    tree = yaml.safe_load(text)
    if not isinstance(tree, dict) or not isinstance(tree.get("knobs"), dict):
        raise ValueError(f"{os.fspath(path)}: no 'knobs' mapping")
    # safe_load silently keeps the last of two equal keys: the composed nodes show both.
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    names = [
        name.value for key, block in root.value if key.value == "knobs" for name, _ in block.value
    ]
    return tree, names


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def calibration_differences(
    result: CalibrationResult, path: str | os.PathLike[str] = "config/calibration/ceo.yaml"
) -> list[str]:
    """Names of the entries of a calibration file that a fresh calibration does not reproduce.

    Parameters
    ----------
    result : CalibrationResult
    path : str or os.PathLike
        A file of :func:`write_calibration`.

    Returns
    -------
    list[str]
        The knobs that differ by more than :data:`REPRODUCED_REL_TOL` (relative) or are missing,
        extra or repeated in the file, and ``gate_g2`` if it differs. Empty when the file is
        reproduced. ``source`` is not compared.

    Raises
    ------
    FileNotFoundError
        No such file.
    ValueError
        The file has no ``knobs`` mapping.
    """
    tree, names = _read_knobs(path)
    fresh = {name: v for name, v in asdict(result.knobs).items() if name not in NEO_KNOBS}
    differences = []
    for name, value in fresh.items():
        written = tree["knobs"].get(name)
        same = _is_number(written) and math.isclose(written, value, rel_tol=REPRODUCED_REL_TOL)
        if names.count(name) != 1 or not same:
            differences.append(name)
    differences += [name for name in dict.fromkeys(names) if name not in fresh]
    if tree.get("gate_g2") is not result.gate_g2:
        differences.append("gate_g2")
    return differences


def load_knobs(
    path: str | os.PathLike[str] = "config/calibration/ceo.yaml",
    neo_path: str | os.PathLike[str] | None = None,
) -> ModelKnobs:
    """Read the calibrated knobs of :func:`write_calibration`, and for stage 2 the neo file.

    Parameters
    ----------
    path : str or os.PathLike
        The ceo calibration: every knob of :class:`ModelKnobs` but those of :data:`NEO_KNOBS`.
    neo_path : str or os.PathLike or None
        The neo calibration of question 1 stage 2 (#97), written by
        :func:`mdo.aircraft.question1.write_neo_calibration`; None keeps ``k_tsfc_leap`` = 1
        (stage 1).

    Returns
    -------
    ModelKnobs

    Raises
    ------
    ValueError
        No ``knobs`` mapping, a missing, unknown or repeated knob name, or a value that is not a
        finite number >= 0; for ``neo_path``, a ``knobs`` mapping other than exactly
        ``{k_tsfc_leap: finite number > 0}``.
    """
    tree, names = _read_knobs(path)
    expected = {field.name for field in fields(ModelKnobs)} - set(NEO_KNOBS)
    missing, unknown = expected - set(names), set(names) - expected
    repeated = {name for name in names if names.count(name) > 1}
    if missing or unknown or repeated:
        raise ValueError(
            f"{os.fspath(path)}: knobs missing {sorted(missing)}, unknown {sorted(unknown)}, "
            f"repeated {sorted(repeated)}"
        )
    for name, value in tree["knobs"].items():
        if not (_is_number(value) and math.isfinite(value) and value >= 0.0):
            raise ValueError(
                f"{os.fspath(path)}: knob {name} must be a finite number >= 0, got {value!r}"
            )
    knobs = ModelKnobs(**{name: float(value) for name, value in tree["knobs"].items()})
    if neo_path is None:
        return knobs
    neo = yaml.safe_load(Path(neo_path).read_text(encoding="utf-8"))
    block = neo.get("knobs") if isinstance(neo, dict) else None
    value = (
        block.get("k_tsfc_leap")
        if isinstance(block, dict) and set(block) == set(NEO_KNOBS)
        else None
    )
    if not (_is_number(value) and math.isfinite(value) and value > 0.0):
        raise ValueError(
            f"{os.fspath(neo_path)}: 'knobs' must be exactly {{k_tsfc_leap: finite number > 0}}, "
            f"got {block!r}"
        )
    return replace(knobs, k_tsfc_leap=float(value))


_REPO_DIR = Path(__file__).resolve().parents[3]  # src/mdo/aircraft/calibration.py -> repository


def _main(argv: Sequence[str] | None = None) -> int:
    """``python -m mdo.aircraft.calibration [--write] [--out PATH] [--reference DIR]``.

    Recalibrates and compares with ``--out``: 0 if the file is reproduced, 1 if not; an unreadable
    ``--out`` or a ``--reference`` without the data is a usage error, 2. With
    ``--write`` it writes ``--out`` instead; the commit gets "-dirty" if tracked files changed.
    Paths default to the repository of this file, so the command works from any directory.
    """
    parser = argparse.ArgumentParser(description="Recalibrate the model on the A320ceo (#30)")
    parser.add_argument("--write", action="store_true", help="write --out instead of comparing")
    parser.add_argument("--out", type=Path, default=_REPO_DIR / "config/calibration/ceo.yaml")
    parser.add_argument("--reference", type=Path, default=_REPO_DIR / "config/reference")
    arguments = parser.parse_args(argv)
    committed: dict[str, Any] = {}
    if not arguments.write:
        try:
            committed = _read_knobs(arguments.out)[0]["knobs"]
        except (OSError, ValueError, yaml.YAMLError) as error:
            parser.error(f"cannot compare with {arguments.out}: {error}")
    commit = git_commit(_REPO_DIR)  # before anything is written
    try:
        result = calibrate(arguments.reference)
    except FileNotFoundError as error:
        parser.error(f"--reference: {error}")
    if arguments.write:
        write_calibration(result, arguments.out, commit=commit)
        print(f"Written: {arguments.out}")
        return 0
    differences = calibration_differences(result, arguments.out)
    for name, value in asdict(result.knobs).items():
        if name not in NEO_KNOBS:
            print(f"{name}: {value!r}, committed {committed.get(name, 'missing')!r}")
    if differences:
        print(f"Differs: {', '.join(differences)}")
        return 1
    print(f"Reproduced: {arguments.out}")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
