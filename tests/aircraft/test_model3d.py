"""Parts of the 3D model (step spec #143): pure Python, no OpenVSP."""

import json
from pathlib import Path

import numpy
import pytest

from mdo.aircraft.model3d import Surface, aircraft_parts, section_points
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


# y, leading edge, chord (m), t/c: table of the three aircraft of step #142, rounded to 1e-6.
A320_WING = (
    (0.0, 12.804230, 6.07, 0.1515),
    (1.975, 12.804230, 6.07, 0.1515),
    (6.270120, 15.031158, 3.76, 0.1175),
    (16.955, 20.571041, 1.50, 0.1084),
)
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
    """Premise of the step: geometry.json holds the wings of #142; dihedral only outside."""
    wing = _parts(GEOMETRY[name])["wing"]
    x0, y0, z0 = wing.position
    assert (y0, z0) == (0.0, -0.78)
    assert wing.cambered and wing.mirrored and not wing.vertical
    for station, thickness, (y, x, chord, ratio) in zip(
        wing.stations, wing.thickness, expected, strict=True
    ):
        assert (station[0], x0 + station[1], station[3]) == pytest.approx((y, x, chord), abs=1e-6)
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
