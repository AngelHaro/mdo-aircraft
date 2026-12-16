"""1.0 g buffet-onset lift coefficient of a wing (SPECIFICATIONS §2.6).

Semi-empirical method of Bérard and Isikveren, "Conceptual Design Prediction of the Buffet Envelope
of Transport Aircraft", J. Aircraft 46(5), 2009, 1593-1606, doi:10.2514/1.41367. A seed buffet
curve C_LB(M) of a known wing is carried to the 2-D plane normal to the maximum-thickness line by
simple sweep theory (eqs. 8-13), multiplied by the fractional-change factors of sweep, tip
thickness and tip camber (eqs. 16-17) and carried back with the sweep of the target wing (eqs.
18-21). The seed is the A320 curve of the FCOM buffet-onset chart (step spec #73).
"""

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.interpolate import PchipInterpolator

from mdo.aircraft.aero.drag import X_TMAX_CHORD
from mdo.aircraft.geometry import WingGeometry, sweep_at_chord

# Bérard and Isikveren 2009, Table 6 (all-aircraft fit, ESDU reference-wing convention).
TAU: float = 10.000
K1: float = -0.1024
K2: float = 1.0000
K3: float = 2.4872
K4: float = 0.2963
K5: float = -1.0000
K6: float = 3.1464
BETA: float = 25.353
THETA: float = 2.0364
GAMMA: float = 10.050
TIP_CAMBER_HYPOTHESIS: float = 0.0115  # generic wing of Table 8; A320 tip camber not public


@dataclass(frozen=True)
class BuffetWing:
    """ESDU-convention inputs of the method; angles in rad, thickness and camber as fractions."""

    sweep_c4_rad: float
    aspect_ratio: float
    taper: float
    tip_thickness_ratio: float  # tip-section t/c
    tip_camber: float  # tip-section maximum camber / chord
    x_tmax: float  # chordwise position of maximum thickness

    @classmethod
    def from_wing(cls, wing: WingGeometry, tip_to_mean_thickness: float) -> "BuffetWing":
        """Return the buffet inputs of a reference-trapezoid wing.

        The tip t/c is ``wing.thickness_mean * tip_to_mean_thickness``, the tip camber
        :data:`TIP_CAMBER_HYPOTHESIS` and the maximum-thickness line
        :data:`~mdo.aircraft.aero.drag.X_TMAX_CHORD`.
        """
        return cls(
            sweep_c4_rad=wing.sweep_c4_rad,
            aspect_ratio=wing.aspect_ratio,
            taper=wing.taper_ratio,
            tip_thickness_ratio=wing.thickness_mean * tip_to_mean_thickness,
            tip_camber=TIP_CAMBER_HYPOTHESIS,
            x_tmax=X_TMAX_CHORD,
        )


@dataclass(frozen=True)
class BuffetSeed:
    """Seed buffet-onset curve: Mach (increasing) and C_LB of a known wing."""

    mach: tuple[float, ...]
    cl_b: tuple[float, ...]
    wing: BuffetWing

    def __post_init__(self) -> None:
        """Check equal lengths (at least 2) and a strictly increasing Mach."""
        if len(self.mach) != len(self.cl_b) or len(self.mach) < 2:
            raise ValueError("mach and cl_b must have the same length, at least 2")
        if any(b <= a for a, b in zip(self.mach, self.mach[1:], strict=False)):
            raise ValueError(f"seed mach must be strictly increasing, got {self.mach!r}")

    @classmethod
    def from_reference(cls, design_data: Any, identity: Any) -> "BuffetSeed":
        """Return the A320 FCOM seed curve and wing from the loaded reference trees.

        Curve: ``design_data.buffet_onset_curve.{mach_nd, c_lb_nd}``. Wing: ``identity.wing``
        (``sweep_c4_rad``, ``aspect_ratio_nd``, ``taper_ratio_nd``, ``thickness_tip_nd``), tip
        camber :data:`TIP_CAMBER_HYPOTHESIS`, maximum-thickness line
        :data:`~mdo.aircraft.aero.drag.X_TMAX_CHORD`.
        """
        curve = design_data.buffet_onset_curve
        w = identity.wing
        return cls(
            mach=tuple(float(m) for m in curve.mach_nd),
            cl_b=tuple(float(c) for c in curve.c_lb_nd),
            wing=BuffetWing(
                sweep_c4_rad=float(w.sweep_c4_rad),
                aspect_ratio=float(w.aspect_ratio_nd),
                taper=float(w.taper_ratio_nd),
                tip_thickness_ratio=float(w.thickness_tip_nd),
                tip_camber=TIP_CAMBER_HYPOTHESIS,
                x_tmax=X_TMAX_CHORD,
            ),
        )


def sweep_tmax_rad(wing: BuffetWing) -> float:
    """Sweep of the maximum-thickness line, rad.

    Bérard and Isikveren 2009 eq. 1: tan L_tmax = tan L_c4 + 4/AR (l - 1)/(l + 1) (x_tmax - 0.25),
    the trapezoid sweep conversion of :func:`mdo.aircraft.geometry.sweep_at_chord`.
    """
    return sweep_at_chord(wing.x_tmax, wing.sweep_c4_rad, wing.aspect_ratio, wing.taper)


def alpha(mach_2d: float) -> float:
    """Sweep exponent alpha(M_B,2D) = K1 + K2 M**K3 (Bérard and Isikveren 2009 eq. 3)."""
    return K1 + K2 * mach_2d**K3


def omega(mach_2d: float) -> float:
    """Thickness coefficient omega(M_B,2D) = K4 + K5 M**K6 (Bérard and Isikveren 2009 eq. 5)."""
    return K4 + K5 * mach_2d**K6


def _section_2d(wing: BuffetWing) -> tuple[float, float, float]:
    """Return (L_tmax in degrees, (t/c)_T,2D, c_T,2D) of eqs. 10-13: x_2D = x sec L_tmax."""
    sweep_rad = sweep_tmax_rad(wing)
    cos_sweep = math.cos(sweep_rad)
    return (
        math.degrees(sweep_rad),
        wing.tip_thickness_ratio / cos_sweep,
        wing.tip_camber / cos_sweep,
    )


def fractional_factor(mach_2d: float, seed: BuffetWing, target: BuffetWing) -> float:
    """Return C_LB1,2D / C_LB0,2D = Phi_L Phi_t/c Phi_c (Bérard and Isikveren 2009 eqs. 16-17).

    Phi_L = [1 + tau L0/(tau L0 + 1) dL]**alpha, Phi_t/c = [1 + w t0/(w t0 + 1) dt]**beta,
    Phi_c = [1 + theta c0/(theta c0 + 1) dc]**gamma, with dX = X1/X0 - 1, L the
    maximum-thickness sweep in degrees, t and c the tip t/c and camber in the 2-D plane, and
    alpha, w evaluated at ``mach_2d``.

    Raises
    ------
    ValueError
        Seed L_tmax, (t/c)_T,2D or c_T,2D not positive.
    """
    sweep0_deg, tc0, camber0 = _section_2d(seed)
    if not (sweep0_deg > 0.0 and tc0 > 0.0 and camber0 > 0.0):
        raise ValueError(
            "seed sweep of the maximum-thickness line, tip t/c and tip camber must be positive, "
            f"got {sweep0_deg!r} deg, {tc0!r}, {camber0!r}"
        )
    sweep1_deg, tc1, camber1 = _section_2d(target)
    w = omega(mach_2d)
    phi_sweep = (
        1.0 + TAU * sweep0_deg / (TAU * sweep0_deg + 1.0) * (sweep1_deg / sweep0_deg - 1.0)
    ) ** alpha(mach_2d)
    phi_thickness = (1.0 + w * tc0 / (w * tc0 + 1.0) * (tc1 / tc0 - 1.0)) ** BETA
    phi_camber = (
        1.0 + THETA * camber0 / (THETA * camber0 + 1.0) * (camber1 / camber0 - 1.0)
    ) ** GAMMA
    return phi_sweep * phi_thickness * phi_camber


def buffet_curve(seed: BuffetSeed, target: BuffetWing) -> tuple[np.ndarray, np.ndarray]:
    """Return the buffet-onset curve (mach, cl_b) of ``target``, Mach increasing.

    At every seed point (Bérard and Isikveren 2009 eqs. 8-9, 18-21): M_2D = M0 cos L0,
    C_2D = C0 sec² L0, C_1,2D = C_2D Phi(M_2D), M1 = M_2D sec L1, C1 = C_1,2D cos² L1, with L the
    maximum-thickness sweep of each wing and Phi of :func:`fractional_factor`.
    """
    cos0 = math.cos(sweep_tmax_rad(seed.wing))
    cos1 = math.cos(sweep_tmax_rad(target))
    mach_2d = np.asarray(seed.mach) * cos0
    cl_2d = np.asarray(seed.cl_b) / cos0**2
    phi = np.array([fractional_factor(float(m), seed.wing, target) for m in mach_2d])
    return mach_2d / cos1, cl_2d * phi * cos1**2


def buffet_cl(seed: BuffetSeed, target: BuffetWing, mach: float) -> float:
    """Return the 1.0 g buffet-onset C_LB of ``target`` at ``mach``.

    PCHIP interpolation (``scipy.interpolate.PchipInterpolator``, C¹, no overshoot) of
    :func:`buffet_curve`.

    Raises
    ------
    ValueError
        ``mach`` outside the Mach range of the transformed curve, or an invalid seed.
    """
    mach_1, cl_1 = buffet_curve(seed, target)
    if not (mach_1[0] <= mach <= mach_1[-1]):
        raise ValueError(
            f"mach {mach!r} outside the buffet curve range [{mach_1[0]:.4f}, {mach_1[-1]:.4f}]"
        )
    return float(PchipInterpolator(mach_1, cl_1)(mach))
