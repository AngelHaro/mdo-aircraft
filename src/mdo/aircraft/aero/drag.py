"""Drag of the aircraft in cruise (SPECIFICATIONS §2.6).

Zero-lift drag by the Roskam component build-up of the course notes (UPM *Aeronaves de Ala Fija*,
AAF, tema 5, slides 13-16), with the DATCOM lifting-surface and wing-body factors R_LS and R_WB
fitted by least squares to their digitised charts (``config/reference/datcom_drag_factors.yaml``).
Every function is pure and works in SI units.
"""

import dataclasses
import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.polynomial import chebyshev

from mdo.aircraft.geometry import (
    Nacelle,
    WettedAreas,
    WingGeometry,
    sweep_at_chord,
    trapezoid_mac_m,
)
from mdo.common.atmosphere import dynamic_viscosity_pa_s, isa

L_SUPERCRITICAL: float = 1.2  # AAF tema 5 slide 13: L in 1.2-2.0; 1.2 for t/c_max at >= 0.3 c
X_TMAX_CHORD: float = 0.35  # chord fraction of the maximum-thickness line (step spec #22)
K_E_D0_JET: float = 0.873  # Nita-Scholz 2012, k_e,D0 of jet transports
WAVE_DRAG_AT_MDD: float = 0.002  # AAF tema 5 slide 19
WAVE_DELTA_MACH: float = 0.1  # Lock: Delta M of the AAF form (step spec #22)
WAVE_EXPONENT: float = 4.0  # Lock: n of the AAF form

_MACH_FIT_RANGE: tuple[float, float] = (0.25, 0.90)  # Mach range of the DATCOM curves
_COS_RANGE: tuple[float, float] = (0.5, 1.0)  # range of cos L_tmax of the R_LS chart
_R_LS_DEGREE = 3  # total degree in (M, cos L_tmax) (step spec #22, Decisions)
_R_WB_DEGREES = (3, 6)  # Chebyshev degrees in M and log10 Re (step spec #22, Decisions)
_RE_MIN = 1.0e3  # lower limit of the turbulent skin-friction formula accepted
_THICKNESS_MAX = 0.3


def skin_friction_turbulent(reynolds: float) -> float:
    """Turbulent flat-plate skin friction, ``c_f = 0.455 / (log10 Re)**2.58``.

    AAF tema 5 slide 14 (Prandtl-Schlichting), fully turbulent, no compressibility term.

    Parameters
    ----------
    reynolds : float
        Reynolds number on the component length.

    Returns
    -------
    float

    Raises
    ------
    ValueError
        ``reynolds <= 1e3`` or not finite.
    """
    if not (math.isfinite(reynolds) and reynolds > _RE_MIN):
        raise ValueError(f"reynolds must be finite and > {_RE_MIN}, got {reynolds!r}")
    return 0.455 / math.log10(reynolds) ** 2.58


def form_factor_lifting(thickness_ratio: float, l_factor: float = L_SUPERCRITICAL) -> float:
    """Form factor of a lifting surface, ``1 + L t/c + 100 (t/c)**4`` (AAF tema 5 slide 13).

    Parameters
    ----------
    thickness_ratio : float
        t/c, in (0, 0.3).
    l_factor : float
        Airfoil thickness-location parameter L (1.2 when t/c_max is at >= 0.3 c).

    Returns
    -------
    float

    Raises
    ------
    ValueError
        t/c outside (0, 0.3).
    """
    if not (math.isfinite(thickness_ratio) and 0.0 < thickness_ratio < _THICKNESS_MAX):
        raise ValueError(
            f"thickness_ratio must be in (0, {_THICKNESS_MAX}), got {thickness_ratio!r}"
        )
    return 1.0 + l_factor * thickness_ratio + 100.0 * thickness_ratio**4


def form_factor_body(fineness_ratio: float) -> float:
    """Form factor of a body, ``1 + 60/(l/d)**3 + 0.0025 l/d`` (AAF tema 5 slide 13).

    Parameters
    ----------
    fineness_ratio : float
        l/d, > 1.

    Returns
    -------
    float

    Raises
    ------
    ValueError
        l/d <= 1 or not finite.
    """
    if not (math.isfinite(fineness_ratio) and fineness_ratio > 1.0):
        raise ValueError(f"fineness_ratio must be finite and > 1, got {fineness_ratio!r}")
    return 1.0 + 60.0 / fineness_ratio**3 + 0.0025 * fineness_ratio


def _curves(block: Any) -> list[Any]:
    """Return the Mach curves of one block of the loaded DATCOM file (all fields but source)."""
    return [
        getattr(block, field.name)
        for field in dataclasses.fields(block)
        if field.name != "source" and dataclasses.is_dataclass(getattr(block, field.name))
    ]


def _r_ls_basis(mach: np.ndarray, cos_sweep: np.ndarray) -> np.ndarray:
    """Columns M**i cos**j, i + j <= 3, i outer and j inner."""
    return np.column_stack(
        [
            mach**i * cos_sweep**j
            for i in range(_R_LS_DEGREE + 1)
            for j in range(_R_LS_DEGREE + 1 - i)
        ]
    )


def _clamp(value: float, bounds: tuple[float, float]) -> float:
    return min(max(value, bounds[0]), bounds[1])


@dataclass(frozen=True)
class DragFactorFits:
    """Least-squares fits of the DATCOM R_LS and R_WB charts (step spec #22, Decisions).

    R_LS: polynomial of total degree 3 in (M, cos L_tmax), coefficients of the terms
    ``M**i cos**j`` with ``i + j <= 3``, ``i`` outer and ``j`` inner. R_WB: Chebyshev tensor
    product of degree 3 in M and 6 in log10 Re, coefficients ``T_i(u) T_j(v)``, ``i`` outer.
    """

    r_ls_coeffs: tuple[float, ...]
    r_wb_coeffs: tuple[float, ...]
    log10_re_bounds: tuple[float, float]  # min and max log10 Re over all r_wb points
    re_clamp: tuple[float, float]  # (max of per-curve minima, min of per-curve maxima) of Re
    r_ls_max_residual: float
    r_wb_max_residual: float

    @classmethod
    def from_reference(cls, datcom: Any) -> "DragFactorFits":
        """Fit every point of the loaded ``datcom_drag_factors.yaml`` (all Mach curves together).

        Parameters
        ----------
        datcom : Any
            Tree returned by :func:`mdo.common.data.load` for ``datcom_drag_factors.yaml``.

        Returns
        -------
        DragFactorFits
        """
        mach_ls, cos_ls, r_ls = [], [], []
        for curve in _curves(datcom.r_ls):
            n = len(curve.r_ls_nd)
            mach_ls += [curve.mach_nd] * n
            cos_ls += list(curve.cos_sweep_tmax_nd)
            r_ls += list(curve.r_ls_nd)
        basis_ls = _r_ls_basis(np.asarray(mach_ls), np.asarray(cos_ls))
        coeffs_ls = np.linalg.lstsq(basis_ls, np.asarray(r_ls), rcond=None)[0]
        residual_ls = float(np.max(np.abs(basis_ls @ coeffs_ls - np.asarray(r_ls))))

        mach_wb, re_wb, r_wb = [], [], []
        minima, maxima = [], []
        for curve in _curves(datcom.r_wb):
            reynolds = list(curve.reynolds_fuselage_nd)
            mach_wb += [curve.mach_nd] * len(reynolds)
            re_wb += reynolds
            r_wb += list(curve.r_wb_nd)
            minima.append(min(reynolds))
            maxima.append(max(reynolds))
        log_re = np.log10(np.asarray(re_wb))
        bounds = (float(log_re.min()), float(log_re.max()))
        u = _mach_to_u(np.asarray(mach_wb))
        v = 2.0 * (log_re - bounds[0]) / (bounds[1] - bounds[0]) - 1.0
        basis_wb = chebyshev.chebvander2d(u, v, list(_R_WB_DEGREES))
        coeffs_wb = np.linalg.lstsq(basis_wb, np.asarray(r_wb), rcond=None)[0]
        residual_wb = float(np.max(np.abs(basis_wb @ coeffs_wb - np.asarray(r_wb))))
        return cls(
            r_ls_coeffs=tuple(float(c) for c in coeffs_ls),
            r_wb_coeffs=tuple(float(c) for c in coeffs_wb),
            log10_re_bounds=bounds,
            re_clamp=(float(max(minima)), float(min(maxima))),
            r_ls_max_residual=residual_ls,
            r_wb_max_residual=residual_wb,
        )

    def r_ls(self, mach: float, cos_sweep_tmax: float) -> float:
        """Lifting-surface factor R_LS; Mach clamped to [0.25, 0.90].

        Raises
        ------
        ValueError
            ``cos_sweep_tmax`` outside [0.5, 1].
        """
        if not (_COS_RANGE[0] <= cos_sweep_tmax <= _COS_RANGE[1]):
            raise ValueError(f"cos_sweep_tmax must be in {_COS_RANGE}, got {cos_sweep_tmax!r}")
        m = _clamp(mach, _MACH_FIT_RANGE)
        basis = _r_ls_basis(np.asarray([m]), np.asarray([cos_sweep_tmax]))
        return float(basis[0] @ np.asarray(self.r_ls_coeffs))

    def r_wb(self, mach: float, reynolds_fuselage: float) -> float:
        """Wing-body factor R_WB; Mach clamped to [0.25, 0.90], Re clamped to ``re_clamp``."""
        u = float(_mach_to_u(_clamp(mach, _MACH_FIT_RANGE)))
        lo, hi = self.log10_re_bounds
        log_re = math.log10(_clamp(reynolds_fuselage, self.re_clamp))
        v = 2.0 * (log_re - lo) / (hi - lo) - 1.0
        coeffs = np.asarray(self.r_wb_coeffs).reshape(_R_WB_DEGREES[0] + 1, _R_WB_DEGREES[1] + 1)
        return float(chebyshev.chebval2d(u, v, coeffs))


def _mach_to_u(mach: Any) -> Any:
    """Chebyshev variable of Mach: ``u = 2 (M - 0.25)/0.65 - 1``."""
    lo, hi = _MACH_FIT_RANGE
    return 2.0 * (mach - lo) / (hi - lo) - 1.0


@dataclass(frozen=True)
class Surface:
    """One fixed lifting surface (tail), SI."""

    mac_m: float
    sweep_tmax_rad: float  # sweep at X_TMAX_CHORD
    thickness_ratio: float
    wetted_area_m2: float


@dataclass(frozen=True)
class AirframeAero:
    """Class-A data the drag build-up needs."""

    fuselage_length_m: float
    fuselage_width_m: float
    horizontal_tail: Surface
    vertical_tail: Surface
    highlight_to_fan_ratio: float  # D_hl / D_fan of the CFM56-5B4

    @classmethod
    def from_reference(
        cls, identity: Any, design_data: Any, engines: Any, wetted: WettedAreas
    ) -> "AirframeAero":
        """Tails, fuselage and inlet ratio from the loaded reference files.

        Tails from ``design_data.jenkinson``; t/c = ``tail_thickness_statistics`` ratios times
        the A320 identity mean t/c (class A); HT MAC ``trapezoid_mac_m(S, b, l)`` with its
        tabulated AR; VT MAC ``trapezoid_mac_m(2 S, 2 h, l)`` with ``AR = 2 h**2 / S``; sweep at
        :data:`X_TMAX_CHORD`; wetted areas from ``wetted`` (Sforza, #16).

        Parameters
        ----------
        identity : Any
            Loaded ``a320_identity.yaml``.
        design_data : Any
            Loaded ``a320_design_data.yaml``.
        engines : Any
            Loaded ``engines.yaml``; the CFM56-5B4 inlet gives the highlight ratio.
        wetted : WettedAreas
            Wetted areas of :func:`mdo.aircraft.geometry.wetted_areas`.

        Returns
        -------
        AirframeAero
        """
        tc_wing = identity.wing.thickness_mean_nd
        ratios = design_data.tail_thickness_statistics
        ht = design_data.jenkinson.horizontal_tail
        vt = design_data.jenkinson.vertical_tail
        vt_aspect_ratio = 2.0 * vt.height_m**2 / vt.area_m2  # mirrored fin
        horizontal = Surface(
            mac_m=trapezoid_mac_m(ht.area_m2, ht.span_m, ht.taper_ratio_nd),
            sweep_tmax_rad=sweep_at_chord(
                X_TMAX_CHORD, ht.sweep_c4_rad, ht.aspect_ratio_nd, ht.taper_ratio_nd
            ),
            thickness_ratio=ratios.horizontal_to_wing_nd * tc_wing,
            wetted_area_m2=wetted.horizontal_tail_m2,
        )
        vertical = Surface(
            mac_m=trapezoid_mac_m(2.0 * vt.area_m2, 2.0 * vt.height_m, vt.taper_ratio_nd),
            sweep_tmax_rad=sweep_at_chord(
                X_TMAX_CHORD, vt.sweep_c4_rad, vt_aspect_ratio, vt.taper_ratio_nd
            ),
            thickness_ratio=ratios.vertical_to_wing_nd * tc_wing,
            wetted_area_m2=wetted.vertical_tail_m2,
        )
        ceo = engines.cfm56_5b4
        return cls(
            fuselage_length_m=identity.class_a.fuselage.length_m,
            fuselage_width_m=identity.class_a.fuselage.width_m,
            horizontal_tail=horizontal,
            vertical_tail=vertical,
            highlight_to_fan_ratio=ceo.nacelle.inlet.highlight_diameter_m / ceo.fan_diameter_m,
        )


@dataclass(frozen=True)
class ZeroLiftDrag:
    """Zero-lift drag contributions referred to the design wing area S, before k_cd0.

    ``wing`` and ``fuselage`` hold ``c_f FF (R_LS) S_wet / S`` before R_WB; the tails include
    their own R_LS; ``nacelles`` is both nacelles.
    """

    wing: float
    fuselage: float
    horizontal_tail: float
    vertical_tail: float
    nacelles: float
    r_ls_wing: float
    r_wb: float
    lip_thickness_m: float
    k_cd0: float
    total: float  # k_cd0 * (r_wb (wing + fuselage) + horizontal_tail + vertical_tail + nacelles)


def zero_lift_drag(
    wing: WingGeometry,
    nacelle: Nacelle,
    wetted: WettedAreas,
    airframe: AirframeAero,
    fits: DragFactorFits,
    mach: float,
    altitude_m: float,
    k_cd0: float = 1.0,
) -> ZeroLiftDrag:
    """Roskam build-up of AAF tema 5 (slides 13, 16) at ISA (``mach``, ``altitude_m``).

    ``C_D0 = k_cd0 {[c_fW FF_W R_LS S_wet,W/S + c_fB FF_B S_wet,B/S] R_WB + tails + nacelles}``;
    tails use the wing expression with their own R_LS; nacelles use the body expression with
    ``l/d = L_nac / t_lip``, ``t_lip = (D_nac - r_hl D_fan)/2``, no R factor (slide 16). Fuselage
    base drag is zero (step spec #22, Decisions). Reynolds numbers ``rho M a l / mu`` with
    Sutherland's viscosity.

    Parameters
    ----------
    wing : WingGeometry
    nacelle : Nacelle
        One nacelle; the wetted area of both comes from ``wetted``.
    wetted : WettedAreas
    airframe : AirframeAero
    fits : DragFactorFits
    mach : float
        Flight Mach number, in (0, 1).
    altitude_m : float
        ISA geopotential altitude.
    k_cd0 : float
        Calibration factor on the total (#28), > 0.

    Returns
    -------
    ZeroLiftDrag

    Raises
    ------
    ValueError
        ``mach`` outside (0, 1), ``k_cd0 <= 0``, or a lip thickness <= 0.
    """
    if not (math.isfinite(mach) and 0.0 < mach < 1.0):
        raise ValueError(f"mach must be in (0, 1), got {mach!r}")
    if not (math.isfinite(k_cd0) and k_cd0 > 0.0):
        raise ValueError(f"k_cd0 must be positive, got {k_cd0!r}")
    lip_m = (nacelle.diameter_m - airframe.highlight_to_fan_ratio * nacelle.fan_diameter_m) / 2.0
    if not lip_m > 0.0:
        raise ValueError(f"inlet lip thickness must be positive, got {lip_m!r} m")

    state = isa(altitude_m)
    reynolds_per_m = (
        state.density_kg_m3
        * mach
        * state.speed_of_sound_m_s
        / dynamic_viscosity_pa_s(state.temperature_K)
    )
    area_m2 = wing.area_m2

    def surface_term(mac_m: float, sweep_tmax_rad: float, tc: float, wet_m2: float) -> float:
        r_ls = fits.r_ls(mach, math.cos(sweep_tmax_rad))
        cf = skin_friction_turbulent(reynolds_per_m * mac_m)
        return cf * form_factor_lifting(tc) * r_ls * wet_m2 / area_m2

    def body_term(length_m: float, fineness: float, wet_m2: float) -> float:
        cf = skin_friction_turbulent(reynolds_per_m * length_m)
        return cf * form_factor_body(fineness) * wet_m2 / area_m2

    sweep_tmax_rad = sweep_at_chord(
        X_TMAX_CHORD, wing.sweep_c4_rad, wing.aspect_ratio, wing.taper_ratio
    )
    r_ls_wing = fits.r_ls(mach, math.cos(sweep_tmax_rad))
    wing_term = surface_term(wing.mac_m, sweep_tmax_rad, wing.thickness_mean, wetted.wing_m2)
    fuselage_term = body_term(
        airframe.fuselage_length_m,
        airframe.fuselage_length_m / airframe.fuselage_width_m,
        wetted.fuselage_m2,
    )
    r_wb = fits.r_wb(mach, reynolds_per_m * airframe.fuselage_length_m)
    tails = [
        surface_term(s.mac_m, s.sweep_tmax_rad, s.thickness_ratio, s.wetted_area_m2)
        for s in (airframe.horizontal_tail, airframe.vertical_tail)
    ]
    nacelles_term = body_term(nacelle.length_m, nacelle.length_m / lip_m, wetted.nacelles_m2)
    total = k_cd0 * (r_wb * (wing_term + fuselage_term) + tails[0] + tails[1] + nacelles_term)
    return ZeroLiftDrag(
        wing=wing_term,
        fuselage=fuselage_term,
        horizontal_tail=tails[0],
        vertical_tail=tails[1],
        nacelles=nacelles_term,
        r_ls_wing=r_ls_wing,
        r_wb=r_wb,
        lip_thickness_m=lip_m,
        k_cd0=k_cd0,
        total=total,
    )


def oswald_factor(wing: WingGeometry, fuselage_width_m: float) -> float:
    """Oswald factor by Nita and Scholz (DLRK 2012) without the Mach factor k_e,M.

    ``e = k_e,F k_e,D0 / (1 + f(l - Dl) AR)`` with
    ``f(x) = 0.0524 x**4 - 0.15 x**3 + 0.1659 x**2 - 0.0706 x + 0.0119``,
    ``Dl = -0.357 + 0.45 exp(-0.0375 phi25[deg])``, ``k_e,F = 1 - 2 (d_F/b)**2`` and
    ``k_e,D0`` = :data:`K_E_D0_JET`. Compressibility is in the wave drag, so k_e,M is left out;
    the result is AAF's phi of the parabolic polar (tema 5 slide 17, 0.75-0.85).

    Parameters
    ----------
    wing : WingGeometry
    fuselage_width_m : float
        Fuselage width d_F.

    Returns
    -------
    float
    """
    sweep_deg = math.degrees(wing.sweep_c4_rad)
    delta_taper = -0.357 + 0.45 * math.exp(-0.0375 * sweep_deg)
    x = wing.taper_ratio - delta_taper
    f = 0.0524 * x**4 - 0.15 * x**3 + 0.1659 * x**2 - 0.0706 * x + 0.0119
    k_fuselage = 1.0 - 2.0 * (fuselage_width_m / wing.span_m) ** 2
    return k_fuselage * K_E_D0_JET / (1.0 + f * wing.aspect_ratio)


_MDD_LOWER: float = 0.40  # lower end of the M_DD bracket (step spec #22, Interfaces)
_MDD_XTOL: float = 1e-12  # bracket width at which the M_DD bisection stops


def _torenbeek_thickness(mach: float, cos_sweep: float, mach_prime: float) -> float:
    """t/c of Torenbeek eq. 7-38 at drag-divergence Mach ``mach`` (AAF temas 11-12)."""
    mc = mach * cos_sweep
    base = 1.0 - ((5.0 + mc**2) / (5.0 + (mach_prime * cos_sweep) ** 2)) ** 3.5
    return 0.30 / mach * (1.0 / mc - mc) ** (1.0 / 3.0) * base ** (2.0 / 3.0)


def drag_divergence_mach(
    thickness_ratio: float, cl: float, sweep_c4_rad: float, m_star: float
) -> float:
    """Drag-divergence Mach: root of Torenbeek eq. 7-38 (AAF temas 11-12).

    ``t/c = 0.30/M (1/(M c) - M c)**(1/3) [1 - ((5 + M**2 c**2)/(5 + M'**2 c**2))**3.5]**(2/3)``
    with ``c = cos L_c4`` and ``M' = m_star - cl/(4 c**2)``, solved for M by
    bisection on ``[0.40, min(M', 1/c) - 1e-9]`` down to a bracket of 1e-12 (no
    ``scipy.optimize`` outside ``studies/`` and the core drivers, SPECIFICATIONS §4). t/c is
    decreasing in M on that bracket and vanishes at M', so the root is unique.

    Parameters
    ----------
    thickness_ratio : float
        Mean t/c of the wing.
    cl : float
        Lift coefficient, >= 0.
    sweep_c4_rad : float
        Quarter-chord sweep.
    m_star : float
        Technology factor M* (about 1.12-1.15 for supercritical sections).

    Returns
    -------
    float

    Raises
    ------
    ValueError
        ``cl < 0``, ``M' <= 0.40``, or t/c at M = 0.40 below ``thickness_ratio`` (no root).
    """
    if not (math.isfinite(cl) and cl >= 0.0):
        raise ValueError(f"cl must be >= 0, got {cl!r}")
    cos_sweep = math.cos(sweep_c4_rad)
    mach_prime = m_star - cl / (4.0 * cos_sweep**2)
    if not mach_prime > _MDD_LOWER:
        raise ValueError(
            f"M' = m_star - cl/(4 cos**2 L) must be > {_MDD_LOWER}, got {mach_prime!r}"
        )
    if _torenbeek_thickness(_MDD_LOWER, cos_sweep, mach_prime) < thickness_ratio:
        raise ValueError(
            f"no drag-divergence Mach >= {_MDD_LOWER}: thickness_ratio {thickness_ratio!r} "
            "too large"
        )
    lo, hi = _MDD_LOWER, min(mach_prime, 1.0 / cos_sweep) - 1e-9
    while hi - lo > _MDD_XTOL:
        mid = 0.5 * (lo + hi)
        if _torenbeek_thickness(mid, cos_sweep, mach_prime) > thickness_ratio:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


KORN_CL_DIVISOR: float = 10.0  # C_L/(10 cos**3 L) of Korn's equation, Mason eq. 7-4


def korn_drag_divergence_mach(
    thickness_ratio: float, cl: float, sweep_c4_rad: float, kappa: float
) -> float:
    """Drag-divergence Mach by Korn's equation with simple sweep theory.

    ``M_DD = kappa/c - (t/c)/c**2 - cl/(10 c**3)``, ``c = cos L_c4`` (Mason, *Configuration
    Aerodynamics*, ch. 7, eq. 7-4; Malone and Mason, J. Aircraft 1995). Used in question 3
    instead of Torenbeek eq. 7-38 (``2.11-question3.md``, *Drag-divergence law*).

    Parameters
    ----------
    thickness_ratio : float
        Mean t/c of the wing.
    cl : float
        Lift coefficient, >= 0.
    sweep_c4_rad : float
        Quarter-chord sweep.
    kappa : float
        Airfoil technology factor (about 0.95 for supercritical sections in Mason).

    Returns
    -------
    float

    Raises
    ------
    ValueError
        ``cl < 0`` or not finite, ``kappa <= 0`` or not finite, or a result <= 0.

    Examples
    --------
    >>> round(korn_drag_divergence_mach(0.12, 0.0, 0.0, 0.95), 6)
    0.83
    """
    if not (math.isfinite(cl) and cl >= 0.0):
        raise ValueError(f"cl must be >= 0 and finite, got {cl!r}")
    if not (math.isfinite(kappa) and kappa > 0.0):
        raise ValueError(f"kappa must be positive and finite, got {kappa!r}")
    c = math.cos(sweep_c4_rad)
    mach_dd = kappa / c - thickness_ratio / c**2 - cl / (KORN_CL_DIVISOR * c**3)
    if not mach_dd > 0.0:  # also refuses nan
        raise ValueError(f"Korn's M_DD must be positive, got {mach_dd!r}")
    return mach_dd


def korn_kappa(mach_dd: float, thickness_ratio: float, cl: float, sweep_c4_rad: float) -> float:
    """Technology factor kappa of :func:`korn_drag_divergence_mach` that gives ``mach_dd``.

    ``kappa = c M_DD + (t/c)/c + cl/(10 c**2)``, ``c = cos L_c4`` (Mason eq. 7-4 solved for
    kappa).

    Parameters
    ----------
    mach_dd : float
    thickness_ratio : float
    cl : float
        Lift coefficient, >= 0.
    sweep_c4_rad : float

    Returns
    -------
    float

    Raises
    ------
    ValueError
        ``cl < 0``, any argument not finite, or a result <= 0.
    """
    arguments = (mach_dd, thickness_ratio, cl, sweep_c4_rad)
    if not all(math.isfinite(value) for value in arguments):
        raise ValueError(f"every argument must be finite, got {arguments!r}")
    if cl < 0.0:
        raise ValueError(f"cl must be >= 0, got {cl!r}")
    c = math.cos(sweep_c4_rad)
    kappa = c * mach_dd + thickness_ratio / c + cl / (KORN_CL_DIVISOR * c**2)
    if not kappa > 0.0:
        raise ValueError(f"kappa must be positive, got {kappa!r}")
    return kappa


def wave_drag(mach: float, mach_dd: float) -> float:
    """Wave drag ``0.002 [1 + (M - M_DD)/0.1]**4`` for ``M >= M_DD - 0.1``, else 0.

    AAF tema 5 slide 19 with Lock's exponent n = 4 and Delta M = 0.1 (= 20 (M - M_crit)**4,
    ``M_crit = M_DD - 0.1``); C3-continuous at ``M_DD - 0.1``.

    Parameters
    ----------
    mach : float
    mach_dd : float

    Returns
    -------
    float
    """
    x = 1.0 + (mach - mach_dd) / WAVE_DELTA_MACH
    if x <= 0.0:
        return 0.0
    return WAVE_DRAG_AT_MDD * x**WAVE_EXPONENT


def drag_coefficient(
    cl: float, cd0: float, oswald: float, aspect_ratio: float, cd_wave: float
) -> float:
    """Parabolic polar ``C_D = C_D0 + C_L**2 / (pi AR e) + C_DW`` (AAF tema 5).

    Parameters
    ----------
    cl, cd0, oswald, aspect_ratio, cd_wave : float

    Returns
    -------
    float
    """
    return cd0 + cl**2 / (math.pi * aspect_ratio * oswald) + cd_wave
