"""Cranked wing and wing sections of the drawings (``docs/knowledge/spec/2.4-geometry.md``).

The model optimises the reference trapezoid of :mod:`mdo.aircraft.geometry`; this module draws the
wing that belongs to it: chord constant and unswept inside the fuselage, a straight leading edge
outside it, and a kink where the trailing edge changes direction. Nothing here feeds the model.

The chords are linear in y between the stations 0, side of the fuselage, kink and tip, so the area,
the mean aerodynamic chord and the mean leading edge are exact integrals (step spec #142,
*Interfaces*; definition of the MAC ``2/S int c**2 dy``: TUM equation list, 2.1). Lengths in m, x
from the nose, angles in rad.
"""

import math
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

import numpy

_QUARTER = 0.25  # the sweep and the wing position are given at the quarter chord


def _require_positive(**values: float) -> None:
    for name, value in values.items():
        if not (math.isfinite(value) and value > 0.0):
            raise ValueError(f"{name} must be positive and finite, got {value!r}")


def _require_ratio(**values: float) -> None:
    for name, value in values.items():
        if not (math.isfinite(value) and 0.0 < value <= 1.0):
            raise ValueError(f"{name} must be in (0, 1], got {value!r}")


def _require_kink_inside(side_y_m: float, kink_y_m: float, half_span_m: float) -> None:
    if not side_y_m < kink_y_m < half_span_m:
        raise ValueError(
            f"the kink must be between the side {side_y_m!r} m and the tip {half_span_m!r} m, "
            f"got {kink_y_m!r} m"
        )


def kink_station_m(
    area_m2: float,
    span_m: float,
    side_y_m: float,
    side_chord_m: float,
    kink_chord_m: float,
    tip_chord_m: float,
) -> float:
    """Spanwise station of the kink that gives the wing its area.

    Solves ``S/2 = c_s r + (c_s + c_k)/2 (k - r) + (c_k + c_t)/2 (h - k)`` for ``k``, with ``r``
    the side of the fuselage and ``h`` the half span (step spec #142, *Interfaces*).

    Parameters
    ----------
    area_m2 : float
        Wing area S, the part inside the fuselage included.
    span_m : float
        Span without tip devices.
    side_y_m : float
        Side of the fuselage, from the centreline.
    side_chord_m, kink_chord_m, tip_chord_m : float
        Chords at the side of the fuselage, the kink and the tip.

    Returns
    -------
    float
        Station in m from the centreline.

    Raises
    ------
    ValueError
        An argument not positive and finite, a kink or tip chord over the side chord, side and tip
        chords equal (any kink gives the same area), a kink outside (side, tip).

    Examples
    --------
    >>> kink_station_m(26.0, 10.0, 1.0, 4.0, 2.0, 1.0)  # 4 + 3 (k - 1) + 1.5 (5 - k) = 13
    3.0
    """
    _require_positive(
        area_m2=area_m2,
        span_m=span_m,
        side_y_m=side_y_m,
        side_chord_m=side_chord_m,
        kink_chord_m=kink_chord_m,
        tip_chord_m=tip_chord_m,
    )
    _require_ratio(
        kink_chord_ratio=kink_chord_m / side_chord_m, tip_chord_ratio=tip_chord_m / side_chord_m
    )
    if tip_chord_m == side_chord_m:
        raise ValueError("the kink station is undefined for equal side and tip chords")
    half_span_m = span_m / 2.0
    kink_y_m = (
        area_m2
        - (side_chord_m - kink_chord_m) * side_y_m
        - (kink_chord_m + tip_chord_m) * half_span_m
    ) / (side_chord_m - tip_chord_m)
    _require_kink_inside(side_y_m, kink_y_m, half_span_m)
    return kink_y_m


@dataclass(frozen=True)
class CrankedReference:
    """What the drawn wing keeps from the A320, m."""

    side_y_m: float  # side of the fuselage, width / 2
    kink_y_m: float
    kink_chord_ratio: float  # kink / side chord
    tip_chord_ratio: float  # tip / side chord
    quarter_chord_x_m: float  # MAC quarter chord from the nose, fixed

    @classmethod
    def from_reference(cls, identity: Any, balance: Any) -> "CrankedReference":
        """From the loaded identity and balance files.

        The published root chord is the chord at the side of the fuselage, where the Airbus figure
        dimensions it. The balance stations start ``nose_station_m`` ahead of the nose.

        Parameters
        ----------
        identity : Any
            Loaded ``a320_identity.yaml`` (``class_a.fuselage.width_m``, ``wing``).
        balance : Any
            Loaded ``question3/a320_balance.yaml`` (``certified_cg``, ``engine_position``).

        Returns
        -------
        CrankedReference
        """
        w = identity.wing
        side_y_m = identity.class_a.fuselage.width_m / 2.0
        cg = balance.certified_cg
        return cls(
            side_y_m=side_y_m,
            kink_y_m=kink_station_m(
                w.area_m2, w.span_m, side_y_m, w.root_chord_m, w.kink_chord_m, w.tip_chord_m
            ),
            kink_chord_ratio=w.kink_chord_m / w.root_chord_m,
            tip_chord_ratio=w.tip_chord_m / w.root_chord_m,
            quarter_chord_x_m=cg.lemac_station_m
            + _QUARTER * cg.reference_chord_m
            - balance.engine_position.nose_station_m,
        )


@dataclass(frozen=True)
class CrankedWing:
    """Drawn wing: chord constant and unswept inside the fuselage, straight leading edge outside.

    x from the nose, m; angles in rad.
    """

    area_m2: float
    span_m: float
    y_m: tuple[float, float, float, float]  # 0, side, kink, tip
    leading_edge_x_m: tuple[float, float, float, float]
    chord_m: tuple[float, float, float, float]
    mac_m: float
    sweep_le_rad: float
    sweep_c4_rad: float  # of the outer panel

    def _at(self, y_m: float, values: tuple[float, ...]) -> float:
        if not 0.0 <= y_m <= self.y_m[-1]:
            raise ValueError(f"y_m must be in [0, {self.y_m[-1]!r}], got {y_m!r}")
        return float(numpy.interp(y_m, self.y_m, values))

    def chord_at(self, y_m: float) -> float:
        """Chord at a spanwise station, m.

        Raises
        ------
        ValueError
            ``y_m`` outside [0, half span].
        """
        return self._at(y_m, self.chord_m)

    def leading_edge_at(self, y_m: float) -> float:
        """Leading edge at a spanwise station, m from the nose.

        Raises
        ------
        ValueError
            ``y_m`` outside [0, half span].
        """
        return self._at(y_m, self.leading_edge_x_m)


def _integral_of_product(
    y_m: tuple[float, ...], a: tuple[float, ...], b: tuple[float, ...]
) -> float:
    """Exact integral over y of the product of two piecewise-linear functions given at ``y_m``."""
    return sum(
        (y1 - y0) * (2.0 * a0 * b0 + a0 * b1 + a1 * b0 + 2.0 * a1 * b1) / 6.0
        for (y0, y1), (a0, a1), (b0, b1) in zip(
            pairwise(y_m), pairwise(a), pairwise(b), strict=True
        )
    )


def cranked_wing(
    area_m2: float, span_m: float, sweep_c4_rad: float, reference: CrankedReference
) -> CrankedWing:
    """Drawn wing of a design: the kink, the chord ratios and the MAC quarter chord of the A320.

    With ``c_s`` from the area, ``tan L_LE = tan L_c4 + (c_k - c_t)/(4 (h - k))`` and
    ``x_LE = x_side + tan L_LE max(y - r, 0)``; ``x_side`` puts a quarter of the MAC behind the mean
    leading edge ``2/S int c x_LE dy`` at ``reference.quarter_chord_x_m`` (step spec #142,
    *Interfaces*).

    Parameters
    ----------
    area_m2 : float
        Wing area S, the part inside the fuselage included.
    span_m : float
        Span without tip devices.
    sweep_c4_rad : float
        Quarter-chord sweep of the outer panel, below pi/2.
    reference : CrankedReference

    Returns
    -------
    CrankedWing

    Raises
    ------
    ValueError
        An argument or a length of ``reference`` not positive and finite, a sweep of pi/2 or more, a
        chord ratio outside (0, 1], a kink outside (side, tip).
    """
    _require_positive(
        area_m2=area_m2,
        span_m=span_m,
        sweep_c4_rad=sweep_c4_rad,
        side_y_m=reference.side_y_m,
        kink_y_m=reference.kink_y_m,
        quarter_chord_x_m=reference.quarter_chord_x_m,
    )
    if not sweep_c4_rad < math.pi / 2.0:
        raise ValueError(f"sweep_c4_rad must be below pi/2, got {sweep_c4_rad!r}")
    kink_ratio, tip_ratio = reference.kink_chord_ratio, reference.tip_chord_ratio
    _require_ratio(kink_chord_ratio=kink_ratio, tip_chord_ratio=tip_ratio)
    side, kink, half_span = reference.side_y_m, reference.kink_y_m, span_m / 2.0
    _require_kink_inside(side, kink, half_span)

    side_chord_m = area_m2 / (
        2.0 * side
        + (1.0 + kink_ratio) * (kink - side)
        + (kink_ratio + tip_ratio) * (half_span - kink)
    )
    kink_chord_m, tip_chord_m = kink_ratio * side_chord_m, tip_ratio * side_chord_m
    y_m = (0.0, side, kink, half_span)
    chord_m = (side_chord_m, side_chord_m, kink_chord_m, tip_chord_m)
    tan_le = math.tan(sweep_c4_rad) + _QUARTER * (kink_chord_m - tip_chord_m) / (half_span - kink)
    offset_m = (0.0, 0.0, tan_le * (kink - side), tan_le * (half_span - side))
    mac_m = 2.0 / area_m2 * _integral_of_product(y_m, chord_m, chord_m)
    mean_offset_m = 2.0 / area_m2 * _integral_of_product(y_m, chord_m, offset_m)
    side_x_m = reference.quarter_chord_x_m - _QUARTER * mac_m - mean_offset_m
    return CrankedWing(
        area_m2=area_m2,
        span_m=span_m,
        y_m=y_m,
        leading_edge_x_m=tuple(side_x_m + offset for offset in offset_m),
        chord_m=chord_m,
        mac_m=mac_m,
        sweep_le_rad=math.atan(tan_le),
        sweep_c4_rad=sweep_c4_rad,
    )


def section_thickness(thickness_mean: float, identity: Any) -> tuple[float, float, float]:
    """t/c at side, kink and tip: the A320's times thickness_mean / 0.119.

    Root, kink and tip move together (SPECIFICATIONS §1.5); 0.119 is the mean of the identity file.

    Parameters
    ----------
    thickness_mean : float
        Mean t/c of the design, as a fraction.
    identity : Any
        Loaded ``a320_identity.yaml``.

    Returns
    -------
    tuple[float, float, float]
        Thickness ratios as fractions.

    Raises
    ------
    ValueError
        ``thickness_mean`` not positive and finite.
    """
    _require_positive(thickness_mean=thickness_mean)
    w = identity.wing
    scale = thickness_mean / w.thickness_mean_nd
    return (
        w.thickness_root_nd * scale,
        w.thickness_kink_nd * scale,
        w.thickness_tip_nd * scale,
    )


def section(
    airfoil: Any, chord_m: float, thickness: float
) -> tuple[numpy.ndarray, numpy.ndarray, numpy.ndarray]:
    """x, upper z and lower z in m: ordinates times thickness / airfoil.thickness_nd.

    Scaling both ordinates scales the camber with the thickness; no twist. A drawing hypothesis: the
    A320 sections are not public.

    Parameters
    ----------
    airfoil : Any
        ``airfoil`` of the loaded ``a320_drawing.yaml`` (``x_nd``, ``upper_nd``, ``lower_nd``,
        ``thickness_nd``).
    chord_m : float
    thickness : float
        t/c of the section, as a fraction.

    Returns
    -------
    tuple[numpy.ndarray, numpy.ndarray, numpy.ndarray]
        Stations from the leading edge, upper and lower ordinates from the chord line.

    Raises
    ------
    ValueError
        ``chord_m`` or ``thickness`` not positive and finite.
    """
    _require_positive(chord_m=chord_m, thickness=thickness)
    scale_m = chord_m * thickness / airfoil.thickness_nd
    return (
        chord_m * numpy.asarray(airfoil.x_nd),
        scale_m * numpy.asarray(airfoil.upper_nd),
        scale_m * numpy.asarray(airfoil.lower_nd),
    )
