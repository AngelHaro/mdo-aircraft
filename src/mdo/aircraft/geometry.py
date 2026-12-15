"""Geometry of the aircraft from the design variables (SPECIFICATIONS §2.4).

The wing is the **reference trapezoid** defined by the area, the aspect ratio, the A320 taper
ratio and the quarter-chord sweep; no kink is modelled, and the trapezoid's mean aerodynamic chord
is reported against the real cranked wing's. Every function is pure: it reads loaded reference data
(:func:`mdo.common.data.load`) or plain numbers and returns frozen dataclasses in SI units.
"""

import math
from dataclasses import dataclass
from typing import Any

_THICKNESS_MAX = 0.3  # upper bound of the mean t/c accepted (step spec #16, *Errors*)
_SWEEP_MAX_RAD = math.radians(60.0)  # sweep accepted in [0, 60 deg) (step spec #16, *Errors*)


def _require_positive(name: str, value: float) -> None:
    if not (math.isfinite(value) and value > 0.0):
        raise ValueError(f"{name} must be positive and finite, got {value!r}")


@dataclass(frozen=True)
class AirframeIdentity:
    """Class-A data of the A320 that geometry needs (SPECIFICATIONS §1.5)."""

    fuselage_length_m: float
    fuselage_width_m: float
    sharklet_span_increment_m: float
    reference_wing_area_m2: float  # A320 area that sizes the fixed tails
    taper_ratio: float

    @classmethod
    def from_reference(cls, identity: Any) -> "AirframeIdentity":
        """From the loaded ``a320_identity.yaml`` (class_a.fuselage, class_a.airport, wing).

        Parameters
        ----------
        identity : Any
            The tree returned by :func:`mdo.common.data.load` for ``a320_identity.yaml``.

        Returns
        -------
        AirframeIdentity
        """
        return cls(
            fuselage_length_m=identity.class_a.fuselage.length_m,
            fuselage_width_m=identity.class_a.fuselage.width_m,
            sharklet_span_increment_m=identity.class_a.airport.sharklet_span_increment_m,
            reference_wing_area_m2=identity.wing.area_m2,
            taper_ratio=identity.wing.taper_ratio_nd,
        )


@dataclass(frozen=True)
class WingGeometry:
    """Reference-trapezoid wing; lengths in m, angles in rad, thickness as a fraction."""

    area_m2: float
    aspect_ratio: float
    sweep_c4_rad: float
    thickness_mean: float
    taper_ratio: float
    span_m: float  # wing without tip devices
    span_total_m: float  # span_m + sharklet increment
    root_chord_m: float
    tip_chord_m: float
    mac_m: float
    sweep_le_rad: float
    sweep_c2_rad: float


def _sweep_at(x_chord: float, sweep_c4_rad: float, aspect_ratio: float, taper: float) -> float:
    """Sweep of the chord line at fraction ``x_chord`` of a straight-tapered wing.

    tan L_x = tan L_c4 - 4/AR (x - 1/4) (1 - l)/(1 + l) (TUM equation list, sweep conversion of a
    trapezoidal wing; step spec #16 *Interfaces*).
    """
    tan_x = math.tan(sweep_c4_rad) - 4.0 / aspect_ratio * (x_chord - 0.25) * (1.0 - taper) / (
        1.0 + taper
    )
    return math.atan(tan_x)


def wing(
    area_m2: float,
    aspect_ratio: float,
    sweep_c4_rad: float,
    thickness_mean: float,
    identity: AirframeIdentity,
) -> WingGeometry:
    """Planform of the reference trapezoid.

    Parameters
    ----------
    area_m2 : float
        Reference wing area S.
    aspect_ratio : float
        AR = b**2 / S.
    sweep_c4_rad : float
        Quarter-chord sweep, in [0, 60 deg).
    thickness_mean : float
        Mean thickness ratio t/c as a fraction, in (0, 0.3).
    identity : AirframeIdentity
        Gives the taper ratio and the sharklet span increment.

    Returns
    -------
    WingGeometry

    Raises
    ------
    ValueError
        Non-positive or non-finite area or aspect ratio, thickness or sweep out of range.
    """
    _require_positive("area_m2", area_m2)
    _require_positive("aspect_ratio", aspect_ratio)
    if not (math.isfinite(thickness_mean) and 0.0 < thickness_mean < _THICKNESS_MAX):
        raise ValueError(f"thickness_mean must be in (0, {_THICKNESS_MAX}), got {thickness_mean!r}")
    if not (math.isfinite(sweep_c4_rad) and 0.0 <= sweep_c4_rad < _SWEEP_MAX_RAD):
        raise ValueError(f"sweep_c4_rad must be in [0, 60 deg), got {sweep_c4_rad!r}")
    taper = identity.taper_ratio
    span_m = math.sqrt(aspect_ratio * area_m2)  # AR = b**2 / S
    root_chord_m = 2.0 * area_m2 / (span_m * (1.0 + taper))  # S = b c_r (1 + l) / 2
    # MAC of a trapezoid: 2/3 c_r (1 + l + l**2) / (1 + l) (TUM equation list, eq. 2.1)
    mac_m = 2.0 / 3.0 * root_chord_m * (1.0 + taper + taper**2) / (1.0 + taper)
    return WingGeometry(
        area_m2=area_m2,
        aspect_ratio=aspect_ratio,
        sweep_c4_rad=sweep_c4_rad,
        thickness_mean=thickness_mean,
        taper_ratio=taper,
        span_m=span_m,
        span_total_m=span_m + identity.sharklet_span_increment_m,
        root_chord_m=root_chord_m,
        tip_chord_m=taper * root_chord_m,
        mac_m=mac_m,
        sweep_le_rad=_sweep_at(0.0, sweep_c4_rad, aspect_ratio, taper),
        sweep_c2_rad=_sweep_at(0.5, sweep_c4_rad, aspect_ratio, taper),
    )
