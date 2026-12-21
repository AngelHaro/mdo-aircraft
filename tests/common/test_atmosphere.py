"""ISA against the U.S. Standard Atmosphere 1976 tables (geopotential altitude)."""

import math

import numpy as np
import pytest

from mdo.common import atmosphere
from mdo.common.atmosphere import H_MAX_M, dynamic_viscosity_pa_s, isa

# U.S. Standard Atmosphere 1976 (NOAA/NASA/USAF), Table I, geopotential altitude:
# h (m), T (K), p (Pa), rho (kg/m^3), a (m/s).
US76_TABLE_I = [
    (0.0, 288.15, 101325.0, 1.2250, 340.29),
    (11000.0, 216.65, 22632.1, 0.36392, 295.07),
    (20000.0, 216.65, 5474.89, 0.088035, 295.07),
]
# The table is given to 5-6 significant digits and the project accepts 0.1 % (step spec, Done
# when). A wrong exponent, a missing stratosphere layer or a wrong gas constant is off by > 1 %.
REL_TOL_US76 = 1e-3


@pytest.mark.parametrize(("h_m", "t_k", "p_pa", "rho_kg_m3", "a_m_s"), US76_TABLE_I)
def test_us76_reference_points(
    h_m: float, t_k: float, p_pa: float, rho_kg_m3: float, a_m_s: float
) -> None:
    state = isa(h_m)
    assert state.temperature_K == pytest.approx(t_k, rel=REL_TOL_US76)
    assert state.pressure_Pa == pytest.approx(p_pa, rel=REL_TOL_US76)
    assert state.density_kg_m3 == pytest.approx(rho_kg_m3, rel=REL_TOL_US76)
    assert state.speed_of_sound_m_s == pytest.approx(a_m_s, rel=REL_TOL_US76)


def test_continuity_at_tropopause() -> None:
    """Both layers meet at 11 km: a jump would mean p_11 is not the troposphere value there."""
    eps_m = 1e-6
    below, at, above = isa(11000.0 - eps_m), isa(11000.0), isa(11000.0 + eps_m)
    for field in range(4):
        # Over 1e-6 m every quantity changes by < 1e-9 relative (dp/dh / p ~ 1.6e-4 per m).
        assert below[field] == pytest.approx(at[field], rel=1e-9)
        assert above[field] == pytest.approx(at[field], rel=1e-9)


def test_array_and_scalar_types() -> None:
    scalar = isa(5000.0)
    assert all(isinstance(value, float) for value in scalar)
    assert isinstance(isa(0).temperature_K, float)  # an int altitude is a scalar too

    h_m = np.array([[0.0, 5000.0, 11000.0], [15000.0, 19000.0, H_MAX_M]])
    state = isa(h_m)
    for value in state:
        assert isinstance(value, np.ndarray)
        assert value.shape == h_m.shape
    # Element-wise results equal the scalar calls (no mixing of layers across elements).
    for index in np.ndindex(h_m.shape):
        point = isa(float(h_m[index]))
        for field in range(4):
            assert state[field][index] == pytest.approx(point[field], rel=1e-14)
    # Isothermal layer: T constant and p decays exponentially (US76 eq. 33b), hand computed.
    assert state.temperature_K[1, 1] == 216.65
    ratio = state.pressure_Pa[1, 1] / state.pressure_Pa[1, 0]
    assert ratio == pytest.approx(math.exp(-9.80665 * 4000.0 / (287.05287 * 216.65)), rel=1e-12)


@pytest.mark.parametrize(
    "h_m",
    [-1.0, 20000.001, math.nan, math.inf, np.array([0.0, 1000.0, -0.5]), np.array([0.0, np.nan])],
)
def test_out_of_range_raises(h_m: float | np.ndarray) -> None:
    with pytest.raises(ValueError, match="altitude"):
        isa(h_m)


def test_sutherland_viscosity() -> None:
    """US76 eq. 51: sea level 1.7894e-5 Pa s (US76 Table I); cruise point of step spec #22."""
    assert dynamic_viscosity_pa_s(288.15) == pytest.approx(1.7894e-5, rel=1e-4)
    t_cruise_k = isa(10668.0).temperature_K
    assert t_cruise_k == pytest.approx(218.808, rel=1e-6)
    assert dynamic_viscosity_pa_s(t_cruise_k) == pytest.approx(1.43345e-5, rel=2e-3)
    assert dynamic_viscosity_pa_s(300.0) > dynamic_viscosity_pa_s(200.0)  # gas: grows with T
    for bad in (0.0, -10.0, math.nan, math.inf):
        with pytest.raises(ValueError, match="temperature_K"):
            dynamic_viscosity_pa_s(bad)


def test_cached_state_is_exact() -> None:
    """The state from memory equals the uncached computation bit for bit, first call or not."""
    atmosphere._isa_float.cache_clear()
    for h_m in (0.0, 457.2, 10668.0, 11000.0, 11887.2, H_MAX_M):
        direct = atmosphere._isa_state(h_m)
        assert isa(h_m) == direct
        assert isa(h_m) == direct
    assert atmosphere._isa_float.cache_info().hits == 6
    # A neighbouring float is another altitude, not the stored one.
    assert isa(math.nextafter(10668.0, 0.0)) == atmosphere._isa_state(math.nextafter(10668.0, 0.0))
    assert atmosphere._isa_float.cache_info().misses == 7
