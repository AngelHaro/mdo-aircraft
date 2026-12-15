"""Geometry against the A320 point (SPECIFICATIONS §2.4).

Expected values: step spec #16 *Validation*, recomputed by hand in the design session (15 Dec
2026); real-aircraft values from the reference files (#15). Tolerance 1e-3 relative unless stated:
the *Validation* values are printed to 4-5 significant digits.
"""

import dataclasses
import math
from pathlib import Path

import pytest

from mdo.aircraft.geometry import AirframeIdentity, wing
from mdo.common.data import load

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "config" / "reference"
REL = 1e-3  # Validation values printed to 4-5 significant digits


@pytest.fixture(scope="module")
def identity_tree():
    return load(REFERENCE_DIR / "a320_identity.yaml")


@pytest.fixture(scope="module")
def identity(identity_tree):
    return AirframeIdentity.from_reference(identity_tree)


@pytest.fixture(scope="module")
def a320_wing(identity_tree, identity):
    w = identity_tree.wing
    return wing(w.area_m2, w.aspect_ratio_nd, w.sweep_c4_rad, w.thickness_mean_nd, identity)


def test_a320_wing_point(identity_tree, identity, a320_wing):
    """Spans, chords and sweeps of the A320 point (Validation table, rows 1-4)."""
    assert identity == AirframeIdentity(37.57, 3.95, 1.89, 122.4, 0.25)
    g = a320_wing
    assert g.area_m2 == 122.4
    assert g.aspect_ratio == 9.40
    assert g.thickness_mean == pytest.approx(0.119, rel=1e-12)
    assert g.span_m == pytest.approx(33.920, rel=REL)
    assert g.span_m == pytest.approx(identity_tree.wing.span_m, abs=0.02)  # real 33.91 m
    assert g.span_total_m == pytest.approx(35.810, rel=REL)
    assert g.span_total_m == pytest.approx(35.80, abs=0.02)  # Airbus AC overall span
    assert g.root_chord_m == pytest.approx(5.7736, rel=REL)
    assert g.tip_chord_m == pytest.approx(1.4434, rel=REL)
    assert math.degrees(g.sweep_le_rad) == pytest.approx(27.898, rel=REL)
    assert math.degrees(g.sweep_c2_rad) == pytest.approx(21.889, rel=REL)
    # invariant: the trapezoid closes on its own area, S = b (c_r + c_t) / 2
    assert g.span_m * (g.root_chord_m + g.tip_chord_m) / 2 == pytest.approx(g.area_m2, rel=1e-12)


def test_mac_reported_against_real_wing(identity_tree, a320_wing):
    """Trapezoid MAC 4.0415 m (TUM eq. 2.1) is 3.5 +/- 0.5 % below the real 4.19 m."""
    real_mac_m = identity_tree.wing.mac_m
    assert a320_wing.mac_m == pytest.approx(4.0415, rel=REL)
    diff_pct = 100.0 * (real_mac_m - a320_wing.mac_m) / real_mac_m
    print(
        f"trapezoid MAC {a320_wing.mac_m:.4f} m vs real {real_mac_m:.2f} m: {diff_pct:.2f} % lower"
    )
    assert diff_pct == pytest.approx(3.5, abs=0.5)


def test_span_bound_matches_identity(identity_tree, identity):
    """AR = b_max**2 / S at 122.4 m2 is 9.51 +/- 0.01 and gives exactly the wing span bound."""
    b_max_m = identity_tree.class_a.airport.wing_span_max_m
    area_m2 = identity_tree.wing.area_m2
    ar_max = b_max_m**2 / area_m2
    assert ar_max == pytest.approx(9.51, abs=0.01)
    g = wing(area_m2, ar_max, identity_tree.wing.sweep_c4_rad, 0.119, identity)
    assert g.span_m == pytest.approx(b_max_m, rel=1e-12)


def test_wing_scaling(identity):
    """Doubling S at fixed AR multiplies span and chords by sqrt(2); sweeps and MAC ratio stay."""
    sweep_rad = math.radians(25.0)
    a = wing(100.0, 9.0, sweep_rad, 0.12, identity)
    b = wing(200.0, 9.0, sweep_rad, 0.12, identity)
    k = math.sqrt(2.0)
    for name in ("span_m", "root_chord_m", "tip_chord_m", "mac_m"):
        assert getattr(b, name) == pytest.approx(k * getattr(a, name), rel=1e-12), name
    assert b.span_total_m - b.span_m == pytest.approx(identity.sharklet_span_increment_m)
    assert b.sweep_le_rad == pytest.approx(a.sweep_le_rad, rel=1e-12)
    # limit case: an untapered unswept wing has every chord line unswept and MAC = chord
    rect = wing(100.0, 9.0, 0.0, 0.12, dataclasses.replace(identity, taper_ratio=1.0))
    assert rect.sweep_le_rad == pytest.approx(0.0, abs=1e-15)
    assert rect.mac_m == pytest.approx(rect.root_chord_m, rel=1e-12)


@pytest.mark.parametrize(
    ("area_m2", "aspect_ratio", "sweep_deg", "thickness"),
    [
        (-1.0, 9.4, 25.0, 0.119),
        (0.0, 9.4, 25.0, 0.119),
        (float("nan"), 9.4, 25.0, 0.119),
        (float("inf"), 9.4, 25.0, 0.119),
        (122.4, 0.0, 25.0, 0.119),
        (122.4, float("nan"), 25.0, 0.119),
        (122.4, 9.4, 25.0, 0.0),
        (122.4, 9.4, 25.0, 0.3),
        (122.4, 9.4, -1.0, 0.119),
        (122.4, 9.4, 60.0, 0.119),
        (122.4, 9.4, float("nan"), 0.119),
    ],
)
def test_wing_invalid_inputs(identity, area_m2, aspect_ratio, sweep_deg, thickness):
    """Each rejection of *Errors* fires."""
    with pytest.raises(ValueError):
        wing(area_m2, aspect_ratio, math.radians(sweep_deg), thickness, identity)
