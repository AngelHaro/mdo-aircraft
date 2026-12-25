"""Fan sizing by continuity at the fan face (SPECIFICATIONS §2.5; 2.5-propulsion decisions 2, 3, 6).

The total air flow ``m_dot_0 = F / (F_N/m_dot_0)`` passes the fan face at a fixed axial Mach number
and hub-to-tip ratio; the inlet is isentropic apart from its total-pressure recovery, so
``Tt2 = Tt0`` and ``pt2 = recovery pt0`` (TUM Flight Propulsion, lecture 6, corrected mass flow;
TUM Flight Propulsion ch. 3). Every quantity is SI.

Examples
--------
>>> d_m = fan_diameter_raw_m(25000.0, 150.0, 0.80, 10668.0)
>>> m_kg_s = fan_mass_flow_kg_s(d_m, 0.80, 10668.0)
>>> round(m_kg_s * 150.0)
25000
"""

import math

from mdo.common.atmosphere import P_SEA_LEVEL_PA, T_SEA_LEVEL_K, isa
from mdo.common.constants import GAMMA_AIR, R_AIR_J_KGK

# gamma/(gamma - 1): exponent of the isentropic p-T relation (TUM Flight Propulsion, lecture 3).
_GAMMA_EXP = GAMMA_AIR / (GAMMA_AIR - 1.0)


def _check_positive(name: str, value: float) -> None:
    if not (math.isfinite(value) and value > 0.0):
        raise ValueError(f"{name} must be finite and > 0, got {value!r}")


def _check_fan_face(fan_face_mach: float, hub_tip_ratio: float, inlet_recovery: float) -> None:
    _check_positive("fan_face_mach", fan_face_mach)
    _check_positive("inlet_recovery", inlet_recovery)
    if not (math.isfinite(hub_tip_ratio) and 0.0 <= hub_tip_ratio < 1.0):
        raise ValueError(f"hub_tip_ratio must be in [0, 1), got {hub_tip_ratio!r}")


def _total_conditions(
    mach: float, altitude_m: float, inlet_recovery: float, static_allowed: bool = False
) -> tuple[float, float]:
    """``(Tt2 [K], pt2 [Pa])`` at the fan face: ``Tt2 = Tt0``, ``pt2 = recovery pt0``.

    ``Tt0 = T0 (1 + (gamma-1)/2 M**2)``, ``pt0 = p0 (Tt0/T0)**(gamma/(gamma-1))`` (TUM Flight
    Propulsion, lecture 3, total quantities). Raises ValueError for a non-positive Mach number
    (zero accepted when ``static_allowed``) or an altitude outside
    :func:`mdo.common.atmosphere.isa`.
    """
    if not (static_allowed and mach == 0.0):
        _check_positive("mach", mach)
    _check_positive("inlet_recovery", inlet_recovery)
    state = isa(altitude_m)
    t0_K = state.temperature_K
    tt0_K = t0_K * (1.0 + 0.5 * (GAMMA_AIR - 1.0) * mach**2)
    pt0_Pa = state.pressure_Pa * (tt0_K / t0_K) ** _GAMMA_EXP
    return tt0_K, inlet_recovery * pt0_Pa


def _flow_per_annulus_area_kg_s_m2(
    mach: float, altitude_m: float, fan_face_mach: float, inlet_recovery: float
) -> float:
    """``rho2 M2 a2`` at the fan face: static ``T2``, ``p2`` at ``fan_face_mach``, from totals."""
    tt2_K, pt2_Pa = _total_conditions(mach, altitude_m, inlet_recovery)
    t2_K = tt2_K / (1.0 + 0.5 * (GAMMA_AIR - 1.0) * fan_face_mach**2)
    p2_Pa = pt2_Pa * (t2_K / tt2_K) ** _GAMMA_EXP
    rho2_kg_m3 = p2_Pa / (R_AIR_J_KGK * t2_K)
    a2_m_s = math.sqrt(GAMMA_AIR * R_AIR_J_KGK * t2_K)
    return rho2_kg_m3 * fan_face_mach * a2_m_s


def fan_diameter_raw_m(
    thrust_n: float,
    specific_thrust_m_s: float,
    mach: float,
    altitude_m: float,
    fan_face_mach: float = 0.62,
    hub_tip_ratio: float = 0.30,
    inlet_recovery: float = 0.99,
) -> float:
    """Fan diameter before the factor ``k_D`` (2.5-propulsion decision 3).

    ``m_dot_0 = thrust_n / specific_thrust_m_s``; ``A2 = m_dot_0 / (rho2 M2 a2)`` with the static
    state at ``fan_face_mach``; ``D = sqrt(4 A2 / (pi (1 - nu**2)))`` (continuity).

    Parameters
    ----------
    thrust_n : float
        Net thrust of one engine, N, > 0.
    specific_thrust_m_s : float
        Net thrust per unit of total air flow, m/s, > 0.
    mach, altitude_m : float
        Flight condition: Mach number > 0, geopotential altitude within the ISA domain.
    fan_face_mach : float
        Axial Mach number at the fan face, > 0.
    hub_tip_ratio : float
        Hub-to-tip radius ratio ``nu``, in [0, 1).
    inlet_recovery : float
        Inlet total-pressure recovery, > 0.

    Returns
    -------
    float
        Raw fan tip diameter in m.

    Raises
    ------
    ValueError
        For a non-finite or non-positive input, ``hub_tip_ratio`` outside [0, 1) or an altitude
        outside the ISA domain.
    """
    _check_positive("thrust_n", thrust_n)
    _check_positive("specific_thrust_m_s", specific_thrust_m_s)
    _check_fan_face(fan_face_mach, hub_tip_ratio, inlet_recovery)
    mass_flow_kg_s = thrust_n / specific_thrust_m_s
    area_m2 = mass_flow_kg_s / _flow_per_annulus_area_kg_s_m2(
        mach, altitude_m, fan_face_mach, inlet_recovery
    )
    return math.sqrt(4.0 * area_m2 / (math.pi * (1.0 - hub_tip_ratio**2)))


def fan_mass_flow_kg_s(
    fan_diameter_raw_m: float,
    mach: float,
    altitude_m: float,
    fan_face_mach: float = 0.62,
    hub_tip_ratio: float = 0.30,
    inlet_recovery: float = 0.99,
) -> float:
    """Total air flow through a fan of raw diameter ``fan_diameter_raw_m``, kg/s.

    Exact inverse of :func:`fan_diameter_raw_m`: ``m_dot = rho2 M2 a2 pi D**2 (1 - nu**2) / 4``.

    Raises
    ------
    ValueError
        As :func:`fan_diameter_raw_m`.
    """
    _check_positive("fan_diameter_raw_m", fan_diameter_raw_m)
    _check_fan_face(fan_face_mach, hub_tip_ratio, inlet_recovery)
    area_m2 = 0.25 * math.pi * fan_diameter_raw_m**2 * (1.0 - hub_tip_ratio**2)
    return area_m2 * _flow_per_annulus_area_kg_s_m2(mach, altitude_m, fan_face_mach, inlet_recovery)


def corrected_flow_kg_s(
    mass_flow_kg_s: float, mach: float, altitude_m: float, inlet_recovery: float = 0.99
) -> float:
    """Mass flow corrected to sea-level standard conditions at the fan face, kg/s.

    ``m_dot sqrt(Tt2 / 288.15 K) / (pt2 / 101325 Pa)`` with ``Tt2 = Tt0``,
    ``pt2 = inlet_recovery pt0`` (TUM Flight Propulsion, lecture 6, corrected mass flow).
    ``mach = 0`` (static) is accepted.

    Raises
    ------
    ValueError
        For a non-finite or non-positive input or an altitude outside the ISA domain.
    """
    _check_positive("mass_flow_kg_s", mass_flow_kg_s)
    tt2_K, pt2_Pa = _total_conditions(mach, altitude_m, inlet_recovery, static_allowed=True)
    return mass_flow_kg_s * math.sqrt(tt2_K / T_SEA_LEVEL_K) / (pt2_Pa / P_SEA_LEVEL_PA)


def corrected_core_flow_kg_s(
    thrust_n: float,
    specific_thrust_m_s: float,
    mach: float,
    altitude_m: float,
    bpr: float,
    inlet_recovery: float = 0.99,
) -> float:
    """Corrected core flow ``corrected_flow_kg_s(thrust_n / specific_thrust_m_s) / (1 + bpr)``.

    The flow of Drela's weight law (2.5-propulsion decision 6).

    Raises
    ------
    ValueError
        For a non-finite or non-positive input or an altitude outside the ISA domain.
    """
    _check_positive("thrust_n", thrust_n)
    _check_positive("specific_thrust_m_s", specific_thrust_m_s)
    _check_positive("bpr", bpr)
    total_kg_s = corrected_flow_kg_s(
        thrust_n / specific_thrust_m_s, mach, altitude_m, inlet_recovery
    )
    return total_kg_s / (1.0 + bpr)
