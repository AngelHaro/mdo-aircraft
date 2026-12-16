"""Maximum lift and approach speed (step spec #22, P3).

Expected values: step spec #22 *Validation* (design session of 16 Dec 2026); tolerance 2e-3
relative unless stated. The calibration reproduces the VS1g lift coefficients by construction.
"""

import math
from pathlib import Path

import pytest

from mdo.aircraft import geometry
from mdo.aircraft.aero.highlift import (
    APPROACH_FACTOR,
    approach_speed_mps,
    calibrate_high_lift,
    cl_max,
    flapped_area_ratios,
    lift_increment_unit,
    stall_lift_coefficient,
)
from mdo.common.data import load
from mdo.common.units import MPS_PER_KT

REFERENCE_DIR = Path(__file__).resolve().parents[3] / "config" / "reference"
REL = 2e-3
CONFIGS = ("1", "1+F", "2", "3", "FULL")
VS1G_KEYS = {
    None: "vs1g_clean_mps",
    "1": "vs1g_conf_1_mps",
    "1+F": "vs1g_conf_1f_mps",
    "2": "vs1g_conf_2_mps",
    "3": "vs1g_conf_3_mps",
    "FULL": "vs1g_conf_full_mps",
}


@pytest.fixture(scope="module")
def trees():
    names = ("a320_identity", "a320_design_data", "a320_airbus_ac")
    return {name: load(REFERENCE_DIR / f"{name}.yaml") for name in names}


@pytest.fixture(scope="module")
def model(trees):
    return calibrate_high_lift(trees["a320_identity"], trees["a320_design_data"])


@pytest.fixture(scope="module")
def a320_wing(trees):
    tree = trees["a320_identity"]
    w = tree.wing
    identity = geometry.AirframeIdentity.from_reference(tree)
    return geometry.wing(
        w.area_m2, w.aspect_ratio_nd, w.sweep_c4_rad, w.thickness_mean_nd, identity
    )


def _identity():
    """A320 identity with the data of a320_identity.yaml used here (no sharklet: span unused)."""
    return geometry.AirframeIdentity(37.57, 3.95, 0.0, 122.4, 0.25)


def _approach_kt(model, wing, weight_kg):
    return approach_speed_mps(model, wing, weight_kg) / MPS_PER_KT


def test_flapped_area_ratios(a320_wing):
    """Flaps d_F/2 to 0.78 b/2, slats d_F/2 to b/2 on the reference trapezoid."""
    flap, slat = flapped_area_ratios(a320_wing, 3.95, 0.78)
    assert flap == pytest.approx(0.704775, rel=REL)
    assert slat == pytest.approx(0.821815, rel=REL)
    assert math.cos(a320_wing.sweep_c4_rad) == pytest.approx(0.906553, rel=1e-6)
    # A longer flap or a narrower fuselage covers more wing.
    assert flapped_area_ratios(a320_wing, 3.95, 0.9)[0] > flap
    assert flapped_area_ratios(a320_wing, 3.0, 0.78)[1] > slat


def test_calibration_reproduces_vs1g(trees, model, a320_wing):
    """At the reference wing, every configuration returns its VS1g C_L (1e-12, by construction)."""
    stall = trees["a320_design_data"].stall_speeds
    expected = {
        None: 1.30315,
        "1": 1.88529,
        "1+F": 2.08436,
        "2": 2.39025,
        "3": 2.46735,
        "FULL": 2.67725,
    }
    for config, key in VS1G_KEYS.items():
        cl_data = stall_lift_coefficient(getattr(stall, key), stall.weight_kg, a320_wing.area_m2)
        assert cl_data == pytest.approx(expected[config], rel=REL), config
        assert cl_max(model, a320_wing, config) == pytest.approx(cl_data, rel=1e-12), config


def test_factors_hand_values(model):
    """Lumped factors K of *Validation* (CONF 1 is slat only)."""
    expected = {"1": 2.12332, "1+F": 0.752388, "2": 1.04699, "3": 1.12125, "FULL": 1.32340}
    assert set(model.factors) == set(CONFIGS)
    for config, value in expected.items():
        assert model.factors[config] == pytest.approx(value, rel=REL), config
    assert model.flap_span_ratio == 0.78
    assert model.fuselage_width_m == 3.95


def test_ceo_approach_speed_airbus_ac(trees, model, a320_wing):
    """1.23 VS1g(FULL) at the ceo MLW 66 t: 135.77 kt, within 2 % of the Airbus AC 136 kt."""
    ceo = trees["a320_airbus_ac"].final_approach_speed.ceo
    v_kt = _approach_kt(model, a320_wing, ceo.mlw_kg)
    assert v_kt == pytest.approx(135.77, rel=REL)
    assert v_kt == pytest.approx(ceo.vapp_mps / MPS_PER_KT, rel=0.02)
    # Same as scaling the FULL stall speed of the data by sqrt(66/78) and 1.23.
    stall = trees["a320_design_data"].stall_speeds
    by_hand = APPROACH_FACTOR * stall.vs1g_conf_full_mps * math.sqrt(ceo.mlw_kg / stall.weight_kg)
    assert v_kt * MPS_PER_KT == pytest.approx(by_hand, rel=1e-12)


def test_neo_approach_speed_reported(trees, model, a320_wing):
    """Neo at MLW 67.4 t: 137.20 kt against the Airbus AC 131.5 kt (+4.3 %), reported only."""
    neo = trees["a320_airbus_ac"].final_approach_speed.neo
    v_kt = _approach_kt(model, a320_wing, neo.mlw_kg)
    published_kt = neo.vapp_mps / MPS_PER_KT
    print(
        f"\nneo approach speed: {v_kt:.2f} kt vs Airbus AC {published_kt:.1f} kt "
        f"({100.0 * (v_kt / published_kt - 1.0):+.1f} %)"
    )
    assert v_kt == pytest.approx(137.20, rel=REL)


def test_inside_aaf_table(model, a320_wing):
    """C_L,max / cos L inside the AAF rows (primer Table 7): FULL 2.953, 1+F 2.299."""
    cos_sweep = math.cos(a320_wing.sweep_c4_rad)
    full = cl_max(model, a320_wing, "FULL") / cos_sweep
    takeoff = cl_max(model, a320_wing, "1+F") / cos_sweep
    assert full == pytest.approx(2.953, rel=REL)
    assert takeoff == pytest.approx(2.299, rel=REL)
    assert 2.50 <= full <= 3.20
    assert 2.00 <= takeoff <= 2.60


def test_sweep_trend(model, a320_wing):
    """+2 deg of sweep lowers every C_L,max; the increment follows cos L and S_fw/S."""
    swept = geometry.wing(
        a320_wing.area_m2,
        a320_wing.aspect_ratio,
        a320_wing.sweep_c4_rad + math.radians(2.0),
        a320_wing.thickness_mean,
        _identity(),
    )
    for config in (None, *CONFIGS):
        assert cl_max(model, swept, config) < cl_max(model, a320_wing, config), config
    ratio = math.cos(swept.sweep_c4_rad) / math.cos(a320_wing.sweep_c4_rad)
    assert cl_max(model, swept, None) == pytest.approx(ratio * cl_max(model, a320_wing, None))
    # A larger AR at the same area moves the stations: the increment follows S_fw/S by hand.
    slender = geometry.wing(122.4, 9.4 * 1.21, a320_wing.sweep_c4_rad, 0.119, _identity())
    flap, slat = flapped_area_ratios(slender, 3.95, 0.78)
    by_hand = 0.92 * math.cos(slender.sweep_c4_rad) * (1.3 * flap + 0.4 * slat)
    assert lift_increment_unit(slender, 3.95, 0.78, "FULL") == pytest.approx(by_hand, rel=1e-14)
    assert cl_max(model, slender, "FULL") == pytest.approx(
        cl_max(model, slender, None) + model.factors["FULL"] * by_hand, rel=1e-14
    )


def test_unknown_config_raises(model, a320_wing):
    """Negative controls: an unknown configuration raises."""
    for bad in ("4", "full", "CONF 3", ""):
        with pytest.raises(ValueError, match="config"):
            cl_max(model, a320_wing, bad)
        with pytest.raises(ValueError, match="config"):
            lift_increment_unit(a320_wing, 3.95, 0.78, bad)
