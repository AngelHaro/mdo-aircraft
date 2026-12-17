"""Reference data of config/reference/: loading, values, statuses and the primer K values."""

import dataclasses
import math
from pathlib import Path

import pytest

from mdo.common.data import load
from mdo.common.units import (
    KG_PER_T,
    M3_PER_L,
    M_PER_FT,
    M_PER_IN,
    M_PER_NM,
    MPS_PER_KT,
    N_PER_DAN,
    N_PER_LBF,
)

REFERENCE = Path(__file__).resolve().parents[2] / "config" / "reference"

# Primer values.tex (\ValKceo, \ValKneo, \ValOEWceo, \ValOEWneo), printed rounded to 1 NM and
# 0.01 t: the tolerances are that rounding.
K_CEO_NM = 12391.0
K_NEO_NM = 15017.0
OEW_CEO_T = 42.46
OEW_NEO_T = 45.08
K_TOL_NM = 1.0
OEW_TOL_T = 0.01
# MZFW of the basic weight variants WV000 (ceo) and WV050 (neo), Airbus AC 2-1-1 (primer Table 10).
MZFW_CEO_T = 60.5
MZFW_NEO_T = 62.8
# Hand conversions of the spec (Validation): only round-off of the factors is tolerated.
REL_SI = 1e-9
REFERENCE_FILES = (
    "a320_airbus_ac.yaml",
    "a320ceo.yaml",
    "a320neo.yaml",
    "engines.yaml",
    "mission.yaml",
    "a320_identity.yaml",
)


def _ac():
    return load(REFERENCE / "a320_airbus_ac.yaml")


def k_from_ab(curve, mzfw_t: float) -> tuple[float, float]:
    """Implied OEW (t) and range parameter K (NM) from points A and B of a loaded curve.

    Primer eq. 38: OEW = MZFW - PL_A (point A MZFW-limited) and
    K = (R_B - R_A) / ln((OEW + PL_A) / (OEW + PL_B)).
    """
    pl_a_t = curve.A.payload_kg / KG_PER_T
    pl_b_t = curve.B.payload_kg / KG_PER_T
    r_a_nm = curve.A.range_m / M_PER_NM
    r_b_nm = curve.B.range_m / M_PER_NM
    oew_t = mzfw_t - pl_a_t
    return oew_t, (r_b_nm - r_a_nm) / math.log((oew_t + pl_a_t) / (oew_t + pl_b_t))


def test_airbus_ac_loads():
    ac = _ac()
    assert ac.source.document == "Airbus A320 AC, rev. May 01/23"
    assert ac.final_approach_speed.ceo.vapp_mps == pytest.approx(136.0 * 1852.0 / 3600.0)
    assert ac.final_approach_speed.neo.mlw_kg == 67400.0
    assert ac.nacelle_ground_clearance.ceo_cfm56_5b.mrw_range_m == (0.568, 0.592)
    assert ac.dimensions.span_sharklets_m == 35.80
    point = ac.payload_range.ceo_sharklet.mtow_73500.A
    assert point.payload_kg == pytest.approx(18040.0, rel=1e-12)
    assert point.range_m == pytest.approx(1738 * 1852.0, rel=1e-12)
    # Every curve the primer script reads exists, with points A and B.
    for variant, mtow in [
        ("ceo_sharklet", "mtow_73500"),
        ("ceo_sharklet", "mtow_78000"),
        ("neo", "mtow_73500"),
        ("neo", "mtow_79000"),
    ]:
        curve = getattr(getattr(ac.payload_range, variant), mtow)
        assert curve.A.range_m < curve.B.range_m


def test_airbus_ac_is_ascii():
    # make_artifacts.py reads the file with the platform encoding (cp1252 on Windows).
    (REFERENCE / "a320_airbus_ac.yaml").read_bytes().decode("ascii")


@pytest.mark.parametrize(
    ("variant", "mzfw_t", "oew_t", "k_nm"),
    [
        ("ceo_sharklet", MZFW_CEO_T, OEW_CEO_T, K_CEO_NM),
        ("neo", MZFW_NEO_T, OEW_NEO_T, K_NEO_NM),
    ],
)
def test_primer_k_values_reproduced(variant, mzfw_t, oew_t, k_nm):
    curve = getattr(_ac().payload_range, variant).mtow_73500
    oew, k = k_from_ab(curve, mzfw_t)
    assert oew == pytest.approx(oew_t, abs=OEW_TOL_T)
    assert k == pytest.approx(k_nm, abs=K_TOL_NM)


def _ref(name: str):
    return load(REFERENCE / name)


def test_reference_folder_has_the_six_files():
    present = {path.name for path in REFERENCE.glob("*.yaml")}
    assert set(REFERENCE_FILES) <= present


@pytest.mark.parametrize("path", sorted(REFERENCE.glob("*.yaml")), ids=lambda path: path.name)
def test_all_reference_files_load(path):
    tree = load(path)
    assert dataclasses.is_dataclass(tree)


def test_aircraft_weights():
    ceo, neo = _ref("a320ceo.yaml"), _ref("a320neo.yaml")
    assert (ceo.designation, ceo.engine) == ("A320-214", "CFM56-5B4")
    assert (neo.designation, neo.engine) == ("A320-251N", "LEAP-1A26")
    basic = ceo.weights_basic
    assert (basic.mtow_kg, basic.mlw_kg, basic.mzfw_kg) == (73500.0, 64500.0, 60500.0)
    top = ceo.weights_max
    assert (top.mtow_kg, top.mlw_kg, top.mzfw_kg) == (78000.0, 66000.0, 62500.0)
    basic = neo.weights_basic
    assert (basic.mtow_kg, basic.mlw_kg, basic.mzfw_kg) == (73500.0, 66300.0, 62800.0)
    top = neo.weights_max
    assert (top.mtow_kg, top.mlw_kg, top.mzfw_kg) == (79000.0, 68400.0, 65300.0)
    assert ceo.weights_basic.source.locator == "section 2-1-1, weight variant WV000"
    assert neo.weights_basic.source.locator == "section 2-1-1, weight variant WV050"
    assert ceo.usable_fuel_m3 == pytest.approx((23859 * M3_PER_L, 24209 * M3_PER_L), rel=REL_SI)
    assert neo.usable_fuel_m3 == pytest.approx(23725 * M3_PER_L, rel=REL_SI)
    for aircraft in (ceo, neo):
        assert aircraft.mmo_nd == 0.82
        assert aircraft.vmo_mps == pytest.approx(350 * MPS_PER_KT, rel=REL_SI)
        assert aircraft.max_altitude_m == pytest.approx(39100 * M_PER_FT, rel=REL_SI)
    assert ceo.range_sharklets_m == pytest.approx(3350 * M_PER_NM, rel=REL_SI)
    assert neo.range_m == pytest.approx(3400 * M_PER_NM, rel=REL_SI)
    assert (ceo.seats_max_nd, ceo.seats_two_class_nd) == (180.0, (140.0, 170.0))
    assert (neo.seats_max_nd, neo.seats_two_class_nd) == (194.0, (150.0, 180.0))
    # The basic MZFW is the one the primer K uses.
    assert ceo.weights_basic.mzfw_kg / KG_PER_T == MZFW_CEO_T
    assert neo.weights_basic.mzfw_kg / KG_PER_T == MZFW_NEO_T


def test_engine_data_and_status():
    engines = _ref("engines.yaml")
    cfm, leap = engines.cfm56_5b4, engines.leap_1a26
    assert leap.fan_diameter_m == pytest.approx(78.0 * 0.0254, rel=REL_SI)
    assert cfm.fan_diameter_m == pytest.approx(68.3 * M_PER_IN, rel=REL_SI)
    assert cfm.max_climb.thrust_n == pytest.approx(5630 * 4.4482216152605, rel=REL_SI)
    assert cfm.takeoff_thrust_n == pytest.approx(12010 * N_PER_DAN, rel=REL_SI)
    assert leap.takeoff.thrust_n == pytest.approx(27120 * N_PER_LBF, rel=REL_SI)
    assert (cfm.bpr_nd, leap.bpr_nd) == (5.7, 11.0)
    assert cfm.dry_weight_kg == 2454.8
    assert leap.certificate_weight.weight_kg == 2990.0
    # Documented states.
    assert (
        leap.certificate_weight.source.status == "verified"
    )  # EASA TCDS E.110 Iss. 14 (preflight #20)
    # Verified against the FAA TCDS in the review of queue A (was 26000 lbf, secondary source).
    assert leap.takeoff.source.status == "verified"
    assert leap.takeoff.source.document.startswith("FAA TCDS E00089EN")
    assert cfm.max_climb.source.status == "to_check"
    assert cfm.max_climb.source.document == "CFM International, CFM56-5B engine fact sheet"
    for block in (cfm.cycle, leap.cycle, engines.common_cycle, engines.sizing):
        assert block.source.status == "estimate"
    assert cfm.source.status == "verified"
    assert leap.source.status == "verified"
    assert cfm.nacelle.source.status == "verified"
    # Nacelle width over fan diameter (Validation: 1.2105 ceo, 1.3123 neo).
    assert cfm.nacelle.max_width_m / cfm.fan_diameter_m == pytest.approx(1.2105, abs=1e-4)
    assert leap.nacelle.max_width_m / leap.fan_diameter_m == pytest.approx(1.3123, abs=1e-4)
    assert engines.sizing.toc_altitude_m == pytest.approx(35000 * M_PER_FT, rel=REL_SI)


def _bound_violations(identity, mission) -> list[str]:
    """Names of the class-B baselines that lie outside their bounds (SI, inclusive)."""
    b = identity.class_b
    checks = [
        ("bpr ceo", b.bpr.ceo_nd, b.bpr.bounds_nd),
        ("bpr neo", b.bpr.neo_nd, b.bpr.bounds_nd),
        ("wing area", identity.wing.area_m2, b.wing_area.bounds_m2),
        ("sweep", identity.wing.sweep_c4_rad, b.sweep_c4.bounds_rad),
        ("thickness", identity.wing.thickness_mean_nd, b.thickness_mean.bounds_nd),
        ("cruise mach", mission.reference_cruise.mach_nd, b.cruise_mach.bounds_nd),
        ("cruise altitude", mission.reference_cruise.altitude_m, b.cruise_altitude.bounds_m),
    ]
    return [name for name, value, (low, high) in checks if not low <= value <= high]


def test_identity_baseline_inside_bounds():
    identity, mission = _ref("a320_identity.yaml"), _ref("mission.yaml")
    assert _bound_violations(identity, mission) == []
    # Negative control: a lower BPR bound above the ceo baseline must be caught.
    bpr = dataclasses.replace(identity.class_b.bpr, bounds_nd=(6.0, 12.0))
    altered = dataclasses.replace(identity, class_b=dataclasses.replace(identity.class_b, bpr=bpr))
    assert _bound_violations(altered, mission) == ["bpr ceo"]
    # Copies of class A and of the BPR baselines equal their sources.
    ac, engines = _ref("a320_airbus_ac.yaml"), _ref("engines.yaml")
    fuselage, gear = identity.class_a.fuselage, identity.class_a.landing_gear
    assert fuselage.length_m == pytest.approx(ac.dimensions.length_m, rel=REL_SI)
    assert gear.track_m == pytest.approx(ac.dimensions.track_m, rel=REL_SI)
    assert gear.wheelbase_m == pytest.approx(ac.dimensions.wheelbase_m, rel=REL_SI)
    assert identity.class_b.bpr.ceo_nd == pytest.approx(engines.cfm56_5b4.bpr_nd, rel=REL_SI)
    assert identity.class_b.bpr.neo_nd == pytest.approx(engines.leap_1a26.bpr_nd, rel=REL_SI)
    assert identity.wing.sweep_c4_rad == pytest.approx(math.radians(24.9667), rel=REL_SI)
    assert identity.wing.source.status == "verified"
    for entry in dataclasses.fields(identity.class_b):
        if entry.name != "source":
            assert getattr(identity.class_b, entry.name).reason


def test_wing_consistency():
    identity, ac = _ref("a320_identity.yaml"), _ref("a320_airbus_ac.yaml")
    wing, airport = identity.wing, identity.class_a.airport
    # Rounding of the published AR and area: sqrt(9.40 * 122.40) = 33.92 m vs 33.91 m.
    assert math.sqrt(wing.aspect_ratio_nd * wing.area_m2) == pytest.approx(wing.span_m, abs=0.05)
    assert wing.span_m + airport.sharklet_span_increment_m == pytest.approx(
        ac.dimensions.span_sharklets_m, abs=0.005
    )
    assert airport.wing_span_max_m == pytest.approx(
        airport.span_max_m - airport.sharklet_span_increment_m, abs=1e-9
    )
    # Mean thickness = (3 t_tip + t_root) / 4 (SPECIFICATIONS §1.5), printed to 0.1 %.
    mean = (3 * wing.thickness_tip_nd + wing.thickness_root_nd) / 4
    assert wing.thickness_mean_nd == pytest.approx(mean, abs=0.0005)


def test_mission_fractions():
    mission = _ref("mission.yaml")
    fractions = mission.segment_weight_fractions
    values = [
        getattr(fractions, entry.name)
        for entry in dataclasses.fields(fractions)
        if entry.name != "source"
    ]
    assert len(values) == 6
    assert math.prod(values) == pytest.approx(0.9386, abs=1e-4)
    assert fractions.source.status == "verified"
    assert mission.reference_cruise.mach_nd == 0.78
    assert mission.reference_cruise.altitude_m == pytest.approx(350 * 30.48, rel=REL_SI)


def test_neo_airframe_unchanged():
    light = _ref("a320_airbus_ac.yaml").ground_clearance_light
    for point in ("d1_m", "cp1_m", "w1_m", "w2_m", "vt_m"):
        assert getattr(light.neo, point) == pytest.approx(getattr(light.ceo, point), abs=0.01)
    assert light.ceo.n1_m - light.neo.n1_m == pytest.approx(0.112, abs=1e-9)
    assert light.source.read_on.isoformat() == "2026-12-15"
