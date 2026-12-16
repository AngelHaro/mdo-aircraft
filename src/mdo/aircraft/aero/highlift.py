"""Maximum lift coefficients of the A320 high-lift configurations (SPECIFICATIONS §2.6).

Method of the course notes (UPM *Aeronaves de Ala Fija*, AAF, tema 13, slides 23-24): the clean
value scales with cos L_c4 (the AAF table normalises C_L,max by cos L), and each device adds
``0.92 cos L_c4 (S_fw/S) Delta c_l,max``. The chord ratio c'/c, the Fowler motion and the
deflection effect of the A320 devices are not public, so one lumped factor K per configuration is
calibrated on the A320 1-g stall speeds VS1g (step spec #22, Decisions).
"""

import math
from dataclasses import dataclass
from typing import Any, Literal, get_args

from mdo.aircraft.geometry import AirframeIdentity, WingGeometry, wing, wing_strip_area_m2
from mdo.common.atmosphere import isa
from mdo.common.constants import G0_M_S2

HighLiftConfig = Literal["1", "1+F", "2", "3", "FULL"]
WING_TRANSFER: float = 0.92  # AAF tema 13 slide 23
DELTA_CL_FOWLER: float = 1.3  # AAF tema 13 slide 24, times c'/c (c'/c = 1, step spec #22)
DELTA_CL_SLAT: float = 0.4  # AAF tema 13 slide 24, times c'/c (c'/c = 1, step spec #22)
APPROACH_FACTOR: float = 1.23  # V_REF = 1.23 V_SR, CS 25.125

# Configuration -> key of a320_design_data.yaml stall_speeds (step spec #22, Data contracts).
_VS1G_KEYS: dict[str, str] = {
    "1": "vs1g_conf_1_mps",
    "1+F": "vs1g_conf_1f_mps",
    "2": "vs1g_conf_2_mps",
    "3": "vs1g_conf_3_mps",
    "FULL": "vs1g_conf_full_mps",
}
_SLAT_ONLY: frozenset[str] = frozenset({"1"})


def _check_config(config: str) -> None:
    if config not in get_args(HighLiftConfig):
        raise ValueError(f"config must be one of {get_args(HighLiftConfig)}, got {config!r}")


@dataclass(frozen=True)
class HighLiftModel:
    """Calibrated maximum-lift model."""

    clean_over_cos: float  # (C_L,max,clean / cos L_c4) of the A320 reference wing
    factors: dict[str, float]  # lumped factor K per HighLiftConfig
    flap_span_ratio: float  # jenkinson.high_lift.flap_span_ratio_nd
    fuselage_width_m: float


def flapped_area_ratios(
    wing: WingGeometry, fuselage_width_m: float, flap_span_ratio: float
) -> tuple[float, float]:
    """Flapped-area ratios ``(S_fw,flap / S, S_fw,slat / S)``.

    Flaps from ``y = d_F/2`` to ``flap_span_ratio b/2``; slats from ``y = d_F/2`` to ``b/2``
    (:func:`mdo.aircraft.geometry.wing_strip_area_m2`).

    Parameters
    ----------
    wing : WingGeometry
    fuselage_width_m : float
    flap_span_ratio : float
        Outer flap station as a fraction of the semi-span from the centreline.

    Returns
    -------
    tuple[float, float]
    """
    y_side_m = fuselage_width_m / 2.0
    half_span_m = wing.span_m / 2.0
    flap_m2 = wing_strip_area_m2(wing, y_side_m, flap_span_ratio * half_span_m)
    slat_m2 = wing_strip_area_m2(wing, y_side_m, half_span_m)
    return flap_m2 / wing.area_m2, slat_m2 / wing.area_m2


def lift_increment_unit(
    wing: WingGeometry, fuselage_width_m: float, flap_span_ratio: float, config: str
) -> float:
    """Lift increment of ``config`` per unit lumped factor (AAF tema 13, slides 23-24).

    ``0.92 cos L_c4 [S_fw,flap/S 1.3 + S_fw,slat/S 0.4]`` for 1+F, 2, 3, FULL; slat term only for
    "1".

    Parameters
    ----------
    wing : WingGeometry
    fuselage_width_m : float
    flap_span_ratio : float
    config : {"1", "1+F", "2", "3", "FULL"}

    Returns
    -------
    float

    Raises
    ------
    ValueError
        Unknown ``config``.
    """
    _check_config(config)
    flap_ratio, slat_ratio = flapped_area_ratios(wing, fuselage_width_m, flap_span_ratio)
    sections = slat_ratio * DELTA_CL_SLAT
    if config not in _SLAT_ONLY:
        sections += flap_ratio * DELTA_CL_FOWLER
    return WING_TRANSFER * math.cos(wing.sweep_c4_rad) * sections


def _rho0_kg_m3() -> float:
    return float(isa(0.0).density_kg_m3)


def stall_lift_coefficient(vs1g_mps: float, weight_kg: float, area_m2: float) -> float:
    """Lift coefficient at the 1-g stall speed, ``2 W g0 / (rho0 S V**2)``.

    VS1g is a calibrated airspeed, so the density is ISA sea level.

    Parameters
    ----------
    vs1g_mps : float
        VS1g, CAS.
    weight_kg : float
    area_m2 : float

    Returns
    -------
    float
    """
    return 2.0 * weight_kg * G0_M_S2 / (_rho0_kg_m3() * area_m2 * vs1g_mps**2)


def calibrate_high_lift(identity: Any, design_data: Any) -> HighLiftModel:
    """Calibrate the clean value and the lumped factors on the A320 VS1g stall speeds.

    On the A320 reference wing (``identity.wing``: area, AR, sweep, mean t/c; taper from the
    identity): ``clean_over_cos = C_L(VS1g clean)/cos L`` and
    ``K_config = (C_L(VS1g config) - C_L,clean) / lift_increment_unit(config)``.

    Parameters
    ----------
    identity : Any
        Loaded ``a320_identity.yaml``.
    design_data : Any
        Loaded ``a320_design_data.yaml`` (``stall_speeds``, ``jenkinson.high_lift``).

    Returns
    -------
    HighLiftModel
    """
    w = identity.wing
    reference = wing(
        w.area_m2,
        w.aspect_ratio_nd,
        w.sweep_c4_rad,
        w.thickness_mean_nd,
        AirframeIdentity.from_reference(identity),
    )
    fuselage_width_m = identity.class_a.fuselage.width_m
    flap_span_ratio = design_data.jenkinson.high_lift.flap_span_ratio_nd
    stall = design_data.stall_speeds

    def cl_at(key: str) -> float:
        return stall_lift_coefficient(getattr(stall, key), stall.weight_kg, reference.area_m2)

    cl_clean = cl_at("vs1g_clean_mps")
    factors = {
        config: (cl_at(key) - cl_clean)
        / lift_increment_unit(reference, fuselage_width_m, flap_span_ratio, config)
        for config, key in _VS1G_KEYS.items()
    }
    return HighLiftModel(
        clean_over_cos=cl_clean / math.cos(reference.sweep_c4_rad),
        factors=factors,
        flap_span_ratio=flap_span_ratio,
        fuselage_width_m=fuselage_width_m,
    )


def cl_max(model: HighLiftModel, wing: WingGeometry, config: str | None) -> float:
    """Maximum lift coefficient of ``wing`` in ``config``.

    ``None`` is clean: ``clean_over_cos cos L``; otherwise clean plus
    ``K_config lift_increment_unit(config)``.

    Parameters
    ----------
    model : HighLiftModel
    wing : WingGeometry
    config : {"1", "1+F", "2", "3", "FULL"} or None

    Returns
    -------
    float

    Raises
    ------
    ValueError
        Unknown ``config``.
    """
    clean = model.clean_over_cos * math.cos(wing.sweep_c4_rad)
    if config is None:
        return clean
    _check_config(config)
    unit = lift_increment_unit(wing, model.fuselage_width_m, model.flap_span_ratio, config)
    return clean + model.factors[config] * unit


def approach_speed_mps(
    model: HighLiftModel, wing: WingGeometry, weight_kg: float, config: str = "FULL"
) -> float:
    """Return the approach speed ``1.23 sqrt(2 W g0 / (rho0 S C_L,max))``, CAS (CS 25.125).

    Parameters
    ----------
    model : HighLiftModel
    wing : WingGeometry
    weight_kg : float
    config : {"1", "1+F", "2", "3", "FULL"}

    Returns
    -------
    float
    """
    cl = cl_max(model, wing, config)
    return APPROACH_FACTOR * math.sqrt(
        2.0 * weight_kg * G0_M_S2 / (_rho0_kg_m3() * wing.area_m2 * cl)
    )
