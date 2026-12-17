"""Mission against the hand values of step spec #25 *Validation* (SPECIFICATIONS §2.8).

Expected values: design session of 17 Dec 2026 (AH-agent, independent script), recomputed by hand
in the build session. Tolerance 1e-6 relative unless stated; the A320 points are printed to
1e-3 kg / 1e-3 NM.
"""

import dataclasses
import math
from pathlib import Path

import pytest

from mdo.aircraft.mission import (
    MissionFractions,
    ReservesPolicy,
    block_time_s,
    cruise_lift_coefficient,
    fuel_capacity_kg,
    hold_time_constant_s,
    landing_weight_kg,
    max_lift_to_drag,
    mission_for_range,
    mission_range,
    range_parameter_from_points,
    range_parameter_m,
    reserve_ratio,
    true_airspeed_mps,
)
from mdo.common.data import load

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "config" / "reference"
REL = 1e-6
M_PER_NM = 1852.0
G0 = 9.80665

# Common inputs of *Validation*.
MACH = 0.78
ALTITUDE_M = 10668.0
LIFT_TO_DRAG = 16.0
TSFC = 1.5e-5
CD0, OSWALD, ASPECT_RATIO = 0.0171, 0.833, 9.4
WING_AREA_M2 = 122.4
# Hand values of *Validation*.
V_HAND_MPS = 231.2976
K_HAND_M = 25_158_179.62
K_HAND_NM = 13_584.33
E_MAX_HAND = 18.964147
TAU_HAND_S = 128_920.32
R_HAND = 0.9352231
OEW_KG, MTOW_KG, MZFW_KG, MFW_KG = 42950.0, 78000.0, 62500.0, 19004.065
# Point: (TOW, ZFW, R NM, LW, trip, reserve) in kg.
POINTS = {
    "A": (78000.0, 62500.0, 1441.194, 67176.180, 10823.820, 4676.180),
    "B": (78000.0, 58995.935, 2195.896, 63545.863, 14454.137, 4549.928),
    "C": (61954.065, 42950.0, 3332.221, 46423.073, 15530.992, 3473.073),
}


@pytest.fixture(scope="module")
def mission_tree():
    return load(REFERENCE_DIR / "mission.yaml")


@pytest.fixture(scope="module")
def fractions(mission_tree):
    return MissionFractions.from_reference(mission_tree)


@pytest.fixture(scope="module")
def policy(mission_tree):
    return ReservesPolicy.from_reference(mission_tree)


@pytest.fixture(scope="module")
def chain(fractions, policy):
    """K, tau and r at the common inputs, computed by the module."""
    k_m = range_parameter_m(MACH, ALTITUDE_M, LIFT_TO_DRAG, TSFC)
    tau_s = hold_time_constant_s(max_lift_to_drag(CD0, OSWALD, ASPECT_RATIO), TSFC)
    return k_m, tau_s, reserve_ratio(k_m, tau_s, fractions, policy)


def _unit_fractions() -> MissionFractions:
    return MissionFractions(1.0, 1.0, 1.0, 1.0, 1.0, 1.0)


def test_fractions_and_policy_from_reference(fractions, policy, mission_tree):
    assert fractions == MissionFractions(0.99, 0.99, 0.995, 0.98, 0.99, 0.992)
    assert fractions.trip == pytest.approx(0.995 * 0.98 * 0.99 * 0.992, rel=1e-15)
    assert policy == ReservesPolicy(0.03, 200 * M_PER_NM, 1800.0)
    assert mission_tree.reference_cruise.altitude_m == pytest.approx(ALTITUDE_M, rel=1e-12)


def test_range_parameter_and_airspeed():
    """K = V (L/D)/(g0 TSFC) against the hand value; V from an independent ISA temperature."""
    temperature_k = 288.15 - 0.0065 * ALTITUDE_M  # US76 troposphere
    v_independent = MACH * math.sqrt(1.4 * 287.05287 * temperature_k)
    assert true_airspeed_mps(MACH, ALTITUDE_M) == pytest.approx(v_independent, rel=1e-12)
    assert true_airspeed_mps(MACH, ALTITUDE_M) == pytest.approx(V_HAND_MPS, rel=REL)
    k_m = range_parameter_m(MACH, ALTITUDE_M, LIFT_TO_DRAG, TSFC)
    assert k_m == pytest.approx(K_HAND_M, rel=REL)
    assert k_m / M_PER_NM == pytest.approx(K_HAND_NM, rel=REL)


def test_max_lift_to_drag_and_hold_constant(chain):
    e_max = max_lift_to_drag(CD0, OSWALD, ASPECT_RATIO)
    assert e_max == pytest.approx(E_MAX_HAND, rel=REL)
    assert hold_time_constant_s(e_max, TSFC) == pytest.approx(TAU_HAND_S, rel=REL)
    assert chain[2] == pytest.approx(R_HAND, rel=REL)


def test_breguet_limit_without_reserves(policy):
    """k_reserve = 0 and all fractions 1: R = K ln(TOW/ZFW) exactly, LW = ZFW."""
    unit = _unit_fractions()
    result = mission_range(MTOW_KG, MZFW_KG, K_HAND_M, R_HAND, unit, policy, k_reserve=0.0)
    assert result.landing_weight_kg == pytest.approx(MZFW_KG, rel=1e-15)
    assert result.reserve_fuel_kg == pytest.approx(0.0, abs=1e-9)
    assert result.range_m == pytest.approx(K_HAND_M * math.log(MTOW_KG / MZFW_KG), rel=1e-12)


def test_aaf_alpha_limit():
    """AAF tema 10 / primer eq. 36: reserves alpha = 7 % of LW -> R_A = K ln(MTOW(1-a)/MZFW)."""
    alpha = 0.07
    policy = ReservesPolicy(0.0, 200 * M_PER_NM, 1800.0)
    k_reserve = alpha / (1.0 - alpha) / (1.0 / R_HAND - 1.0)
    unit = _unit_fractions()
    lw = landing_weight_kg(MTOW_KG, MZFW_KG, R_HAND, policy, k_reserve)
    assert lw == pytest.approx(MZFW_KG / (1.0 - alpha), rel=1e-12)
    result = mission_range(MTOW_KG, MZFW_KG, K_HAND_M, R_HAND, unit, policy, k_reserve)
    expected = K_HAND_M * math.log(MTOW_KG * (1.0 - alpha) / MZFW_KG)
    assert result.range_m == pytest.approx(expected, rel=1e-12)


@pytest.mark.parametrize("point", list(POINTS))
def test_a320_points_hand_values(point, chain, fractions, policy):
    tow, zfw, r_nm, lw, trip, reserve = POINTS[point]
    k_m, _, r = chain
    result = mission_range(tow, zfw, k_m, r, fractions, policy)
    assert result.range_m / M_PER_NM == pytest.approx(r_nm, rel=REL)
    assert result.landing_weight_kg == pytest.approx(lw, rel=REL)
    assert result.trip_fuel_kg == pytest.approx(trip, rel=REL)
    assert result.reserve_fuel_kg == pytest.approx(reserve, rel=REL)
    assert result.takeoff_weight_kg == tow
    assert result.zero_fuel_weight_kg == zfw
    assert result.toc_weight_kg == pytest.approx(tow * 0.995 * 0.98, rel=1e-15)
    assert result.trip_fuel_kg + result.reserve_fuel_kg == pytest.approx(tow - zfw, rel=1e-12)


def test_inverse_consistency(chain, fractions, policy):
    k_m, _, r = chain
    for tow, zfw, *_ in POINTS.values():
        forward = mission_range(tow, zfw, k_m, r, fractions, policy)
        inverse = mission_for_range(forward.range_m, zfw, k_m, r, fractions, policy)
        assert inverse.takeoff_weight_kg == pytest.approx(tow, rel=1e-9)
        assert inverse.landing_weight_kg == pytest.approx(forward.landing_weight_kg, rel=1e-9)
    # Design case: ZFW = OEW + 17 200 kg, 2 933 NM.
    design = mission_for_range(2933 * M_PER_NM, 60150.0, k_m, r, fractions, policy)
    assert design.takeoff_weight_kg == pytest.approx(84146.32, rel=REL)
    assert design.range_m == 2933 * M_PER_NM
    back = mission_range(design.takeoff_weight_kg, 60150.0, k_m, r, fractions, policy)
    assert back.range_m == pytest.approx(design.range_m, rel=1e-9)
    # k_reserve other than 1 is inverted too.
    for k_reserve in (0.0, 0.6, 1.4):
        tow = mission_for_range(4e6, 60150.0, k_m, r, fractions, policy, k_reserve)
        again = mission_range(tow.takeoff_weight_kg, 60150.0, k_m, r, fractions, policy, k_reserve)
        assert again.range_m == pytest.approx(4e6, rel=1e-9)


def test_contingency_exceeds_five_minute_hold(chain, fractions, policy):
    """3 % of trip fuel vs 5 min hold at LW: the 5 min floor would act only below ~450 NM."""
    k_m, tau_s, r = chain
    expected_contingency = {150: 104.0, 300: 125.9, 500: 155.5}
    for range_nm in (150, 300, 500, 1000):
        result = mission_for_range(range_nm * M_PER_NM, 57950.0, k_m, r, fractions, policy)
        contingency_kg = policy.contingency_fraction * result.trip_fuel_kg
        hold_kg = result.landing_weight_kg * (1.0 - math.exp(-300.0 / tau_s))
        assert hold_kg == pytest.approx(144.3, abs=0.4)
        if range_nm in expected_contingency:
            assert contingency_kg == pytest.approx(expected_contingency[range_nm], abs=0.05)
        if range_nm >= 500:
            assert contingency_kg > hold_kg
        if range_nm == 300:
            # Documented case: below ~450 NM the floor would act (not modelled, see 2.8-mission).
            assert contingency_kg < hold_kg


def test_primer_k_from_points():
    """Primer eq. 38 on the 73.5 t charts: K = 12 391 NM (ceo) and 15 017 NM (neo), +-1 NM."""
    charts = load(REFERENCE_DIR / "a320_airbus_ac.yaml").payload_range
    for curve, mzfw_kg, k_nm in (
        (charts.ceo_sharklet.mtow_73500, 60500.0, 12391.0),
        (charts.neo.mtow_73500, 62800.0, 15017.0),
    ):
        oew_kg = mzfw_kg - curve.A.payload_kg
        k_m = range_parameter_from_points(
            curve.A.range_m, curve.A.payload_kg, curve.B.range_m, curve.B.payload_kg, oew_kg
        )
        assert k_m / M_PER_NM == pytest.approx(k_nm, abs=1.0)


def test_fuel_capacity_and_ceo_oew_consistency():
    """24.209 m3 x 785 kg/m3 makes the implied OEW of chart points A and B agree; 23.859 not."""
    ac = load(REFERENCE_DIR / "a320_airbus_ac.yaml")
    ceo = load(REFERENCE_DIR / "a320ceo.yaml")
    density = ac.fuel.density_kg_m3
    assert density == 785.0
    assert ceo.usable_fuel_m3 == pytest.approx((23.859, 24.209), rel=1e-12)
    assert fuel_capacity_kg(24.209, density) == pytest.approx(MFW_KG, rel=1e-12)
    curve = ac.payload_range.ceo_sharklet.mtow_78000
    mtow = ceo.weights_max.mtow_kg
    oew_a = ceo.weights_max.mzfw_kg - curve.A.payload_kg

    def oew_b(volume_m3: float) -> float:
        return mtow - fuel_capacity_kg(volume_m3, density) - curve.B.payload_kg

    small, large = ceo.usable_fuel_m3
    assert abs(oew_a - oew_b(large)) <= 50.0
    assert abs(oew_a - oew_b(small)) > 200.0  # negative control


def test_cruise_lift_coefficient_and_block_time():
    toc_kg = 78000.0 * 0.995 * 0.98
    assert toc_kg == pytest.approx(76057.8, rel=1e-12)
    cl = cruise_lift_coefficient(toc_kg, MACH, ALTITUDE_M, WING_AREA_M2)
    assert cl == pytest.approx(0.600134, rel=REL)
    range_m = 1441.194 * M_PER_NM
    assert block_time_s(range_m, MACH, ALTITUDE_M) == pytest.approx(range_m / V_HAND_MPS, rel=REL)


def test_short_segment_scaling(chain, fractions, policy):
    assert fractions.scaled(1.0) == fractions
    assert fractions.scaled(0.0) == _unit_fractions()
    assert fractions.scaled(0.5).takeoff == pytest.approx(1.0 - 0.5 * 0.005, rel=1e-15)
    k_m, _, r = chain
    result = mission_range(78000.0, 62500.0, k_m, r, fractions.scaled(0.2), policy)
    assert result.range_m / M_PER_NM == pytest.approx(1912.379, rel=REL)
    assert result.landing_weight_kg == pytest.approx(67176.180, rel=REL)


def test_lido_block_loads_and_slopes():
    """Block fuel per NM of the ceo between consecutive routes: 5.55, 5.46, 5.73 kg/NM."""
    lido = load(REFERENCE_DIR / "a320_design_data.yaml").lido_flight_plans
    assert lido.routes == ("JFK-ORD", "JFK-MCI", "JFK-DEN", "JFK-LAX")
    assert lido.alternate_distance_m == pytest.approx(
        tuple(nm * M_PER_NM for nm in (88, 370, 71, 56)), rel=1e-12
    )
    for variant in (lido.a320_214, lido.a320_251n):
        assert len(variant.esad_m) == len(variant.block_fuel_kg) == 4
        assert len(variant.block_time_s) == len(variant.payload_kg) == 4
    ceo = lido.a320_214
    assert ceo.block_time_s[0] == 144 * 60.0
    esad_nm = [d / M_PER_NM for d in ceo.esad_m]
    slopes = [
        (ceo.block_fuel_kg[i + 1] - ceo.block_fuel_kg[i]) / (esad_nm[i + 1] - esad_nm[i])
        for i in range(3)
    ]
    assert slopes == pytest.approx([5.55, 5.46, 5.73], abs=0.005)


def test_invalid_inputs_raise(chain, fractions, policy):
    k_m, tau_s, r = chain
    with pytest.raises(ValueError, match="must be below"):
        mission_range(62500.0, 62500.0, k_m, r, fractions, policy)
    with pytest.raises(ValueError, match="k_reserve"):
        mission_range(78000.0, 62500.0, k_m, r, fractions, policy, k_reserve=-0.1)
    with pytest.raises(ValueError, match="k_short_segments"):
        fractions.scaled(-0.1)
    with pytest.raises(ValueError, match="reserve_ratio"):
        mission_range(78000.0, 62500.0, k_m, 1.2, fractions, policy)
    with pytest.raises(ValueError, match="not reachable"):
        mission_for_range(50000 * M_PER_NM, 60150.0, k_m, r, fractions, policy)
    with pytest.raises(ValueError, match="does not reach the cruise"):
        mission_range(62600.0, 62500.0, k_m, r, fractions, policy)
    with pytest.raises(ValueError, match="range_parameter_m"):
        mission_range(78000.0, 62500.0, 0.0, r, fractions, policy)
    with pytest.raises(ValueError, match="range_m"):
        mission_for_range(-1.0, 60150.0, k_m, r, fractions, policy)
    with pytest.raises(ValueError, match="takeoff_weight_kg"):
        landing_weight_kg(-1.0, 62500.0, r, policy)
    with pytest.raises(ValueError, match="same payload"):
        range_parameter_from_points(1e6, 1e4, 2e6, 1e4, 4e4)
    with pytest.raises(ValueError, match="fraction"):
        dataclasses.replace(fractions, climb=1.2)
    with pytest.raises(ValueError, match="fraction"):
        fractions.scaled(250.0)
