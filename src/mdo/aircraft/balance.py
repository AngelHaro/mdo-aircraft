"""Balance of the remodelled A320: static margin and trim no worse than the neo (§2.11).

A new wing on the fixed A320 tail must be as stable at the aft CG and as controllable at the
forward CG as the neo (``docs/knowledge/spec/2.11-question3.md``, *Balance*). Every length is
measured from the quarter chord of the mean aerodynamic chord (station 18.85 m), aft positive;
``wing_shift_m`` moves the wing, its quarter chord and the wing group (wing and engines) aft.

- Lift slopes by Polhamus (TUM equation list 2.1, K = 1); downwash gradient by DATCOM (Scholz,
  *Aircraft Design*, ch. 11, eqs. 11.34-11.37); tail efficiency 0.9 (Scholz eq. 11.6).
- Tail arm: the tail trapezoid of Jenkinson (Data A) placed by the trailing edge of its tip on the
  Airbus drawing (A320 AC, FIGURE-2-2-0-991-009-A01; :func:`tail_quarter_chord_station_m`).
- Stick-fixed neutral point N0 = k (l_h - d)/(a_w + k) + d, k = a_h (1 - de/da) eta_h S_h/S
  (UPM *Mecanica del Vuelo*, tema 10; TUM equation list 2.6); static margin (N0 - x_cg,aft)/MAC.
- Aft CG in two groups (AAF tema 14): the fuselage group fixed, the wing group changed by the
  design's wing and propulsion weights.
- Trim at the forward limit (AAF tema 15): tail lift coefficient proportional to
  S [abs(C_m0) c + C_L (0.25 - x_fwd) c_ref + C_L d (1 - (W_wing + W_prop)/W_aft)], C_L the landing
  C_L,max / 1.23**2 (V_REF = 1.23 V_S, CS 25.125); the weight cancels.
- Zero-lift moment with landing flaps C_m0 of each wing: the A320 section moment with flaps
  (Scholz, *Aircraft Design*, ch. 11, eqs. 11.30-11.31, after DATCOM) carried to the wing by
  eq. 11.33 without twist (:func:`flapped_section_moment`, :func:`wing_zero_lift_moment`).

``c`` is the design's trapezoid MAC (:func:`~mdo.aircraft.geometry.wing`); the certified
reference chord 4.1935 m only places the certified CG limits and the 0.5 % MAC tolerance.
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mdo.aircraft.aero.highlift import (
    APPROACH_FACTOR,
    DELTA_CL_FOWLER,
    calibrate_high_lift,
    flapped_area_ratios,
)
from mdo.aircraft.geometry import AirframeIdentity, WingGeometry, sweep_at_chord, wing
from mdo.common.data import load
from mdo.core.discipline import Discipline
from mdo.core.variables import Value, Variable

BALANCE_FILE: str = "config/question3/a320_balance.yaml"
"""Balance data of question 3, outside ``config/reference/`` (2.11-question3.md, *Data files*)."""

STABILITY_MACHS: tuple[float, float] = (0.2, 0.78)
"""Mach numbers of the static-margin rows: low speed and cruise."""

_QUARTER = 0.25  # aerodynamic centre at the quarter chord of the MAC
_SHIFT_BOUNDS_M = (-0.3, 0.3)  # search interval of wing_shift_range_m
_SHIFT_TOL_M = 1e-4  # resolution of its ends
_STATUSES = ("verified", "estimate")


def _require_positive(name: str, value: float) -> float:
    value = float(value)
    if not (math.isfinite(value) and value > 0.0):
        raise ValueError(f"{name} must be positive and finite, got {value!r}")
    return value


def _require_finite(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return value


def _require_fraction(name: str, value: float) -> float:
    value = float(value)
    if not (math.isfinite(value) and 0.0 < value < 1.0):
        raise ValueError(f"{name} must be in (0, 100) %, got {100.0 * value!r} %")
    return value


def _require_mach(mach: float) -> float:
    mach = float(mach)
    if not (math.isfinite(mach) and 0.0 <= mach < 1.0):
        raise ValueError(f"mach must be in [0, 1), got {mach!r}")
    return mach


def lift_slope_polhamus(aspect_ratio: float, sweep_c2_rad: float, mach: float) -> float:
    """Lift-curve slope of a surface by Polhamus, 1/rad.

    ``a = 2 pi A / (2 + sqrt(A**2 beta**2 / K**2 (1 + tan**2 L_c2 / beta**2) + 4))`` with
    ``beta**2 = 1 - M**2`` and ``K = 1`` (TUM equation list, eq. 2.1).

    Parameters
    ----------
    aspect_ratio : float
        Aspect ratio A, > 0.
    sweep_c2_rad : float
        Half-chord sweep, rad.
    mach : float
        Mach number, in [0, 1).

    Returns
    -------
    float
        Slope in 1/rad.

    Raises
    ------
    ValueError
        Non-positive aspect ratio, non-finite sweep, Mach outside [0, 1).

    Examples
    --------
    >>> round(lift_slope_polhamus(8.0, 0.0, 0.0), 6) == round(16 * math.pi / (2 + math.sqrt(68)), 6)
    True
    """
    _require_positive("aspect_ratio", aspect_ratio)
    _require_finite("sweep_c2_rad", sweep_c2_rad)
    beta2 = 1.0 - _require_mach(mach) ** 2
    root = math.sqrt(aspect_ratio**2 * (beta2 + math.tan(sweep_c2_rad) ** 2) + 4.0)
    return 2.0 * math.pi * aspect_ratio / (2.0 + root)


def tail_quarter_chord_station_m(
    tip_trailing_edge_m: float, area_m2: float, span_m: float, taper: float, sweep_c4_rad: float
) -> float:
    """Station of the MAC quarter chord of a straight-tapered tail, m, same origin as the tip.

    ``c_r = 2 S/(b (1 + l))``, ``c_t = l c_r``, ``y = b/6 (1 + 2 l)/(1 + l)`` (TUM equation list,
    2.1); ``x = x_TE,tip - 0.75 c_t - tan(L_c4) (b/2 - y)``.

    Parameters
    ----------
    tip_trailing_edge_m : float
        Station of the trailing edge of the tip, aft positive, > 0.
    area_m2, span_m : float
        Area S and span b of the tail, > 0.
    taper : float
        Tip over root chord l, in (0, 1].
    sweep_c4_rad : float
        Quarter-chord sweep, rad.

    Returns
    -------
    float

    Raises
    ------
    ValueError
        A length or area not positive and finite, taper outside (0, 1], a non-finite sweep.

    Examples
    --------
    >>> tail_quarter_chord_station_m(30.0, 20.0, 10.0, 1.0, 0.0)  # unswept, chord 2 m
    28.5
    """
    tip_m = _require_positive("tip_trailing_edge_m", tip_trailing_edge_m)
    area_m2 = _require_positive("area_m2", area_m2)
    span_m = _require_positive("span_m", span_m)
    sweep_rad = _require_finite("sweep_c4_rad", sweep_c4_rad)
    taper = float(taper)
    if not (math.isfinite(taper) and 0.0 < taper <= 1.0):
        raise ValueError(f"taper must be in (0, 1], got {taper!r}")
    tip_chord_m = taper * 2.0 * area_m2 / (span_m * (1.0 + taper))
    mac_y_m = span_m / 6.0 * (1.0 + 2.0 * taper) / (1.0 + taper)
    sweep_m = math.tan(sweep_rad) * (0.5 * span_m - mac_y_m)
    return tip_m - (1.0 - _QUARTER) * tip_chord_m - sweep_m


def downwash_gradient(
    wing: WingGeometry, tail_arm_m: float, tail_height_m: float, mach: float
) -> float:
    """Downwash gradient at the tail, de/da, by DATCOM.

    ``4.44 [k_A k_l k_H sqrt(cos L_c4)]**1.19 a(M)/a(0)`` with ``k_A = 1/A - 1/(1 + A**1.7)``,
    ``k_l = (10 - 3 l)/7``, ``k_H = (1 - abs(h/b))/(2 l_h/b)**(1/3)`` and ``a`` the wing's Polhamus
    slope (Scholz, *Aircraft Design*, ch. 11, eqs. 11.34-11.37).

    Parameters
    ----------
    wing : WingGeometry
    tail_arm_m : float
        Distance from the wing to the tail quarter chords, > 0.
    tail_height_m : float
        Height of the tail plane over the wing plane.
    mach : float
        Mach number, in [0, 1).

    Returns
    -------
    float

    Raises
    ------
    ValueError
        Non-positive tail arm, non-finite height, Mach outside [0, 1).
    """
    _require_positive("tail_arm_m", tail_arm_m)
    _require_finite("tail_height_m", tail_height_m)
    aspect, span_m = wing.aspect_ratio, wing.span_m
    k_a = 1.0 / aspect - 1.0 / (1.0 + aspect**1.7)
    k_taper = (10.0 - 3.0 * wing.taper_ratio) / 7.0
    k_h = (1.0 - abs(tail_height_m / span_m)) / (2.0 * tail_arm_m / span_m) ** (1.0 / 3.0)
    incompressible = 4.44 * (k_a * k_taper * k_h * math.sqrt(math.cos(wing.sweep_c4_rad))) ** 1.19
    slope_ratio = lift_slope_polhamus(aspect, wing.sweep_c2_rad, mach) / lift_slope_polhamus(
        aspect, wing.sweep_c2_rad, 0.0
    )
    return incompressible * slope_ratio


def flapped_section_moment(
    airfoil_moment: float,
    flap_lift_increment: float,
    centre_of_pressure: float,
    chord_extension: float,
) -> float:
    """Zero-lift pitching moment of a section with flaps, about its quarter chord.

    ``c_m0 + dc_l (0.25 - x_cp c'/c)`` (Scholz, *Aircraft Design*, ch. 11, eqs. 11.30 and 11.31,
    after DATCOM): the flap lift acts at ``x_cp`` of the extended chord ``c'``.

    Parameters
    ----------
    airfoil_moment : float
        Zero-lift moment of the clean airfoil, c_m0.
    flap_lift_increment : float
        Section lift increment of the flap, dc_l >= 0.
    centre_of_pressure : float
        Centre of pressure of the flap lift, fraction of the extended chord, in (0, 1).
    chord_extension : float
        Extended over clean chord, c'/c >= 1.

    Returns
    -------
    float

    Raises
    ------
    ValueError
        A value not finite, dc_l < 0, x_cp outside (0, 1), c'/c < 1.

    Examples
    --------
    >>> round(flapped_section_moment(-0.1, 1.0, 0.44, 1.0), 12)
    -0.29
    """
    moment = _require_finite("airfoil_moment", airfoil_moment)
    increment = _require_finite("flap_lift_increment", flap_lift_increment)
    if increment < 0.0:
        raise ValueError(f"flap_lift_increment must be >= 0, got {increment!r}")
    centre = float(centre_of_pressure)
    if not (math.isfinite(centre) and 0.0 < centre < 1.0):
        raise ValueError(f"centre_of_pressure must be in (0, 1), got {centre!r}")
    extension = _require_finite("chord_extension", chord_extension)
    if extension < 1.0:
        raise ValueError(f"chord_extension must be >= 1, got {extension!r}")
    return moment + increment * (_QUARTER - centre * extension)


def wing_zero_lift_moment(section_moment: float, wing: WingGeometry) -> float:
    """Zero-lift pitching moment of a wing from that of its sections.

    ``c_m0 A cos(L)**2 / (A + 2 cos L)``, L the quarter-chord sweep (Scholz, *Aircraft Design*,
    ch. 11, eq. 11.33, without the twist term and with the Mach factor 1).

    Parameters
    ----------
    section_moment : float
        Section zero-lift moment, e.g. :func:`flapped_section_moment`.
    wing : WingGeometry

    Returns
    -------
    float

    Raises
    ------
    ValueError
        ``section_moment`` not finite.
    """
    moment = _require_finite("section_moment", section_moment)
    aspect, cos_sweep = wing.aspect_ratio, math.cos(wing.sweep_c4_rad)
    return moment * aspect * cos_sweep**2 / (aspect + 2.0 * cos_sweep)


def _a320_section_moment(tree: Any, identity_tree: Any, design_data: Any) -> float:
    """Section moment with landing flaps of the A320 (2.11-question3.md, *Balance*).

    ``dc_l`` = :data:`DELTA_CL_FOWLER` times the calibrated FULL factor; ``c'/c`` = 1 + flap area
    over the flapped wing area (the whole flap chord beyond the trailing edge).
    """
    airfoil = _require_finite(
        "airfoil_zero_lift_moment", _get(tree, "flap_moment.airfoil_zero_lift_moment_nd")
    )
    centre = _require_finite(
        "flap_centre_of_pressure", _get(tree, "flap_moment.flap_centre_of_pressure_nd")
    )
    high_lift = calibrate_high_lift(identity_tree, design_data)
    w = identity_tree.wing
    a320 = wing(
        w.area_m2,
        w.aspect_ratio_nd,
        w.sweep_c4_rad,
        w.thickness_mean_nd,
        AirframeIdentity.from_reference(identity_tree),
    )
    flap_ratio = flapped_area_ratios(a320, high_lift.fuselage_width_m, high_lift.flap_span_ratio)[0]
    flap_area_m2 = _require_positive("flap_area_m2", design_data.jenkinson.high_lift.flap_area_m2)
    extension = 1.0 + flap_area_m2 / (flap_ratio * a320.area_m2)
    increment = DELTA_CL_FOWLER * high_lift.factors["FULL"]
    return flapped_section_moment(airfoil, increment, centre, extension)


@dataclass(frozen=True)
class HorizontalTail:
    """The fixed A320 horizontal tail.

    Trapezoid of Jenkinson, Data A (``a320_design_data.yaml``); arm from the Airbus drawing
    (``tail_position`` of the balance file, :func:`tail_quarter_chord_station_m`).
    """

    area_m2: float
    aspect_ratio: float
    taper_ratio: float
    sweep_c4_rad: float
    arm_m: float  # wing to tail quarter chords of the MACs

    @property
    def sweep_c2_rad(self) -> float:
        """Half-chord sweep of the tail trapezoid."""
        return sweep_at_chord(0.5, self.sweep_c4_rad, self.aspect_ratio, self.taper_ratio)


def _get(tree: Any, path: str) -> Any:
    """``tree.<path>`` or ``ValueError`` naming the missing key."""
    node = tree
    for key in path.split("."):
        if not hasattr(node, key):
            raise ValueError(f"balance file: missing key {path!r}")
        node = getattr(node, key)
    return node


@dataclass(frozen=True)
class BalanceReference:
    """Balance data and the neo state every design is compared with.

    Lengths in m (stations from the balance datum ahead of the nose, arms from the quarter chord
    of the MAC), CG limits as fractions of ``reference_chord_m``, weights in kg.
    """

    reference_chord_m: float  # certified MAC that places the limits
    forward_limit: float
    document_tolerance: float
    aft_limit: float
    aft_weight_kg: float
    engine_arm_m: float  # engine CG from the MAC quarter chord, aft positive
    flapped_section_moment: float  # of the A320, the same for every wing
    wing_cg_chord: float
    tail_efficiency: float
    tail_height_m: float
    tail: HorizontalTail
    identity: AirframeIdentity
    neo_wing: WingGeometry
    neo_wing_weight_kg: float
    neo_propulsion_weight_kg: float
    neo_cl_max_landing: float

    @classmethod
    def from_reference(
        cls,
        balance_file: str | os.PathLike[str] = BALANCE_FILE,
        reference_dir: str | os.PathLike[str] = "config/reference",
        *,
        neo_wing_weight_kg: float,
        neo_propulsion_weight_kg: float,
        neo_cl_max_landing: float,
    ) -> BalanceReference:
        """Read the balance file and the A320 tail and wing; take the neo values as given.

        The neo values come from the neo point of ``question3_problem`` under the same settings
        (A320 wing, BPR 11, LEAP thrust). The engine arm is
        ``inlet + nose cowl + fan module + flange-to-CG + nose station - (LEMAC + c_ref/4)``, the
        tail arm ``tail quarter-chord station + nose station - (LEMAC + c_ref/4)``.

        Parameters
        ----------
        balance_file : str or os.PathLike
            The balance YAML (:data:`BALANCE_FILE`).
        reference_dir : str or os.PathLike
            Directory of ``a320_identity.yaml`` and ``a320_design_data.yaml``.
        neo_wing_weight_kg, neo_propulsion_weight_kg : float
            Wing and propulsion-group (both engines) weights of the neo, kg.
        neo_cl_max_landing : float
            Landing C_L,max of the neo with its settings.

        Returns
        -------
        BalanceReference

        Raises
        ------
        ValueError
            A missing key in the file, a non-positive length or weight, a limit outside
            (0, 100) %, a status other than ``verified`` or ``estimate``, a non-positive or
            non-finite neo value, a flap moment value refused by :func:`flapped_section_moment`.
        """
        tree = load(balance_file)
        for group in (
            "certified_cg",
            "aft_limit",
            "engine_position",
            "tail_position",
            "flap_moment",
            "estimates",
        ):
            status = _get(tree, group).source.status
            if status not in _STATUSES:
                raise ValueError(f"balance file: {group} has status {status!r}, not in {_STATUSES}")
        lengths = {
            path: _require_positive(path, _get(tree, path))
            for path in (
                "certified_cg.reference_chord_m",
                "certified_cg.lemac_station_m",
                "aft_limit.aft_weight_kg",
                "engine_position.inlet_to_nose_m",
                "engine_position.nose_cowl_length_m",
                "engine_position.fan_module_length_m",
                "engine_position.hpc_flange_to_cg_m",
                "engine_position.nose_gear_to_nose_m",
                "engine_position.wheelbase_m",
                "engine_position.nose_station_m",
                "tail_position.tip_trailing_edge_to_nose_m",
            )
        }
        reference_chord_m = lengths["certified_cg.reference_chord_m"]
        forward = _require_fraction("forward_limit", _get(tree, "certified_cg.forward_limit_nd"))
        aft_limit = _require_fraction("aft_limit", _get(tree, "aft_limit.aft_limit_nd"))
        if not forward < aft_limit:
            raise ValueError(f"forward limit {forward!r} must be ahead of the aft {aft_limit!r}")
        engine_station_m = sum(
            lengths[f"engine_position.{key}"]
            for key in (
                "inlet_to_nose_m",
                "nose_cowl_length_m",
                "fan_module_length_m",
                "hpc_flange_to_cg_m",
                "nose_station_m",
            )
        )
        quarter_station_m = lengths["certified_cg.lemac_station_m"] + _QUARTER * reference_chord_m
        directory = Path(reference_dir)
        identity_tree = load(directory / "a320_identity.yaml")
        identity = AirframeIdentity.from_reference(identity_tree)
        w = identity_tree.wing
        neo_wing = wing(w.area_m2, w.aspect_ratio_nd, w.sweep_c4_rad, w.thickness_mean_nd, identity)
        design_data = load(directory / "a320_design_data.yaml")
        ht = design_data.jenkinson.horizontal_tail
        tail_station_m = lengths["engine_position.nose_station_m"] + tail_quarter_chord_station_m(
            lengths["tail_position.tip_trailing_edge_to_nose_m"],
            float(ht.area_m2),
            float(ht.span_m),
            float(ht.taper_ratio_nd),
            float(ht.sweep_c4_rad),
        )
        return cls(
            reference_chord_m=reference_chord_m,
            forward_limit=forward,
            document_tolerance=_require_fraction(
                "document_tolerance", _get(tree, "certified_cg.document_tolerance_nd")
            ),
            aft_limit=aft_limit,
            aft_weight_kg=lengths["aft_limit.aft_weight_kg"],
            engine_arm_m=engine_station_m - quarter_station_m,
            flapped_section_moment=_a320_section_moment(tree, identity_tree, design_data),
            wing_cg_chord=_require_fraction(
                "wing_cg_chord", _get(tree, "estimates.wing_cg_chord_nd")
            ),
            tail_efficiency=_require_positive(
                "tail_efficiency", _get(tree, "estimates.tail_efficiency_nd")
            ),
            tail_height_m=_require_finite("tail_height_m", _get(tree, "estimates.tail_height_m")),
            tail=HorizontalTail(
                area_m2=float(ht.area_m2),
                aspect_ratio=float(ht.aspect_ratio_nd),
                taper_ratio=float(ht.taper_ratio_nd),
                sweep_c4_rad=float(ht.sweep_c4_rad),
                arm_m=tail_station_m - quarter_station_m,
            ),
            identity=identity,
            neo_wing=neo_wing,
            neo_wing_weight_kg=_require_positive("neo_wing_weight_kg", neo_wing_weight_kg),
            neo_propulsion_weight_kg=_require_positive(
                "neo_propulsion_weight_kg", neo_propulsion_weight_kg
            ),
            neo_cl_max_landing=_require_positive("neo_cl_max_landing", neo_cl_max_landing),
        )


def _check_design(
    wing_weight_kg: float, propulsion_weight_kg: float, wing_shift_m: float
) -> tuple[float, float, float]:
    return (
        _require_positive("wing_weight_kg", wing_weight_kg),
        _require_positive("propulsion_weight_kg", propulsion_weight_kg),
        _require_finite("wing_shift_m", wing_shift_m),
    )


def _neutral_point_m(
    ref: BalanceReference, wing: WingGeometry, mach: float, shift_m: float
) -> float:
    """N0 from the original MAC quarter chord: k (l_h - d)/(a_w + k) + d (tema 10; TUM 2.6)."""
    arm_m = ref.tail.arm_m - shift_m
    a_w = lift_slope_polhamus(wing.aspect_ratio, wing.sweep_c2_rad, mach)
    a_h = lift_slope_polhamus(ref.tail.aspect_ratio, ref.tail.sweep_c2_rad, mach)
    downwash = downwash_gradient(wing, arm_m, ref.tail_height_m, mach)
    k = a_h * (1.0 - downwash) * ref.tail_efficiency * ref.tail.area_m2 / wing.area_m2
    return k * arm_m / (a_w + k) + shift_m


def _aft_cg_m(
    ref: BalanceReference,
    wing: WingGeometry,
    wing_weight_kg: float,
    propulsion_weight_kg: float,
    shift_m: float,
) -> float:
    """Aft CG from the original MAC quarter chord: certified limit plus the wing-group change."""
    change_kg_m = (
        (wing_weight_kg - ref.neo_wing_weight_kg) * (ref.wing_cg_chord - _QUARTER) * wing.mac_m
        + (propulsion_weight_kg - ref.neo_propulsion_weight_kg) * ref.engine_arm_m
        + shift_m * (wing_weight_kg + propulsion_weight_kg)
    )
    return (ref.aft_limit - _QUARTER) * ref.reference_chord_m + change_kg_m / ref.aft_weight_kg


def static_margin(
    ref: BalanceReference,
    wing: WingGeometry,
    wing_weight_kg: float,
    propulsion_weight_kg: float,
    mach: float,
    wing_shift_m: float = 0.0,
) -> float:
    """Return the static margin at the aft CG, (N0 - x_cg,aft) / MAC (the design's trapezoid MAC).

    Parameters
    ----------
    ref : BalanceReference
    wing : WingGeometry
        The design wing.
    wing_weight_kg, propulsion_weight_kg : float
        The design's wing and propulsion-group (both engines) weights, kg.
    mach : float
        Mach number, in [0, 1).
    wing_shift_m : float
        Aft shift of the MAC quarter chord and the wing group, m.

    Returns
    -------
    float

    Raises
    ------
    ValueError
        A non-finite or non-positive weight, Mach outside [0, 1), a non-finite shift.
    """
    wing_kg, prop_kg, shift_m = _check_design(wing_weight_kg, propulsion_weight_kg, wing_shift_m)
    mach = _require_mach(mach)
    neutral_m = _neutral_point_m(ref, wing, mach, shift_m)
    return (neutral_m - _aft_cg_m(ref, wing, wing_kg, prop_kg, shift_m)) / wing.mac_m


def _tail_load(
    ref: BalanceReference,
    wing: WingGeometry,
    weight_ratio: float,
    cl_max_landing: float,
    shift_m: float,
) -> float:
    """S [abs(C_m0) c + C_L (0.25 - x_fwd) c_ref + C_L d (1 - (W_w + W_p)/W_aft)] (tema 15).

    C_m0 is the wing's own (:func:`wing_zero_lift_moment` of the A320 flapped section).
    """
    cl = cl_max_landing / APPROACH_FACTOR**2
    arm_m = (_QUARTER - ref.forward_limit) * ref.reference_chord_m + shift_m * (1.0 - weight_ratio)
    moment = abs(wing_zero_lift_moment(ref.flapped_section_moment, wing))
    return wing.area_m2 * (moment * wing.mac_m + cl * arm_m)


def tail_load_ratio(
    ref: BalanceReference,
    wing: WingGeometry,
    wing_weight_kg: float,
    propulsion_weight_kg: float,
    cl_max_landing: float,
    wing_shift_m: float = 0.0,
) -> float:
    """Tail lift coefficient to trim the landing at the forward limit, over the neo's.

    The forward limit is the certified station, not moved by the design weights; only the wing
    shift moves the wing group. The neo is the A320 wing, no shift, ``ref.neo_cl_max_landing``.

    Parameters
    ----------
    ref, wing, wing_weight_kg, propulsion_weight_kg, wing_shift_m
        As :func:`static_margin`.
    cl_max_landing : float
        The design's landing C_L,max (with ``k_cl_max_landing``).

    Returns
    -------
    float

    Raises
    ------
    ValueError
        A non-finite or non-positive weight or C_L,max, a non-finite shift.
    """
    wing_kg, prop_kg, shift_m = _check_design(wing_weight_kg, propulsion_weight_kg, wing_shift_m)
    cl_max = _require_positive("cl_max_landing", cl_max_landing)
    design = _tail_load(ref, wing, (wing_kg + prop_kg) / ref.aft_weight_kg, cl_max, shift_m)
    neo = _tail_load(ref, ref.neo_wing, 0.0, ref.neo_cl_max_landing, 0.0)
    return design / neo


def forward_tolerance(ref: BalanceReference, cl_max_landing_neo: float) -> float:
    """Increase of :func:`tail_load_ratio` equal to moving the neo's forward CG 0.5 % MAC forward.

    ``C_L tol c_ref / (abs(C_m0) c_neo + C_L (0.25 - x_fwd) c_ref)``, ``tol`` the document tolerance
    of the certified chord (*Getting to Grips with Weight and Balance*, p. 139), C_m0 the neo wing's
    (:func:`wing_zero_lift_moment`).

    Raises
    ------
    ValueError
        A non-finite or non-positive C_L,max.
    """
    cl = _require_positive("cl_max_landing_neo", cl_max_landing_neo) / APPROACH_FACTOR**2
    neo_load = _tail_load(ref, ref.neo_wing, 0.0, cl_max_landing_neo, 0.0) / ref.neo_wing.area_m2
    return cl * ref.document_tolerance * ref.reference_chord_m / neo_load


def _slacks(
    ref: BalanceReference,
    wing: WingGeometry,
    wing_weight_kg: float,
    propulsion_weight_kg: float,
    cl_max_landing: float,
    shift_m: float,
) -> tuple[float, float]:
    """Return the slacks (>= 0 met) of the margin rows (the lower of the two) and the trim row."""
    neo_weights = (ref.neo_wing_weight_kg, ref.neo_propulsion_weight_kg)
    margin = min(
        static_margin(ref, wing, wing_weight_kg, propulsion_weight_kg, mach, shift_m)
        - static_margin(ref, ref.neo_wing, *neo_weights, mach)
        for mach in STABILITY_MACHS
    )
    ratio = tail_load_ratio(
        ref, wing, wing_weight_kg, propulsion_weight_kg, cl_max_landing, shift_m
    )
    trim = 1.0 + forward_tolerance(ref, ref.neo_cl_max_landing) - ratio
    return margin + ref.document_tolerance, trim


def _rows_met(
    ref: BalanceReference,
    wing: WingGeometry,
    wing_weight_kg: float,
    propulsion_weight_kg: float,
    cl_max_landing: float,
    shift_m: float,
) -> bool:
    """Whether a shifted design meets the three balance rows of question 3."""
    margin, trim = _slacks(ref, wing, wing_weight_kg, propulsion_weight_kg, cl_max_landing, shift_m)
    return margin >= 0.0 and trim >= 0.0


def wing_shift_range_m(
    ref: BalanceReference,
    wing: WingGeometry,
    wing_weight_kg: float,
    propulsion_weight_kg: float,
    cl_max_landing: float,
) -> tuple[float, float]:
    """Shifts of the MAC quarter chord (aft positive) that meet the three balance rows.

    The rows: static margin changes at :data:`STABILITY_MACHS` no lower than minus the document
    tolerance, tail load ratio no higher than 1 + :func:`forward_tolerance`. An aft shift raises
    the static margin (the neutral point moves aft faster than the CG) and the tail load (a
    longer arm from the forward CG to the wing lift), so the forward end is where the lower margin
    row reaches its limit and the aft end where the trim row does: each is bisected in
    [-0.3, 0.3] m to 1e-4 m, keeping the side that meets the row.

    Parameters
    ----------
    ref, wing, wing_weight_kg, propulsion_weight_kg, cl_max_landing
        As :func:`tail_load_ratio`.

    Returns
    -------
    tuple[float, float]
        Forward and aft ends, m; both meet the three rows.

    Raises
    ------
    ValueError
        No shift in [-0.3, 0.3] m meets the rows; an argument refused by :func:`static_margin`
        or :func:`tail_load_ratio`.
    """
    wing_kg, prop_kg, _ = _check_design(wing_weight_kg, propulsion_weight_kg, 0.0)
    cl_max = _require_positive("cl_max_landing", cl_max_landing)
    low_m, high_m = _SHIFT_BOUNDS_M
    none = ValueError(f"no wing shift in [{low_m}, {high_m}] m meets the balance rows")

    def slack(shift_m: float, row: int) -> float:
        return _slacks(ref, wing, wing_kg, prop_kg, cl_max, shift_m)[row]

    def end(inside_m: float, outside_m: float, row: int) -> float:
        while abs(outside_m - inside_m) > _SHIFT_TOL_M:
            middle_m = 0.5 * (inside_m + outside_m)
            if slack(middle_m, row) >= 0.0:
                inside_m = middle_m
            else:
                outside_m = middle_m
        return inside_m

    if slack(high_m, 0) < 0.0 or slack(low_m, 1) < 0.0:
        raise none
    forward_m = low_m if slack(low_m, 0) >= 0.0 else end(high_m, low_m, 0)
    aft_m = high_m if slack(high_m, 1) >= 0.0 else end(low_m, high_m, 1)
    met = (_rows_met(ref, wing, wing_kg, prop_kg, cl_max, s) for s in (forward_m, aft_m))
    if forward_m > aft_m or not all(met):
        raise none
    return forward_m, aft_m


BALANCE_OUTPUTS: tuple[str, ...] = (
    "static_margin_change_low",
    "static_margin_change_cruise",
    "tail_load_ratio",
)
"""Outputs of :class:`BalanceDiscipline`, the rows of question 3 in this order."""


class BalanceDiscipline(Discipline):
    """Balance of a design against the neo of ``reference``; the wing station is fixed.

    Inputs: ``wing_area_m2`` (m2), ``aspect_ratio``, ``sweep_c4_rad`` (rad), ``thickness_mean``,
    ``wing_weight_kg``, ``propulsion_weight_kg`` (kg, both engines), ``cl_max_landing``. Outputs
    (dimensionless): ``static_margin_change_low`` and ``static_margin_change_cruise`` (design
    minus neo at Mach 0.2 and 0.78, :func:`static_margin`) and ``tail_load_ratio``
    (:func:`tail_load_ratio`).

    Parameters
    ----------
    reference : BalanceReference
    name : str or None
        Discipline name; default the class name.
    """

    def __init__(self, reference: BalanceReference, name: str | None = None) -> None:
        super().__init__(name)
        self.reference = reference
        neo = (reference.neo_wing_weight_kg, reference.neo_propulsion_weight_kg)
        self._neo_margins = tuple(
            static_margin(reference, reference.neo_wing, *neo, mach) for mach in STABILITY_MACHS
        )
        self._inputs = (
            Variable("wing_area_m2", "m**2", ref=120.0),
            Variable("aspect_ratio", "1", ref=10.0),
            Variable("sweep_c4_rad", "rad", ref=0.4),
            Variable("thickness_mean", "1", ref=0.12),
            Variable("wing_weight_kg", "kg", ref=8.0e3),
            Variable("propulsion_weight_kg", "kg", ref=7.0e3),
            Variable("cl_max_landing", "1", ref=2.7),
        )
        self._outputs = tuple(Variable(name, "1") for name in BALANCE_OUTPUTS)

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """The wing planform, the two weights and the landing C_L,max."""
        return self._inputs

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """:data:`BALANCE_OUTPUTS`."""
        return self._outputs

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return the static margin changes and the tail load ratio of the design."""
        ref = self.reference
        design = wing(
            float(inputs["wing_area_m2"]),
            float(inputs["aspect_ratio"]),
            float(inputs["sweep_c4_rad"]),
            float(inputs["thickness_mean"]),
            ref.identity,
        )
        weights = (float(inputs["wing_weight_kg"]), float(inputs["propulsion_weight_kg"]))
        low, cruise = (
            static_margin(ref, design, *weights, mach) - neo
            for mach, neo in zip(STABILITY_MACHS, self._neo_margins, strict=True)
        )
        return {
            "static_margin_change_low": low,
            "static_margin_change_cruise": cruise,
            "tail_load_ratio": tail_load_ratio(
                ref, design, *weights, float(inputs["cl_max_landing"])
            ),
        }
