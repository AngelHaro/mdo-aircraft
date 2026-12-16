"""Weights: operating empty weight split and characteristic weights (SPECIFICATIONS §2.7).

The operating empty weight is a fixed calibrated rest plus the two parts that move with the
design: the wing (Torenbeek, with the maximum zero-fuel weight as reference weight) and the
propulsion group. Masses are in kg; Torenbeek's equation is homogeneous in ``W_ref / S``, so it is
used in kg and m directly.
"""

import math
from dataclasses import dataclass
from typing import Any, Literal

from mdo.aircraft.geometry import AirframeIdentity, WingGeometry, wing
from mdo.common.units import KG_PER_LB

# CS 25.337(b) and CS 25.303 as in the UPM course notes (Mantenimiento y Certificación, 9.3 and
# "CS 25.303 Factor de seguridad").
N_LIM_MIN: float = 2.5
N_LIM_MAX: float = 3.8
SAFETY_FACTOR: float = 1.5
# Torenbeek, Synthesis of Subsonic Airplane Design (1976) §8.4.1 eq. 8-12, as on AAF tema 14
# slide 11; constants for aircraft above 5670 kg (Scholz, HAW Aircraft Design ch. 10 eq. 10.6;
# AeroSandbox torenbeek_weights.mass_wing_simple).
K_W: float = 6.67e-3
B_REF_M: float = 1.905

WeightsMode = Literal["fixed", "remodelled"]
Variant = Literal["ceo", "neo"]


def _require_positive(name: str, value: float) -> None:
    if not (math.isfinite(value) and value > 0.0):
        raise ValueError(f"{name} must be positive and finite, got {value!r}")


def limit_load_factor(mtow_kg: float) -> float:
    """Positive limit manoeuvring load factor of CS 25.337(b).

    n_lim = min(3.8, max(2.5, 2.1 + 24000 / (W + 10000))), W = MTOW in lb.

    Parameters
    ----------
    mtow_kg : float
        Maximum take-off weight.

    Returns
    -------
    float

    Raises
    ------
    ValueError
        Non-positive or non-finite ``mtow_kg``.

    Examples
    --------
    >>> limit_load_factor(78000.0)
    2.5
    """
    _require_positive("mtow_kg", mtow_kg)
    mtow_lb = mtow_kg / KG_PER_LB
    formula = 2.1 + 24000.0 / (mtow_lb + 10000.0)  # CS 25.337(b)
    return min(N_LIM_MAX, max(N_LIM_MIN, formula))


def ultimate_load_factor(mtow_kg: float) -> float:
    """Ultimate load factor: CS 25.303 safety factor times :func:`limit_load_factor`.

    Parameters
    ----------
    mtow_kg : float
        Maximum take-off weight.

    Returns
    -------
    float
    """
    return SAFETY_FACTOR * limit_load_factor(mtow_kg)


def wing_weight_torenbeek_kg(
    wing: WingGeometry,
    root_thickness_ratio: float,
    reference_weight_kg: float,
    n_ult: float,
) -> float:
    """Wing mass by Torenbeek (1976) eq. 8-12, main gear on the wing (factor 1.0).

    W_w = W_ref k_w b_s**0.75 [1 + sqrt(b_ref/b_s)] n_ult**0.55 ((b_s/t_r)/(W_ref/S))**0.30,
    with b_s = b / cos(sweep_c2) the structural span and t_r = (t/c)_root c_root.

    Parameters
    ----------
    wing : WingGeometry
        Reference trapezoid (span, root chord, half-chord sweep, area).
    root_thickness_ratio : float
        (t/c) at the root, as a fraction.
    reference_weight_kg : float
        W_ref; the maximum zero-fuel weight in this project.
    n_ult : float
        Ultimate load factor.

    Returns
    -------
    float
        Wing mass in kg.

    Raises
    ------
    ValueError
        Non-positive or non-finite thickness ratio, reference weight or load factor.
    """
    _require_positive("root_thickness_ratio", root_thickness_ratio)
    _require_positive("reference_weight_kg", reference_weight_kg)
    _require_positive("n_ult", n_ult)
    span_struct_m = wing.span_m / math.cos(wing.sweep_c2_rad)
    root_thickness_m = root_thickness_ratio * wing.root_chord_m
    wing_loading = reference_weight_kg / wing.area_m2
    return (
        reference_weight_kg
        * K_W
        * span_struct_m**0.75
        * (1.0 + math.sqrt(B_REF_M / span_struct_m))
        * n_ult**0.55
        * ((span_struct_m / root_thickness_m) / wing_loading) ** 0.30
    )


@dataclass(frozen=True)
class WingWeightReference:
    """The A320 wing weight, computed once from the reference files."""

    wing_weight_kg: float  # Torenbeek on the identity wing, MZFW ceo max, n_ult
    mzfw_kg: float  # a320ceo weights_max.mzfw_kg
    root_to_mean_thickness: float  # identity thickness_root / thickness_mean
    n_ult: float

    @classmethod
    def from_reference(cls, identity: Any, ceo: Any) -> "WingWeightReference":
        """From the loaded ``a320_identity.yaml`` and ``a320ceo.yaml``.

        ``n_ult`` is :func:`ultimate_load_factor` at the lower bound of
        ``class_a.weight_class.mtow_range_kg`` (the largest formula value of the band).

        Parameters
        ----------
        identity : Any
            Loaded ``a320_identity.yaml``.
        ceo : Any
            Loaded ``a320ceo.yaml``.

        Returns
        -------
        WingWeightReference
        """
        w = identity.wing
        n_ult = ultimate_load_factor(float(identity.class_a.weight_class.mtow_range_kg[0]))
        ratio = w.thickness_root_nd / w.thickness_mean_nd
        planform = wing(
            w.area_m2,
            w.aspect_ratio_nd,
            w.sweep_c4_rad,
            w.thickness_mean_nd,
            AirframeIdentity.from_reference(identity),
        )
        mzfw_kg = float(ceo.weights_max.mzfw_kg)
        return cls(
            wing_weight_kg=wing_weight_torenbeek_kg(
                planform, ratio * w.thickness_mean_nd, mzfw_kg, n_ult
            ),
            mzfw_kg=mzfw_kg,
            root_to_mean_thickness=ratio,
            n_ult=n_ult,
        )


_BRACKET = (0.3, 3.0)  # bisection bracket of the wing weight, x ref.wing_weight_kg
_XTOL_KG = 1e-9


def remodelled_wing(
    wing: WingGeometry,
    prop_weight_kg: float,
    prop_weight_ref_kg: float,
    ref: WingWeightReference,
) -> tuple[float, float]:
    """Wing weight and MZFW of a remodelled wing that keeps the A320 structural payload.

    Solves W_w = Torenbeek(wing, MZFW) with
    MZFW = ref.mzfw_kg + (W_w - ref.wing_weight_kg) + (prop_weight_kg - prop_weight_ref_kg)
    and (t/c)_root = ref.root_to_mean_thickness * wing.thickness_mean (step spec #23,
    *Decisions*), by bisection on [0.3, 3] x ref.wing_weight_kg to 1e-9 kg.

    Parameters
    ----------
    wing : WingGeometry
        Reference trapezoid of the design.
    prop_weight_kg : float
        Propulsion group of the design (both engines).
    prop_weight_ref_kg : float
        Propulsion group of the ceo reference (both engines).
    ref : WingWeightReference

    Returns
    -------
    tuple of float
        ``(wing_weight_kg, mzfw_kg)``.

    Raises
    ------
    ValueError
        The root is not bracketed (including no positive MZFW in the bracket).
    """
    root_ratio = ref.root_to_mean_thickness * wing.thickness_mean
    offset_kg = ref.mzfw_kg - ref.wing_weight_kg + (prop_weight_kg - prop_weight_ref_kg)

    def residual(wing_kg: float) -> float:
        return wing_kg - wing_weight_torenbeek_kg(wing, root_ratio, offset_kg + wing_kg, ref.n_ult)

    lo = _BRACKET[0] * ref.wing_weight_kg
    hi = _BRACKET[1] * ref.wing_weight_kg
    if not offset_kg + lo > 0.0:  # MZFW grows with W_w: positive at lo means positive everywhere
        raise ValueError(f"root not bracketed: MZFW {offset_kg + lo!r} kg at the lower end")
    f_lo = residual(lo)
    f_hi = residual(hi)
    if f_lo * f_hi > 0.0:
        raise ValueError(f"root not bracketed in [{lo!r}, {hi!r}] kg: f = {f_lo!r}, {f_hi!r}")
    while hi - lo > _XTOL_KG:
        mid = 0.5 * (lo + hi)
        if mid in (lo, hi):  # float resolution reached
            break
        f_mid = residual(mid)
        if (f_mid > 0.0) == (f_lo > 0.0):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
    wing_kg = 0.5 * (lo + hi)
    return wing_kg, offset_kg + wing_kg
