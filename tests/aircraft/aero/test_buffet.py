"""Buffet onset by the Bérard-Isikveren transfer of the A320 FCOM curve (step spec #73).

Expected values come from the *Validation* section of ``plans/73-buffet-onset.md``: the worked
example and the generic wing of Bérard and Isikveren, J. Aircraft 46(5) 2009, Tables 1-3, 7 and 8,
and the A320 trends computed in the design session (16 Dec 2026).
"""

import dataclasses
import math
from pathlib import Path

import numpy as np
import pytest
from scipy.optimize import brentq

from mdo.aircraft import geometry
from mdo.aircraft.aero import buffet
from mdo.aircraft.aero.buffet import (
    BuffetSeed,
    BuffetWing,
    alpha,
    buffet_cl,
    buffet_curve,
    fractional_factor,
    omega,
    sweep_tmax_rad,
)
from mdo.aircraft.aero.discipline import AeroDiscipline
from mdo.common.data import load

REFERENCE_DIR = Path(__file__).resolve().parents[3] / "config" / "reference"

# Paper worked example (Tables 1-3): seed and target wings.
PAPER_SEED = BuffetWing(math.radians(33.1), 6.81, 0.328, 0.105, 0.0110, 0.370)
PAPER_TARGET = BuffetWing(math.radians(27.0), 9.00, 0.250, 0.130, 0.0150, 0.400)
# Generic reference wing (Table 8) and its 3-D 1.0 g buffet curve (Table 7); test data only.
GENERIC_WING = BuffetWing(math.radians(26.14), 7.889, 0.2698, 0.1101, 0.0115, 0.3763)
GENERIC_MACH = tuple(round(0.31 + 0.02 * k, 2) for k in range(27))
GENERIC_CL = (
    1.2178, 1.1953, 1.1733, 1.1520, 1.1313, 1.1112, 1.0912, 1.0717, 1.0529, 1.0346, 1.0166,
    0.9993, 0.9826, 0.9664, 0.9501, 0.9333, 0.9160, 0.8997, 0.8841, 0.8671, 0.8486, 0.8287,
    0.8050, 0.7722, 0.7224, 0.6541, 0.5750,
)  # fmt: skip
A320_POINT = {
    "wing_area_m2": 122.4,
    "aspect_ratio": 9.4,
    "sweep_c4_rad": 0.43575,
    "thickness_mean": 0.119,
    "fan_diameter_m": 1.73482,
    "mach_cruise": 0.78,
    "altitude_cruise_m": 10668.0,
    "cl_cruise": 0.5,
}


@pytest.fixture(scope="module")
def trees():
    return load(REFERENCE_DIR / "a320_design_data.yaml"), load(REFERENCE_DIR / "a320_identity.yaml")


@pytest.fixture(scope="module")
def seed(trees):
    return BuffetSeed.from_reference(*trees)


def test_paper_example_transformations():
    """L_tmax, 2-D tip t/c and camber, and fractional changes of the worked example.

    *Validation* values (paper Tables 1-3: 31.6/25.2 deg, 0.1233/0.1436, 0.01292/0.01658); 1e-4
    absolute covers their last digit. The 2-D section values come from the private helper of eqs.
    10-13, the only place they exist.
    """
    sweep0_deg, tc0, camber0 = buffet._section_2d(PAPER_SEED)
    sweep1_deg, tc1, camber1 = buffet._section_2d(PAPER_TARGET)
    assert math.degrees(sweep_tmax_rad(PAPER_SEED)) == pytest.approx(31.6424, abs=1e-4)
    assert sweep0_deg == pytest.approx(31.6424, abs=1e-4)
    assert sweep1_deg == pytest.approx(25.1513, abs=1e-4)
    assert (tc0, tc1) == pytest.approx((0.12334, 0.14362), abs=1e-4)
    assert (camber0, camber1) == pytest.approx((0.012921, 0.016571), abs=1e-4)
    changes = (sweep1_deg / sweep0_deg - 1.0, tc1 / tc0 - 1.0, camber1 / camber0 - 1.0)
    assert changes == pytest.approx((-0.20514, 0.16444, 0.28251), abs=1e-4)


def test_generic_wing_sweep_tmax(seed):
    """Table 8 planform gives L_tmax 24.415 deg (paper 24.42); A320 seed wing 23.7528 deg."""
    assert math.degrees(sweep_tmax_rad(GENERIC_WING)) == pytest.approx(24.415, abs=1e-3)
    assert math.degrees(sweep_tmax_rad(seed.wing)) == pytest.approx(23.7528, abs=1e-4)


def test_alpha_omega_thresholds():
    """The roots: alpha = 0 at M_2D 0.40002, omega = 0 at 0.67937 (paper 0.400, 0.679)."""
    assert brentq(alpha, 0.1, 1.0, xtol=1e-12) == pytest.approx(0.40002, abs=1e-5)
    assert brentq(omega, 0.1, 1.0, xtol=1e-12) == pytest.approx(0.67937, abs=1e-5)
    assert alpha(0.3) < 0.0 < alpha(0.5)
    assert omega(0.6) > 0.0 > omega(0.75)


def test_identity_returns_seed(trees, seed):
    """A target equal to the seed returns the seed points (Phi = 1, sweep transforms cancel)."""
    assert len(seed.mach) == 16
    assert seed.wing.tip_thickness_ratio == pytest.approx(0.1084, abs=1e-12)
    mach, cl_b = buffet_curve(seed, seed.wing)
    np.testing.assert_allclose(mach, seed.mach, rtol=0.0, atol=1e-12)
    np.testing.assert_allclose(cl_b, seed.cl_b, rtol=0.0, atol=1e-12)
    # The A320 trapezoid through from_wing is the same buffet wing.
    identity = trees[1]
    a320 = geometry.wing(
        122.4,
        identity.wing.aspect_ratio_nd,
        identity.wing.sweep_c4_rad,
        identity.wing.thickness_mean_nd,
        geometry.AirframeIdentity.from_reference(identity),
    )
    target = BuffetWing.from_wing(
        a320, identity.wing.thickness_tip_nd / identity.wing.thickness_mean_nd
    )
    assert buffet_cl(seed, target, 0.78) == pytest.approx(0.832, abs=1e-12)


@pytest.mark.parametrize(
    ("change", "expected_074", "expected_078", "mach_range"),
    [
        ({}, 0.888, 0.832, (0.52, 0.82)),
        ({"sweep_c4_rad": math.radians(3.0)}, 0.8865, 0.8634, (0.5333, 0.8410)),
        ({"sweep_c4_rad": math.radians(-3.0)}, 0.8746, 0.7666, (0.5088, 0.8023)),
        ({"tip_thickness_ratio": 0.109 * 0.1084 / 0.119 - 0.1084}, 0.8874, 0.8426, None),
        ({"aspect_ratio": 9.0 - 9.4}, 0.8879, 0.8312, None),
    ],
    ids=["seed", "sweep+3deg", "sweep-3deg", "tc0.109", "ar9.0"],
)
def test_sweep_and_thickness_trends(seed, change, expected_074, expected_078, mach_range):
    """*Validation* trends at the A320 point (1e-3 absolute, the design-session digits).

    More sweep raises the transonic C_LB, a thinner tip raises it, a lower AR lowers it a little.
    """
    target = dataclasses.replace(
        seed.wing, **{name: getattr(seed.wing, name) + delta for name, delta in change.items()}
    )
    assert buffet_cl(seed, target, 0.74) == pytest.approx(expected_074, abs=1e-3)
    assert buffet_cl(seed, target, 0.78) == pytest.approx(expected_078, abs=1e-3)
    mach, _ = buffet_curve(seed, target)
    assert np.all(np.diff(mach) > 0.0)
    if mach_range is not None:
        assert (mach[0], mach[-1]) == pytest.approx(mach_range, abs=1e-4)


def test_outside_range_raises(seed):
    """A Mach outside the transformed range raises instead of extrapolating."""
    with pytest.raises(ValueError, match="outside"):
        buffet_cl(seed, seed.wing, 0.85)
    with pytest.raises(ValueError, match="outside"):
        buffet_cl(seed, seed.wing, 0.50)
    less_swept = dataclasses.replace(seed.wing, sweep_c4_rad=seed.wing.sweep_c4_rad - 0.05236)
    with pytest.raises(ValueError, match="outside"):
        buffet_cl(seed, less_swept, 0.81)  # inside the seed range, outside the moved one
    assert buffet_cl(seed, seed.wing, 0.82) == pytest.approx(0.658, abs=1e-12)


def test_invalid_seed_raises(seed):
    """Negative controls of the seed checks and of the camber factor.

    An unswept, zero-thickness or zero-camber seed raises; a camber change alone changes C_LB
    (Phi_c != 1); a non-increasing seed Mach raises.
    """
    for change in ({"sweep_c4_rad": 0.0}, {"tip_thickness_ratio": 0.0}, {"tip_camber": 0.0}):
        bad = BuffetSeed(seed.mach, seed.cl_b, dataclasses.replace(seed.wing, **change))
        with pytest.raises(ValueError, match="positive"):
            buffet_cl(bad, seed.wing, 0.78)
    with pytest.raises(ValueError, match="positive"):
        fractional_factor(0.6, dataclasses.replace(seed.wing, sweep_c4_rad=0.0), seed.wing)
    doubled = dataclasses.replace(seed.wing, tip_camber=2.0 * seed.wing.tip_camber)
    assert fractional_factor(0.6, seed.wing, doubled) > 1.0
    assert abs(buffet_cl(seed, doubled, 0.78) - 0.832) > 1e-2
    with pytest.raises(ValueError, match="increasing"):
        BuffetSeed(seed.mach[::-1], seed.cl_b, seed.wing)
    with pytest.raises(ValueError, match="length"):
        BuffetSeed(seed.mach, seed.cl_b[:-1], seed.wing)


def test_generic_seed_error_reported(seed):
    """Generic seed (Tables 7-8) carried to the A320 wing, relative error against the chart.

    At M 0.52...0.82 (linear interpolation of the transformed generic curve). *Validation*
    errors in %; reported, not gated; 0.3 points absorbs their rounding. The generic seed
    predicts the chart 8-11 % low at M 0.74-0.82: why the A320 curve is the seed.
    """
    generic = BuffetSeed(GENERIC_MACH, GENERIC_CL, GENERIC_WING)
    mach, cl_b = buffet_curve(generic, seed.wing)
    error_pct = 100.0 * (np.interp(seed.mach, mach, cl_b) / np.asarray(seed.cl_b) - 1.0)
    expected_pct = [1.0, 1.8, 1.4, 0.9, 0.4, -0.2, -1.2, -2.1, -3.3, -5.0, -6.9, -8.4, -10.1]
    expected_pct += [-11.1, -10.8, -8.7]
    np.testing.assert_allclose(error_pct, expected_pct, rtol=0.0, atol=0.3)


def _cl_buffet(discipline: AeroDiscipline, **change: float) -> float:
    return float(discipline.evaluate({**A320_POINT, **change})["cl_buffet"])


def test_discipline_cl_buffet(trees, seed):
    """``cl_buffet`` of AeroDiscipline at the A320 point and its smoothness.

    Value: ``buffet_cl`` of the A320 trapezoid at M 0.78 (1e-12) and the chart 0.832 (1e-3).
    Smoothness: thickness has the 1e-5 plateau over 1e-3...1e-6 x ref. M 0.78 is a chart point,
    hence a PCHIP knot whose second derivative jumps: there central differences converge at first
    order (measured spread 1.1e-2 for Mach, 1.7e-3 for sweep over 1e-3...1e-6), so at the knot the
    test checks C¹ (forward and backward differences at 1e-6 x ref agree within 1e-4, a kink would
    differ by O(1)), and the 1e-5 plateau (1e-4...1e-6 x ref) off the knot at M 0.77.
    """
    discipline = AeroDiscipline("cfm56_5b4", REFERENCE_DIR, m_star=1.15)
    refs = {v.name: v.ref for v in discipline.inputs}
    assert {v.name: (v.unit, v.ref) for v in discipline.outputs}["cl_buffet"] == ("1", 0.9)
    identity = trees[1]
    a320 = geometry.wing(
        A320_POINT["wing_area_m2"],
        A320_POINT["aspect_ratio"],
        A320_POINT["sweep_c4_rad"],
        A320_POINT["thickness_mean"],
        geometry.AirframeIdentity.from_reference(identity),
    )
    target = BuffetWing.from_wing(
        a320, identity.wing.thickness_tip_nd / identity.wing.thickness_mean_nd
    )
    value = _cl_buffet(discipline)
    assert value == pytest.approx(buffet_cl(seed, target, 0.78), abs=1e-12)
    assert value == pytest.approx(0.832, abs=1e-3)

    def central(variable: str, steps: tuple[float, ...], **base: float) -> list[float]:
        point = {**A320_POINT, **base}
        out = []
        for step in steps:
            h = step * refs[variable]
            plus = _cl_buffet(discipline, **{**base, variable: point[variable] + h})
            minus = _cl_buffet(discipline, **{**base, variable: point[variable] - h})
            out.append((plus - minus) / (2.0 * h))
        return out

    def spread(values: list[float]) -> float:
        scale = max(abs(v) for v in values)
        assert scale > 0.0, values
        return (max(values) - min(values)) / scale

    assert spread(central("thickness_mean", (1e-3, 1e-4, 1e-5, 1e-6))) < 1e-5
    for variable in ("sweep_c4_rad", "mach_cruise"):
        h = 1e-6 * refs[variable]
        mid = _cl_buffet(discipline)
        forward = (_cl_buffet(discipline, **{variable: A320_POINT[variable] + h}) - mid) / h
        backward = (mid - _cl_buffet(discipline, **{variable: A320_POINT[variable] - h})) / h
        assert abs(forward - backward) / abs(forward) < 1e-4, (variable, forward, backward)
        off_knot = central(variable, (1e-4, 1e-5, 1e-6), mach_cruise=0.77)
        assert spread(off_knot) < 1e-5, (variable, off_knot)


def test_fractional_factor_limits_and_degrees():
    """Limit cases of eqs. 17a-17b and the degrees of Phi_L, by hand.

    With the 2-D tip t/c and camber kept equal (3-D values scaled by cos L1 / cos L0), only Phi_L
    acts: it is 1 at the alpha root M_2D 0.40002. With the sweep kept, a tip t/c change acts only
    through Phi_t/c: 1 at the omega root 0.67937. At M_2D 0.6 the paper sweeps (31.6424 ->
    25.1513 deg, dL -0.20514) give by hand alpha = -0.1024 + 0.6**2.4872 = 0.17828, weight
    316.424 / 317.424 = 0.99685, Phi_L = (1 - 0.99685 * 0.20514)**0.17828 = 0.96004; with L in
    radians the weight would be 0.8467 and Phi_L 0.9666, so 1e-4 catches the unit.
    """
    seed_wing = PAPER_SEED
    ratio = math.cos(sweep_tmax_rad(PAPER_TARGET)) / math.cos(sweep_tmax_rad(seed_wing))
    sweep_only = dataclasses.replace(
        PAPER_TARGET,
        tip_thickness_ratio=seed_wing.tip_thickness_ratio * ratio,
        tip_camber=seed_wing.tip_camber * ratio,
    )
    assert fractional_factor(0.40002, seed_wing, sweep_only) == pytest.approx(1.0, abs=1e-5)
    assert fractional_factor(0.6, seed_wing, sweep_only) == pytest.approx(0.96004, abs=1e-4)
    thicker = dataclasses.replace(seed_wing, tip_thickness_ratio=0.130)
    assert fractional_factor(0.67937, seed_wing, thicker) == pytest.approx(1.0, abs=1e-4)
    assert fractional_factor(0.75, seed_wing, thicker) < 1.0  # thicker tip buffets earlier
    assert fractional_factor(0.6, seed_wing, seed_wing) == 1.0
