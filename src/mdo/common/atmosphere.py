"""International Standard Atmosphere from sea level to 20 km.

Two layers of the U.S. Standard Atmosphere 1976 (NOAA/NASA/USAF, 1976, Table 4 layer constants;
identical to ISO 2533 below 20 km): the troposphere with a constant lapse rate and the lower
stratosphere at constant temperature. Altitude is **geopotential**: the layers are defined on it,
and the difference to geometric altitude (about 19 m at 11 km) is far below every tolerance of
the project.

Examples
--------
>>> isa(0.0).temperature_K
288.15
"""

from functools import lru_cache
from typing import NamedTuple

import numpy as np

from mdo.common.constants import G0_M_S2, GAMMA_AIR, R_AIR_J_KGK

# Layer constants, U.S. Standard Atmosphere 1976, Table 4 (geopotential altitude).
T_SEA_LEVEL_K: float = 288.15  # US76 sea-level temperature
P_SEA_LEVEL_PA: float = 101325.0  # US76 sea-level pressure
LAPSE_RATE_K_M: float = 0.0065  # US76 troposphere lapse rate, -dT/dh
H_TROPOPAUSE_M: float = 11000.0  # US76 base of the first isothermal layer
T_TROPOPAUSE_K: float = 216.65  # US76 temperature of the layer 11-20 km
H_MAX_M: float = 20000.0  # US76 top of the isothermal layer; upper limit of this model

# Sutherland's law constants, U.S. Standard Atmosphere 1976, eq. 51.
SUTHERLAND_BETA_KG_MSK05: float = 1.458e-6  # US76 eq. 51, kg/(m s K**0.5)
SUTHERLAND_S_K: float = 110.4  # US76 eq. 51, K


def dynamic_viscosity_pa_s(temperature_K: float) -> float:
    """Dynamic viscosity of air by Sutherland's law (U.S. Standard Atmosphere 1976, eq. 51).

    ``mu = beta T**1.5 / (T + S)``, with ``beta`` = :data:`SUTHERLAND_BETA_KG_MSK05` and
    ``S`` = :data:`SUTHERLAND_S_K`.

    Parameters
    ----------
    temperature_K : float
        Static temperature in kelvin.

    Returns
    -------
    float
        Dynamic viscosity in Pa s.

    Raises
    ------
    ValueError
        If the temperature is not finite or not positive.

    Examples
    --------
    >>> round(dynamic_viscosity_pa_s(288.15) * 1e5, 4)
    1.7894
    """
    t_k = float(temperature_K)
    if not (np.isfinite(t_k) and t_k > 0.0):
        raise ValueError(f"temperature_K must be positive and finite, got {temperature_K!r}")
    return SUTHERLAND_BETA_KG_MSK05 * t_k**1.5 / (t_k + SUTHERLAND_S_K)


class IsaState(NamedTuple):
    """ISA state at one or several altitudes, in SI.

    Fields: ``temperature_K`` (K), ``pressure_Pa`` (Pa), ``density_kg_m3`` (kg/m³) and
    ``speed_of_sound_m_s`` (m/s). Each is a float for a scalar altitude and an array of the
    altitude's shape for an array altitude.
    """

    temperature_K: float | np.ndarray
    pressure_Pa: float | np.ndarray
    density_kg_m3: float | np.ndarray
    speed_of_sound_m_s: float | np.ndarray


def _troposphere_pressure_pa(t_k: float | np.ndarray) -> float | np.ndarray:
    """Pressure in the troposphere from its temperature (US76, hydrostatic with constant lapse)."""
    exponent = G0_M_S2 / (LAPSE_RATE_K_M * R_AIR_J_KGK)
    return P_SEA_LEVEL_PA * (t_k / T_SEA_LEVEL_K) ** exponent


def isa(h_m: float | np.ndarray) -> IsaState:
    """Return the ISA state at geopotential altitude ``h_m``.

    Troposphere (h <= 11 km): ``T = T0 - L h``, ``p = p0 (T/T0)**(g0/(L R))``. Lower stratosphere
    (11 km < h <= 20 km): ``T = 216.65 K``, ``p = p11 exp(-g0 (h - 11000)/(R T))``, with ``p11``
    the troposphere pressure at 11 km, so pressure is continuous. Then ``rho = p/(R T)`` and
    ``a = sqrt(gamma R T)`` (U.S. Standard Atmosphere 1976, eqs. 23, 33a and 33b; TUM
    formulary).

    Parameters
    ----------
    h_m : float or numpy.ndarray
        Geopotential altitude in metres, every value in ``[0, H_MAX_M]``.

    Returns
    -------
    IsaState
        Temperature, pressure, density and speed of sound. A scalar altitude gives floats; an
        array gives arrays of the same shape.

    Raises
    ------
    ValueError
        If any altitude is not finite or lies outside ``[0, H_MAX_M]``.

    Notes
    -----
    The states of the last float altitudes are kept in memory: the engine cycle asks for the same
    altitude at every fan pressure ratio it tries.

    Examples
    --------
    >>> round(isa(11000.0).pressure_Pa)
    22632
    """
    if isinstance(h_m, float):
        return _isa_float(h_m)
    return _isa_state(h_m)


@lru_cache(maxsize=4096)
def _isa_float(h_m: float) -> IsaState:
    """Return :func:`_isa_state` of a float altitude and keep it (floats only: immutable)."""
    return _isa_state(h_m)


def _isa_state(h_m: float | np.ndarray) -> IsaState:
    """Compute :func:`isa`, without the cache."""
    is_scalar = not isinstance(h_m, np.ndarray) and np.ndim(h_m) == 0
    h = np.asarray(h_m, dtype=float)
    if not np.all(np.isfinite(h)) or np.any(h < 0.0) or np.any(h > H_MAX_M):
        raise ValueError(f"isa: altitude must be finite and within [0, {H_MAX_M}] m, got {h_m!r}")

    in_troposphere = h <= H_TROPOPAUSE_M
    t_trop_k = T_SEA_LEVEL_K - LAPSE_RATE_K_M * np.minimum(h, H_TROPOPAUSE_M)
    p_tropopause_pa = _troposphere_pressure_pa(T_SEA_LEVEL_K - LAPSE_RATE_K_M * H_TROPOPAUSE_M)
    dh_strat_m = np.maximum(h - H_TROPOPAUSE_M, 0.0)
    p_strat_pa = p_tropopause_pa * np.exp(-G0_M_S2 * dh_strat_m / (R_AIR_J_KGK * T_TROPOPAUSE_K))

    temperature_k = np.where(in_troposphere, t_trop_k, T_TROPOPAUSE_K)
    pressure_pa = np.where(in_troposphere, _troposphere_pressure_pa(t_trop_k), p_strat_pa)
    density_kg_m3 = pressure_pa / (R_AIR_J_KGK * temperature_k)
    speed_of_sound_m_s = np.sqrt(GAMMA_AIR * R_AIR_J_KGK * temperature_k)

    values = (temperature_k, pressure_pa, density_kg_m3, speed_of_sound_m_s)
    if is_scalar:
        return IsaState(*(float(v) for v in values))
    return IsaState(*values)
