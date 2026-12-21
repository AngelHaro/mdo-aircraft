"""Weights: operating empty weight split and characteristic weights (SPECIFICATIONS §2.7).

The operating empty weight is a fixed calibrated rest plus the two parts that move with the
design: the wing (Torenbeek, with the maximum zero-fuel weight as reference weight) and the
propulsion group. Masses are in kg and lengths in m: the constant ``K_W`` is the SI value for
masses in kg (the equation is not dimensionally homogeneous; ``W_ref / S`` in N/m**2 would change
the result by g**-0.3).
"""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, get_args

from mdo.aircraft.geometry import AirframeIdentity, WingGeometry, wing
from mdo.common.data import load
from mdo.common.units import KG_PER_LB
from mdo.core.discipline import Discipline
from mdo.core.variables import Value, Variable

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

WeightsMode = Literal["fixed", "remodelled", "anchored"]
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
    k_wing_weight: float = 1.0,
) -> tuple[float, float]:
    """Wing weight and MZFW of a remodelled wing that keeps the A320 structural payload.

    Solves W_w = Torenbeek(wing, MZFW) with
    MZFW = ref.mzfw_kg + (W_w - ref.wing_weight_kg) + (prop_weight_kg - prop_weight_ref_kg)
    and (t/c)_root = ref.root_to_mean_thickness * wing.thickness_mean (step spec #23,
    *Decisions*), by bisection on [0.3, 3] x ref.wing_weight_kg to 1e-9 kg. With
    ``k_wing_weight`` != 1 it solves W_w = ref.wing_weight_kg + k (Torenbeek(wing, MZFW) -
    ref.wing_weight_kg) instead, the same bisection (step spec #116, *Interfaces*): the factor
    scales the change of the wing weight from the A320 wing.

    Parameters
    ----------
    wing : WingGeometry
        Reference trapezoid of the design.
    prop_weight_kg : float
        Propulsion group of the design (both engines).
    prop_weight_ref_kg : float
        Propulsion group of the reference engines (both engines).
    ref : WingWeightReference
    k_wing_weight : float
        Factor on the change of the wing weight; 1 is the plain Torenbeek wing.

    Returns
    -------
    tuple of float
        ``(wing_weight_kg, mzfw_kg)``.

    Raises
    ------
    ValueError
        The root is not bracketed (including no positive MZFW in the bracket), or
        ``k_wing_weight`` not positive and finite.
    """
    _require_positive("k_wing_weight", k_wing_weight)
    root_ratio = ref.root_to_mean_thickness * wing.thickness_mean
    offset_kg = ref.mzfw_kg - ref.wing_weight_kg + (prop_weight_kg - prop_weight_ref_kg)

    def residual(wing_kg: float) -> float:
        return wing_kg - wing_weight_torenbeek_kg(wing, root_ratio, offset_kg + wing_kg, ref.n_ult)

    def residual_scaled(wing_kg: float) -> float:
        torenbeek_kg = wing_weight_torenbeek_kg(wing, root_ratio, offset_kg + wing_kg, ref.n_ult)
        return wing_kg - ref.wing_weight_kg - k_wing_weight * (torenbeek_kg - ref.wing_weight_kg)

    if k_wing_weight != 1.0:  # k = 1 keeps the residual of #23, so its numbers keep every digit
        residual = residual_scaled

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


@dataclass(frozen=True)
class WeightsBreakdown:
    """Operating empty weight split and characteristic weights, in kg."""

    wing_kg: float
    propulsion_kg: float  # 2 (engine + nacelle + pylon)
    rest_kg: float
    oew_kg: float
    mzfw_kg: float
    mlw_kg: float
    mtow_kg: float | None  # fixed, anchored: certificate; remodelled: None (from the mission)


@dataclass(frozen=True)
class CertificateWeights:
    """MTOW, MLW and MZFW of the fixed mode, in kg."""

    mtow_kg: float
    mlw_kg: float
    mzfw_kg: float


_INPUTS: tuple[Variable, ...] = (
    Variable("wing_area_m2", "m**2", ref=120.0),
    Variable("aspect_ratio", "1", ref=10.0),
    Variable("sweep_c4_rad", "rad", ref=0.4),
    Variable("thickness_mean", "1", ref=0.12),
    Variable("engine_weight_kg", "kg", ref=3.0e3),
    Variable("nacelle_weight_kg", "kg", ref=250.0),
    Variable("pylon_weight_kg", "kg", ref=300.0),
)

_OUTPUTS_BOTH: tuple[Variable, ...] = (
    Variable("wing_weight_kg", "kg", ref=8.0e3),
    Variable("propulsion_weight_kg", "kg", ref=7.0e3),
    Variable("oew_kg", "kg", ref=4.5e4),
    Variable("mzfw_kg", "kg", ref=6.0e4),
    Variable("mlw_kg", "kg", ref=6.5e4),
)
_MTOW_OUTPUT = Variable("mtow_kg", "kg", ref=7.5e4)


class WeightsDiscipline(Discipline):
    """OEW split and characteristic weights in the fixed, remodelled or anchored mode.

    Inputs: ``wing_area_m2`` (m**2), ``aspect_ratio``, ``sweep_c4_rad`` (rad),
    ``thickness_mean`` and, per engine, ``engine_weight_kg``, ``nacelle_weight_kg``,
    ``pylon_weight_kg`` (kg). Outputs (kg): ``wing_weight_kg``, ``propulsion_weight_kg``,
    ``oew_kg``, ``mzfw_kg``, ``mlw_kg`` and, in the fixed and anchored modes, ``mtow_kg``.

    - **fixed**: the wing is the A320 reference wing whatever the wing inputs (accepted and
      ignored); MZFW, MLW and MTOW are ``weights_max`` of the variant file, or
      ``certificate`` when given.
    - **remodelled**: wing and MZFW from :func:`remodelled_wing`; MLW = MZFW + (ceo MLW - ceo MZFW);
      no MTOW (it comes from the mission). ``variant`` is ignored.
    - **anchored** (question 3, ``2.11-question3.md``): wing and MZFW from :func:`remodelled_wing`
      with ``prop_weight_ref_kg`` (the LEAP-1A26 group); MZFW and MLW = ``weights_max`` of the
      variant + (that MZFW - the A320 reference MZFW), MTOW = ``weights_max.mtow_kg``. At the
      A320 wing with the reference engines they are the certificate weights.

    Both modes: propulsion = 2 (engine + nacelle + pylon); OEW = ``w_rest_kg`` + wing + propulsion.
    Derivatives are left to finite differences in the core.

    Parameters
    ----------
    mode : {"fixed", "remodelled"}
    reference_dir : str or os.PathLike
        Directory of ``a320_identity.yaml``, ``a320ceo.yaml`` and ``a320neo.yaml``; a relative
        path is resolved against the current working directory.
    w_rest_kg : float
        OEW minus wing and propulsion group, calibrated on the ceo (#28).
    variant : {"ceo", "neo"}
        Certificate weights of the fixed mode.
    prop_weight_ref_kg : float or None
        Propulsion group of the reference engines (both engines): the ceo's in the remodelled
        mode, the LEAP-1A26's in the anchored mode; required in both.
    certificate : CertificateWeights or None
        Fixed mode only: weights that replace ``weights_max`` of the variant file (a chart drawn
        at another weight variant, ``2.10-calibration.md``).
    k_wing_weight : float
        Remodelled and anchored modes: factor on the change of the wing weight from the A320
        wing (:func:`remodelled_wing`); 1 by default.
    name : str or None
        Discipline name; default: the class name.

    Raises
    ------
    ValueError
        Unknown mode or variant, non-positive ``w_rest_kg``, remodelled or anchored mode without
        ``prop_weight_ref_kg``, ``certificate`` outside the fixed mode or with a non-positive
        weight, ``k_wing_weight`` not positive and finite or != 1 in the fixed mode.
    """

    def __init__(
        self,
        mode: WeightsMode,
        reference_dir: str | os.PathLike[str],
        w_rest_kg: float,
        variant: Variant = "ceo",
        prop_weight_ref_kg: float | None = None,
        certificate: CertificateWeights | None = None,
        k_wing_weight: float = 1.0,
        name: str | None = None,
    ) -> None:
        super().__init__(name)
        if mode not in get_args(WeightsMode):
            raise ValueError(f"mode must be one of {get_args(WeightsMode)}, got {mode!r}")
        if variant not in get_args(Variant):
            raise ValueError(f"variant must be one of {get_args(Variant)}, got {variant!r}")
        _require_positive("w_rest_kg", w_rest_kg)
        _require_positive("k_wing_weight", k_wing_weight)
        if mode == "fixed" and k_wing_weight != 1.0:
            raise ValueError("k_wing_weight is only for the remodelled and anchored modes")
        if mode != "fixed":
            if prop_weight_ref_kg is None:
                raise ValueError(f"the {mode} mode needs prop_weight_ref_kg")
            _require_positive("prop_weight_ref_kg", prop_weight_ref_kg)
            if certificate is not None:
                raise ValueError("certificate is only for the fixed mode")
        if certificate is not None:
            _require_positive("certificate.mtow_kg", certificate.mtow_kg)
            _require_positive("certificate.mlw_kg", certificate.mlw_kg)
            _require_positive("certificate.mzfw_kg", certificate.mzfw_kg)
        directory = Path(reference_dir)
        identity = load(directory / "a320_identity.yaml")
        ceo = load(directory / "a320ceo.yaml")
        self.mode: WeightsMode = mode
        self.variant: Variant = variant
        self.w_rest_kg: float = float(w_rest_kg)
        self.prop_weight_ref_kg: float | None = (
            None if prop_weight_ref_kg is None else float(prop_weight_ref_kg)
        )
        self.identity: AirframeIdentity = AirframeIdentity.from_reference(identity)
        self.reference: WingWeightReference = WingWeightReference.from_reference(identity, ceo)
        self.k_wing_weight: float = float(k_wing_weight)
        self.mlw_margin_kg: float = float(ceo.weights_max.mlw_kg - ceo.weights_max.mzfw_kg)
        self.certificate: CertificateWeights | None = None
        if mode != "remodelled":
            weights = certificate
            if weights is None:
                variant_file = ceo if variant == "ceo" else load(directory / "a320neo.yaml")
                weights = variant_file.weights_max
            self.certificate = CertificateWeights(
                mtow_kg=float(weights.mtow_kg),
                mlw_kg=float(weights.mlw_kg),
                mzfw_kg=float(weights.mzfw_kg),
            )

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Wing planform, mean thickness and the three per-engine weights."""
        return _INPUTS

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """Wing, propulsion, OEW, MZFW, MLW; MTOW in the fixed and anchored modes."""
        if self.mode != "remodelled":
            return (*_OUTPUTS_BOTH, _MTOW_OUTPUT)
        return _OUTPUTS_BOTH

    def breakdown(self, inputs: Mapping[str, Value]) -> WeightsBreakdown:
        """Return the weights at ``inputs`` (one value per declared input name)."""
        propulsion_kg = 2.0 * (
            float(inputs["engine_weight_kg"])
            + float(inputs["nacelle_weight_kg"])
            + float(inputs["pylon_weight_kg"])
        )
        mtow_kg: float | None
        if self.mode == "fixed":
            assert self.certificate is not None  # set in __init__
            wing_kg = self.reference.wing_weight_kg
            mzfw_kg = self.certificate.mzfw_kg
            mlw_kg = self.certificate.mlw_kg
            mtow_kg = self.certificate.mtow_kg
        else:
            assert self.prop_weight_ref_kg is not None  # checked in __init__
            planform = wing(
                float(inputs["wing_area_m2"]),
                float(inputs["aspect_ratio"]),
                float(inputs["sweep_c4_rad"]),
                float(inputs["thickness_mean"]),
                self.identity,
            )
            wing_kg, mzfw_kg = remodelled_wing(
                planform,
                propulsion_kg,
                self.prop_weight_ref_kg,
                self.reference,
                self.k_wing_weight,
            )
            if self.mode == "anchored":
                assert self.certificate is not None  # set in __init__
                change_kg = mzfw_kg - self.reference.mzfw_kg
                mzfw_kg = self.certificate.mzfw_kg + change_kg
                mlw_kg = self.certificate.mlw_kg + change_kg
                mtow_kg = self.certificate.mtow_kg
            else:
                mlw_kg = mzfw_kg + self.mlw_margin_kg
                mtow_kg = None
        return WeightsBreakdown(
            wing_kg=wing_kg,
            propulsion_kg=propulsion_kg,
            rest_kg=self.w_rest_kg,
            oew_kg=self.w_rest_kg + wing_kg + propulsion_kg,
            mzfw_kg=mzfw_kg,
            mlw_kg=mlw_kg,
            mtow_kg=mtow_kg,
        )

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return the outputs of :meth:`breakdown` at ``inputs``."""
        weights = self.breakdown(inputs)
        outputs: dict[str, Value] = {
            "wing_weight_kg": weights.wing_kg,
            "propulsion_weight_kg": weights.propulsion_kg,
            "oew_kg": weights.oew_kg,
            "mzfw_kg": weights.mzfw_kg,
            "mlw_kg": weights.mlw_kg,
        }
        if weights.mtow_kg is not None:
            outputs["mtow_kg"] = weights.mtow_kg
        return outputs
