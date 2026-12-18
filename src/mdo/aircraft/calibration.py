"""Calibration of the coupled model on the A320ceo (SPECIFICATIONS §2.10).

Contract and data roles: ``docs/knowledge/spec/2.10-calibration.md`` (#28). Each knob of
:class:`~mdo.aircraft.model.ModelKnobs` is identified from its own datum, one block at a time, so
the sensitivity matrix is block-triangular and nothing is iterated across blocks. The neo never
enters the fit.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

from mdo.aircraft.aero.drag import drag_divergence_mach
from mdo.aircraft.mission import fuel_capacity_kg, range_parameter_from_points
from mdo.aircraft.model import (
    ModelKnobs,
    Variant,
    _usable_fuel_m3,
    build_aircraft,
    solve_aircraft,
)
from mdo.aircraft.weights import CertificateWeights
from mdo.common.data import load
from mdo.common.units import KG_PER_T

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

_M_STAR_BRACKET = (1.15, 1.40)  # step spec #30, Interfaces
_M_STAR_XTOL = 1e-12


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
    airbus_ac = load(directory / "a320_airbus_ac.yaml")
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
    certificate = load(Path(reference_dir) / f"a320{variant}.yaml").weights_max
    weights = CertificateWeights(
        mtow_kg=chart.mtow_kg, mlw_kg=float(certificate.mlw_kg), mzfw_kg=chart.mzfw_kg
    )
    problem = build_aircraft(
        variant, "fixed", point, reference_dir=reference_dir, knobs=knobs, weights=weights
    )
    return float(solve_aircraft(problem).values["range_m"])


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
    return sum(ratios) / len(ratios)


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
    directory = Path(reference_dir)
    wing = load(directory / "a320_identity.yaml").wing
    datum = load(directory / "a320_design_data.yaml").drag_divergence

    def residual(m_star: float) -> float:
        mach_dd = drag_divergence_mach(
            float(wing.thickness_mean_nd), float(datum.cl_nd), float(wing.sweep_c4_rad), m_star
        )
        return mach_dd - float(datum.mach_nd)

    return _bisect(residual, *_M_STAR_BRACKET, _M_STAR_XTOL, "m_star")
