"""Fan sizing by continuity (2.5-propulsion decisions 3 and 6; step spec #20 *Validation*).

The oracle of the hand calculation is the compressible mass-flow function
``m = A pt sqrt(gamma/(R Tt)) M (1 + (gamma-1)/2 M**2)**(-(gamma+1)/(2(gamma-1)))``
(TUM Flight Propulsion, lecture 6, corrected mass flow), an algebraic form different from the
static-state route of the code.
"""

import math

import pytest

from mdo.aircraft.propulsion.sizing import (
    corrected_core_flow_kg_s,
    corrected_flow_kg_s,
    fan_diameter_raw_m,
    fan_mass_flow_kg_s,
)
from mdo.common.atmosphere import isa
from mdo.common.constants import GAMMA_AIR, R_AIR_J_KGK

CONDITIONS = [(0.80, 10668.0), (0.25, 0.0), (0.78, 11887.2), (1e-4, 0.0)]


def _flow_function_kg_s(area_m2, tt_K, pt_Pa, mach):
    g = GAMMA_AIR
    return (
        area_m2
        * pt_Pa
        * math.sqrt(g / (R_AIR_J_KGK * tt_K))
        * mach
        * (1.0 + 0.5 * (g - 1.0) * mach**2) ** (-(g + 1.0) / (2.0 * (g - 1.0)))
    )


@pytest.mark.parametrize(("mach", "altitude_m"), CONDITIONS)
def test_inverse_round_trip(mach, altitude_m):
    """fan_mass_flow_kg_s inverts fan_diameter_raw_m to round-off (catches a lost factor)."""
    thrust_n, fs_m_s = 25043.49, 140.0
    for nu in (0.0, 0.30, 0.45):
        d_m = fan_diameter_raw_m(thrust_n, fs_m_s, mach, altitude_m, 0.62, nu, 0.99)
        m_kg_s = fan_mass_flow_kg_s(d_m, mach, altitude_m, 0.62, nu, 0.99)
        assert m_kg_s == pytest.approx(thrust_n / fs_m_s, rel=1e-12)


def test_continuity_hand_calculation():
    """FL350, M 0.80, M2 0.62, nu 0.30, recovery 0.99 against the mass-flow function.

    Tolerance 1e-12: both are exact algebra on the same ISA state (round-off only). A wrong
    exponent, a static/total mix-up or a missing (1 - nu**2) would differ by percent.
    """
    mach, altitude_m, m2, nu, rec = 0.80, 10668.0, 0.62, 0.30, 0.99
    state = isa(altitude_m)
    g = GAMMA_AIR
    tt_K = state.temperature_K * (1.0 + 0.5 * (g - 1.0) * mach**2)
    pt_Pa = rec * state.pressure_Pa * (1.0 + 0.5 * (g - 1.0) * mach**2) ** (g / (g - 1.0))
    mass_flow_kg_s = 25043.49 / 140.0
    flow_per_area = _flow_function_kg_s(1.0, tt_K, pt_Pa, m2)
    expected_d_m = math.sqrt(4.0 * mass_flow_kg_s / flow_per_area / (math.pi * (1.0 - nu**2)))
    d_m = fan_diameter_raw_m(25043.49, 140.0, mach, altitude_m, m2, nu, rec)
    assert d_m == pytest.approx(expected_d_m, rel=1e-12)
    # Plausibility of the size: a 5,630 lbf TOC engine has a fan of about 1.5-2 m.
    assert 1.4 < d_m < 2.0


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"thrust_n": 0.0}, "thrust_n"),
        ({"thrust_n": -1.0}, "thrust_n"),
        ({"thrust_n": math.nan}, "thrust_n"),
        ({"specific_thrust_m_s": 0.0}, "specific_thrust_m_s"),
        ({"specific_thrust_m_s": math.inf}, "specific_thrust_m_s"),
        ({"mach": 0.0}, "mach"),
        ({"mach": -0.5}, "mach"),
        ({"altitude_m": -1.0}, "altitude"),
        ({"altitude_m": 25000.0}, "altitude"),
        ({"fan_face_mach": 0.0}, "fan_face_mach"),
        ({"hub_tip_ratio": 1.0}, "hub_tip_ratio"),
        ({"hub_tip_ratio": -0.1}, "hub_tip_ratio"),
        ({"hub_tip_ratio": math.nan}, "hub_tip_ratio"),
        ({"inlet_recovery": 0.0}, "inlet_recovery"),
    ],
)
def test_invalid_inputs_raise(kwargs, match):
    """Every input outside its domain raises ValueError naming it."""
    args = {
        "thrust_n": 25000.0,
        "specific_thrust_m_s": 140.0,
        "mach": 0.8,
        "altitude_m": 10668.0,
        "fan_face_mach": 0.62,
        "hub_tip_ratio": 0.30,
        "inlet_recovery": 0.99,
    }
    fan_diameter_raw_m(**args)  # the valid point passes
    with pytest.raises(ValueError, match=match):
        fan_diameter_raw_m(**{**args, **kwargs})
    flow_args = {k: v for k, v in args.items() if k not in ("thrust_n", "specific_thrust_m_s")}
    flow_kwargs = {k: v for k, v in kwargs.items() if k in flow_args}
    if flow_kwargs:
        with pytest.raises(ValueError, match=match):
            fan_mass_flow_kg_s(1.8, **{**flow_args, **flow_kwargs})


def test_invalid_flow_inputs_raise():
    """Corrected flows reject non-positive flow, BPR and recovery, and negative Mach."""
    with pytest.raises(ValueError, match="fan_diameter_raw_m"):
        fan_mass_flow_kg_s(0.0, 0.8, 10668.0)
    with pytest.raises(ValueError, match="mass_flow_kg_s"):
        corrected_flow_kg_s(-1.0, 0.8, 10668.0)
    with pytest.raises(ValueError, match="mach"):
        corrected_flow_kg_s(100.0, -0.1, 0.0)
    with pytest.raises(ValueError, match="inlet_recovery"):
        corrected_flow_kg_s(100.0, 0.8, 0.0, inlet_recovery=0.0)
    with pytest.raises(ValueError, match="bpr"):
        corrected_core_flow_kg_s(25000.0, 140.0, 0.8, 10668.0, 0.0)


def test_corrected_flow_reference_condition():
    """Sea level static, recovery 1: the corrected flow is the flow itself (definition)."""
    assert corrected_flow_kg_s(350.0, 0.0, 0.0, inlet_recovery=1.0) == pytest.approx(
        350.0, rel=1e-12
    )
    # Recovery 0.99 lowers pt2 by 1 %: corrected flow rises by 1/0.99.
    assert corrected_flow_kg_s(350.0, 0.0, 0.0, inlet_recovery=0.99) == pytest.approx(
        350.0 / 0.99, rel=1e-12
    )
    # At FL350, M 0.80: m sqrt(theta)/delta with the hand totals.
    state = isa(10668.0)
    g = GAMMA_AIR
    ratio = 1.0 + 0.5 * (g - 1.0) * 0.8**2
    theta = state.temperature_K * ratio / 288.15
    delta = state.pressure_Pa * ratio ** (g / (g - 1.0)) / 101325.0
    assert corrected_flow_kg_s(150.0, 0.8, 10668.0, 1.0) == pytest.approx(
        150.0 * math.sqrt(theta) / delta, rel=1e-12
    )
    # Core flow: total corrected flow over (1 + BPR).
    core = corrected_core_flow_kg_s(25000.0, 125.0, 0.8, 10668.0, 11.0, 1.0)
    assert core == pytest.approx(200.0 * math.sqrt(theta) / delta / 12.0, rel=1e-12)
