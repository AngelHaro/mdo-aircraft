"""Performance against the hand values of step spec #26 *Validation* (SPECIFICATIONS §2.8).

A320 ceo point: identity wing, CFM56-5B4 at 68.3 in, k_cd0 1, M* 1.15; MTOW 78 000 kg, MLW
66 000 kg, ``thrust_v2_n`` 97 731.66 N, ``thrust_takeoff_static_n`` 120 100 N,
``thrust_max_climb_cruise_n`` 25 041.15 N. Hand values: independent script, design session of
17 Dec 2026; tolerance 1e-5 relative unless stated. Values printed to six decimals (0.023188,
0.026618, 0.017374, 0.035247) carry up to 2.9e-5 relative rounding, so they are checked to 1e-6
absolute.
"""

import math
from pathlib import Path

import pytest

from mdo.aircraft.aero.discipline import AeroDiscipline
from mdo.aircraft.aero.highlift import approach_speed_mps
from mdo.aircraft.geometry import wing
from mdo.aircraft.performance import (
    APPROACH_CLIMB_FACTOR,
    V2_FACTOR_MIN,
    SpeedsDiscipline,
    climb_gradient,
    low_speed_drag_coefficient,
    stall_speed_mps,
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
