"""Separate-flow turbofan design-point cycle (TUM Flight Propulsion ch. 3).

Ideal gas with constant cp, isentropic component efficiencies, adapted nozzles and the overall
pressure ratio counted from the inlet, as in the TUM Flight Propulsion
course (stations 0, 2, 13, 3, 4, 5, 9, 19). :func:`cycle_point` evaluates one design;
:func:`design_point` picks the fan pressure ratio that minimises TSFC.

Examples
--------
>>> p = cycle_point(0.78, 10668.0, 5.7, 1.85, 32.0, 1450.0)
>>> round(p.tsfc_kg_Ns * 1e6, 1)  # g/(kN s)
15.2
"""

import math
from dataclasses import dataclass, fields, replace
from functools import lru_cache

from mdo.common.atmosphere import isa
from mdo.common.constants import CP_AIR_J_KGK, GAMMA_AIR, LHV_KEROSENE_J_KG, R_AIR_J_KGK

# (gamma - 1)/gamma: exponent of the isentropic T-p relation (TUM Flight Propulsion, isentropic
# relations).
_GX = (GAMMA_AIR - 1.0) / GAMMA_AIR


class InfeasibleCycleError(ValueError):
    """The cycle has no physical solution at this point; the message says which check failed."""


@dataclass(frozen=True)
class CycleTechnology:
    """Component technology of the cycle; the defaults are the 2.5-propulsion.md base values.

    Fields: ``eta_is_fan``, ``eta_is_comp`` and ``eta_is_turb`` (isentropic efficiencies of fan,
    core compressor and turbine), ``pi_inlet`` (inlet total-pressure recovery), ``pi_burner``
    (combustor total-pressure ratio), ``eta_mech`` (shaft mechanical efficiency) and
    ``eta_burner`` (combustion efficiency). All dimensionless.
    """

    eta_is_fan: float = 0.90
    eta_is_comp: float = 0.88
    eta_is_turb: float = 0.90
    pi_inlet: float = 0.99
    pi_burner: float = 0.96
    eta_mech: float = 0.99
    eta_burner: float = 0.995

    def __post_init__(self) -> None:
        """Check that every field lies in (0, 1].

        Each field is an efficiency or the total-pressure ratio of a passive component. A value
        read in percent (90 instead of 0.90) would otherwise give a finite but meaningless cycle.

        Raises
        ------
        ValueError
            If a field is not finite or lies outside (0, 1].
        """
        for field in fields(self):
            value = getattr(self, field.name)
            if not (math.isfinite(value) and 0.0 < value <= 1.0):
                raise ValueError(f"CycleTechnology.{field.name} must be in (0, 1], got {value!r}")


@dataclass(frozen=True)
class CyclePoint:
    """One evaluated design point of the cycle, in SI.

    Inputs: ``mach``, ``altitude_m``, ``bpr``, ``fpr``, ``opr`` and ``tt4_K``. Results:
    ``specific_thrust_m_s`` (net thrust per unit of total, core plus bypass, air flow),
    ``tsfc_kg_Ns`` (kg/(N s)), ``fuel_air_ratio`` (fuel per unit of core air), ``eta_overall``
    (``F_N c0 / (m_dot_f LHV)``), ``eta_propulsive`` (two jets), ``eta_thermal``
    (``eta_overall / eta_propulsive``), the flight and adapted nozzle exit velocities
    ``c0_m_s``, ``c9_m_s`` (core) and ``c19_m_s`` (bypass), and the total temperatures
    ``tt3_K``, ``tt13_K`` and ``tt5_K``. ``fpr_at_bound`` is set only by :func:`design_point`:
    the optimum lies on a bound of its ``fpr_bounds``.
    """

    mach: float
    altitude_m: float
    bpr: float
    fpr: float
    opr: float
    tt4_K: float
    specific_thrust_m_s: float
    tsfc_kg_Ns: float
    fuel_air_ratio: float
    eta_overall: float
    eta_propulsive: float
    eta_thermal: float
    c0_m_s: float
    c9_m_s: float
    c19_m_s: float
    tt3_K: float
    tt13_K: float
    tt5_K: float
    fpr_at_bound: bool = False


def _check_positive(name: str, value: float) -> None:
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError(f"{name} must be finite and > 0, got {value!r}")


def cycle_point(
    mach: float,
    altitude_m: float,
    bpr: float,
    fpr: float,
    opr: float,
    tt4_K: float,
    tech: CycleTechnology = CycleTechnology(),
) -> CyclePoint:
    """Separate-flow, constant-cp turbofan with adapted nozzles (TUM Flight Propulsion ch. 3).

    Equations (TUM Flight Propulsion, real-cycle turbofan):
    ``c0 = M sqrt(gamma R T0)``, ``Tt0 = T0 (1 + (gamma-1)/2 M**2)``,
    ``pt2 = pi_inlet p0 (Tt0/T0)**(1/GX)``, ``Tt13 = Tt0 (1 + (FPR**GX - 1)/eta_is_fan)``,
    ``Tt3 = Tt0 (1 + (OPR**GX - 1)/eta_is_comp)``, the fuel-air ratio (``eq:far``), the turbine
    work balance (``eq:turb``), the turbine and nozzle expansions, the specific thrust and
    ``TSFC = far / ((1 + BPR) Fs)`` (``eq:tsfc_cycle``).

    Parameters
    ----------
    mach : float
        Flight Mach number, finite and > 0.
    altitude_m : float
        Geopotential altitude in m, within the range of :func:`mdo.common.atmosphere.isa`.
    bpr : float
        Bypass ratio, finite and >= 0.
    fpr, opr : float
        Fan and overall pressure ratios, finite and > 0.
    tt4_K : float
        Turbine entry total temperature in K, finite and > 0.
    tech : CycleTechnology
        Component technology.

    Returns
    -------
    CyclePoint
        The evaluated point, with ``fpr_at_bound`` False.

    Raises
    ------
    ValueError
        If an input is outside its domain.
    InfeasibleCycleError
        If, in this order, ``Tt4 <= Tt3``, ``Tt5_is <= 0``, ``pt5 <= p0``, ``pt13 <= p0`` or
        ``Fs <= 0``.
    """
    for name, value in (("mach", mach), ("fpr", fpr), ("opr", opr), ("tt4_K", tt4_K)):
        _check_positive(name, value)
    if not math.isfinite(bpr) or bpr < 0.0:
        raise ValueError(f"bpr must be finite and >= 0, got {bpr!r}")
    state = isa(altitude_m)  # raises ValueError outside [0, 20000] m
    t0_K = state.temperature_K
    p0_Pa = state.pressure_Pa
    cp = CP_AIR_J_KGK

    # Flight condition and inlet (TUM Flight Propulsion, total quantities).
    c0_m_s = mach * math.sqrt(GAMMA_AIR * R_AIR_J_KGK * t0_K)
    tt0_K = t0_K * (1.0 + 0.5 * (GAMMA_AIR - 1.0) * mach**2)
    pt2_Pa = tech.pi_inlet * p0_Pa * (tt0_K / t0_K) ** (1.0 / _GX)
    # Fan and core compressor with isentropic efficiencies.
    tt13_K = tt0_K * (1.0 + (fpr**_GX - 1.0) / tech.eta_is_fan)
    tt3_K = tt0_K * (1.0 + (opr**_GX - 1.0) / tech.eta_is_comp)
    if tt4_K <= tt3_K:
        raise InfeasibleCycleError(
            f"Tt4 <= Tt3 (far <= 0): Tt4 = {tt4_K:.1f} K, Tt3 = {tt3_K:.1f} K"
        )
    # Combustor energy balance (TUM Flight Propulsion ch. 3).
    far = cp * (tt4_K - tt3_K) / (tech.eta_burner * LHV_KEROSENE_J_KG - cp * tt4_K)
    # Turbine drives core compressor and fan (TUM Flight Propulsion ch. 3).
    tt5_K = tt4_K - cp * ((tt3_K - tt0_K) + bpr * (tt13_K - tt0_K)) / (
        tech.eta_mech * (1.0 + far) * cp
    )
    tt5_is_K = tt4_K - (tt4_K - tt5_K) / tech.eta_is_turb
    if tt5_is_K <= 0.0:
        raise InfeasibleCycleError(
            f"Tt5_is <= 0: the turbine cannot drive fan and compressor (Tt5_is = {tt5_is_K:.1f} K)"
        )
    pt5_Pa = pt2_Pa * opr * tech.pi_burner * (tt5_is_K / tt4_K) ** (1.0 / _GX)
    if pt5_Pa <= p0_Pa:
        raise InfeasibleCycleError(f"pt5 <= p0: pt5 = {pt5_Pa:.0f} Pa, p0 = {p0_Pa:.0f} Pa")
    pt13_Pa = pt2_Pa * fpr
    if pt13_Pa <= p0_Pa:
        raise InfeasibleCycleError(f"pt13 <= p0: pt13 = {pt13_Pa:.0f} Pa, p0 = {p0_Pa:.0f} Pa")
    # Adapted nozzles (isentropic expansion to p0).
    c9_m_s = math.sqrt(2.0 * cp * tt5_K * (1.0 - (p0_Pa / pt5_Pa) ** _GX))
    c19_m_s = math.sqrt(2.0 * cp * tt13_K * (1.0 - (p0_Pa / pt13_Pa) ** _GX))
    fs_m_s = ((1.0 + far) * c9_m_s + bpr * c19_m_s - (1.0 + bpr) * c0_m_s) / (1.0 + bpr)
    if fs_m_s <= 0.0:
        raise InfeasibleCycleError(f"Fs <= 0: specific thrust {fs_m_s:.2f} m/s")
    # TSFC from the fuel-air ratio and the specific thrust
    tsfc_kg_Ns = far / ((1.0 + bpr) * fs_m_s)
    eta_overall = fs_m_s * (1.0 + bpr) * c0_m_s / (far * LHV_KEROSENE_J_KG)
    eta_propulsive = (
        2.0
        * fs_m_s
        * (1.0 + bpr)
        * c0_m_s
        / ((1.0 + far) * c9_m_s**2 + bpr * c19_m_s**2 - (1.0 + bpr) * c0_m_s**2)
    )
    return CyclePoint(
        mach=mach,
        altitude_m=altitude_m,
        bpr=bpr,
        fpr=fpr,
        opr=opr,
        tt4_K=tt4_K,
        specific_thrust_m_s=fs_m_s,
        tsfc_kg_Ns=tsfc_kg_Ns,
        fuel_air_ratio=far,
        eta_overall=eta_overall,
        eta_propulsive=eta_propulsive,
        eta_thermal=eta_overall / eta_propulsive,
        c0_m_s=c0_m_s,
        c9_m_s=c9_m_s,
        c19_m_s=c19_m_s,
        tt3_K=tt3_K,
        tt13_K=tt13_K,
        tt5_K=tt5_K,
    )


def design_point(
    mach: float,
    altitude_m: float,
    bpr: float,
    opr: float,
    tt4_K: float,
    tech: CycleTechnology = CycleTechnology(),
    fpr_bounds: tuple[float, float] = (1.15, 2.4),
    fpr_tol: float = 1e-6,
) -> CyclePoint:
    """Return :func:`cycle_point` at the FPR that minimises TSFC within ``fpr_bounds``.

    A sweep of 26 evenly spaced FPR values (infeasible ones skipped) brackets the best feasible
    value between its two neighbours; golden-section search (Press et al., *Numerical Recipes*,
    3rd ed., §10.2) then refines the bracket below ``fpr_tol``, with an infeasible FPR counted as
    TSFC = +inf. A continuous optimum keeps TSFC(BPR) smooth, unlike a quantised FPR grid.

    Parameters
    ----------
    mach, altitude_m, opr, tt4_K, tech
        As in :func:`cycle_point`.
    bpr : float
        Bypass ratio, finite and > 0.
    fpr_bounds : tuple of float
        Lower and upper FPR searched, ``0 < lower < upper``.
    fpr_tol : float
        Width of the final FPR bracket, > 0.

    Returns
    -------
    CyclePoint
        The point at the bracket midpoint, with ``fpr_at_bound`` True when it lies within
        ``fpr_tol`` of a bound.

    Raises
    ------
    ValueError
        If an input is outside its domain, ``bpr`` is not > 0 (with no bypass TSFC does not
        depend on FPR) or the bounds or tolerance are invalid.
    InfeasibleCycleError
        If no FPR of the sweep is feasible.

    Notes
    -----
    The last points are kept in memory: the sizing, take-off and V2 points of one engine are the
    same in every iteration of the MDA and in every mission.

    Examples
    --------
    >>> round(design_point(0.78, 10668.0, 11.0, 40.0, 1550.0).fpr, 3)
    1.489
    """
    return _design_point(mach, altitude_m, bpr, opr, tt4_K, tech, tuple(fpr_bounds), fpr_tol)


@lru_cache(maxsize=4096)
def _design_point(
    mach: float,
    altitude_m: float,
    bpr: float,
    opr: float,
    tt4_K: float,
    tech: CycleTechnology,
    fpr_bounds: tuple[float, float],
    fpr_tol: float,
) -> CyclePoint:
    """Search for :func:`design_point` and keep the point (:class:`CyclePoint` is frozen)."""
    _check_positive("bpr", bpr)
    lo, hi = fpr_bounds
    _check_positive("fpr_bounds[0]", lo)
    _check_positive("fpr_tol", fpr_tol)
    if not math.isfinite(hi) or hi <= lo:
        raise ValueError(f"fpr_bounds must be finite with lower < upper, got {fpr_bounds!r}")

    def tsfc(fpr: float) -> float:
        try:
            return cycle_point(mach, altitude_m, bpr, fpr, opr, tt4_K, tech).tsfc_kg_Ns
        except InfeasibleCycleError:
            return math.inf

    n_sweep = 26
    grid = [lo + (hi - lo) * i / (n_sweep - 1) for i in range(n_sweep)]
    values = [tsfc(fpr) for fpr in grid]
    i_best = min(range(n_sweep), key=values.__getitem__)
    if math.isinf(values[i_best]):
        raise InfeasibleCycleError(
            f"no feasible FPR in {fpr_bounds!r} (BPR {bpr}, OPR {opr}, Tt4 {tt4_K} K)"
        )

    # Golden-section search on [a, b] (Numerical Recipes §10.2).
    a, b = grid[max(i_best - 1, 0)], grid[min(i_best + 1, n_sweep - 1)]
    inv_phi = (math.sqrt(5.0) - 1.0) / 2.0
    x1, x2 = b - inv_phi * (b - a), a + inv_phi * (b - a)
    f1, f2 = tsfc(x1), tsfc(x2)
    while b - a >= fpr_tol:
        if f1 <= f2:
            b, x2, f2 = x2, x1, f1
            x1 = b - inv_phi * (b - a)
            f1 = tsfc(x1)
        else:
            a, x1, f1 = x1, x2, f2
            x2 = a + inv_phi * (b - a)
            f2 = tsfc(x2)
    point = cycle_point(mach, altitude_m, bpr, 0.5 * (a + b), opr, tt4_K, tech)
    at_bound = point.fpr - lo <= fpr_tol or hi - point.fpr <= fpr_tol
    return replace(point, fpr_at_bound=at_bound)
