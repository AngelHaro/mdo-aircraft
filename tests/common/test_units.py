"""Exact definitions of the unit conversion factors (international 1959 agreement, ICAO)."""

import math

import pytest

from mdo.common import units


def test_exact_definitions() -> None:
    """Defined values; a wrong digit or base unit (statute mile, US survey foot) fails."""
    assert units.M_PER_NM == 1852.0
    assert units.M_PER_FT == 0.3048
    assert units.M_PER_IN == 0.0254
    assert units.KG_PER_LB == 0.45359237
    # 1 lbf = 0.45359237 kg x 9.80665 m/s^2 = 4.4482216152605 N (exact product, 13 digits).
    assert pytest.approx(4.4482216152605, abs=1e-12) == units.N_PER_LBF
    # 1 kt = 1852 m / 3600 s = 0.514444... m/s; round-off tolerance only.
    assert pytest.approx(0.5144444444444444, rel=1e-15) == units.MPS_PER_KT
    assert pytest.approx(100.0 * 0.3048, rel=1e-15) == units.M_PER_FL
    assert pytest.approx(0.09290304, rel=1e-15) == units.M2_PER_FT2
    assert units.M3_PER_L == 1.0e-3
    assert units.KG_PER_T == 1000.0
    assert units.N_PER_DAN == 10.0
    assert units.N_PER_KN == 1000.0
    assert pytest.approx(math.pi, rel=1e-15) == 180.0 * units.RAD_PER_DEG
    assert units.S_PER_MIN == 60.0
    assert units.S_PER_H == 3600.0
