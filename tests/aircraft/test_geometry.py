"""Geometry against the A320 point (SPECIFICATIONS §2.4).

Expected values: step spec #16 *Validation*, recomputed by hand in the design session (15 Dec
2026); real-aircraft values from the reference files (#15). Tolerance 1e-3 relative unless stated:
the *Validation* values are printed to 4-5 significant digits.
"""

import dataclasses
import math
from pathlib import Path

import pytest

from mdo.aircraft.geometry import (
    TORENBEEK_TANK_FACTOR,
    AirframeIdentity,
    EngineInstallation,
    FuelTanks,
    calibrate_nacelle_length,
    fuel_capacity_kg,
    installation_from_reference,
    nacelle,
    sweep_at_chord,
    trapezoid_mac_m,
    wetted_areas,
    wing,
    wing_strip_area_m2,
    wing_tank_volume_m3,
)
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


@pytest.fixture(scope="module")
def airbus_ac():
    return load(REFERENCE_DIR / "a320_airbus_ac.yaml")


@pytest.fixture(scope="module")
def engines():
    return load(REFERENCE_DIR / "engines.yaml")


@pytest.fixture(scope="module")
def calibration(identity, engines):
    return calibrate_nacelle_length(identity, engines)


def _nacelle_of(engine, airbus_ac, engines, calibration):
    installation = installation_from_reference(airbus_ac, engines, engine)
    return nacelle(getattr(engines, engine).fan_diameter_m, installation, calibration)


def test_installations_from_reference(airbus_ac, engines):
    """Width ratios (AC 2-12) and axis heights at MRW (AC 2-3) of *Validation*."""
    ceo = installation_from_reference(airbus_ac, engines, "cfm56_5b4")
    neo = installation_from_reference(airbus_ac, engines, "leap_1a26")
    # 2.1 m / 68.3 in; (0.568 + 0.592) / 2 + 2.1 / 2
    assert ceo.nacelle_diameter_ratio == pytest.approx(1.2105, rel=REL)
    assert ceo.axis_height_m == pytest.approx(1.630, rel=REL)
    # 2.60 m / 78.0 in; (0.46 + 0.47) / 2 + 2.60 / 2
    assert neo.nacelle_diameter_ratio == pytest.approx(1.3123, rel=REL)
    assert neo.axis_height_m == pytest.approx(1.765, rel=REL)
    with pytest.raises(ValueError):
        installation_from_reference(airbus_ac, engines, "v2500")


def test_clearance_reproduced(airbus_ac, engines, calibration):
    """At its own fan diameter each engine gives back its mean measured MRW clearance."""
    ceo = _nacelle_of("cfm56_5b4", airbus_ac, engines, calibration)
    neo = _nacelle_of("leap_1a26", airbus_ac, engines, calibration)
    assert ceo.ground_clearance_m == pytest.approx(0.580, abs=1e-9)  # (0.568 + 0.592) / 2
    assert neo.ground_clearance_m == pytest.approx(0.465, abs=1e-9)  # (0.46 + 0.47) / 2
    assert ceo.diameter_m == pytest.approx(2.1, rel=1e-12)  # measured width recovered
    assert neo.diameter_m == pytest.approx(2.60, rel=1e-12)


def test_neo_axis_rise(airbus_ac, engines):
    """The neo raised the engine axis by 0.135 m at MRW; the light-weight rows agree (0.138 m)."""
    ceo = installation_from_reference(airbus_ac, engines, "cfm56_5b4")
    neo = installation_from_reference(airbus_ac, engines, "leap_1a26")
    rise_mrw_m = neo.axis_height_m - ceo.axis_height_m
    light = airbus_ac.ground_clearance_light
    half_width_ceo_m = engines.cfm56_5b4.nacelle.max_width_m / 2
    half_width_neo_m = engines.leap_1a26.nacelle.max_width_m / 2
    rise_light_m = (light.neo.n1_m + half_width_neo_m) - (light.ceo.n1_m + half_width_ceo_m)
    print(f"engine-axis rise ceo -> neo: {rise_mrw_m:.3f} m at MRW, {rise_light_m:.3f} m light")
    assert rise_mrw_m == pytest.approx(0.135, abs=0.002)
    assert rise_light_m == pytest.approx(0.138, abs=0.002)
    assert rise_mrw_m == pytest.approx(rise_light_m, abs=0.01)

    # negative control: the installation really reads the ceo MRW clearance
    clearance = airbus_ac.nacelle_ground_clearance
    shifted = dataclasses.replace(
        clearance.ceo_cfm56_5b,
        mrw_range_m=tuple(h_m + 0.10 for h_m in clearance.ceo_cfm56_5b.mrw_range_m),
    )
    fake_ac = dataclasses.replace(
        airbus_ac,
        nacelle_ground_clearance=dataclasses.replace(clearance, ceo_cfm56_5b=shifted),
    )
    ceo_fake = installation_from_reference(fake_ac, engines, "cfm56_5b4")
    neo_fake = installation_from_reference(fake_ac, engines, "leap_1a26")
    assert ceo_fake.axis_height_m - ceo.axis_height_m == pytest.approx(0.10, abs=1e-12)
    assert neo_fake.axis_height_m - ceo_fake.axis_height_m == pytest.approx(
        rise_mrw_m - 0.10, abs=1e-12
    )


def test_nacelle_wetted_area_check(airbus_ac, engines, calibration):
    """The ceo nacelle is calibrated on Sforza eq. 21; the neo cylinder vs eq. 22 (correlation)."""
    assert calibration.length_ratio == pytest.approx(2.1389, rel=REL)
    ceo = _nacelle_of("cfm56_5b4", airbus_ac, engines, calibration)
    neo = _nacelle_of("leap_1a26", airbus_ac, engines, calibration)
    # 0.4 * 122.4 / 2: one of the two nacelles of eq. 21
    assert ceo.wetted_area_m2 == pytest.approx(24.48, rel=REL)
    assert neo.wetted_area_m2 == pytest.approx(34.61, rel=REL)
    sforza_eq22_m2 = 31.21  # *Validation*, Sforza 2025 eq. 22 at the LEAP-1A
    diff_pct = 100.0 * (neo.wetted_area_m2 - sforza_eq22_m2) / sforza_eq22_m2
    print(
        f"neo nacelle {neo.wetted_area_m2:.2f} m2 vs Sforza eq. 22 {sforza_eq22_m2} m2: "
        f"{diff_pct:+.1f} %"
    )
    assert abs(diff_pct) < 15.0
    with pytest.raises(ValueError):
        nacelle(float("nan"), EngineInstallation(1.2, 1.6), calibration)
    with pytest.raises(ValueError):
        nacelle(0.0, EngineInstallation(1.2, 1.6), calibration)


def test_wetted_areas_a320(airbus_ac, engines, calibration, identity, a320_wing):
    """Sforza eqs. 6, 9, 12, 14 at the A320 point; two ceo nacelles of 24.48 m2 each."""
    ceo = _nacelle_of("cfm56_5b4", airbus_ac, engines, calibration)
    areas = wetted_areas(a320_wing, ceo, identity)
    assert areas.wing_m2 == pytest.approx(203.18, rel=REL)
    assert areas.fuselage_m2 == pytest.approx(366.61, rel=REL)
    assert areas.horizontal_tail_m2 == pytest.approx(59.63, rel=REL)
    assert areas.vertical_tail_m2 == pytest.approx(50.18, rel=REL)
    assert areas.nacelles_m2 == pytest.approx(2 * 24.48, rel=REL)
    expected_total_m2 = 203.18 + 366.61 + 59.63 + 50.18 + 2 * 24.48
    assert areas.total_m2 == pytest.approx(expected_total_m2, rel=REL)


def test_tails_and_fuselage_fixed(airbus_ac, engines, calibration, identity, a320_wing):
    """Changing S changes only the wing; changing D_fan changes only the nacelles."""
    ceo_installation = installation_from_reference(airbus_ac, engines, "cfm56_5b4")
    d_fan_m = engines.cfm56_5b4.fan_diameter_m
    base = wetted_areas(a320_wing, nacelle(d_fan_m, ceo_installation, calibration), identity)
    bigger_wing = wing(135.0, 9.40, a320_wing.sweep_c4_rad, 0.119, identity)
    s_changed = wetted_areas(bigger_wing, nacelle(d_fan_m, ceo_installation, calibration), identity)
    big_fan = nacelle(1.2 * d_fan_m, ceo_installation, calibration)
    d_changed = wetted_areas(a320_wing, big_fan, identity)
    fixed = ("fuselage_m2", "horizontal_tail_m2", "vertical_tail_m2")
    for name in (*fixed, "nacelles_m2"):
        assert getattr(s_changed, name) == getattr(base, name), name
    assert s_changed.wing_m2 == pytest.approx(1.66 * 135.0, rel=1e-12)  # Sforza eq. 6
    for name in (*fixed, "wing_m2"):
        assert getattr(d_changed, name) == getattr(base, name), name
    # cylinder: diameter and length both scale with D_fan, so the area scales with its square
    assert d_changed.nacelles_m2 == pytest.approx(1.44 * base.nacelles_m2, rel=1e-12)


def test_sweep_at_chord_matches_wing(a320_wing):
    """Public sweep conversion equals the wing's LE, c/4 and c/2 sweeps; 0.35 c of spec #22."""
    w = a320_wing
    args = (w.sweep_c4_rad, w.aspect_ratio, w.taper_ratio)
    assert sweep_at_chord(0.0, *args) == w.sweep_le_rad
    assert sweep_at_chord(0.5, *args) == w.sweep_c2_rad
    assert sweep_at_chord(0.25, *args) == pytest.approx(w.sweep_c4_rad, rel=1e-14)
    assert math.degrees(sweep_at_chord(0.35, *args)) == pytest.approx(23.753, rel=REL)


def test_trapezoid_mac_matches_wing(a320_wing):
    """Trapezoid MAC equals the wing's; a rectangle's MAC is its chord; bad inputs raise."""
    w = a320_wing
    assert trapezoid_mac_m(w.area_m2, w.span_m, w.taper_ratio) == pytest.approx(w.mac_m, rel=1e-14)
    assert trapezoid_mac_m(20.0, 10.0, 1.0) == pytest.approx(2.0, rel=1e-14)
    # A320 horizontal tail of spec #22 Validation (Jenkinson S 31, b 12.45, taper 0.256)
    assert trapezoid_mac_m(31.0, 12.45, 0.256) == pytest.approx(2.78119, rel=REL)
    for args in ((0.0, 10.0, 0.5), (20.0, -1.0, 0.5), (20.0, 10.0, 0.0), (20.0, 10.0, 1.1)):
        with pytest.raises(ValueError):
            trapezoid_mac_m(*args)


def test_strip_area_full_span_equals_area(a320_wing):
    """Full span gives S; strips add up; a rectangle strip is chord x width; bad stations raise."""
    w = a320_wing
    half_m = w.span_m / 2.0
    assert wing_strip_area_m2(w, 0.0, half_m) == pytest.approx(w.area_m2, rel=1e-14)
    inner = wing_strip_area_m2(w, 0.0, 5.0)
    outer = wing_strip_area_m2(w, 5.0, half_m)
    assert inner + outer == pytest.approx(w.area_m2, rel=1e-14)
    assert inner > outer * 5.0 / (half_m - 5.0)  # tapered: inner strips carry more area per m
    square = dataclasses.replace(w, root_chord_m=2.0, tip_chord_m=2.0)
    assert wing_strip_area_m2(square, 1.0, 3.0) == pytest.approx(8.0, rel=1e-14)
    for y_in, y_out in ((-0.1, 1.0), (3.0, 3.0), (4.0, 2.0), (0.0, half_m + 1e-6)):
        with pytest.raises(ValueError):
            wing_strip_area_m2(w, y_in, y_out)


# Fuel capacity (step spec #26, P2). Hand values of *Validation*: usable x 785 kg/m**3.


def _tanks(identity_tree, usable_fuel_m3: float) -> FuelTanks:
    return FuelTanks.from_reference(
        identity_tree,
        load(REFERENCE_DIR / "a320_design_data.yaml"),
        load(REFERENCE_DIR / "a320_airbus_ac.yaml"),
        usable_fuel_m3,
    )


def _identity_wing(identity_tree, identity, **changes):
    w = identity_tree.wing
    values = {
        "area_m2": w.area_m2,
        "aspect_ratio": w.aspect_ratio_nd,
        "sweep_c4_rad": w.sweep_c4_rad,
        "thickness_mean": w.thickness_mean_nd,
        **changes,
    }
    return wing(identity=identity, **values)


def test_fuel_capacity_at_a320_wing(identity_tree, identity):
    """At the A320 wing the capacity is the usable volume x 785 kg/m**3 (ceo and neo)."""
    a320 = _identity_wing(identity_tree, identity)
    ceo_usable_m3 = load(REFERENCE_DIR / "a320ceo.yaml").usable_fuel_m3[1]
    neo_usable_m3 = load(REFERENCE_DIR / "a320neo.yaml").usable_fuel_m3
    assert ceo_usable_m3 == pytest.approx(24.209, rel=1e-12)
    assert neo_usable_m3 == pytest.approx(23.725, rel=1e-12)
    ceo = _tanks(identity_tree, ceo_usable_m3)
    neo = _tanks(identity_tree, neo_usable_m3)
    assert fuel_capacity_kg(a320, ceo) == pytest.approx(ceo_usable_m3 * 785.0, rel=1e-12)
    assert fuel_capacity_kg(a320, neo) == pytest.approx(neo_usable_m3 * 785.0, rel=1e-12)
    assert fuel_capacity_kg(a320, ceo) == pytest.approx(19004.065, rel=1e-5)
    assert fuel_capacity_kg(a320, neo) == pytest.approx(18624.125, rel=1e-5)
    # Centre tank 8 250 l (Airbus AC 2-1-1); the wing share of the ceo is 15 959 l.
    assert ceo.center_m3 == pytest.approx(8.25, rel=1e-12)
    assert ceo.wing_reference_m3 * ceo.density_kg_m3 == pytest.approx(12527.815, rel=1e-5)
    assert ceo.root_to_mean_thickness == pytest.approx(0.1515 / 0.119, rel=1e-12)
    assert ceo.tip_to_mean_thickness == pytest.approx(0.1084 / 0.119, rel=1e-12)
    with pytest.raises(ValueError):
        _tanks(identity_tree, 8.0)  # below the centre tank


def test_fuel_capacity_trends(identity_tree, identity):
    """Grows with S and t/c, falls with AR, does not move with sweep; the centre tank is fixed."""
    tanks = _tanks(identity_tree, 24.209)
    base = fuel_capacity_kg(_identity_wing(identity_tree, identity), tanks)

    def capacity(**changes) -> float:
        return fuel_capacity_kg(_identity_wing(identity_tree, identity, **changes), tanks)

    assert capacity(area_m2=130.0) > base
    assert capacity(thickness_mean=0.125) > base
    assert capacity(aspect_ratio=10.0) < base
    # Negative control: a sweep change alone leaves the capacity unchanged.
    assert capacity(sweep_c4_rad=0.40) == pytest.approx(base, rel=1e-14)
    # Only the wing share scales: V_wing ~ t/c, so +10 % t/c adds 10 % of the wing tanks.
    thicker = capacity(thickness_mean=1.1 * identity_tree.wing.thickness_mean_nd)
    wing_share_kg = tanks.wing_reference_m3 * tanks.density_kg_m3
    assert thicker - base == pytest.approx(0.1 * wing_share_kg, rel=1e-12)


def test_wing_tank_volume_torenbeek(identity_tree, identity):
    """Torenbeek eq. 7.35 (Scholz ch. 7) by hand; oracle 5: sweep invariance and S**1.5."""
    w = identity_tree.wing
    a320 = _identity_wing(identity_tree, identity)
    root, tip, taper = w.thickness_root_nd, w.thickness_tip_nd, w.taper_ratio_nd
    tau = tip / root
    span_m = math.sqrt(w.aspect_ratio_nd * w.area_m2)
    by_hand = (
        0.54
        * w.area_m2**2
        / span_m
        * root
        * (1.0 + taper * math.sqrt(tau) + taper**2 * tau)
        / (1.0 + taper) ** 2
    )
    assert TORENBEEK_TANK_FACTOR == 0.54
    assert wing_tank_volume_m3(a320, root, tip) == pytest.approx(by_hand, rel=1e-14)
    # Oracle 5 (invariance): sweep has no effect; at fixed A, l, t/c the volume scales as S**1.5.
    swept = _identity_wing(identity_tree, identity, sweep_c4_rad=0.0)
    assert wing_tank_volume_m3(swept, root, tip) == pytest.approx(by_hand, rel=1e-14)
    double = _identity_wing(identity_tree, identity, area_m2=2.0 * w.area_m2)
    assert wing_tank_volume_m3(double, root, tip) == pytest.approx(2.0**1.5 * by_hand, rel=1e-13)
    for bad in ((0.0, tip), (root, -0.1)):
        with pytest.raises(ValueError):
            wing_tank_volume_m3(a320, *bad)
