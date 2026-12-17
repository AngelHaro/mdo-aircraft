"""Performance against the hand values of step spec #26 *Validation* (SPECIFICATIONS §2.8).

A320 ceo point: identity wing, CFM56-5B4 at 68.3 in, k_cd0 1, M* 1.15; MTOW 78 000 kg, MLW
66 000 kg, ``thrust_v2_n`` 97 731.66 N, ``thrust_takeoff_static_n`` 120 100 N,
``thrust_max_climb_cruise_n`` 25 041.15 N. Hand values: independent script, design session of
17 Dec 2026; tolerance 1e-5 relative unless stated. Values printed to six decimals (0.023188,
0.026618, 0.017374, 0.035247) carry up to 2.9e-5 relative rounding, so they are checked to 1e-6
absolute.
"""

import math
import pickle
from pathlib import Path

import pytest

from mdo.aircraft.aero.discipline import AeroDiscipline
from mdo.aircraft.aero.highlift import approach_speed_mps
from mdo.aircraft.geometry import wing
from mdo.aircraft.mission import true_airspeed_mps
from mdo.aircraft.performance import (
    APPROACH_CLIMB_FACTOR,
    CEILING_CLIMB_RATE_MPS,
    V2_FACTOR_MIN,
    PerformanceDiscipline,
    SpeedsDiscipline,
    buffet_margin_ratio,
    climb_gradient,
    landing_field_length_m,
    low_speed_drag_coefficient,
    stall_speed_mps,
    takeoff_field_length_m,
    thrust_ceiling_ratio,
)
from mdo.common.atmosphere import isa
from mdo.common.constants import G0_M_S2
from mdo.common.data import load
from mdo.common.units import MPS_PER_KT

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "config" / "reference"
REL = 1e-5
MTOW_KG = 78000.0
MLW_KG = 66000.0
AREA_M2 = 122.4
ASPECT_RATIO = 9.4
THRUST_V2_N = 97731.66
A320_AERO_POINT = {
    "wing_area_m2": AREA_M2,
    "aspect_ratio": ASPECT_RATIO,
    "sweep_c4_rad": 0.4357511183576683,
    "thickness_mean": 0.119,
    "fan_diameter_m": 68.3 * 0.0254,
    "mach_cruise": 0.78,
    "altitude_cruise_m": 10668.0,
    "cl_cruise": 0.5,
}


@pytest.fixture(scope="module")
def aero():
    """Return the outputs of the aerodynamic discipline at the A320 ceo point."""
    discipline = AeroDiscipline("cfm56_5b4", REFERENCE_DIR, m_star=1.15)
    return discipline.evaluate(A320_AERO_POINT)


def _speeds_inputs(aero: dict) -> dict:
    return {
        "mtow_kg": MTOW_KG,
        "mlw_kg": MLW_KG,
        "wing_area_m2": AREA_M2,
        "cl_max_takeoff": aero["cl_max_takeoff"],
        "cl_max_approach": aero["cl_max_approach"],
        "cl_max_landing": aero["cl_max_landing"],
    }


@pytest.fixture(scope="module")
def speeds(aero):
    """Return the SpeedsDiscipline outputs at the default V2 factor 1.13."""
    return SpeedsDiscipline().evaluate(_speeds_inputs(aero))


def test_stall_speed_and_speeds_a320(aero, speeds):
    """V2, approach-climb speed and V_REF of *Validation*; two published oracles."""
    assert speeds["v2_mps"] == pytest.approx(79.0598, rel=REL)
    assert speeds["mach_v2"] == pytest.approx(0.232328, rel=REL)
    assert speeds["cl_v2"] == pytest.approx(1.632361, rel=REL)
    assert speeds["v_approach_climb_mps"] == pytest.approx(83.4050, rel=REL)
    assert speeds["cl_approach_climb"] == pytest.approx(1.241059, rel=REL)
    assert speeds["approach_speed_mps"] == pytest.approx(69.8473, rel=REL)
    assert speeds["approach_speed_mps"] / MPS_PER_KT == pytest.approx(135.772, rel=REL)
    assert speeds["cl_landing_climb"] == pytest.approx(aero["cl_max_landing"] / 1.23**2, rel=1e-14)
    # Oracle 1 (published value): Airbus A320 AC rev. May 2023, final approach speed of the ceo at
    # MLW 66 t, 136.0 kt (as recorded in step spec #22); the model is -0.2 %.
    assert speeds["approach_speed_mps"] / MPS_PER_KT == pytest.approx(136.0, rel=5e-3)
    # Oracle 2 (published value): VS1g of CONF 3 at 78 t, A320 FCOM LIM-13 as stored in
    # a320_design_data.yaml stall_speeds (125 kt); C_L,max(CONF 3) is calibrated on it (#22).
    stall = load(REFERENCE_DIR / "a320_design_data.yaml").stall_speeds
    assert stall_speed_mps(MTOW_KG, AREA_M2, aero["cl_max_approach"]) == pytest.approx(
        stall.vs1g_conf_3_mps, rel=1e-9
    )
    assert stall.vs1g_conf_3_mps == pytest.approx(64.3056, rel=REL)
    # V_REF is the highlift.approach_speed_mps of #22.
    tree = load(REFERENCE_DIR / "a320_identity.yaml")
    discipline = AeroDiscipline("cfm56_5b4", REFERENCE_DIR, m_star=1.15)
    a320_wing = wing(AREA_M2, ASPECT_RATIO, tree.wing.sweep_c4_rad, 0.119, discipline.identity)
    expected = approach_speed_mps(discipline.high_lift, a320_wing, MLW_KG, "FULL")
    assert speeds["approach_speed_mps"] == pytest.approx(expected, rel=1e-12)


def test_low_speed_polar_scholz(aero, speeds):
    """Scholz low-speed polar: flap increment and the L/D at the three climb points."""
    cd0 = aero["cd0_low_speed"]
    cl_v2 = speeds["cl_v2"]
    flap_only = low_speed_drag_coefficient(cl_v2, cd0, ASPECT_RATIO, gear_down=False)
    induced = cl_v2**2 / (math.pi * ASPECT_RATIO * 0.7)
    assert flap_only - cd0 - induced == pytest.approx(0.026618, abs=1e-6)
    assert cl_v2 / flap_only == pytest.approx(9.56213, rel=REL)
    cl_app = speeds["cl_approach_climb"]
    approach = low_speed_drag_coefficient(cl_app, cd0, ASPECT_RATIO, gear_down=False)
    assert cl_app / approach == pytest.approx(12.82696, rel=REL)
    cl_land = speeds["cl_landing_climb"]
    landing = low_speed_drag_coefficient(cl_land, cd0, ASPECT_RATIO, gear_down=True)
    assert cl_land / landing == pytest.approx(8.22459, rel=REL)
    gear_up = low_speed_drag_coefficient(cl_land, cd0, ASPECT_RATIO, gear_down=False)
    assert landing - gear_up == pytest.approx(0.015, rel=1e-12)
    # Negative control: below C_L 1.1 the flap increment of eq. 5.21b is negative.
    with pytest.raises(ValueError):
        low_speed_drag_coefficient(1.0, cd0, ASPECT_RATIO, gear_down=False)
    assert low_speed_drag_coefficient(1.1, cd0, ASPECT_RATIO, gear_down=False) > cd0


def _gradients(aero: dict, speeds: dict) -> tuple[float, float, float]:
    cd0 = aero["cd0_low_speed"]

    def lift_to_drag(cl: float, gear_down: bool) -> float:
        return cl / low_speed_drag_coefficient(cl, cd0, ASPECT_RATIO, gear_down)

    return (
        climb_gradient(THRUST_V2_N, MTOW_KG, lift_to_drag(speeds["cl_v2"], False)),
        climb_gradient(THRUST_V2_N, MLW_KG, lift_to_drag(speeds["cl_approach_climb"], False)),
        climb_gradient(2.0 * THRUST_V2_N, MLW_KG, lift_to_drag(speeds["cl_landing_climb"], True)),
    )


def test_climb_gradients_a320(aero, speeds):
    """Second segment (OEI), approach climb (OEI) and landing climb (AEO) of *Validation*."""
    second, approach, landing = _gradients(aero, speeds)
    # Below the 2.4 % of CS 25.121(b): V2 at the CS minimum; reported, not a gate.
    assert second == pytest.approx(0.023188, abs=1e-6)
    assert approach == pytest.approx(0.073037, rel=REL)
    assert landing == pytest.approx(0.180409, rel=REL)
    # Oracle 3 (limit case): thrust equal to the drag gives a zero gradient.
    weight_kg, lift_to_drag = 70000.0, 9.5
    level = climb_gradient(weight_kg * G0_M_S2 / lift_to_drag, weight_kg, lift_to_drag)
    assert level == pytest.approx(0.0, abs=1e-15)
    with pytest.raises(ValueError):
        climb_gradient(THRUST_V2_N, 0.0, 9.5)


def test_v2_factor(aero):
    """V2 = 1.2 VS1g: *Validation* values; below the CS 25.107 minimum the constructor refuses."""
    speeds = SpeedsDiscipline(v2_factor=1.2).evaluate(_speeds_inputs(aero))
    assert speeds["v2_mps"] == pytest.approx(83.9573, rel=REL)
    assert speeds["mach_v2"] == pytest.approx(0.246720, rel=REL)
    assert speeds["cl_v2"] == pytest.approx(1.447473, rel=REL)
    cd0 = aero["cd0_low_speed"]
    drag = low_speed_drag_coefficient(speeds["cl_v2"], cd0, ASPECT_RATIO, gear_down=False)
    assert 0.05 * speeds["cl_v2"] - 0.055 == pytest.approx(0.017374, abs=1e-6)
    assert speeds["cl_v2"] / drag == pytest.approx(10.80845, rel=REL)
    gradient = climb_gradient(THRUST_V2_N, MTOW_KG, speeds["cl_v2"] / drag)
    assert gradient == pytest.approx(0.035247, abs=1e-6)
    assert SpeedsDiscipline(v2_factor=V2_FACTOR_MIN).v2_factor == V2_FACTOR_MIN
    for bad in (1.10, 1.1299, math.nan):
        with pytest.raises(ValueError):
            SpeedsDiscipline(v2_factor=bad)


def test_speeds_discipline(aero, speeds):
    """Variables of the spec table, definitions of the outputs, no partials, default name."""
    discipline = SpeedsDiscipline()
    assert {v.name: (v.unit, v.ref) for v in discipline.inputs} == {
        "mtow_kg": ("kg", 7.5e4),
        "mlw_kg": ("kg", 6.5e4),
        "wing_area_m2": ("m**2", 120.0),
        "cl_max_takeoff": ("1", 2.0),
        "cl_max_approach": ("1", 2.5),
        "cl_max_landing": ("1", 2.7),
    }
    assert {v.name: (v.unit, v.ref) for v in discipline.outputs} == {
        "v2_mps": ("m/s", 80.0),
        "mach_v2": ("1", 0.2),
        "cl_v2": ("1", 1.6),
        "v_approach_climb_mps": ("m/s", 85.0),
        "cl_approach_climb": ("1", 1.2),
        "approach_speed_mps": ("m/s", 70.0),
        "cl_landing_climb": ("1", 1.8),
    }
    assert discipline.name == "SpeedsDiscipline"
    assert discipline.compute_partials(_speeds_inputs(aero)) is None
    assert speeds["cl_v2"] == pytest.approx(aero["cl_max_takeoff"] / 1.13**2, rel=1e-14)
    assert speeds["cl_approach_climb"] == pytest.approx(
        aero["cl_max_approach"] / APPROACH_CLIMB_FACTOR**2, rel=1e-14
    )
    # The lift at each climb speed equals the weight: q S C_L = W g0 (sea level).
    rho0 = float(isa(0.0).density_kg_m3)
    for speed, cl, weight in (
        ("v2_mps", "cl_v2", MTOW_KG),
        ("v_approach_climb_mps", "cl_approach_climb", MLW_KG),
        ("approach_speed_mps", "cl_landing_climb", MLW_KG),
    ):
        lift_n = 0.5 * rho0 * speeds[speed] ** 2 * AREA_M2 * speeds[cl]
        assert lift_n == pytest.approx(weight * G0_M_S2, rel=1e-12), speed
    assert speeds["mach_v2"] == pytest.approx(speeds["v2_mps"] / 340.294, rel=REL)


# Placeholder constants of *Validation* (calibrated in #30): K_TO of AAF tema 7 for N_e = 2 and
# K_L = 1 / (g0 0.107) of Scholz eq. 5.5, both in m**3/N.
K_TAKEOFF = 0.260
K_LANDING = 1.0 / (G0_M_S2 * 0.107)
THRUST_TAKEOFF_STATIC_N = 120100.0
THRUST_MAX_CLIMB_N = 25041.15
# TOC of point A (#25, 3 % contingency): weight, cruise L/D, Mach, altitude; buffet and cruise C_L.
TOC_WEIGHT_KG = 76057.8
TOC_LIFT_TO_DRAG = 16.0196
CL_BUFFET = 0.832
CL_CRUISE = 0.600134


def test_field_lengths_a320(aero):
    """TOFL and LFL with the placeholder constants (reported; #30 calibrates K_TO and K_L)."""
    assert pytest.approx(0.953006, rel=REL) == K_LANDING
    tofl = takeoff_field_length_m(
        MTOW_KG, AREA_M2, aero["cl_max_takeoff"], 2.0 * THRUST_TAKEOFF_STATIC_N, K_TAKEOFF
    )
    lfl = landing_field_length_m(MLW_KG, AREA_M2, aero["cl_max_landing"], K_LANDING)
    # Airbus AC curves, sea level: ~2 077 m at 78 t and ~1 509 m at 66 t (uncalibrated here).
    assert tofl == pytest.approx(2482.43, rel=REL)
    assert lfl == pytest.approx(1882.31, rel=REL)
    # sigma scales both lengths as 1/sigma.
    hot = takeoff_field_length_m(
        MTOW_KG, AREA_M2, aero["cl_max_takeoff"], 2.0 * THRUST_TAKEOFF_STATIC_N, K_TAKEOFF, 0.8
    )
    assert hot == pytest.approx(tofl / 0.8, rel=1e-14)
    assert landing_field_length_m(
        MLW_KG, AREA_M2, aero["cl_max_landing"], K_LANDING, 0.8
    ) == pytest.approx(lfl / 0.8, rel=1e-14)
    # TOFL grows as W**2: W/S times W/T.
    heavier = takeoff_field_length_m(
        2.0 * MTOW_KG, AREA_M2, aero["cl_max_takeoff"], 2.0 * THRUST_TAKEOFF_STATIC_N, K_TAKEOFF
    )
    assert heavier == pytest.approx(4.0 * tofl, rel=1e-14)


def test_ceiling_and_buffet_a320():
    """Thrust ceiling at the TOC of point A and the 1.3 g buffet margin; one limit-case oracle.

    The ceiling ratio printed in *Validation* is 0.97300; the equation of the spec with the
    inputs it states gives 0.972954, which agrees with it to four decimals only (-4.7e-5
    relative, reported in the PR). The value is checked against the equation evaluated here.
    """
    speed_mps = true_airspeed_mps(0.78, 10668.0)
    ratio = thrust_ceiling_ratio(
        2.0 * THRUST_MAX_CLIMB_N, TOC_WEIGHT_KG, TOC_LIFT_TO_DRAG, speed_mps
    )
    by_hand = (2.0 * 25041.15) / (
        76057.8 * 9.80665 * (1.0 / 16.0196 + 300.0 * 0.3048 / 60.0 / speed_mps)
    )
    assert ratio == pytest.approx(by_hand, rel=1e-14)
    assert round(ratio, 4) == pytest.approx(0.9730, abs=1e-12)
    assert pytest.approx(1.524, rel=1e-15) == CEILING_CLIMB_RATE_MPS
    assert buffet_margin_ratio(CL_BUFFET, CL_CRUISE) == pytest.approx(1.066429, rel=REL)
    # Oracle 4 (limit case): thrust exactly for 300 ft/min gives a ratio of 1.
    weight_kg, lift_to_drag, speed = 70000.0, 17.0, 230.0
    thrust_n = weight_kg * G0_M_S2 * (1.0 / lift_to_drag + 1.524 / speed)
    assert thrust_ceiling_ratio(thrust_n, weight_kg, lift_to_drag, speed) == pytest.approx(
        1.0, rel=1e-12
    )
    # The climb rate at the ratio is V (T/(W g0) - 1/E): above 1.524 m/s when the ratio > 1.
    more = 1.1 * thrust_n
    rate = speed * climb_gradient(more, weight_kg, lift_to_drag)
    assert rate > CEILING_CLIMB_RATE_MPS
    assert thrust_ceiling_ratio(more, weight_kg, lift_to_drag, speed) == pytest.approx(1.1)


A320_PERFORMANCE_POINT = {
    "mtow_kg": MTOW_KG,
    "mlw_kg": MLW_KG,
    "wing_area_m2": AREA_M2,
    "aspect_ratio": ASPECT_RATIO,
    "thrust_v2_n": THRUST_V2_N,
    "thrust_takeoff_static_n": THRUST_TAKEOFF_STATIC_N,
    "thrust_max_climb_cruise_n": THRUST_MAX_CLIMB_N,
    "lift_to_drag": TOC_LIFT_TO_DRAG,
    "toc_weight_kg": TOC_WEIGHT_KG,
    "mach_cruise": 0.78,
    "altitude_cruise_m": 10668.0,
    "cl_cruise": CL_CRUISE,
    "cl_buffet": CL_BUFFET,
    # Point B of #25: trip + reserve = MFW.
    "trip_fuel_kg": 14454.137,
    "reserve_fuel_kg": 4549.928,
    "fuel_capacity_kg": 19004.065,
    # Landing weight of point A (#25).
    "landing_weight_kg": 67176.180,
}

PERFORMANCE_INPUTS = {
    "mtow_kg": ("kg", 7.5e4),
    "mlw_kg": ("kg", 6.5e4),
    "wing_area_m2": ("m**2", 120.0),
    "aspect_ratio": ("1", 10.0),
    "cd0_low_speed": ("1", 0.02),
    "cl_v2": ("1", 1.6),
    "cl_approach_climb": ("1", 1.2),
    "cl_landing_climb": ("1", 1.8),
    "cl_max_takeoff": ("1", 2.0),
    "cl_max_landing": ("1", 2.7),
    "thrust_v2_n": ("N", 1.0e5),
    "thrust_takeoff_static_n": ("N", 1.2e5),
    "thrust_max_climb_cruise_n": ("N", 2.5e4),
    "lift_to_drag": ("1", 18.0),
    "toc_weight_kg": ("kg", 7.5e4),
    "mach_cruise": ("1", 1.0),
    "altitude_cruise_m": ("m", 1.0e4),
    "cl_cruise": ("1", 0.5),
    "cl_buffet": ("1", 0.9),
    "trip_fuel_kg": ("kg", 1.5e4),
    "reserve_fuel_kg": ("kg", 5.0e3),
    "fuel_capacity_kg": ("kg", 2.0e4),
    "landing_weight_kg": ("kg", 6.5e4),
}
PERFORMANCE_OUTPUTS = {
    "gradient_second_segment": ("1", 0.03),
    "gradient_approach_climb": ("1", 0.03),
    "gradient_landing_climb": ("1", 0.03),
    "takeoff_field_length_m": ("m", 2.0e3),
    "landing_field_length_m": ("m", 1.5e3),
    "thrust_ceiling_ratio": ("1", 1.0),
    "buffet_margin_ratio": ("1", 1.0),
    "fuel_volume_ratio": ("1", 1.0),
    "landing_weight_ratio": ("1", 1.0),
}
_LOW_SPEED = {"aspect_ratio", "cd0_low_speed", "thrust_v2_n"}
# Inputs each output depends on (the definitions of the spec); every other pair is zero.
DEPENDS = {
    "gradient_second_segment": _LOW_SPEED | {"mtow_kg", "cl_v2"},
    "gradient_approach_climb": _LOW_SPEED | {"mlw_kg", "cl_approach_climb"},
    "gradient_landing_climb": _LOW_SPEED | {"mlw_kg", "cl_landing_climb"},
    "takeoff_field_length_m": {
        "mtow_kg",
        "wing_area_m2",
        "cl_max_takeoff",
        "thrust_takeoff_static_n",
    },
    "landing_field_length_m": {"mlw_kg", "wing_area_m2", "cl_max_landing"},
    "thrust_ceiling_ratio": {
        "thrust_max_climb_cruise_n",
        "toc_weight_kg",
        "lift_to_drag",
        "mach_cruise",
        "altitude_cruise_m",
    },
    "buffet_margin_ratio": {"cl_buffet", "cl_cruise"},
    "fuel_volume_ratio": {"trip_fuel_kg", "reserve_fuel_kg", "fuel_capacity_kg"},
    "landing_weight_ratio": {"landing_weight_kg", "mlw_kg"},
}


@pytest.fixture(scope="module")
def performance_point(aero, speeds):
    """Return the full input point of PerformanceDiscipline at the A320 ceo."""
    return {
        **A320_PERFORMANCE_POINT,
        "cd0_low_speed": aero["cd0_low_speed"],
        "cl_max_takeoff": aero["cl_max_takeoff"],
        "cl_max_landing": aero["cl_max_landing"],
        "cl_v2": speeds["cl_v2"],
        "cl_approach_climb": speeds["cl_approach_climb"],
        "cl_landing_climb": speeds["cl_landing_climb"],
    }


@pytest.fixture(scope="module")
def performance():
    return PerformanceDiscipline(k_takeoff=K_TAKEOFF, k_landing=K_LANDING)


def test_performance_discipline_matches_functions(aero, speeds, performance, performance_point):
    """Every output equals its function of the spec definitions; *Validation* values."""
    assert {v.name: (v.unit, v.ref) for v in performance.inputs} == PERFORMANCE_INPUTS
    assert {v.name: (v.unit, v.ref) for v in performance.outputs} == PERFORMANCE_OUTPUTS
    assert "cl_max_approach" not in PERFORMANCE_INPUTS  # no false cycle through mach_v2
    assert performance.name == "PerformanceDiscipline"
    assert performance.compute_partials(performance_point) is None
    outputs = performance.evaluate(performance_point)
    second, approach, landing = _gradients(aero, speeds)
    expected = {
        "gradient_second_segment": second,
        "gradient_approach_climb": approach,
        "gradient_landing_climb": landing,
        "takeoff_field_length_m": takeoff_field_length_m(
            MTOW_KG, AREA_M2, aero["cl_max_takeoff"], 2.0 * THRUST_TAKEOFF_STATIC_N, K_TAKEOFF
        ),
        "landing_field_length_m": landing_field_length_m(
            MLW_KG, AREA_M2, aero["cl_max_landing"], K_LANDING
        ),
        "thrust_ceiling_ratio": thrust_ceiling_ratio(
            2.0 * THRUST_MAX_CLIMB_N,
            TOC_WEIGHT_KG,
            TOC_LIFT_TO_DRAG,
            true_airspeed_mps(0.78, 10668.0),
        ),
        "buffet_margin_ratio": buffet_margin_ratio(CL_BUFFET, CL_CRUISE),
        "fuel_volume_ratio": (14454.137 + 4549.928) / 19004.065,
        "landing_weight_ratio": 67176.180 / MLW_KG,
    }
    assert set(outputs) == set(expected)
    for name, value in expected.items():
        assert outputs[name] == pytest.approx(value, rel=1e-14), name
    assert outputs["gradient_second_segment"] == pytest.approx(0.023188, abs=1e-6)
    assert outputs["gradient_approach_climb"] == pytest.approx(0.073037, rel=REL)
    assert outputs["gradient_landing_climb"] == pytest.approx(0.180409, rel=REL)
    assert outputs["takeoff_field_length_m"] == pytest.approx(2482.43, rel=REL)
    assert outputs["landing_field_length_m"] == pytest.approx(1882.31, rel=REL)
    assert outputs["buffet_margin_ratio"] == pytest.approx(1.066429, rel=REL)
    assert outputs["fuel_volume_ratio"] == pytest.approx(1.0, rel=1e-9)
    assert outputs["landing_weight_ratio"] == pytest.approx(1.017821, rel=REL)


@pytest.mark.parametrize("variable", list(PERFORMANCE_INPUTS))
def test_performance_discipline_finite_difference_plateau(performance, performance_point, variable):
    """Central differences with steps 1e-4...1e-6 x ref agree within 1e-6 relative.

    At 1e-3 x ref the central truncation of the 1/S and 1/E terms is ~1e-6 (step spec #26, P2).
    A derivative that is zero by construction (``DEPENDS``) is checked as
    |d| <= 1e-9 ref(output) / ref(input).
    """
    ref = PERFORMANCE_INPUTS[variable][1]
    estimates: dict[str, list[float]] = {}
    for step in (1e-4, 1e-5, 1e-6):
        h = step * ref
        plus = performance.evaluate(
            {**performance_point, variable: performance_point[variable] + h}
        )
        minus = performance.evaluate(
            {**performance_point, variable: performance_point[variable] - h}
        )
        for name in PERFORMANCE_OUTPUTS:
            estimates.setdefault(name, []).append((plus[name] - minus[name]) / (2.0 * h))
    for name, values in estimates.items():
        if variable not in DEPENDS[name]:
            bound = 1e-9 * PERFORMANCE_OUTPUTS[name][1] / ref
            assert max(abs(v) for v in values) <= bound, (name, values)
            continue
        scale = max(abs(v) for v in values)
        assert scale > 0.0, (name, values)
        assert (max(values) - min(values)) / scale < 1e-6, (name, values)


def test_performance_discipline_picklable(performance, performance_point):
    """The instance keeps only floats and a name, so it pickles for parallel evaluation."""
    clone = pickle.loads(pickle.dumps(performance))
    assert clone.evaluate(performance_point) == performance.evaluate(performance_point)
    speeds = SpeedsDiscipline(v2_factor=1.2)
    assert pickle.loads(pickle.dumps(speeds)).v2_factor == 1.2


def test_invalid_inputs_raise(performance, performance_point):
    """Non-positive constants and arguments raise ValueError (negative controls)."""
    for kwargs in (
        {"k_takeoff": 0.0, "k_landing": K_LANDING},
        {"k_takeoff": K_TAKEOFF, "k_landing": -1.0},
        {"k_takeoff": math.nan, "k_landing": K_LANDING},
    ):
        with pytest.raises(ValueError):
            PerformanceDiscipline(**kwargs)
    with pytest.raises(ValueError):
        takeoff_field_length_m(MTOW_KG, AREA_M2, 2.0, 2.4e5, K_TAKEOFF, density_ratio=0.0)
    with pytest.raises(ValueError):
        landing_field_length_m(MLW_KG, 0.0, 2.7, K_LANDING)
    with pytest.raises(ValueError):
        thrust_ceiling_ratio(5.0e4, TOC_WEIGHT_KG, TOC_LIFT_TO_DRAG, 0.0)
    with pytest.raises(ValueError):
        buffet_margin_ratio(CL_BUFFET, 0.0)
    with pytest.raises(ValueError):
        stall_speed_mps(MTOW_KG, AREA_M2, -2.0)
    # A climb C_L below 1.1 is outside the Scholz polar: the discipline does not clip it.
    with pytest.raises(ValueError):
        performance.evaluate({**performance_point, "cl_approach_climb": 1.0})
    with pytest.raises(ValueError):
        performance.evaluate({**performance_point, "fuel_capacity_kg": 0.0})
