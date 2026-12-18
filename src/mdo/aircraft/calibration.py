"""Calibration of the coupled model on the A320ceo (SPECIFICATIONS §2.10).

Contract and data roles: ``docs/knowledge/spec/2.10-calibration.md`` (#28). Each knob of
:class:`~mdo.aircraft.model.ModelKnobs` is identified from its own datum, one block at a time, so
the sensitivity matrix is block-triangular and nothing is iterated across blocks. The neo never
enters the fit.
"""

from __future__ import annotations

import functools
import math
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

import numpy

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
from mdo.aircraft.performance import buffet_margin_ratio, thrust_ceiling_ratio
from mdo.aircraft.propulsion.discipline import PropulsionDiscipline
from mdo.aircraft.weights import CertificateWeights, WingWeightReference
from mdo.common.constants import G0_M_S2
from mdo.common.data import load
from mdo.common.units import KG_PER_T, M_PER_FL
from mdo.core.discipline import Discipline
from mdo.core.problem import Problem
from mdo.core.variables import Value

ChartKey = tuple[Variant, float]
"""(variant, MTOW in t) of an Airbus payload-range chart."""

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

GATE_G2_TOLERANCE: float = 0.03  # SPECIFICATIONS §7, gate G2

CHART_TARGETS_G2: tuple[str, ...] = (
    "chart_ceo_78_A",
    "chart_ceo_78_B",
    "chart_ceo_78_C",
    "chart_ceo_73.5_A",
    "chart_ceo_73.5_B",
)
"""Residuals under gate G2: the fit chart (78 t) and the hold-out chart (73.5 t)."""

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


def _fit_residuals(
    knobs: ModelKnobs, fence_drag: float, reference_dir: str | os.PathLike[str]
) -> dict[str, float]:
    """Residual of every fit target at ``knobs``."""
    residuals = _chart_residuals(_FIT_CHART_MTOW_T, knobs, reference_dir)
    for name, (weight_kg, altitude_m) in _edge_points(reference_dir).items():
        point = _fcom_off_point(knobs, weight_kg, altitude_m, fence_drag, reference_dir)
        residuals[name] = point.thrust_ceiling_ratio - 1.0
    for name, (weight_kg, altitude_m, flow_kg_s) in _fuel_flow_points(reference_dir).items():
        point = _fcom_off_point(knobs, weight_kg, altitude_m, fence_drag, reference_dir)
        residuals[name] = point.fuel_flow_per_engine_kg_s / flow_kg_s - 1.0
    return residuals


def _validation(
    knobs: ModelKnobs, fence_drag: float, reference_dir: str | os.PathLike[str]
) -> dict[str, float]:
    """Residual of every datum that no knob was fitted to."""
    return _chart_residuals(_HOLD_OUT_CHART_MTOW_T, knobs, reference_dir)


def calibrate(reference_dir: str | os.PathLike[str] = "config/reference") -> CalibrationResult:
    """Fix the knobs on the A320ceo, block by block in the order of ``2.10-calibration.md``.

    Each block uses only the knobs fixed before it. Then every residual is evaluated at the final
    knobs. Takes a few minutes.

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

    fit_residuals = _fit_residuals(knobs, fence_drag, reference_dir)
    validation = _validation(knobs, fence_drag, reference_dir)
    return CalibrationResult(
        knobs=knobs,
        estimates=MappingProxyType(estimates),
        fit_residuals=MappingProxyType(fit_residuals),
        validation=MappingProxyType(validation),
        sharklet_ratio=fence_drag,
        jacobian_targets=(),
        jacobian_knobs=(),
        jacobian=numpy.empty((0, 0)),
        singular_values=(),
        condition_number=math.nan,
        gate_g2=gate_g2_failures({**fit_residuals, **validation}) == (),
    )
