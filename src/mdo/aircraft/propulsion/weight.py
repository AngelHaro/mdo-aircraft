"""Engine, nacelle and pylon weights from Drela's historical model (2.5-propulsion decision 6).

Source: M. Drela, *Turbofan weight model from historical data*, TASOPT 2.16 documentation,
11 Nov 2016: eq. 1 with the frozen constants of Table 2 (bare engine), eq. 31 (accessories),
eqs. 21-30 (nacelle) and eq. 32 (pylon). The law is written in pounds, feet and inches; those units
live only inside this module, converted through :mod:`mdo.common.units`. Inputs and outputs are SI.

Examples
--------
>>> round(pylon_weight_drela_kg(2454.8, 189.798), 3)
264.46
"""

import math

from mdo.common.units import KG_PER_LB, M_PER_FT, M_PER_IN

# Drela 2016, eq. 1 and Table 2: W_bare = (m_core/100 lb/s) [a + b (OPR/30)**e_b + c (BPR/5)**e_c].
DRELA_BARE_A_LB: float = 1684.5
DRELA_BARE_B_LB: float = 17.7
DRELA_BARE_C_LB: float = 1662.2
DRELA_OPR_EXPONENT: float = 1.0
DRELA_BPR_EXPONENT: float = 1.2
DRELA_CORE_FLOW_REF_LB_S: float = 100.0
DRELA_OPR_REF: float = 30.0
DRELA_BPR_REF: float = 5.0
DRELA_F_ADD: float = 0.10  # eq. 31: accessories, fraction of the bare weight

# Drela 2016, eqs. 21-30: nacelle areas and areal densities.
DRELA_NACELLE_AREA_RATIO: float = 12.0  # r_S: S_nace = r_S (d_fan/2)**2
DRELA_F_INLET: float = 0.4  # fraction of S_nace that is inlet
DRELA_F_FAN: float = 0.2  # fan cowl
DRELA_F_EXIT: float = 0.4  # exhaust / thrust reverser
DRELA_CORE_AREA_RATIO: float = 12.0  # r_core: A_core = r_core (d_LPC/2)**2
DRELA_INLET_DENSITY_LB_FT2: float = 2.5  # + 0.0238 d_fan[in]
DRELA_INLET_DENSITY_SLOPE_LB_FT2_IN: float = 0.0238
DRELA_FAN_COWL_DENSITY_LB_FT2: float = 1.9
DRELA_EXIT_DENSITY_LB_FT2: float = 2.5  # + 0.0363 d_fan[in]
DRELA_EXIT_DENSITY_SLOPE_LB_FT2_IN: float = 0.0363
DRELA_CORE_COWL_DENSITY_LB_FT2: float = 1.9

DRELA_F_PYLON: float = 0.10  # eq. 32: pylon, fraction of engine plus nacelle


def _check_positive(name: str, value: float) -> None:
    if not (math.isfinite(value) and value > 0.0):
        raise ValueError(f"{name} must be finite and > 0, got {value!r}")


def engine_weight_drela_kg(
    core_corrected_flow_kg_s: float, opr: float, bpr: float, tech_factor: float = 1.0
) -> float:
    """Installed-ready engine weight ``tech_factor (1 + f_add) W_bare`` (Drela 2016, eqs. 1, 31).

    ``W_bare [lb] = (m_core / 100 lb/s) [1684.5 + 17.7 (OPR/30) + 1662.2 (BPR/5)**1.2]``.

    Parameters
    ----------
    core_corrected_flow_kg_s : float
        Core mass flow corrected to sea-level standard conditions, kg/s, > 0.
    opr, bpr : float
        Overall pressure ratio and bypass ratio, > 0.
    tech_factor : float
        Technology factor ``k_W``, > 0.

    Returns
    -------
    float
        Engine weight in kg.

    Raises
    ------
    ValueError
        For a non-finite or non-positive input.
    """
    _check_positive("core_corrected_flow_kg_s", core_corrected_flow_kg_s)
    _check_positive("opr", opr)
    _check_positive("bpr", bpr)
    _check_positive("tech_factor", tech_factor)
    core_lb_s = core_corrected_flow_kg_s / KG_PER_LB
    bare_lb = (core_lb_s / DRELA_CORE_FLOW_REF_LB_S) * (
        DRELA_BARE_A_LB
        + DRELA_BARE_B_LB * (opr / DRELA_OPR_REF) ** DRELA_OPR_EXPONENT
        + DRELA_BARE_C_LB * (bpr / DRELA_BPR_REF) ** DRELA_BPR_EXPONENT
    )
    return tech_factor * (1.0 + DRELA_F_ADD) * bare_lb * KG_PER_LB


def nacelle_weight_drela_kg(fan_diameter_m: float, bpr: float) -> float:
    """Weight of one nacelle (Drela 2016, eqs. 21-30), kg.

    ``S_nace = r_S (d_fan/2)**2``; inlet, fan cowl and exit take the fractions 0.4, 0.2, 0.4 of it
    at areal densities ``2.5 + 0.0238 d_fan[in]``, ``1.9`` and ``2.5 + 0.0363 d_fan[in]`` lb/ft²;
    the core cowl ``A_core = r_core (d_LPC/2)**2`` at 1.9 lb/ft², with
    ``d_LPC = d_fan / sqrt(1 + bpr)`` (step spec #20: LPC face sized like the fan face).

    Parameters
    ----------
    fan_diameter_m : float
        Fan diameter, m, > 0.
    bpr : float
        Bypass ratio, > 0.

    Raises
    ------
    ValueError
        For a non-finite or non-positive input.
    """
    _check_positive("fan_diameter_m", fan_diameter_m)
    _check_positive("bpr", bpr)
    d_fan_ft = fan_diameter_m / M_PER_FT
    d_fan_in = fan_diameter_m / M_PER_IN
    d_lpc_ft = d_fan_ft / math.sqrt(1.0 + bpr)
    s_nace_ft2 = DRELA_NACELLE_AREA_RATIO * (0.5 * d_fan_ft) ** 2
    a_core_ft2 = DRELA_CORE_AREA_RATIO * (0.5 * d_lpc_ft) ** 2
    inlet_lb = (
        DRELA_F_INLET
        * s_nace_ft2
        * (DRELA_INLET_DENSITY_LB_FT2 + DRELA_INLET_DENSITY_SLOPE_LB_FT2_IN * d_fan_in)
    )
    fan_cowl_lb = DRELA_F_FAN * s_nace_ft2 * DRELA_FAN_COWL_DENSITY_LB_FT2
    exit_lb = (
        DRELA_F_EXIT
        * s_nace_ft2
        * (DRELA_EXIT_DENSITY_LB_FT2 + DRELA_EXIT_DENSITY_SLOPE_LB_FT2_IN * d_fan_in)
    )
    core_cowl_lb = a_core_ft2 * DRELA_CORE_COWL_DENSITY_LB_FT2
    return (inlet_lb + fan_cowl_lb + exit_lb + core_cowl_lb) * KG_PER_LB


def pylon_weight_drela_kg(engine_weight_kg: float, nacelle_weight_kg: float) -> float:
    """Pylon weight ``0.10 (engine + nacelle)`` (Drela 2016, eq. 32), kg.

    Raises
    ------
    ValueError
        For a non-finite or non-positive input.
    """
    _check_positive("engine_weight_kg", engine_weight_kg)
    _check_positive("nacelle_weight_kg", nacelle_weight_kg)
    return DRELA_F_PYLON * (engine_weight_kg + nacelle_weight_kg)
