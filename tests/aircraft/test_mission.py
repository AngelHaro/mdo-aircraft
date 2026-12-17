"""Mission against the hand values of step spec #25 *Validation* (SPECIFICATIONS §2.8).

Expected values: design session of 17 Dec 2026 (AH-agent, independent script), recomputed by hand
in the build session. Tolerance 1e-6 relative unless stated; the A320 points are printed to
1e-3 kg / 1e-3 NM.
"""

import dataclasses
import math
import pickle
from pathlib import Path

import pytest

from mdo.aircraft.mission import (
    MissionDiscipline,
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
from mdo.core.problem import Problem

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
    # Negative controls of the remaining guards.
    for bad in ((-0.01, 370400.0, 1800.0), (0.03, -1.0, 1800.0), (0.03, 370400.0, -1.0)):
        with pytest.raises(ValueError, match="must be non-negative"):
            ReservesPolicy(*bad)
    with pytest.raises(ValueError, match="needs no fuel"):
        mission_for_range(0.0, 60150.0, k_m, r, _unit_fractions(), policy, k_reserve=0.0)
    with pytest.raises(ValueError, match="zero_fuel_weight_kg"):
        mission_for_range(1e6, 0.0, k_m, r, fractions, policy)
    with pytest.raises(ValueError, match="oew_kg"):
        range_parameter_from_points(1e6, 1e4, 2e6, 2e4, -1e4)
    with pytest.raises(ValueError, match="wing_area_m2"):
        cruise_lift_coefficient(7e4, MACH, ALTITUDE_M, 0.0)
    with pytest.raises(ValueError, match="density_kg_m3"):
        fuel_capacity_kg(24.209, 0.0)
    with pytest.raises(ValueError, match="mach"):
        true_airspeed_mps(0.0, ALTITUDE_M)
    with pytest.raises(ValueError, match="cd0"):
        max_lift_to_drag(0.0, OSWALD, ASPECT_RATIO)
    with pytest.raises(ValueError, match="tsfc_kg_ns"):
        hold_time_constant_s(E_MAX_HAND, 0.0)
    with pytest.raises(ValueError, match="hold_time_constant_s"):
        reserve_ratio(k_m, 0.0, fractions, policy)


# --- Discipline (P2) -------------------------------------------------------------------------

COMMON_INPUTS = {
    "oew_kg": ("kg", 4.5e4),
    "lift_to_drag": ("1", 18.0),
    "tsfc_cruise_kg_ns": ("kg/(N*s)", 1.5e-5),
    "cd0": ("1", 0.02),
    "oswald": ("1", 1.0),
    "aspect_ratio": ("1", 10.0),
    "mach_cruise": ("1", 1.0),
    "altitude_cruise_m": ("m", 1.0e4),
    "wing_area_m2": ("m**2", 120.0),
}
POINT_INPUTS = {
    "A": {"mtow_kg": ("kg", 7.5e4), "mzfw_kg": ("kg", 6.0e4)},
    "B": {"mtow_kg": ("kg", 7.5e4), "fuel_capacity_kg": ("kg", 2.0e4)},
    "C": {"fuel_capacity_kg": ("kg", 2.0e4)},
    "design": {"design_payload_kg": ("kg", 1.5e4), "design_range_m": ("m", 5.0e6)},
}
OUTPUTS = {
    "range_m": ("m", 5e6),
    "payload_kg": ("kg", 1.5e4),
    "takeoff_weight_kg": ("kg", 7.5e4),
    "landing_weight_kg": ("kg", 6.5e4),
    "trip_fuel_kg": ("kg", 1.5e4),
    "reserve_fuel_kg": ("kg", 5e3),
    "toc_weight_kg": ("kg", 7.5e4),
    "cl_cruise": ("1", 0.5),
    "block_time_s": ("s", 2e4),
    "range_parameter_m": ("m", 2.5e7),
}
# Inputs a point's FD output does not depend on by construction (B and C have no MZFW; A and B
# take ZFW from the weights, not from OEW; the wing area only enters cl_cruise).
ZERO_BY_CONSTRUCTION = {
    "A": {"oew_kg", "wing_area_m2"},
    "B": {"oew_kg", "wing_area_m2"},
    "C": {"wing_area_m2"},
    "design": {"wing_area_m2"},
}
FD_OUTPUT = {"A": "range_m", "B": "range_m", "C": "range_m", "design": "takeoff_weight_kg"}
ALL_INPUTS = {
    "oew_kg": OEW_KG,
    "lift_to_drag": LIFT_TO_DRAG,
    "tsfc_cruise_kg_ns": TSFC,
    "cd0": CD0,
    "oswald": OSWALD,
    "aspect_ratio": ASPECT_RATIO,
    "mach_cruise": MACH,
    "altitude_cruise_m": ALTITUDE_M,
    "wing_area_m2": WING_AREA_M2,
    "mtow_kg": MTOW_KG,
    "mzfw_kg": MZFW_KG,
    "fuel_capacity_kg": MFW_KG,
    "design_payload_kg": 17200.0,
    "design_range_m": 2933 * M_PER_NM,
}


def _inputs(point: str) -> dict[str, float]:
    names = {**COMMON_INPUTS, **POINT_INPUTS[point]}
    return {name: ALL_INPUTS[name] for name in names}


@pytest.mark.parametrize("point", ["A", "B", "C", "design"])
def test_discipline_points_match_functions(point, chain, fractions, policy):
    """Each point returns the P1 functions at the same inputs (and the Validation values)."""
    k_m, _, r = chain
    outputs = MissionDiscipline(point, REFERENCE_DIR).evaluate(_inputs(point))
    if point == "design":
        expected = mission_for_range(2933 * M_PER_NM, 60150.0, k_m, r, fractions, policy)
        assert outputs["takeoff_weight_kg"] == pytest.approx(84146.32, rel=REL)
    else:
        tow, zfw, r_nm, *_ = POINTS[point]
        expected = mission_range(tow, zfw, k_m, r, fractions, policy)
        assert outputs["range_m"] / M_PER_NM == pytest.approx(r_nm, rel=REL)
    rel = 1e-12
    assert outputs["range_m"] == pytest.approx(expected.range_m, rel=rel)
    assert outputs["payload_kg"] == pytest.approx(expected.zero_fuel_weight_kg - OEW_KG, rel=rel)
    for name in ("takeoff_weight_kg", "landing_weight_kg", "trip_fuel_kg", "reserve_fuel_kg"):
        assert outputs[name] == pytest.approx(getattr(expected, name), rel=rel), name
    assert outputs["toc_weight_kg"] == pytest.approx(expected.toc_weight_kg, rel=rel)
    assert outputs["cl_cruise"] == pytest.approx(
        cruise_lift_coefficient(expected.toc_weight_kg, MACH, ALTITUDE_M, WING_AREA_M2), rel=rel
    )
    assert outputs["block_time_s"] == pytest.approx(
        block_time_s(expected.range_m, MACH, ALTITUDE_M), rel=rel
    )
    assert outputs["range_parameter_m"] == pytest.approx(k_m, rel=rel)
    if point == "A":
        assert outputs["cl_cruise"] == pytest.approx(0.600134, rel=REL)


def test_discipline_k_factors_reach_the_chain(chain, fractions, policy):
    """k_reserve and k_short_segments reach the trip and the reserve chain."""
    k_m, tau_s, _ = chain
    scaled = fractions.scaled(0.5)
    r = reserve_ratio(k_m, tau_s, scaled, policy)
    expected = mission_range(78000.0, 62500.0, k_m, r, scaled, policy, k_reserve=0.8)
    discipline = MissionDiscipline("A", REFERENCE_DIR, k_reserve=0.8, k_short_segments=0.5)
    outputs = discipline.evaluate(_inputs("A"))
    assert outputs["range_m"] == pytest.approx(expected.range_m, rel=1e-12)
    assert outputs["reserve_fuel_kg"] == pytest.approx(expected.reserve_fuel_kg, rel=1e-12)


@pytest.mark.parametrize("point", ["A", "B", "C", "design"])
def test_discipline_variables_per_point(point):
    discipline = MissionDiscipline(point, REFERENCE_DIR)
    expected_inputs = {**COMMON_INPUTS, **POINT_INPUTS[point]}
    assert {v.name: (v.unit, v.ref) for v in discipline.inputs} == expected_inputs
    assert {v.name: (v.unit, v.ref) for v in discipline.outputs} == OUTPUTS
    variables = discipline.inputs + discipline.outputs
    assert all(v.shape == () and v.lower is None and v.upper is None for v in variables)
    assert discipline.compute_partials(_inputs(point)) is None
    assert discipline.name == "MissionDiscipline"


def test_discipline_sizes_mtow():
    plain = MissionDiscipline("design", REFERENCE_DIR)
    sizing = MissionDiscipline("design", REFERENCE_DIR, sizes_mtow=True, name="mission")
    names = [v.name for v in sizing.outputs]
    assert "mtow_kg" in names and "takeoff_weight_kg" not in names
    assert "mtow_kg" not in [v.name for v in sizing.inputs]
    a = plain.evaluate(_inputs("design"))
    b = sizing.evaluate(_inputs("design"))
    assert b["mtow_kg"] == a["takeoff_weight_kg"]
    assert {k: v for k, v in b.items() if k != "mtow_kg"} == {
        k: v for k, v in a.items() if k != "takeoff_weight_kg"
    }


@pytest.mark.parametrize("point", ["A", "B", "C", "design"])
def test_discipline_finite_difference_plateau(point):
    """Central differences of range_m (A, B, C) or takeoff_weight_kg (design) for every input.

    Steps 1e-4...1e-6 x ref agree within 1e-6 (measured <= 3.2e-8); the 1e-3 step carries the
    O(h**2) truncation error (up to 2.1e-6, e.g. exactly (h/x)**2 = 1e-6 for TSFC, where
    ref = value and K ~ 1/TSFC), so it is checked against the plateau within 1e-5. A derivative
    zero by construction is checked as |d| <= 1e-9 ref(output)/ref(input).
    """
    discipline = MissionDiscipline(point, REFERENCE_DIR)
    output = FD_OUTPUT[point]
    point_inputs = _inputs(point)
    for variable in discipline.inputs:
        h_values = [step * variable.ref for step in (1e-3, 1e-4, 1e-5, 1e-6)]
        estimates = []
        for h in h_values:
            x = point_inputs[variable.name]
            plus = discipline.evaluate({**point_inputs, variable.name: x + h})[output]
            minus = discipline.evaluate({**point_inputs, variable.name: x - h})[output]
            estimates.append((plus - minus) / (2.0 * h))
        if variable.name in ZERO_BY_CONSTRUCTION[point]:
            bound = 1e-9 * OUTPUTS["range_m" if output == "range_m" else output][1] / variable.ref
            assert max(abs(d) for d in estimates) <= bound, (variable.name, estimates)
            continue
        plateau = estimates[1:]
        scale = max(abs(d) for d in plateau)
        assert scale > 0.0, (variable.name, estimates)
        assert (max(plateau) - min(plateau)) / scale < 1e-6, (variable.name, estimates)
        assert abs(estimates[0] - plateau[-1]) / scale < 1e-5, (variable.name, estimates)


def test_discipline_from_problem_yaml(tmp_path):
    """Built by the core from a problem YAML with ``class`` and ``kwargs``."""
    problem_yaml = tmp_path / "mission.yaml"
    point = _inputs("design")
    parameters = ", ".join(f"{k}: {v!r}" for k, v in point.items() if k != "lift_to_drag")
    problem_yaml.write_text(
        "disciplines:\n"
        '  - class: "mdo.aircraft.mission:MissionDiscipline"\n'
        "    name: mission\n"
        f"    kwargs: {{point: design, reference_dir: '{REFERENCE_DIR.as_posix()}',"
        " k_reserve: 0.9, sizes_mtow: true}\n"
        "design_variables:\n"
        "  - {name: lift_to_drag, lower: 14.0, upper: 20.0, initial: 16.0, ref: 18.0}\n"
        "objective: {name: mtow_kg, ref: 7.5e4, sense: min}\n"
        f"parameters: {{{parameters}}}\n",
        encoding="utf-8",
    )
    problem = Problem.from_yaml(problem_yaml)
    (discipline,) = problem.disciplines
    assert isinstance(discipline, MissionDiscipline)
    assert discipline.name == "mission"
    assert discipline.k_reserve == 0.9
    reference = MissionDiscipline("design", REFERENCE_DIR, k_reserve=0.9, sizes_mtow=True)
    assert discipline.evaluate(point) == reference.evaluate(point)


def test_discipline_picklable():
    """The instance keeps only numbers, text and frozen dataclasses, so it pickles."""
    for point in ("A", "design"):
        discipline = MissionDiscipline(point, REFERENCE_DIR, k_short_segments=0.3)
        clone = pickle.loads(pickle.dumps(discipline))
        assert clone.evaluate(_inputs(point)) == discipline.evaluate(_inputs(point))
        assert all(
            isinstance(value, (str, int, float)) or dataclasses.is_dataclass(value)
            for value in vars(discipline).values()
        )


def test_discipline_invalid_construction_raises():
    """Unknown point, negative factors, sizes_mtow outside the design mission raise.

    An unreachable design range propagates its ValueError out of evaluate (not a NaN).
    """
    with pytest.raises(ValueError, match="point must be one of"):
        MissionDiscipline("D", REFERENCE_DIR)
    with pytest.raises(ValueError, match="k_reserve"):
        MissionDiscipline("A", REFERENCE_DIR, k_reserve=-0.1)
    with pytest.raises(ValueError, match="k_short_segments"):
        MissionDiscipline("A", REFERENCE_DIR, k_short_segments=-0.1)
    with pytest.raises(ValueError, match="sizes_mtow"):
        MissionDiscipline("A", REFERENCE_DIR, sizes_mtow=True)
    design = MissionDiscipline("design", REFERENCE_DIR)
    with pytest.raises(ValueError, match="not reachable"):
        design.evaluate({**_inputs("design"), "design_range_m": 50000 * M_PER_NM})
