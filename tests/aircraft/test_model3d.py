"""Parts of the 3D model: pure Python, no OpenVSP."""

import copy
import json
import math
from pathlib import Path

import numpy
import pytest

from mdo.aircraft.model3d import PARTS, Body, Surface, aircraft_parts, magnified, section_points
from mdo.common.data import load

REPO_DIR = Path(__file__).resolve().parents[2]
SHAPES = load(REPO_DIR / "config" / "model3d" / "a320_3d.yaml")
DRAWING = load(REPO_DIR / "config" / "geometry" / "a320_drawing.yaml")
TAIL = load(REPO_DIR / "config/reference/a320_design_data.yaml").jenkinson.horizontal_tail
BALANCE = load(REPO_DIR / "config" / "question3" / "a320_balance.yaml")
GEOMETRY = json.loads(
    (REPO_DIR / "results" / "x_geometry" / "geometry.json").read_text(encoding="utf-8")
)["aircraft"]


def _parts(aircraft):
    tip_x_m = BALANCE.tail_position.tip_trailing_edge_to_nose_m
    return aircraft_parts(aircraft, SHAPES, DRAWING, TAIL, tip_x_m)


# y, leading edge, chord (m), t/c: table of the three aircraft of the drawings, rounded to 1e-6.
A320_WING = (
    (0.0, 12.804230, 6.07, 0.1515),
    (1.975, 12.804230, 6.07, 0.1515),
    (6.270120, 15.031158, 3.76, 0.1175),
    (16.955, 20.571041, 1.50, 0.1084),
)
# The optimum of question 3 is found again to about 2e-6 m.
ABS_M = 1e-5
REMODELLED_WING = (
    (0.0, 12.680831, 6.109672, 0.138769),
    (1.975, 12.680831, 6.109672, 0.138769),
    (6.270120, 14.996163, 3.784574, 0.107626),
    (17.055, 20.809869, 1.509804, 0.099291),
)


@pytest.mark.parametrize(
    ("name", "expected"),
    [("ceo", A320_WING), ("neo", A320_WING), ("remodelled", REMODELLED_WING)],
)
def test_wing_stations(name, expected):
    """Premise of the step: geometry.json holds the drawn wings; dihedral only outside."""
    wing = _parts(GEOMETRY[name])["wing"]
    x0, y0, z0 = wing.position
    assert (y0, z0) == (0.0, -0.78)
    assert wing.cambered and wing.mirrored and not wing.vertical
    for station, thickness, (y, x, chord, ratio) in zip(
        wing.stations, wing.thickness, expected, strict=True
    ):
        assert (station[0], x0 + station[1], station[3]) == pytest.approx((y, x, chord), abs=ABS_M)
        assert thickness == pytest.approx(ratio, abs=1e-6)
        rise_m = 0.0874886635 * max(y - 1.975, 0.0)  # tan 5 deg
        assert station[2] == pytest.approx(rise_m, abs=1e-6)


def test_section_points():
    """The NASA table keeps its thickness; the symmetric law is the NACA 0012."""
    wing = _parts(GEOMETRY["neo"])["wing"]
    for index, thickness in enumerate((0.1515, 0.1515, 0.1175, 0.1084)):
        x, upper, lower = section_points(wing, index, DRAWING.airfoil)
        assert (x[0], x[-1]) == (0.0, 1.0)
        # The table is rounded to 1e-4 of the chord, so its own maximum is 0.12 within 1e-4.
        assert (upper - lower).max() == pytest.approx(thickness, abs=2e-4)
        assert upper[-1] < 0.0  # aft camber of the supercritical section

    symmetric = Surface(((0.0, 0.0, 0.0, 1.0),) * 2, (0.12, 0.06), (0.0, 0.0, 0.0), cambered=False)
    x, upper, lower = section_points(symmetric, 0, DRAWING.airfoil)
    assert len(x) == 61
    assert numpy.array_equal(lower, -upper)
    # NACA 0012: 12 % thick at 30 % of the chord, by the definition of the family.
    assert (upper - lower).max() == pytest.approx(0.12, abs=1e-3)
    assert x[numpy.argmax(upper)] == pytest.approx(0.30, abs=0.03)  # spacing of the points
    assert 2.0 * upper[-1] == pytest.approx(0.00252, abs=1e-6)  # 10 t (sum of the coefficients)
    assert section_points(symmetric, 1, DRAWING.airfoil)[1] == pytest.approx(upper / 2.0)


def test_surface_refuses_missing_thickness():
    stations = ((0.0, 0.0, 0.0, 1.0), (1.0, 0.0, 0.0, 1.0))
    with pytest.raises(ValueError, match="one thickness"):
        Surface(stations, (0.1,), (0.0, 0.0, 0.0), cambered=False)
    with pytest.raises(ValueError, match="two or more"):
        Surface(stations[:1], (0.1,), (0.0, 0.0, 0.0), cambered=False)


def test_parts_of_the_neo():
    """Order, kind and place of the eight parts; hand values from the data file of the step."""
    parts = _parts(GEOMETRY["neo"])
    assert tuple(parts) == PARTS
    bodies = {name for name, part in parts.items() if isinstance(part, Body)}
    assert bodies == {"fuselage", "nacelle", "core"}
    assert {name for name, part in parts.items() if not part.mirrored} == {"fuselage", "fin"}
    vertical = {n for n, p in parts.items() if isinstance(p, Surface) and p.vertical}
    assert vertical == {"fin", "pylon"}

    # Sharklet: from the tip of the wing to 17.90 m (35.80 m span) and 23.45 m, both printed.
    sharklet = parts["sharklet"]
    assert sharklet.position == pytest.approx((20.571041, 16.955, 0.530580), abs=1e-6)
    y_m, x_m, z_m, chord_m = sharklet.stations[-1]
    assert sharklet.position[1] + y_m == pytest.approx(17.90, abs=1e-9)
    assert sharklet.position[0] + x_m + chord_m == pytest.approx(23.45, abs=1e-3)
    assert z_m == 2.43
    assert sharklet.stations[1][3] == pytest.approx(0.8 * 1.5)
    assert sharklet.thickness == pytest.approx((0.1084, 0.10, 0.09))

    # Tail: area 31.00 m2 and span 12.45 m (Jenkinson), tip trailing edge at 36.71 m.
    tail = parts["horizontal_tail"]
    (_, _, _, root_m), (half_m, tip_x_m, tip_z_m, tip_m) = tail.stations
    assert half_m == pytest.approx(6.225)
    assert (root_m + tip_m) * half_m == pytest.approx(31.00, rel=1e-12)
    assert tail.position[0] + tip_x_m + tip_m == pytest.approx(36.71, abs=1e-12)
    quarter_sweep = math.atan((tip_x_m + tip_m / 4.0 - root_m / 4.0) / half_m)
    assert math.degrees(quarter_sweep) == pytest.approx(29.0, abs=1e-9)
    assert math.degrees(math.atan(tip_z_m / half_m)) == pytest.approx(7.0, abs=1e-9)

    # Engine: axis 1.765 m over the ground (z -3.865 m), 5.75 m from the centre line.
    nacelle, core, pylon = parts["nacelle"], parts["core"], parts["pylon"]
    assert nacelle.position == pytest.approx((11.14, 5.75, -2.10))
    assert max(row[2] for row in nacelle.sections) == GEOMETRY["neo"]["nacelle_width_m"]
    assert nacelle.sections[-1][0] == GEOMETRY["neo"]["nacelle_length_m"]
    assert core.position == pytest.approx((11.14 + 0.98 * 3.560820, 5.75, -2.10), abs=1e-6)
    assert core.sections[-1][0] == 1.2
    # Pylon: foot 0.42 widths over the axis, top on the wing (leading edge 14.761456 m there,
    # z = -0.78 + tan 5 deg x 3.775) and 0.3 m behind its edge.
    low, top = pylon.stations
    assert pylon.position == pytest.approx((12.44, 5.75, -2.10 + 0.42 * 2.536475), abs=1e-6)
    assert low[3] == 3.6 and top[3] == 2.6
    edge_m = 12.804230 + (15.031158 - 12.804230) * (5.75 - 1.975) / (6.270120 - 1.975)
    assert pylon.position[0] + top[1] == pytest.approx(edge_m + 0.3, abs=2e-6)
    assert pylon.position[2] + top[0] == pytest.approx(-0.78 + 0.0874886635 * 3.775, abs=1e-6)


def test_ceo_has_the_wing_of_the_neo():
    """The ceo is the sharklet version: it differs from the neo in the engine only."""
    ceo, neo = _parts(GEOMETRY["ceo"]), _parts(GEOMETRY["neo"])
    different = {name for name in PARTS if ceo[name] != neo[name]}
    assert different == {"nacelle", "core", "pylon"}


def test_fuselage_sections():
    """A point at the nose, 3.95 x 4.14 m (printed) in the cylinder, and the length 37.57 m."""
    sections = _parts(GEOMETRY["neo"])["fuselage"].sections
    assert len(sections) == 24
    assert sections[0] == pytest.approx((0.0, -0.72, 0.0, 0.0), abs=1e-12)
    assert sections[0][2] == 0.0  # exactly: it is what makes it a point
    assert sections[-1][0] == 37.57
    cylinder = [row for row in sections if 5.85 <= row[0] <= 23.0]
    assert len(cylinder) == 3
    for _, z_m, width_m, height_m in cylinder:
        assert (z_m, width_m, height_m) == pytest.approx((0.0, 3.95, 4.14), abs=1e-9)
    assert all(width_m > 0.0 and height_m > 0.0 for _, _, width_m, height_m in sections[1:])
    assert max(row[3] for row in sections) == pytest.approx(4.14)  # no overshoot


def test_magnified():
    """Factor 0 is the base, 1 the other and 5 moves the tip five times as much."""
    neo, new = GEOMETRY["neo"], GEOMETRY["remodelled"]
    before = copy.deepcopy(neo)
    assert magnified(neo, new, 0.0) == neo
    same = magnified(neo, new, 1.0)
    for key in ("y_m", "leading_edge_x_m", "chord_m"):
        assert same["wing"][key] == pytest.approx(new["wing"][key], rel=1e-12)
    for key in ("section_thickness", "nacelle_width_m", "nacelle_length_m"):
        assert same[key] == pytest.approx(new[key], rel=1e-12)

    five = magnified(neo, new, 5.0)
    # Half span 16.955 + 5 x 0.1; leading edge of the tip 20.571041 + 5 x 0.238827 m.
    assert five["wing"]["y_m"] == pytest.approx((0.0, 1.975, 6.270120, 17.455), abs=1e-6)
    assert five["wing"]["leading_edge_x_m"][-1] == pytest.approx(21.765178, abs=5e-6)
    assert five["inlet_x_m"] == neo["inlet_x_m"]
    assert five["nacelle_axis_height_m"] == neo["nacelle_axis_height_m"]
    assert neo == before  # the inputs are not changed


def test_fin_area():
    """Above the fuselage the fin has the published 21.50 m2 (Jenkinson), not used to draw it."""
    fin = _parts(GEOMETRY["neo"])["fin"]
    (_, _, _, root_m), (height_m, _, _, tip_m) = fin.stations
    sunk_m = 2.07 - fin.position[2]
    assert sunk_m == pytest.approx(0.40)
    base_m = root_m + (tip_m - root_m) * sunk_m / height_m
    assert base_m == pytest.approx(5.558, abs=1e-9)
    assert (base_m + tip_m) / 2.0 * (height_m - sunk_m) == pytest.approx(21.50, abs=0.05)
