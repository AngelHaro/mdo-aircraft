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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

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


@dataclass(frozen=True)
class ChartPoint:
    """One point of an Airbus payload-range chart, kg and m."""

    name: str  # "ceo_89_A", "ceo_93.5_C", ...
    variant: Variant
    tow_kg: float  # min(MTOW, ZFW + MFW)
    zfw_kg: float  # OEW of the variant + payload
    payload_kg: float
    range_m: float  # Airbus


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
