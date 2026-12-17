"""One engine sized from its top-of-climb thrust (SPECIFICATIONS §2.5; step spec #20).

The chain: design-point cycle at top of climb (TOC) -> mass flow -> fan diameter (continuity,
times the factor ``k_D``) -> Drela weights -> cruise TSFC and the thrust available at the maximum
ratings. The three calibrated numbers (``k_D``, the take-off ``Delta Tt4`` and one ``k_W`` per
engine) are computed at run time from ``engines.yaml`` by :func:`calibrate_propulsion`, never
written as literals (2.5-propulsion decisions 4 and 7). Every ``design_point`` call here uses
``fpr_tol=FPR_TOL``: the specific thrust depends to first order on the FPR.
"""

import math
from dataclasses import dataclass
from typing import Any, get_args

from mdo.aircraft.geometry import EngineName
from mdo.aircraft.propulsion.cycle import CycleTechnology, design_point
from mdo.aircraft.propulsion.sizing import (
    corrected_core_flow_kg_s,
    corrected_flow_kg_s,
    fan_diameter_raw_m,
    fan_mass_flow_kg_s,
)
from mdo.aircraft.propulsion.weight import (
    engine_weight_drela_kg,
    nacelle_weight_drela_kg,
    pylon_weight_drela_kg,
)
from mdo.common.atmosphere import isa

FPR_TOL: float = 1e-10
"""FPR bracket of every ``design_point`` call of this module."""

STATIC_MACH: float = 1e-4
"""Mach number of the "static" take-off rating; ``cycle_point`` rejects ``mach = 0``."""

_TAKEOFF_TT4_BRACKET_K: tuple[float, float] = (0.0, 400.0)  # step spec #20, Delta Tt4 search
_TAKEOFF_TT4_TOL_K: float = 1e-9
_BASE_TECH = CycleTechnology()  # primer §3.4 base technology, default of the lapse ratio


def _check_name(name: str) -> None:
    if name not in get_args(EngineName):
        raise ValueError(f"engine must be one of {get_args(EngineName)}, got {name!r}")


@dataclass(frozen=True)
class EngineData:
    """Cycle, technology and published data of one reference engine, SI.

    ``tt4_climb_K`` is the cycle ``tt4_K`` of ``engines.yaml``: maximum-climb rating and cruise.
    ``fan_diameter_m`` (real diameter) serves calibration and reporting only.
    """

    name: EngineName
    opr: float
    tt4_climb_K: float
    tech: CycleTechnology
    fan_diameter_m: float
    certificate_weight_kg: float

    @classmethod
    def from_reference(cls, engines: Any, name: EngineName) -> "EngineData":
        """From the loaded ``engines.yaml`` (``<name>.cycle``, ``common_cycle``, weights).

        Parameters
        ----------
        engines : Any
            The tree returned by :func:`mdo.common.data.load` for ``engines.yaml``.
        name : {"cfm56_5b4", "leap_1a26"}

        Returns
        -------
        EngineData

        Raises
        ------
        ValueError
            ``name`` is not one of :data:`mdo.aircraft.geometry.EngineName`.
        """
        _check_name(name)
        data = getattr(engines, name)
        common = engines.common_cycle
        cycle = data.cycle
        tech = CycleTechnology(
            eta_is_fan=cycle.eta_is_fan_nd,
            eta_is_comp=cycle.eta_is_comp_nd,
            eta_is_turb=cycle.eta_is_turb_nd,
            pi_inlet=common.pi_inlet_nd,
            pi_burner=common.pi_burner_nd,
            eta_mech=common.eta_mech_nd,
            eta_burner=common.eta_burner_nd,
        )
        # Dry weight of the CFM56-5B (EASA TCDS E.003); LEAP-1A certificate weight with fluids.
        is_cfm = name == "cfm56_5b4"
        weight_kg = data.dry_weight_kg if is_cfm else data.certificate_weight.weight_kg
        return cls(
            name=name,
            opr=cycle.opr_nd,
            tt4_climb_K=cycle.tt4_K,
            tech=tech,
            fan_diameter_m=data.fan_diameter_m,
            certificate_weight_kg=weight_kg,
        )


@dataclass(frozen=True)
class SizingCondition:
    """Top-of-climb sizing condition and fan-face assumptions (2.5-propulsion decisions 1, 3)."""

    mach: float
    altitude_m: float
    fan_face_mach: float
    hub_tip_ratio: float
    inlet_recovery: float

    @classmethod
    def from_reference(cls, engines: Any) -> "SizingCondition":
        """From ``sizing`` and ``common_cycle.pi_inlet_nd`` of the loaded ``engines.yaml``."""
        sizing = engines.sizing
        return cls(
            mach=sizing.toc_mach_nd,
            altitude_m=sizing.toc_altitude_m,
            fan_face_mach=sizing.fan_face_mach_nd,
            hub_tip_ratio=sizing.hub_tip_ratio_nd,
            inlet_recovery=engines.common_cycle.pi_inlet_nd,
        )


@dataclass(frozen=True)
class PropulsionCalibration:
    """Run-time calibration on ``engines.yaml``.

    ``fan_diameter_factor`` is ``k_D`` (CFM56-5B4 -> 68.3 in at its TOC thrust);
    ``takeoff_tt4_increment_K`` is ``Delta Tt4`` (take-off minus climb rating, from the CFM56-5B4
    TOC/take-off thrust ratio); ``weight_factors`` holds ``k_W`` per engine name.
    """

    fan_diameter_factor: float
    takeoff_tt4_increment_K: float
    weight_factors: dict[str, float]


def _sizing_point(bpr: float, engine: EngineData, sizing: SizingCondition) -> Any:
    """Design-point cycle of ``engine`` at the sizing condition, climb rating."""
    return design_point(
        sizing.mach,
        sizing.altitude_m,
        bpr,
        engine.opr,
        engine.tt4_climb_K,
        engine.tech,
        fpr_tol=FPR_TOL,
    )


def _raw_diameter_m(thrust_n: float, specific_thrust_m_s: float, sizing: SizingCondition) -> float:
    return fan_diameter_raw_m(
        thrust_n,
        specific_thrust_m_s,
        sizing.mach,
        sizing.altitude_m,
        sizing.fan_face_mach,
        sizing.hub_tip_ratio,
        sizing.inlet_recovery,
    )


def _weight_factor(engines: Any, name: EngineName, sizing: SizingCondition, k_d: float) -> float:
    """``k_W = certificate weight / Drela weight`` at the real fan diameter (decision 7 of 2.5).

    The core flow of the real engine inverts the sizing chain: raw diameter ``D_real / k_D`` ->
    total flow at the sizing condition -> corrected -> ``/(1 + BPR)``.
    """
    engine = EngineData.from_reference(engines, name)
    bpr = getattr(engines, name).bpr_nd
    mass_flow_kg_s = fan_mass_flow_kg_s(
        engine.fan_diameter_m / k_d,
        sizing.mach,
        sizing.altitude_m,
        sizing.fan_face_mach,
        sizing.hub_tip_ratio,
        sizing.inlet_recovery,
    )
    core_kg_s = corrected_flow_kg_s(
        mass_flow_kg_s, sizing.mach, sizing.altitude_m, sizing.inlet_recovery
    ) / (1.0 + bpr)
    return engine.certificate_weight_kg / engine_weight_drela_kg(core_kg_s, engine.opr, bpr, 1.0)


def _equal_corrected_flow_ratio(
    mach: float, altitude_m: float, mach_ref: float, altitude_ref_m: float, inlet_recovery: float
) -> float:
    """``m_dot(M, h) / m_dot(ref)`` at equal corrected fan flow.

    ``(pt2/pt2_ref) sqrt(Tt2_ref/Tt2)`` (TUM Flight Propulsion, lecture 6, slides 6-10 to 6-15:
    Mach-number similitude keeps the corrected flow at the same operating point).
    """
    return corrected_flow_kg_s(1.0, mach_ref, altitude_ref_m, inlet_recovery) / corrected_flow_kg_s(
        1.0, mach, altitude_m, inlet_recovery
    )


def corrected_flow_thrust_ratio(
    mach: float,
    altitude_m: float,
    mach_ref: float,
    altitude_ref_m: float,
    bpr: float,
    opr: float,
    tt4_K: float,
    tt4_ref_K: float,
    tech: CycleTechnology = _BASE_TECH,
    inlet_recovery: float = 0.99,
) -> float:
    """``F(mach, altitude) / F(ref)`` of one engine at equal corrected fan flow.

    Mass-flow ratio ``(pt2/pt2_ref) sqrt(Tt2_ref/Tt2)`` (TUM Flight Propulsion, lecture 6,
    Mach-number similitude) times the ratio of the specific thrusts of each point, from
    ``design_point(..., fpr_tol=FPR_TOL)`` at its own ``Tt4`` (net thrust with adapted nozzles,
    lecture 4, slide 4-23; cycle, lecture 3).

    Parameters
    ----------
    mach, altitude_m : float
        Condition evaluated.
    mach_ref, altitude_ref_m : float
        Reference condition.
    bpr, opr : float
        Engine design.
    tt4_K, tt4_ref_K : float
        Turbine entry temperature at each condition, K.
    tech : CycleTechnology
    inlet_recovery : float

    Returns
    -------
    float

    Raises
    ------
    ValueError, InfeasibleCycleError
        As :func:`mdo.aircraft.propulsion.cycle.design_point`.
    """
    point = design_point(mach, altitude_m, bpr, opr, tt4_K, tech, fpr_tol=FPR_TOL)
    ref = design_point(mach_ref, altitude_ref_m, bpr, opr, tt4_ref_K, tech, fpr_tol=FPR_TOL)
    flow_ratio = _equal_corrected_flow_ratio(
        mach, altitude_m, mach_ref, altitude_ref_m, inlet_recovery
    )
    return flow_ratio * point.specific_thrust_m_s / ref.specific_thrust_m_s


def rated_thrust_n(
    mass_flow_sizing_kg_s: float,
    mach: float,
    altitude_m: float,
    bpr: float,
    tt4_K: float,
    engine: EngineData,
    sizing: SizingCondition,
) -> float:
    """Thrust of one engine at a maximum rating, N.

    Same corrected flow as at the sizing point (:func:`corrected_flow_thrust_ratio`'s law), FPR
    re-optimised by ``design_point`` at ``(mach, altitude_m, tt4_K)``:
    ``m_dot_sizing (pt2/pt2_s) sqrt(Tt2_s/Tt2) Fs(mach, altitude_m, tt4_K)``.
    """
    point = design_point(mach, altitude_m, bpr, engine.opr, tt4_K, engine.tech, fpr_tol=FPR_TOL)
    return _rated_from_point(
        mass_flow_sizing_kg_s, point.specific_thrust_m_s, mach, altitude_m, sizing
    )


def _rated_from_point(
    mass_flow_sizing_kg_s: float,
    specific_thrust_m_s: float,
    mach: float,
    altitude_m: float,
    sizing: SizingCondition,
) -> float:
    flow_ratio = _equal_corrected_flow_ratio(
        mach, altitude_m, sizing.mach, sizing.altitude_m, sizing.inlet_recovery
    )
    return mass_flow_sizing_kg_s * flow_ratio * specific_thrust_m_s


def _takeoff_tt4_increment(engines: Any, cfm: EngineData, sizing: SizingCondition) -> float:
    """``Delta Tt4`` such that the CFM56-5B4 rated TOC / rated static take-off is the published one.

    Bisection on [0, 400] K to 1e-9 K; the ratio decreases with ``Delta Tt4`` on that bracket.
    """
    data = engines.cfm56_5b4
    toc_n = data.max_climb.thrust_n
    target = toc_n / data.takeoff_thrust_n
    mass_flow_kg_s = toc_n / _sizing_point(data.bpr_nd, cfm, sizing).specific_thrust_m_s

    def residual(increment_K: float) -> float:
        takeoff_n = rated_thrust_n(
            mass_flow_kg_s,
            STATIC_MACH,
            0.0,
            data.bpr_nd,
            cfm.tt4_climb_K + increment_K,
            cfm,
            sizing,
        )
        return toc_n / takeoff_n - target

    lo, hi = _TAKEOFF_TT4_BRACKET_K
    r_lo, r_hi = residual(lo), residual(hi)
    if not (r_lo > 0.0 > r_hi):
        raise ValueError(
            f"Delta Tt4 root not bracketed in [{lo}, {hi}] K: TOC/TO target {target:.6f}, "
            f"residuals {r_lo:.3e} and {r_hi:.3e}"
        )
    while hi - lo > _TAKEOFF_TT4_TOL_K:
        mid = 0.5 * (lo + hi)
        if residual(mid) > 0.0:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def calibrate_propulsion(engines: Any) -> PropulsionCalibration:
    """Calibrate ``k_D``, ``Delta Tt4`` and ``k_W`` of each engine, in that order.

    ``k_D = 68.3 in / fan_diameter_raw_m(CFM56 TOC thrust, CFM56 TOC specific thrust)``
    (2.5-propulsion decision 4). ``Delta Tt4`` (take-off minus climb ``Tt4``) by bisection on
    [0, 400] K to 1e-9 K so that the CFM56-5B4 rated TOC / rated static take-off thrust is
    ``max_climb.thrust_n / takeoff_thrust_n``. ``k_W = certificate weight /
    engine_weight_drela_kg`` with the core flow of the real fan diameter (2.5-propulsion
    decision 7). The LEAP-1A26 take-off thrust is never read.

    Parameters
    ----------
    engines : Any
        The tree returned by :func:`mdo.common.data.load` for ``engines.yaml``.

    Returns
    -------
    PropulsionCalibration

    Raises
    ------
    ValueError
        If the ``Delta Tt4`` root is not bracketed in [0, 400] K.
    """
    sizing = SizingCondition.from_reference(engines)
    cfm = EngineData.from_reference(engines, "cfm56_5b4")
    cfm_bpr = engines.cfm56_5b4.bpr_nd
    cfm_toc_n = engines.cfm56_5b4.max_climb.thrust_n
    cfm_toc = _sizing_point(cfm_bpr, cfm, sizing)
    k_d = cfm.fan_diameter_m / _raw_diameter_m(cfm_toc_n, cfm_toc.specific_thrust_m_s, sizing)
    weight_factors = {
        name: _weight_factor(engines, name, sizing, k_d) for name in get_args(EngineName)
    }
    return PropulsionCalibration(
        fan_diameter_factor=k_d,
        takeoff_tt4_increment_K=_takeoff_tt4_increment(engines, cfm, sizing),
        weight_factors=weight_factors,
    )


@dataclass(frozen=True)
class EngineSizing:
    """One sized engine, SI.

    ``engine_weight_kg`` is ``k_W (1 + f_add) W_bare``. Rated thrusts: ``thrust_takeoff_static_n``
    (sea level ISA, :data:`STATIC_MACH`, take-off rating), ``thrust_v2_n`` (sea level ISA,
    ``mach_v2``, take-off rating), ``thrust_max_climb_cruise_n`` (cruise point, climb rating).
    """

    bpr: float
    thrust_toc_n: float
    fpr_toc: float
    mass_flow_toc_kg_s: float
    core_corrected_flow_kg_s: float
    fan_diameter_m: float
    tsfc_cruise_kg_Ns: float
    fpr_cruise: float
    engine_weight_kg: float
    nacelle_weight_kg: float
    pylon_weight_kg: float
    thrust_takeoff_static_n: float
    thrust_v2_n: float
    thrust_max_climb_cruise_n: float


def _check_mach(name: str, mach: float) -> None:
    if not (math.isfinite(mach) and 0.0 < mach < 1.0):
        raise ValueError(f"{name} must be in (0, 1), got {mach!r}")


def size_engine(
    bpr: float,
    thrust_toc_n: float,
    mach_cruise: float,
    altitude_cruise_m: float,
    mach_v2: float,
    engine: EngineData,
    sizing: SizingCondition,
    calibration: PropulsionCalibration,
) -> EngineSizing:
    """Size one engine from its TOC thrust: the whole chain of step spec #20.

    Cycle at the sizing condition (climb rating) -> ``m_dot_TOC = F_TOC / Fs`` -> ``D_fan = k_D
    D_raw`` -> corrected core flow -> Drela engine (times ``k_W``), nacelle and pylon weights;
    cruise TSFC and FPR from the cycle at the cruise point with the climb-rating ``Tt4``; rated
    thrusts at equal corrected flow (:func:`rated_thrust_n`), take-off ``Tt4`` = climb ``Tt4``
    + ``Delta Tt4``.

    Parameters
    ----------
    bpr : float
        Bypass ratio, > 0.
    thrust_toc_n : float
        Required TOC thrust of one engine, N, > 0.
    mach_cruise, altitude_cruise_m : float
        Cruise point: Mach number in (0, 1), altitude within the ISA domain.
    mach_v2 : float
        Mach number at V2 (sea level ISA), in (0, 1).
    engine : EngineData
    sizing : SizingCondition
    calibration : PropulsionCalibration

    Returns
    -------
    EngineSizing

    Raises
    ------
    ValueError
        For ``bpr <= 0``, ``thrust_toc_n <= 0``, a non-finite input, a Mach number outside
        (0, 1) or an altitude outside the ISA domain.
    InfeasibleCycleError
        If the cycle has no feasible FPR at one of the conditions.
    """
    if not (math.isfinite(bpr) and bpr > 0.0):
        raise ValueError(f"bpr must be finite and > 0, got {bpr!r}")
    if not (math.isfinite(thrust_toc_n) and thrust_toc_n > 0.0):
        raise ValueError(f"thrust_toc_n must be finite and > 0, got {thrust_toc_n!r}")
    _check_mach("mach_cruise", mach_cruise)
    _check_mach("mach_v2", mach_v2)
    isa(altitude_cruise_m)  # ValueError outside [0, 20000] m

    toc = _sizing_point(bpr, engine, sizing)
    mass_flow_kg_s = thrust_toc_n / toc.specific_thrust_m_s
    fan_diameter_m = calibration.fan_diameter_factor * _raw_diameter_m(
        thrust_toc_n, toc.specific_thrust_m_s, sizing
    )
    core_kg_s = corrected_core_flow_kg_s(
        thrust_toc_n,
        toc.specific_thrust_m_s,
        sizing.mach,
        sizing.altitude_m,
        bpr,
        sizing.inlet_recovery,
    )
    cruise = design_point(
        mach_cruise,
        altitude_cruise_m,
        bpr,
        engine.opr,
        engine.tt4_climb_K,
        engine.tech,
        fpr_tol=FPR_TOL,
    )
    engine_kg = engine_weight_drela_kg(
        core_kg_s, engine.opr, bpr, calibration.weight_factors[engine.name]
    )
    nacelle_kg = nacelle_weight_drela_kg(fan_diameter_m, bpr)
    tt4_takeoff_K = engine.tt4_climb_K + calibration.takeoff_tt4_increment_K
    return EngineSizing(
        bpr=bpr,
        thrust_toc_n=thrust_toc_n,
        fpr_toc=toc.fpr,
        mass_flow_toc_kg_s=mass_flow_kg_s,
        core_corrected_flow_kg_s=core_kg_s,
        fan_diameter_m=fan_diameter_m,
        tsfc_cruise_kg_Ns=cruise.tsfc_kg_Ns,
        fpr_cruise=cruise.fpr,
        engine_weight_kg=engine_kg,
        nacelle_weight_kg=nacelle_kg,
        pylon_weight_kg=pylon_weight_drela_kg(engine_kg, nacelle_kg),
        thrust_takeoff_static_n=rated_thrust_n(
            mass_flow_kg_s, STATIC_MACH, 0.0, bpr, tt4_takeoff_K, engine, sizing
        ),
        thrust_v2_n=rated_thrust_n(
            mass_flow_kg_s, mach_v2, 0.0, bpr, tt4_takeoff_K, engine, sizing
        ),
        thrust_max_climb_cruise_n=_rated_from_point(
            mass_flow_kg_s, cruise.specific_thrust_m_s, mach_cruise, altitude_cruise_m, sizing
        ),
    )
