"""Drawn cranked wing and sections (step spec #142, *Validation*).

Oracles: the dimensions printed on the Airbus AC figures (``config/geometry/a320_drawing.yaml``,
``wing_check``), which the construction does not use; hand integration of a trapezoid; numerical
integration; the values computed apart in the design session of 22 Dec 2026.
"""

import dataclasses
import json
import math
from pathlib import Path

import numpy
import pytest

from mdo.aircraft.planform import (
    CrankedReference,
    cranked_wing,
    kink_station_m,
    section,
    section_thickness,
)
from mdo.common.data import load

REPO_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_DIR / "config"
ABS_A320_M = 1e-5  # the design-session values are given to 1e-6 m
ABS_REMODELLED_M = 1e-4  # the optimum is solved again by #141 and its starts scatter by 2e-6 m
ABS_THICKNESS_M = 1e-4  # 0.1 mm
ABS_AIRBUS_M = 0.02  # the figures print 0.01 m; two dimensions add their rounding
ABS_SWEEP_DEG = 1e-5  # given to 1e-6 deg


@pytest.fixture(scope="module")
def identity():
    return load(CONFIG_DIR / "reference" / "a320_identity.yaml")


@pytest.fixture(scope="module")
def drawing():
    return load(CONFIG_DIR / "geometry" / "a320_drawing.yaml")


@pytest.fixture(scope="module")
def reference(identity):
    return CrankedReference.from_reference(
        identity, load(CONFIG_DIR / "question3" / "a320_balance.yaml")
    )


@pytest.fixture(scope="module")
def a320(identity, reference):
    w = identity.wing
    return cranked_wing(w.area_m2, w.span_m, w.sweep_c4_rad, reference)


@pytest.fixture(scope="module")
def best():
    """Design of the committed optimum of question 3 (#40, run again in #141)."""
    path = REPO_DIR / "results" / "q3_remodelled" / "optimum.json"
    return json.loads(path.read_text(encoding="utf-8"))["best"]["design"]


@pytest.fixture(scope="module")
def remodelled(best, reference):
    span_m = math.sqrt(best["wing_area_m2"] * best["aspect_ratio"])
    return cranked_wing(best["wing_area_m2"], span_m, best["sweep_c4_rad"], reference)


def _trailing_edge_m(wing):
    return [x + c for x, c in zip(wing.leading_edge_x_m, wing.chord_m, strict=True)]


def test_kink_station(identity, reference):
    """The kink closes the published area; by hand (S - 2.31 r - 5.26 h)/4.57 = 6.270120 m."""
    assert reference.side_y_m == pytest.approx(1.975, rel=1e-12)  # half of 3.95 m
    assert reference.kink_y_m == pytest.approx(6.270120, abs=ABS_A320_M)
    # 17.8015 + 4.1935/4 - 2.53 (step spec #142, Interfaces)
    assert reference.quarter_chord_x_m == pytest.approx(16.319875, rel=1e-12)
    # A made-up wing: 4 x 1 + 3 (k - 1) + 1.5 (5 - k) = 26/2, so k = 3.
    assert kink_station_m(26.0, 10.0, 1.0, 4.0, 2.0, 1.0) == pytest.approx(3.0, rel=1e-12)


def test_a320_wing(a320):
    """The A320 column of the design session."""
    assert a320.y_m == pytest.approx((0.0, 1.975, 6.270120, 16.955), abs=ABS_A320_M)
    assert a320.chord_m == pytest.approx((6.07, 6.07, 3.76, 1.5), abs=ABS_A320_M)
    assert a320.mac_m == pytest.approx(4.197563, abs=ABS_A320_M)
    assert math.degrees(a320.sweep_le_rad) == pytest.approx(27.405779, abs=ABS_SWEEP_DEG)
    assert a320.leading_edge_x_m == pytest.approx(
        (12.804230, 12.804230, 15.031158, 20.571041), abs=ABS_A320_M
    )
    assert _trailing_edge_m(a320)[1:] == pytest.approx(
        (18.874230, 18.791158, 22.071041), abs=ABS_A320_M
    )


def _airbus_differences(wing, check):
    """Drawn minus printed dimension, m."""
    return {
        "outer_chord": wing.chord_at(check.outer_lateral_m) - check.outer_chord_m,
        "outer_leading_edge": wing.leading_edge_at(check.outer_lateral_m)
        - check.outer_leading_edge_m,
        "tip_chord": wing.chord_m[-1] - check.tip_chord_m,
        "tip_leading_edge": wing.leading_edge_x_m[-1] - check.tip_leading_edge_m,
    }


def test_a320_against_airbus(identity, reference, a320, drawing):
    """Printed Airbus dimensions within 0.02 m; the 6.07 m chord on the centreline is seen."""
    differences = _airbus_differences(a320, drawing.wing_check)
    print(f"\ndrawn - printed: {differences}")
    assert all(abs(value) <= ABS_AIRBUS_M for value in differences.values()), differences
    assert a320.mac_m == pytest.approx(4.1935, abs=ABS_AIRBUS_M)  # weight and balance manual

    # Negative control: same kink equation with the chord on the centreline (side_y -> 0).
    w, side_y_m = identity.wing, 1e-9
    kink_y_m = kink_station_m(
        w.area_m2, w.span_m, side_y_m, w.root_chord_m, w.kink_chord_m, w.tip_chord_m
    )
    centred = cranked_wing(
        w.area_m2,
        w.span_m,
        w.sweep_c4_rad,
        dataclasses.replace(reference, side_y_m=side_y_m, kink_y_m=kink_y_m),
    )
    error_m = _airbus_differences(centred, drawing.wing_check)["outer_leading_edge"]
    assert abs(error_m) > ABS_AIRBUS_M
    assert error_m == pytest.approx(0.089, abs=5e-4)  # design session, given to 1 mm


def test_trapezoid_limit():
    """A kink on the straight line from side to tip: a rectangle plus one trapezoid, by hand.

    Side 2 m, half span 12 m, chords 5 and 2 m. Per half wing: rectangle 10 m2 of chord 5; trapezoid
    35 m2, MAC 2/3 5 (1 + l + l**2)/(1 + l) with l = 0.4, its MAC at 10/3 (1 + 2 l)/(1 + l) from the
    side (TUM equation list, 2.1).
    """
    sweep_rad, quarter_x_m, taper = 0.4, 16.0, 0.4
    kink_y_m = 6.0  # chord 5 - 3 (6 - 2)/10 = 3.8
    reference = CrankedReference(2.0, kink_y_m, 3.8 / 5.0, taper, quarter_x_m)
    wing = cranked_wing(90.0, 24.0, sweep_rad, reference)
    assert wing.chord_m == pytest.approx((5.0, 5.0, 3.8, 2.0), rel=1e-12)
    outer_mac_m = 2.0 / 3.0 * 5.0 * (1.0 + taper + taper**2) / (1.0 + taper)
    outer_y_m = 10.0 / 3.0 * (1.0 + 2.0 * taper) / (1.0 + taper)
    assert wing.mac_m == pytest.approx((10.0 * 5.0 + 35.0 * outer_mac_m) / 45.0, rel=1e-12)
    tan_le = math.tan(sweep_rad) + (5.0 - 2.0) / (4.0 * 10.0)
    assert math.tan(wing.sweep_le_rad) == pytest.approx(tan_le, rel=1e-12)
    mean_le_m = wing.leading_edge_x_m[1] + 35.0 * tan_le * outer_y_m / 45.0
    assert mean_le_m + wing.mac_m / 4.0 == pytest.approx(quarter_x_m, rel=1e-12)


def test_numeric_integration(a320, reference):
    """Area, MAC and mean leading edge against 200 000 midpoint strips of the half wing."""
    n = 200_000
    half_span_m = a320.span_m / 2.0
    y_m = (numpy.arange(n) + 0.5) * half_span_m / n
    chord_m = numpy.interp(y_m, a320.y_m, a320.chord_m)
    edge_m = numpy.interp(y_m, a320.y_m, a320.leading_edge_x_m)
    strip_m = half_span_m / n
    # Error of the midpoint rule at 8.5e-5 m strips: about strip**2 = 7e-9 at most.
    assert 2.0 * strip_m * chord_m.sum() == pytest.approx(122.4, rel=1e-8)
    mac_m = 2.0 / 122.4 * strip_m * (chord_m**2).sum()
    assert a320.mac_m == pytest.approx(mac_m, rel=1e-8)
    mean_le_m = 2.0 / 122.4 * strip_m * (chord_m * edge_m).sum()
    assert reference.quarter_chord_x_m - a320.mac_m / 4.0 == pytest.approx(mean_le_m, rel=1e-8)
    for y in (0.0, 1.0, 4.0, 16.29, half_span_m):
        assert a320.chord_at(y) == pytest.approx(numpy.interp(y, a320.y_m, a320.chord_m))
        assert a320.leading_edge_at(y) == pytest.approx(
            numpy.interp(y, a320.y_m, a320.leading_edge_x_m)
        )


BAD = (0.0, -1.0, math.nan, math.inf)


def test_bad_arguments_raise(a320, reference):
    """Every refusal of the spec: not positive or finite, kink outside (side, tip), ratios."""
    good = [122.4, 33.91, 1.975, 6.07, 3.76, 1.5]
    for i in range(len(good)):
        for bad in BAD:
            with pytest.raises(ValueError, match="must be positive and finite"):
                kink_station_m(*good[:i], bad, *good[i + 1 :])
    with pytest.raises(ValueError, match="kink_chord_ratio"):
        kink_station_m(122.4, 33.91, 1.975, 6.07, 6.08, 1.5)
    with pytest.raises(ValueError, match="tip_chord_ratio"):
        kink_station_m(122.4, 33.91, 1.975, 6.07, 3.76, 6.08)
    with pytest.raises(ValueError, match="undefined"):
        kink_station_m(122.4, 33.91, 1.975, 3.0, 3.0, 3.0)
    for area_m2 in (100.0, 180.0):  # the kink would be inside the fuselage or beyond the tip
        with pytest.raises(ValueError, match="kink must be between"):
            kink_station_m(area_m2, *good[1:])

    arguments = [122.4, 33.91, 0.43]
    for i in range(len(arguments)):
        for bad in BAD:
            with pytest.raises(ValueError, match="must be positive and finite"):
                cranked_wing(*arguments[:i], bad, *arguments[i + 1 :], reference)
    with pytest.raises(ValueError, match="below pi/2"):
        cranked_wing(122.4, 33.91, 1.6, reference)
    for name in ("side_y_m", "kink_y_m", "quarter_chord_x_m"):
        for bad in BAD:
            with pytest.raises(ValueError, match=name):
                cranked_wing(*arguments, dataclasses.replace(reference, **{name: bad}))
    for name in ("kink_chord_ratio", "tip_chord_ratio"):
        for bad in (*BAD, 1.001):
            with pytest.raises(ValueError, match=name):
                cranked_wing(*arguments, dataclasses.replace(reference, **{name: bad}))
    for kink_y_m in (1.9, 17.0):
        with pytest.raises(ValueError, match="kink must be between"):
            cranked_wing(*arguments, dataclasses.replace(reference, kink_y_m=kink_y_m))
    for y_m in (-0.1, 16.96, math.nan):
        with pytest.raises(ValueError, match="y_m must be in"):
            a320.chord_at(y_m)
        with pytest.raises(ValueError, match="y_m must be in"):
            a320.leading_edge_at(y_m)


def test_remodelled_wing(remodelled):
    """The remodelled column of the design session: #141 kept the design of #40."""
    wing = remodelled
    assert wing.y_m == pytest.approx((0.0, 1.975, 6.270120, 17.055), abs=ABS_REMODELLED_M)
    assert wing.chord_m == pytest.approx(
        (6.109672, 6.109672, 3.784574, 1.509804), abs=ABS_REMODELLED_M
    )
    assert wing.mac_m == pytest.approx(4.218943, abs=ABS_REMODELLED_M)
    # 1e-4 m of leading edge over the 15 m outside the fuselage
    assert math.degrees(wing.sweep_le_rad) == pytest.approx(28.327369, abs=3e-4)
    assert wing.leading_edge_x_m[1:] == pytest.approx(
        (12.680831, 14.996163, 20.809869), abs=ABS_REMODELLED_M
    )
    assert _trailing_edge_m(wing)[1:] == pytest.approx(
        (18.790503, 18.780737, 22.319673), abs=ABS_REMODELLED_M
    )


def test_section_thickness(identity, best):
    """At the A320 mean the published 15.15, 11.75 and 10.84 %; proportional to the mean."""
    published = (0.1515, 0.1175, 0.1084)
    assert section_thickness(0.119, identity) == pytest.approx(published, rel=1e-12)
    assert section_thickness(0.0595, identity) == pytest.approx(
        [value / 2.0 for value in published], rel=1e-12
    )
    assert best["thickness_mean"] == pytest.approx(0.109, abs=1e-9)  # at its lower bound
    for bad in BAD:
        with pytest.raises(ValueError, match="thickness_mean must be positive"):
            section_thickness(bad, identity)


def test_sections(identity, drawing, a320, remodelled, best):
    """Maximum thickness of the six sections of the design session, within 0.1 mm."""
    airfoil = drawing.airfoil
    cases = [
        (a320, 0.119, (0.919605, 0.441800, 0.162600)),
        (remodelled, best["thickness_mean"], (0.847832, 0.407319, 0.149910)),
    ]
    for wing, mean, expected_m in cases:
        ratios = section_thickness(mean, identity)
        for chord_m, ratio, thickness_m in zip(wing.chord_m[1:], ratios, expected_m, strict=True):
            x_m, upper_m, lower_m = section(airfoil, chord_m, ratio)
            depth_m = upper_m - lower_m
            assert depth_m.max() == pytest.approx(thickness_m, abs=ABS_THICKNESS_M)
            assert x_m[depth_m.argmax()] == pytest.approx(0.37 * chord_m, rel=1e-12)
            assert (x_m[0], x_m[-1]) == (0.0, chord_m)

    # At its own thickness the section is the table of NASA TP-2969 (at x/c 0.5 and 1).
    x_m, upper_m, lower_m = section(airfoil, 1.0, 0.12)
    assert upper_m[x_m == 0.5] == pytest.approx([0.0586], rel=1e-12)
    assert (upper_m[-1], lower_m[-1]) == pytest.approx((-0.0067, -0.0125), rel=1e-12)
    for bad in BAD:
        with pytest.raises(ValueError, match="chord_m must be positive"):
            section(airfoil, bad, 0.12)
        with pytest.raises(ValueError, match="thickness must be positive"):
            section(airfoil, 1.0, bad)
