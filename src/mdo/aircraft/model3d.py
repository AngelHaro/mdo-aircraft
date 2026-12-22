"""Parts of the 3D model of an aircraft (``docs/knowledge/spec/2.4-geometry.md``, *3D model*).

Turns one aircraft of ``results/x_geometry/geometry.json`` and the shapes of
``config/model3d/a320_3d.yaml`` into lifting surfaces and bodies, without OpenVSP. Nothing here
feeds the model. Axes: x from the nose aft, y to the right, z up from the fuselage centre line;
lengths in m, angles in rad. The definition of each part is the table of the step spec #143,
*Interfaces*.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy

from mdo.aircraft.planform import section

# NACA four-digit thickness law, y/(5 t) = a0 sqrt(x) + a1 x + a2 x^2 + a3 x^3 + a4 x^4, with the
# finite trailing edge (a4 = -0.1015). Coefficients: step spec #143, checked against class ``Naca4``
# (``finite_TE``) of ``vsp_airfoils``, distributed with OpenVSP 3.57.1.
_NACA_SCALE = 5.0
_NACA_SQRT = 0.2969
_NACA_POLYNOMIAL = (0.0, -0.1260, -0.3516, 0.2843, -0.1015)  # powers 0 to 4
_NACA_POINTS = 61  # cosine spacing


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


Part = Surface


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
    return {"wing": _wing(aircraft, shapes)}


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
