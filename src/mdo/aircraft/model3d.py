"""Parts of the 3D model of an aircraft (``docs/knowledge/spec/2.4-geometry.md``, *3D model*).

Turns one aircraft of ``results/x_geometry/geometry.json`` and the shapes of
``config/model3d/a320_3d.yaml`` into lifting surfaces and bodies, without OpenVSP. Nothing here
feeds the model. Axes: x from the nose aft, y to the right, z up from the fuselage centre line;
lengths in m, angles in rad. The definition of each part is the table of the step spec #143,
*Interfaces*.
"""

import copy
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy
from scipy.interpolate import PchipInterpolator

from mdo.aircraft.planform import section

# NACA four-digit thickness law, y/(5 t) = a0 sqrt(x) + a1 x + a2 x^2 + a3 x^3 + a4 x^4, with the
# finite trailing edge (a4 = -0.1015). Coefficients: step spec #143, checked against class ``Naca4``
# (``finite_TE``) of ``vsp_airfoils``, distributed with OpenVSP 3.57.1.
_NACA_SCALE = 5.0
_NACA_SQRT = 0.2969
_NACA_POLYNOMIAL = (0.0, -0.1260, -0.3516, 0.2843, -0.1015)  # powers 0 to 4
_NACA_POINTS = 61  # cosine spacing
_QUARTER = 0.25  # the sweep of the tail is given at the quarter chord

PARTS = ("wing", "sharklet", "fuselage", "horizontal_tail", "fin", "nacelle", "core", "pylon")


@dataclass(frozen=True)
class Surface:
    """Lifting surface by panels. stations: (y, x, z, chord) from the leading edge of the first one.

    Raises
    ------
    ValueError
        Fewer than two stations, or not one thickness per station.
    """

    stations: tuple[tuple[float, float, float, float], ...]
    thickness: tuple[float, ...]  # t/c, one per station
    position: tuple[float, float, float]
    cambered: bool  # NASA section; False: symmetric
    mirrored: bool = True
    vertical: bool = False  # rotated 90 deg about x: local y becomes z

    def __post_init__(self) -> None:
        """Refuse a surface that no builder could draw."""
        if len(self.stations) < 2 or len(self.thickness) != len(self.stations):
            raise ValueError(
                f"a surface needs two or more stations and one thickness for each, got "
                f"{len(self.stations)} and {len(self.thickness)}"
            )


@dataclass(frozen=True)
class Body:
    """Body of elliptic sections: (x, z of the centre, width, height). Width 0: a point."""

    sections: tuple[tuple[float, float, float, float], ...]
    position: tuple[float, float, float]
    mirrored: bool = False


Part = Surface | Body


def _wing_z_m(y_m: float, side_y_m: float, shapes: Any) -> float:
    """Height of the leading edge of the wing: flat inside the fuselage, dihedral outside."""
    position = shapes.wing_position
    return position.side_z_m + math.tan(position.dihedral_rad) * max(y_m - side_y_m, 0.0)


def _wing(aircraft: Mapping[str, Any], shapes: Any) -> Surface:
    wing = aircraft["wing"]
    y_m, edge_m, chord_m = wing["y_m"], wing["leading_edge_x_m"], wing["chord_m"]
    side_z_m = shapes.wing_position.side_z_m
    side, kink, tip = aircraft["section_thickness"]
    return Surface(
        stations=tuple(
            (y, x - edge_m[0], _wing_z_m(y, y_m[1], shapes) - side_z_m, c)
            for y, x, c in zip(y_m, edge_m, chord_m, strict=True)
        ),
        thickness=(side, side, kink, tip),
        position=(edge_m[0], 0.0, side_z_m),
        cambered=True,
    )


def _sharklet(aircraft: Mapping[str, Any], shapes: Any) -> Surface:
    """Tip of the wing, bend and top; the last two are offsets from the tip."""
    wing, shape = aircraft["wing"], shapes.sharklet
    tip_y_m, tip_chord_m = wing["y_m"][-1], wing["chord_m"][-1]
    return Surface(
        stations=(
            (0.0, 0.0, 0.0, tip_chord_m),
            (
                shape.bend_y_m,
                shape.bend_x_m,
                shape.bend_z_m,
                shape.bend_chord_ratio_nd * tip_chord_m,
            ),
            (shape.top_y_m, shape.top_x_m, shape.top_z_m, shape.top_chord_m),
        ),
        thickness=(
            aircraft["section_thickness"][-1],
            shape.bend_thickness_nd,
            shape.top_thickness_nd,
        ),
        position=(
            wing["leading_edge_x_m"][-1],
            tip_y_m,
            _wing_z_m(tip_y_m, wing["y_m"][1], shapes),
        ),
        cambered=False,
    )


def _fuselage(shapes: Any) -> Body:
    """Sections through the measured outlines, interpolated in sqrt(x) for a round nose."""
    shape = shapes.fuselage
    x_m = numpy.asarray(shape.section_x_m)
    upper_m, lower_m, half_m = (
        PchipInterpolator(numpy.sqrt(stations_m), values_m)(numpy.sqrt(x_m))
        for stations_m, values_m in (
            (shape.upper_x_m, shape.upper_z_m),
            (shape.lower_x_m, shape.lower_z_m),
            (shape.half_x_m, shape.half_width_m),
        )
    )
    columns = (x_m, (upper_m + lower_m) / 2.0, 2.0 * half_m, upper_m - lower_m)
    return Body(
        sections=tuple(tuple(row) for row in numpy.column_stack(columns).tolist()),
        position=(0.0, 0.0, 0.0),
    )


def _horizontal_tail(shapes: Any, tail: Any, tail_tip_x_m: float) -> Surface:
    """Trapezoid of the tail, ``c_r = 2 S/(b (1 + l))`` (TUM equation list, 2.1), set by its tip."""
    half_span_m = tail.span_m / 2.0
    root_m = 2.0 * tail.area_m2 / (tail.span_m * (1.0 + tail.taper_ratio_nd))
    tip_m = tail.taper_ratio_nd * root_m
    tip_x_m = half_span_m * math.tan(tail.sweep_c4_rad) + _QUARTER * (root_m - tip_m)
    tip_z_m = half_span_m * math.tan(shapes.tails.horizontal_dihedral_rad)
    return Surface(
        stations=((0.0, 0.0, 0.0, root_m), (half_span_m, tip_x_m, tip_z_m, tip_m)),
        thickness=(shapes.tails.horizontal_thickness_nd,) * 2,
        position=(tail_tip_x_m - tip_m - tip_x_m, 0.0, shapes.tails.horizontal_z_m),
        cambered=False,
    )


def _fin(shapes: Any) -> Surface:
    """Trapezoid of the fin, lengthened into the fuselage along its own edges."""
    shape = shapes.tails
    below = shape.fin_sunk_m / shape.fin_height_m  # share of the height, on the other side
    root_x_m = shape.fin_base_leading_edge_m - below * (
        shape.fin_tip_leading_edge_m - shape.fin_base_leading_edge_m
    )
    root_chord_m = shape.fin_base_chord_m - below * (shape.fin_tip_chord_m - shape.fin_base_chord_m)
    return Surface(
        stations=(
            (0.0, 0.0, 0.0, root_chord_m),
            (
                shape.fin_height_m + shape.fin_sunk_m,
                shape.fin_tip_leading_edge_m - root_x_m,
                0.0,
                shape.fin_tip_chord_m,
            ),
        ),
        thickness=(shape.fin_thickness_nd,) * 2,
        position=(root_x_m, 0.0, shape.fin_base_z_m - shape.fin_sunk_m),
        cambered=False,
        mirrored=False,
        vertical=True,
    )


def _engine_axis_z_m(aircraft: Mapping[str, Any], shapes: Any) -> float:
    return shapes.wing_position.ground_z_m + aircraft["nacelle_axis_height_m"]


def _round_body(
    x_nd: tuple[float, ...],
    width_nd: tuple[float, ...],
    length_m: float,
    width_m: float,
    position: tuple[float, float, float],
) -> Body:
    """Mirrored body of circles, from shares of a length and of a width."""
    return Body(
        sections=tuple(
            (x * length_m, 0.0, width * width_m, width * width_m)
            for x, width in zip(x_nd, width_nd, strict=True)
        ),
        position=position,
        mirrored=True,
    )


def _nacelle_and_core(
    aircraft: Mapping[str, Any], shapes: Any, lateral_m: float
) -> tuple[Body, Body]:
    shape = shapes.engine_shape
    inlet_x_m, length_m = aircraft["inlet_x_m"], aircraft["nacelle_length_m"]
    width_m, axis_z_m = aircraft["nacelle_width_m"], _engine_axis_z_m(aircraft, shapes)
    core_x_m = inlet_x_m + shape.core_start_nd * length_m
    return (
        _round_body(
            shape.nacelle_x_nd,
            shape.nacelle_width_nd,
            length_m,
            width_m,
            (inlet_x_m, lateral_m, axis_z_m),
        ),
        _round_body(
            shape.core_x_nd,
            shape.core_width_nd,
            shape.core_length_m,
            width_m,
            (core_x_m, lateral_m, axis_z_m),
        ),
    )


def _pylon(aircraft: Mapping[str, Any], shapes: Any, lateral_m: float) -> Surface:
    """Vertical plate from above the engine axis to the wing, behind its leading edge."""
    shape, wing = shapes.engine_shape, aircraft["wing"]
    low_x_m = aircraft["inlet_x_m"] + shape.pylon_start_m
    low_z_m = (
        _engine_axis_z_m(aircraft, shapes) + shape.pylon_low_width_nd * aircraft["nacelle_width_m"]
    )
    edge_x_m = float(numpy.interp(lateral_m, wing["y_m"], wing["leading_edge_x_m"]))
    top_x_m = edge_x_m + shape.pylon_top_behind_edge_m
    top_z_m = _wing_z_m(lateral_m, wing["y_m"][1], shapes)
    return Surface(
        stations=(
            (0.0, 0.0, 0.0, shape.pylon_low_chord_m),
            (top_z_m - low_z_m, top_x_m - low_x_m, 0.0, shape.pylon_top_chord_m),
        ),
        thickness=(shape.pylon_low_thickness_nd, shape.pylon_top_thickness_nd),
        position=(low_x_m, lateral_m, low_z_m),
        cambered=False,
        vertical=True,
    )


def aircraft_parts(
    aircraft: Mapping[str, Any], shapes: Any, drawing: Any, tail: Any, tail_tip_x_m: float
) -> dict[str, Part]:
    """Parts of one entry of geometry.json#aircraft, in the order of PARTS.

    Parameters
    ----------
    aircraft : Mapping[str, Any]
        ``wing`` (``y_m``, ``leading_edge_x_m``, ``chord_m``), ``section_thickness``,
        ``nacelle_width_m``, ``nacelle_length_m``, ``nacelle_axis_height_m`` and ``inlet_x_m``.
    shapes : Any
        Loaded ``config/model3d/a320_3d.yaml``.
    drawing : Any
        Loaded ``config/geometry/a320_drawing.yaml``.
    tail : Any
        ``jenkinson.horizontal_tail`` of the loaded ``a320_design_data.yaml``.
    tail_tip_x_m : float
        Trailing edge of the horizontal-tail tip, from the nose.

    Returns
    -------
    dict[str, Part]
    """
    lateral_m = drawing.stations.engine_lateral_m
    nacelle, core = _nacelle_and_core(aircraft, shapes, lateral_m)
    parts = (
        _wing(aircraft, shapes),
        _sharklet(aircraft, shapes),
        _fuselage(shapes),
        _horizontal_tail(shapes, tail, tail_tip_x_m),
        _fin(shapes),
        nacelle,
        core,
        _pylon(aircraft, shapes, lateral_m),
    )
    return dict(zip(PARTS, parts, strict=True))


def magnified(base: Mapping[str, Any], other: Mapping[str, Any], factor: float) -> dict[str, Any]:
    """Exaggerate the change from one aircraft to another: base + factor (other - base).

    Parameters
    ----------
    base, other : Mapping[str, Any]
        Entries of geometry.json#aircraft.
    factor : float
        0 gives ``base`` and 1 the drawn values of ``other``.

    Returns
    -------
    dict[str, Any]
        The wing (``y_m``, ``leading_edge_x_m``, ``chord_m``), ``section_thickness``,
        ``nacelle_width_m`` and ``nacelle_length_m`` magnified; the rest is a copy of ``base``, so
        the area, the MAC and the sweeps of its ``wing`` are still those of ``base``.
    """

    def moved(old: Any, new: Any) -> Any:
        if isinstance(old, float):
            return old + factor * (new - old)
        return [moved(a, b) for a, b in zip(old, new, strict=True)]

    result = copy.deepcopy(dict(base))
    for key in ("y_m", "leading_edge_x_m", "chord_m"):
        result["wing"][key] = moved(base["wing"][key], other["wing"][key])
    for key in ("section_thickness", "nacelle_width_m", "nacelle_length_m"):
        result[key] = moved(base[key], other[key])
    return result


def section_points(
    surface: Surface, index: int, airfoil: Any
) -> tuple[numpy.ndarray, numpy.ndarray, numpy.ndarray]:
    """x, upper and lower ordinates of a station on a unit chord.

    Parameters
    ----------
    surface : Surface
    index : int
        Station of the surface.
    airfoil : Any
        ``airfoil`` of the loaded ``a320_drawing.yaml``, the section of a cambered surface.

    Returns
    -------
    tuple[numpy.ndarray, numpy.ndarray, numpy.ndarray]
        From the leading to the trailing edge: the NASA table scaled to the t/c of the station, or
        the NACA four-digit thickness law for a symmetric surface.
    """
    thickness = surface.thickness[index]
    if surface.cambered:
        return section(airfoil, 1.0, thickness)
    x = (1.0 - numpy.cos(numpy.linspace(0.0, math.pi, _NACA_POINTS))) / 2.0
    law = _NACA_SQRT * numpy.sqrt(x) + numpy.polynomial.polynomial.polyval(x, _NACA_POLYNOMIAL)
    upper = _NACA_SCALE * thickness * law
    return x, upper, -upper
