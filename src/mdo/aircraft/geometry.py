"""Geometry of the aircraft from the design variables (SPECIFICATIONS §2.4).

The wing is the **reference trapezoid** defined by the area, the aspect ratio, the A320 taper
ratio and the quarter-chord sweep; no kink is modelled, and the trapezoid's mean aerodynamic chord
is reported against the real cranked wing's. Every function is pure: it reads loaded reference data
(:func:`mdo.common.data.load`) or plain numbers and returns frozen dataclasses in SI units.
"""

import math
from dataclasses import dataclass
from typing import Any, Literal, get_args

from mdo.common.units import M2_PER_FT2, M_PER_FT

# Sforza, "Wetted and projected area relationships in commercial airplane design", Aerospace
# 12(6) 462, 2025; areas in ft2, lengths in ft.
_SFORZA_WING_WET_RATIO = 1.66  # S_wet = 1.66 S (eq. 6)
_SFORZA_FUSELAGE_COEFF = 1.98  # S_wet = 1.98 (l d)**1.03 (eq. 9)
_SFORZA_FUSELAGE_EXP = 1.03
_SFORZA_HT_COEFF = 0.93  # S_wet = 0.93 S**0.91 (eq. 12)
_SFORZA_HT_EXP = 0.91
_SFORZA_VT_RATIO = 0.41  # S_wet = 0.41 S (eq. 14)
_SFORZA_NACELLES_RATIO = 0.4  # both nacelles, BPR 4-8: S_wet = 0.4 S (eq. 21)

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


def sweep_at_chord(x_chord: float, sweep_c4_rad: float, aspect_ratio: float, taper: float) -> float:
    """Sweep of the chord line at fraction ``x_chord`` of a straight-tapered surface.

    tan L_x = tan L_c4 - 4/AR (x - 1/4) (1 - l)/(1 + l) (TUM equation list, sweep conversion of a
    trapezoidal wing; step spec #16 *Interfaces*). Public form of the helper :func:`wing` uses.

    Parameters
    ----------
    x_chord : float
        Chord fraction of the line (0 leading edge, 1 trailing edge).
    sweep_c4_rad : float
        Quarter-chord sweep.
    aspect_ratio : float
        Aspect ratio of the surface.
    taper : float
        Taper ratio c_t / c_r.

    Returns
    -------
    float
        Sweep in rad.
    """
    return _sweep_at(x_chord, sweep_c4_rad, aspect_ratio, taper)


def trapezoid_mac_m(area_m2: float, span_m: float, taper: float) -> float:
    """Mean aerodynamic chord of a straight-tapered surface.

    ``c_r = 2 S / (b (1 + l))``, ``MAC = 2/3 c_r (1 + l + l**2)/(1 + l)`` (TUM equation list,
    eq. 2.1, as in :func:`wing`). A fin is passed as its mirrored surface (2 S_V, 2 h).

    Parameters
    ----------
    area_m2 : float
        Planform area S.
    span_m : float
        Span b.
    taper : float
        Taper ratio, in (0, 1].

    Returns
    -------
    float
        MAC in m.

    Raises
    ------
    ValueError
        Non-positive area or span, or taper outside (0, 1].
    """
    _require_positive("area_m2", area_m2)
    _require_positive("span_m", span_m)
    if not (math.isfinite(taper) and 0.0 < taper <= 1.0):
        raise ValueError(f"taper must be in (0, 1], got {taper!r}")
    root_chord_m = 2.0 * area_m2 / (span_m * (1.0 + taper))
    return 2.0 / 3.0 * root_chord_m * (1.0 + taper + taper**2) / (1.0 + taper)


def wing_strip_area_m2(wing: WingGeometry, y_inner_m: float, y_outer_m: float) -> float:
    """Planform area of both half-wings between two spanwise stations of the reference trapezoid.

    The chord is linear in y: ``c(y) = c_r - (c_r - c_t) 2 y / b``; the area of both halves is
    ``2 (y_o - y_i) (c(y_i) + c(y_o)) / 2``.

    Parameters
    ----------
    wing : WingGeometry
    y_inner_m, y_outer_m : float
        Stations from the centreline, ``0 <= y_inner_m < y_outer_m <= b/2``.

    Returns
    -------
    float
        Area in m2.

    Raises
    ------
    ValueError
        Stations out of order or outside the half-span.
    """
    half_span_m = wing.span_m / 2.0
    if not (0.0 <= y_inner_m < y_outer_m <= half_span_m):
        raise ValueError(
            f"need 0 <= y_inner_m < y_outer_m <= b/2 = {half_span_m!r}, "
            f"got {y_inner_m!r}, {y_outer_m!r}"
        )

    def chord_m(y_m: float) -> float:
        return wing.root_chord_m - (wing.root_chord_m - wing.tip_chord_m) * y_m / half_span_m

    return (y_outer_m - y_inner_m) * (chord_m(y_inner_m) + chord_m(y_outer_m))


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


@dataclass(frozen=True)
class EngineInstallation:
    """Measured installation of one engine under the A320 wing (Airbus AC, rev. May 01/23)."""

    nacelle_diameter_ratio: float  # max nacelle width / D_fan (AC section 2-12)
    axis_height_m: float  # engine axis above ground at MRW = N1 low point + max width / 2


EngineName = Literal["cfm56_5b4", "leap_1a26"]


def _mean_mrw_clearance_m(airbus_ac: Any, engine: EngineName) -> float:
    """Mean nacelle low-point (N1) clearance at MRW over the CG range (AC section 2-3)."""
    clearance = airbus_ac.nacelle_ground_clearance
    if engine == "cfm56_5b4":
        low_m, high_m = clearance.ceo_cfm56_5b.mrw_range_m
        return (low_m + high_m) / 2.0
    neo = clearance.neo_leap_1a
    return (neo.mrw_fwd_cg_m + neo.mrw_aft_cg_m) / 2.0


def installation_from_reference(
    airbus_ac: Any, engines: Any, engine: EngineName
) -> EngineInstallation:
    """Measured installation of ``engine`` from the loaded reference files (#15).

    Ratio = ``nacelle.max_width_m / fan_diameter_m``; axis height = mean MRW N1 clearance (ceo:
    ``mrw_range_m``; neo: ``mrw_fwd_cg_m`` and ``mrw_aft_cg_m``) + ``max_width_m / 2``, the
    inverse of primer eq. 44.

    Parameters
    ----------
    airbus_ac : Any
        Loaded ``a320_airbus_ac.yaml``.
    engines : Any
        Loaded ``engines.yaml``.
    engine : {"cfm56_5b4", "leap_1a26"}

    Returns
    -------
    EngineInstallation

    Raises
    ------
    ValueError
        ``engine`` is not one of :data:`EngineName`.
    """
    if engine not in get_args(EngineName):
        raise ValueError(f"engine must be one of {get_args(EngineName)}, got {engine!r}")
    data = getattr(engines, engine)
    width_m = data.nacelle.max_width_m
    return EngineInstallation(
        nacelle_diameter_ratio=width_m / data.fan_diameter_m,
        axis_height_m=_mean_mrw_clearance_m(airbus_ac, engine) + width_m / 2.0,
    )


@dataclass(frozen=True)
class NacelleCalibration:
    """Nacelle length per fan diameter, calibrated once on the ceo (decision 13)."""

    length_ratio: float  # L_nac / D_fan


def calibrate_nacelle_length(identity: AirframeIdentity, engines: Any) -> NacelleCalibration:
    """Length ratio that gives one CFM56-5B4 cylinder nacelle the wetted area of Sforza eq. 21.

    Sforza eq. 21 (BPR 4-8) is read as the total of both nacelles: one nacelle has
    ``0.4 S_A320 / 2``, with the measured nacelle width (Airbus AC 2-12) as the cylinder diameter.

    Parameters
    ----------
    identity : AirframeIdentity
        Gives the A320 reference wing area.
    engines : Any
        Loaded ``engines.yaml``; only ``cfm56_5b4`` is read.

    Returns
    -------
    NacelleCalibration
    """
    ceo = engines.cfm56_5b4
    one_nacelle_wet_m2 = _SFORZA_NACELLES_RATIO * identity.reference_wing_area_m2 / 2.0
    length_m = one_nacelle_wet_m2 / (math.pi * ceo.nacelle.max_width_m)
    return NacelleCalibration(length_ratio=length_m / ceo.fan_diameter_m)


@dataclass(frozen=True)
class Nacelle:
    """One nacelle as a cylinder and its low-point ground clearance at MRW."""

    fan_diameter_m: float
    diameter_m: float  # nacelle_diameter_ratio * D_fan
    length_m: float  # length_ratio * D_fan
    wetted_area_m2: float  # one nacelle: pi D_nac L_nac
    ground_clearance_m: float  # axis_height - D_nac / 2 (primer eq. 44), at MRW


def nacelle(
    fan_diameter_m: float, installation: EngineInstallation, calibration: NacelleCalibration
) -> Nacelle:
    """Nacelle of a fan of diameter ``fan_diameter_m`` in the given installation.

    Parameters
    ----------
    fan_diameter_m : float
        Fan diameter D_fan.
    installation : EngineInstallation
        Width ratio and engine-axis height.
    calibration : NacelleCalibration
        Length ratio.

    Returns
    -------
    Nacelle

    Raises
    ------
    ValueError
        Non-positive or non-finite fan diameter.
    """
    _require_positive("fan_diameter_m", fan_diameter_m)
    diameter_m = installation.nacelle_diameter_ratio * fan_diameter_m
    length_m = calibration.length_ratio * fan_diameter_m
    return Nacelle(
        fan_diameter_m=fan_diameter_m,
        diameter_m=diameter_m,
        length_m=length_m,
        wetted_area_m2=math.pi * diameter_m * length_m,  # cylinder side surface
        ground_clearance_m=installation.axis_height_m - diameter_m / 2.0,  # primer eq. 44
    )


@dataclass(frozen=True)
class WettedAreas:
    """Wetted areas of the aircraft, in m2."""

    wing_m2: float
    fuselage_m2: float
    horizontal_tail_m2: float
    vertical_tail_m2: float
    nacelles_m2: float  # both nacelles
    total_m2: float


def wetted_areas(wing: WingGeometry, nacelle: Nacelle, identity: AirframeIdentity) -> WettedAreas:
    """Wetted areas from Sforza 2025 (eqs. 6, 9, 12, 14) and two cylinder nacelles.

    The tails are class A: they are sized by the A320 reference wing area, not the design area.

    Parameters
    ----------
    wing : WingGeometry
    nacelle : Nacelle
        One nacelle; the aircraft has two.
    identity : AirframeIdentity

    Returns
    -------
    WettedAreas
    """
    length_ft = identity.fuselage_length_m / M_PER_FT
    width_ft = identity.fuselage_width_m / M_PER_FT
    reference_area_ft2 = identity.reference_wing_area_m2 / M2_PER_FT2
    wing_m2 = _SFORZA_WING_WET_RATIO * wing.area_m2
    fuselage_m2 = (
        _SFORZA_FUSELAGE_COEFF * (length_ft * width_ft) ** _SFORZA_FUSELAGE_EXP * M2_PER_FT2
    )
    horizontal_tail_m2 = _SFORZA_HT_COEFF * reference_area_ft2**_SFORZA_HT_EXP * M2_PER_FT2
    vertical_tail_m2 = _SFORZA_VT_RATIO * identity.reference_wing_area_m2
    nacelles_m2 = 2.0 * nacelle.wetted_area_m2
    return WettedAreas(
        wing_m2=wing_m2,
        fuselage_m2=fuselage_m2,
        horizontal_tail_m2=horizontal_tail_m2,
        vertical_tail_m2=vertical_tail_m2,
        nacelles_m2=nacelles_m2,
        total_m2=wing_m2 + fuselage_m2 + horizontal_tail_m2 + vertical_tail_m2 + nacelles_m2,
    )


TORENBEEK_TANK_FACTOR: float = 0.54  # Torenbeek 1988 via Scholz, HAW Aircraft Design ch. 7 eq. 7.35


def wing_tank_volume_m3(wing: WingGeometry, root_thickness: float, tip_thickness: float) -> float:
    """Fuel volume of the wing tanks by Torenbeek's correlation.

    ``V = 0.54 (S**2 / b) (t/c)_r (1 + l sqrt(tau) + l**2 tau) / (1 + l)**2`` with
    ``tau = (t/c)_t / (t/c)_r``, ``l`` the taper ratio and ``b`` the span without tip devices
    (Torenbeek 1988, in Scholz, HAW *Aircraft Design* ch. 7, eq. 7.35). The sweep has no effect;
    at fixed A, l and t/c the volume scales as S**1.5.

    Parameters
    ----------
    wing : WingGeometry
    root_thickness, tip_thickness : float
        Thickness ratios t/c at the root and the tip, as fractions.

    Returns
    -------
    float
        Volume in m**3.

    Raises
    ------
    ValueError
        Non-positive or non-finite thickness ratio.
    """
    _require_positive("root_thickness", root_thickness)
    _require_positive("tip_thickness", tip_thickness)
    taper = wing.taper_ratio
    tau = tip_thickness / root_thickness
    shape = (1.0 + taper * math.sqrt(tau) + taper**2 * tau) / (1.0 + taper) ** 2
    return TORENBEEK_TANK_FACTOR * wing.area_m2**2 / wing.span_m * root_thickness * shape


@dataclass(frozen=True)
class FuelTanks:
    """Usable fuel tanks of a variant: a fixed centre tank and wing tanks that follow the wing."""

    center_m3: float  # centre tank in the fuselage wing box, fixed
    wing_reference_m3: float  # usable wing tanks of the variant at the A320 wing = usable - centre
    wing_volume_reference_m3: float  # wing_tank_volume_m3 of the A320 identity wing
    root_to_mean_thickness: float  # identity thickness_root / thickness_mean
    tip_to_mean_thickness: float  # identity thickness_tip / thickness_mean
    density_kg_m3: float  # Airbus AC section 2-1-1

    @classmethod
    def from_reference(
        cls, identity: Any, design_data: Any, airbus_ac: Any, usable_fuel_m3: float
    ) -> "FuelTanks":
        """From the loaded reference files and the usable fuel volume of the variant.

        Parameters
        ----------
        identity : Any
            Loaded ``a320_identity.yaml`` (``wing``, ``class_a``).
        design_data : Any
            Loaded ``a320_design_data.yaml`` (``fuel_tanks.center_tank_m3``).
        airbus_ac : Any
            Loaded ``a320_airbus_ac.yaml`` (``fuel.density_kg_m3``).
        usable_fuel_m3 : float
            Usable fuel of the variant (``a320ceo.yaml`` / ``a320neo.yaml`` ``usable_fuel_m3``).

        Returns
        -------
        FuelTanks

        Raises
        ------
        ValueError
            ``usable_fuel_m3`` not above the centre tank.
        """
        w = identity.wing
        center_m3 = float(design_data.fuel_tanks.center_tank_m3)
        _require_positive("usable_fuel_m3", usable_fuel_m3)
        if not usable_fuel_m3 > center_m3:
            raise ValueError(
                f"usable_fuel_m3 = {usable_fuel_m3!r} must exceed the centre tank {center_m3!r}"
            )
        reference = wing(
            w.area_m2,
            w.aspect_ratio_nd,
            w.sweep_c4_rad,
            w.thickness_mean_nd,
            AirframeIdentity.from_reference(identity),
        )
        return cls(
            center_m3=center_m3,
            wing_reference_m3=float(usable_fuel_m3) - center_m3,
            wing_volume_reference_m3=wing_tank_volume_m3(
                reference, w.thickness_root_nd, w.thickness_tip_nd
            ),
            root_to_mean_thickness=w.thickness_root_nd / w.thickness_mean_nd,
            tip_to_mean_thickness=w.thickness_tip_nd / w.thickness_mean_nd,
            density_kg_m3=float(airbus_ac.fuel.density_kg_m3),
        )


def fuel_capacity_kg(wing: WingGeometry, tanks: FuelTanks) -> float:
    """Maximum fuel mass of the design wing.

    ``density [centre + wing_reference V(wing) / V_reference]`` with V of
    :func:`wing_tank_volume_m3` at the root and tip t/c of the design (the identity ratios times
    ``wing.thickness_mean``). Equals usable volume x density at the A320 wing.

    Parameters
    ----------
    wing : WingGeometry
    tanks : FuelTanks

    Returns
    -------
    float
        Mass in kg.
    """
    volume_m3 = wing_tank_volume_m3(
        wing,
        tanks.root_to_mean_thickness * wing.thickness_mean,
        tanks.tip_to_mean_thickness * wing.thickness_mean,
    )
    wing_m3 = tanks.wing_reference_m3 * volume_m3 / tanks.wing_volume_reference_m3
    return tanks.density_kg_m3 * (tanks.center_m3 + wing_m3)
