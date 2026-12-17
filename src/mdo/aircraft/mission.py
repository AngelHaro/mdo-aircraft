"""Mission: Roskam fractions, Breguet cruise, reserves, payload-range points (SPECIFICATIONS §2.8).

The fuel chain follows the flight phases of the UPM course notes (Aeronaves de Ala Fija, AAF,
tema 8): engine start, taxi, take-off, climb, cruise, descent, landing and taxi-in, with the short
segments charged by the Roskam (1986) weight fractions of ``mission.yaml`` and the cruise by the
Breguet range equation at constant lift coefficient and Mach number (cruise climb, AAF tema 6;
primer eq. 2). The reserves follow the EASA basic fuel scheme chosen in #24 (contingency as a
fraction of trip fuel, 200 NM alternate, 30 min final hold), computed with the same model in the
phase order of AAF tema 8. Everything is in closed form, so it is smooth for SLSQP. Weights are in
kg: every relation is homogeneous in weight, so g0 cancels. Derivation and hypotheses:
``docs/knowledge/spec/2.8-mission.md``.
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, get_args

from mdo.common.atmosphere import isa
from mdo.common.constants import G0_M_S2, GAMMA_AIR
from mdo.common.data import load
from mdo.core.discipline import Discipline
from mdo.core.variables import Value, Variable

MissionPoint = Literal["A", "B", "C", "design"]


def _require_positive(name: str, value: float) -> None:
    if not (math.isfinite(value) and value > 0.0):
        raise ValueError(f"{name} must be positive and finite, got {value!r}")


def _require_non_negative(name: str, value: float) -> None:
    if not (math.isfinite(value) and value >= 0.0):
        raise ValueError(f"{name} must be non-negative and finite, got {value!r}")


def _require_ratio(name: str, value: float) -> None:
    if not (math.isfinite(value) and 0.0 < value < 1.0):
        raise ValueError(f"{name} must lie in (0, 1), got {value!r}")


@dataclass(frozen=True)
class MissionFractions:
    """W_end / W_start of the short segments (Roskam 1986 via AAF tema 8; mission.yaml).

    Each fraction lies in (0, 1].

    Raises
    ------
    ValueError
        A fraction outside (0, 1].
    """

    engine_start: float
    taxi: float
    takeoff: float
    climb: float
    descent: float
    landing_taxi: float

    def __post_init__(self) -> None:
        """Check every fraction."""
        for name, value in vars(self).items():
            if not (math.isfinite(value) and 0.0 < value <= 1.0):
                raise ValueError(f"fraction {name} must lie in (0, 1], got {value!r}")

    @classmethod
    def from_reference(cls, mission: Any) -> MissionFractions:
        """From ``load(mission.yaml).segment_weight_fractions``."""
        f = mission.segment_weight_fractions
        return cls(
            engine_start=float(f.engine_start_nd),
            taxi=float(f.taxi_nd),
            takeoff=float(f.takeoff_nd),
            climb=float(f.climb_nd),
            descent=float(f.descent_nd),
            landing_taxi=float(f.landing_taxi_nd),
        )

    @property
    def trip(self) -> float:
        """Trip fraction takeoff * climb * descent * landing_taxi (no engine start, no taxi-out)."""
        return self.takeoff * self.climb * self.descent * self.landing_taxi

    def scaled(self, k_short_segments: float) -> MissionFractions:
        """Every fraction f -> 1 - k (1 - f).

        ``k`` scales the fuel burnt in each short segment (k = 1 identity, k = 0 no short-segment
        fuel).

        Raises
        ------
        ValueError
            ``k_short_segments < 0``, or a scaled fraction outside (0, 1].
        """
        _require_non_negative("k_short_segments", k_short_segments)
        k = float(k_short_segments)
        return MissionFractions(**{name: 1.0 - k * (1.0 - f) for name, f in vars(self).items()})


@dataclass(frozen=True)
class ReservesPolicy:
    """EASA AMC1 CAT.OP.MPA.181 basic scheme as stored in mission.yaml (#24).

    Raises
    ------
    ValueError
        Negative contingency or alternate distance, non-positive hold time.
    """

    contingency_fraction: float  # of trip fuel, 0.03 (Airbus "JAR3%" profile)
    alternate_distance_m: float  # 370 400 m (200 NM)
    final_hold_s: float  # 1800 s

    def __post_init__(self) -> None:
        """Check the policy values."""
        _require_non_negative("contingency_fraction", self.contingency_fraction)
        _require_non_negative("alternate_distance_m", self.alternate_distance_m)
        _require_non_negative("final_hold_s", self.final_hold_s)

    @classmethod
    def from_reference(cls, mission: Any) -> ReservesPolicy:
        """From ``load(mission.yaml).reserves``."""
        r = mission.reserves
        return cls(
            contingency_fraction=float(r.contingency_trip_fraction_nd),
            alternate_distance_m=float(r.alternate_distance_m),
            final_hold_s=float(r.final_reserve_hold_s),
        )


@dataclass(frozen=True)
class MissionResult:
    """Weights and range of one mission (kg, m)."""

    range_m: float
    takeoff_weight_kg: float
    zero_fuel_weight_kg: float
    landing_weight_kg: float  # at destination after landing and taxi-in, reserves on board
    trip_fuel_kg: float  # takeoff_weight_kg - landing_weight_kg
    reserve_fuel_kg: float  # landing_weight_kg - zero_fuel_weight_kg
    toc_weight_kg: float  # takeoff_weight_kg * takeoff * climb


def true_airspeed_mps(mach: float, altitude_m: float) -> float:
    """V = M a(h), ISA (U.S. Standard Atmosphere 1976 through :func:`mdo.common.atmosphere.isa`).

    Examples
    --------
    >>> round(true_airspeed_mps(0.78, 10668.0), 4)
    231.2976
    """
    _require_positive("mach", mach)
    return float(mach) * float(isa(float(altitude_m)).speed_of_sound_m_s)


def range_parameter_m(
    mach: float, altitude_m: float, lift_to_drag: float, tsfc_kg_ns: float
) -> float:
    """Breguet range parameter K = V (L/D) / (g0 TSFC) (AAF tema 6; primer eq. 2). m.

    Raises
    ------
    ValueError
        Non-positive Mach number, lift-to-drag ratio or TSFC.
    """
    _require_positive("lift_to_drag", lift_to_drag)
    _require_positive("tsfc_kg_ns", tsfc_kg_ns)
    return true_airspeed_mps(mach, altitude_m) * lift_to_drag / (G0_M_S2 * tsfc_kg_ns)


def max_lift_to_drag(cd0: float, oswald: float, aspect_ratio: float) -> float:
    """E_max = 0.5 sqrt(pi A e / C_D0) of the parabolic polar (AAF tema 5).

    Examples
    --------
    >>> round(max_lift_to_drag(0.0171, 0.833, 9.4), 6)
    18.964147
    """
    _require_positive("cd0", cd0)
    _require_positive("oswald", oswald)
    _require_positive("aspect_ratio", aspect_ratio)
    return 0.5 * math.sqrt(math.pi * aspect_ratio * oswald / cd0)


def hold_time_constant_s(max_lift_to_drag: float, tsfc_kg_ns: float) -> float:
    """Hold time constant tau = E_max / (g0 TSFC), s.

    Breguet endurance dt = tau dln W (TUM ADB list 6.3, n_V = 0).
    """
    _require_positive("max_lift_to_drag", max_lift_to_drag)
    _require_positive("tsfc_kg_ns", tsfc_kg_ns)
    return max_lift_to_drag / (G0_M_S2 * tsfc_kg_ns)


def reserve_ratio(
    range_parameter_m: float,
    hold_time_constant_s: float,
    fractions: MissionFractions,
    policy: ReservesPolicy,
) -> float:
    """Reserve ratio, in (0, 1).

    r = climb * exp(-R_alt/K) * descent * exp(-t_hold/tau) * landing_taxi.

    End weight over start weight of the reserve chain of AAF tema 8: missed-approach climb,
    cruise to the alternate with the main-cruise K, descent, final hold at E_max, landing.
    """
    _require_positive("range_parameter_m", range_parameter_m)
    _require_positive("hold_time_constant_s", hold_time_constant_s)
    return (
        fractions.climb
        * math.exp(-policy.alternate_distance_m / range_parameter_m)
        * fractions.descent
        * math.exp(-policy.final_hold_s / hold_time_constant_s)
        * fractions.landing_taxi
    )


def _check_reserve_inputs(reserve_ratio: float, k_reserve: float) -> None:
    _require_ratio("reserve_ratio", reserve_ratio)
    _require_non_negative("k_reserve", k_reserve)


def landing_weight_kg(
    takeoff_weight_kg: float,
    zero_fuel_weight_kg: float,
    reserve_ratio: float,
    policy: ReservesPolicy,
    k_reserve: float = 1.0,
) -> float:
    """LW solving LW = ZFW + k [(ZFW + c (TOW - LW)) / r - ZFW] (closed form).

    The contingency c (TOW - LW) is carried unused to the alternate, so the reserve chain ends at
    ZFW + contingency and starts at (ZFW + contingency) / r. Solving the linear equation for LW:
    ``LW = [ZFW (1 - k) + k (ZFW + c TOW) / r] / (1 + k c / r)``.

    Raises
    ------
    ValueError
        Non-positive weights, ZFW >= TOW, ``reserve_ratio`` outside (0, 1), ``k_reserve < 0``.
    """
    _require_positive("takeoff_weight_kg", takeoff_weight_kg)
    _require_positive("zero_fuel_weight_kg", zero_fuel_weight_kg)
    if zero_fuel_weight_kg >= takeoff_weight_kg:
        raise ValueError(
            f"zero_fuel_weight_kg ({zero_fuel_weight_kg!r}) must be below "
            f"takeoff_weight_kg ({takeoff_weight_kg!r})"
        )
    _check_reserve_inputs(reserve_ratio, k_reserve)
    c = policy.contingency_fraction
    k = k_reserve
    r = reserve_ratio
    zfw = zero_fuel_weight_kg
    return (zfw * (1.0 - k) + k * (zfw + c * takeoff_weight_kg) / r) / (1.0 + k * c / r)


def _result(
    range_m: float, tow_kg: float, zfw_kg: float, lw_kg: float, fractions: MissionFractions
) -> MissionResult:
    return MissionResult(
        range_m=range_m,
        takeoff_weight_kg=tow_kg,
        zero_fuel_weight_kg=zfw_kg,
        landing_weight_kg=lw_kg,
        trip_fuel_kg=tow_kg - lw_kg,
        reserve_fuel_kg=lw_kg - zfw_kg,
        toc_weight_kg=tow_kg * fractions.takeoff * fractions.climb,
    )


def mission_range(
    takeoff_weight_kg: float,
    zero_fuel_weight_kg: float,
    range_parameter_m: float,
    reserve_ratio: float,
    fractions: MissionFractions,
    policy: ReservesPolicy,
    k_reserve: float = 1.0,
) -> MissionResult:
    """Range for a given TOW and ZFW: R = K ln(TOW * fractions.trip / LW).

    The whole stage distance is flown in the Breguet cruise; the short segments only charge their
    fuel (AAF tema 10; primer eqs. 36-38).

    Raises
    ------
    ValueError
        Invalid inputs (see :func:`landing_weight_kg`), ``range_parameter_m <= 0``, or
        LW >= TOW * fractions.trip (fuel does not reach the cruise).
    """
    _require_positive("range_parameter_m", range_parameter_m)
    lw = landing_weight_kg(takeoff_weight_kg, zero_fuel_weight_kg, reserve_ratio, policy, k_reserve)
    cruise_start_over_end = takeoff_weight_kg * fractions.trip / lw
    if cruise_start_over_end <= 1.0:
        raise ValueError(
            f"the fuel does not reach the cruise: landing weight {lw!r} kg >= "
            f"TOW x trip fractions {takeoff_weight_kg * fractions.trip!r} kg"
        )
    range_m = range_parameter_m * math.log(cruise_start_over_end)
    return _result(range_m, takeoff_weight_kg, zero_fuel_weight_kg, lw, fractions)


def mission_for_range(
    range_m: float,
    zero_fuel_weight_kg: float,
    range_parameter_m: float,
    reserve_ratio: float,
    fractions: MissionFractions,
    policy: ReservesPolicy,
    k_reserve: float = 1.0,
) -> MissionResult:
    """TOW for a given range and ZFW (closed-form inverse of :func:`mission_range`).

    ``TOW = ZFW (1 - k + k/r) / (F exp(-R/K) (1 + k c/r) - k c/r)``, F = ``fractions.trip``.

    Raises
    ------
    ValueError
        Negative range, invalid inputs, or a denominator <= 0 (range not reachable at any TOW).
    """
    _require_non_negative("range_m", range_m)
    _require_positive("zero_fuel_weight_kg", zero_fuel_weight_kg)
    _require_positive("range_parameter_m", range_parameter_m)
    _check_reserve_inputs(reserve_ratio, k_reserve)
    c = policy.contingency_fraction
    k = k_reserve
    r = reserve_ratio
    denominator = (
        fractions.trip * math.exp(-range_m / range_parameter_m) * (1.0 + k * c / r) - k * c / r
    )
    if denominator <= 0.0:
        raise ValueError(
            f"range {range_m!r} m is not reachable at any take-off weight "
            f"(denominator {denominator!r} <= 0)"
        )
    tow = zero_fuel_weight_kg * (1.0 - k + k / r) / denominator
    if tow <= zero_fuel_weight_kg:
        # Only possible with k = 0, zero range and all fractions 1: no fuel at all.
        raise ValueError(f"range {range_m!r} m needs no fuel: TOW {tow!r} kg <= ZFW")
    lw = landing_weight_kg(tow, zero_fuel_weight_kg, r, policy, k)
    return _result(float(range_m), tow, zero_fuel_weight_kg, lw, fractions)


def cruise_lift_coefficient(
    weight_kg: float, mach: float, altitude_m: float, wing_area_m2: float
) -> float:
    """C_L = W g0 / (0.5 GAMMA_AIR p(h) M**2 S), ISA (dynamic pressure q = gamma p M**2 / 2)."""
    _require_positive("weight_kg", weight_kg)
    _require_positive("mach", mach)
    _require_positive("wing_area_m2", wing_area_m2)
    pressure_pa = float(isa(float(altitude_m)).pressure_Pa)
    return weight_kg * G0_M_S2 / (0.5 * GAMMA_AIR * pressure_pa * mach**2 * wing_area_m2)


def block_time_s(range_m: float, mach: float, altitude_m: float) -> float:
    """Block time = range / true_airspeed_mps(mach, altitude) over the stage distance. s."""
    _require_non_negative("range_m", range_m)
    return range_m / true_airspeed_mps(mach, altitude_m)


def range_parameter_from_points(
    range_1_m: float, payload_1_kg: float, range_2_m: float, payload_2_kg: float, oew_kg: float
) -> float:
    """K = (R2 - R1) / ln((OEW + PL1) / (OEW + PL2)) (primer eq. 38; AAF tema 10). m.

    Raises
    ------
    ValueError
        ``payload_1_kg == payload_2_kg`` or a non-positive zero-fuel weight.
    """
    if payload_1_kg == payload_2_kg:
        raise ValueError("the two points have the same payload: K is undefined")
    _require_positive("oew_kg + payload_1_kg", oew_kg + payload_1_kg)
    _require_positive("oew_kg + payload_2_kg", oew_kg + payload_2_kg)
    return (range_2_m - range_1_m) / math.log((oew_kg + payload_1_kg) / (oew_kg + payload_2_kg))


def fuel_capacity_kg(usable_fuel_m3: float, density_kg_m3: float) -> float:
    """MFW = usable volume x density."""
    _require_positive("usable_fuel_m3", usable_fuel_m3)
    _require_positive("density_kg_m3", density_kg_m3)
    return usable_fuel_m3 * density_kg_m3


# Discipline variables (step spec #25, Interfaces); ref of each in the spec table.
_COMMON_INPUTS: tuple[Variable, ...] = (
    Variable("oew_kg", "kg", ref=4.5e4),
    Variable("lift_to_drag", "1", ref=18.0),
    Variable("tsfc_cruise_kg_ns", "kg/(N*s)", ref=1.5e-5),
    Variable("cd0", "1", ref=0.02),
    Variable("oswald", "1", ref=1.0),
    Variable("aspect_ratio", "1", ref=10.0),
    Variable("mach_cruise", "1", ref=1.0),
    Variable("altitude_cruise_m", "m", ref=1.0e4),
    Variable("wing_area_m2", "m**2", ref=120.0),
)
_MTOW_INPUT = Variable("mtow_kg", "kg", ref=7.5e4)
_POINT_INPUTS: dict[str, tuple[Variable, ...]] = {
    "A": (_MTOW_INPUT, Variable("mzfw_kg", "kg", ref=6.0e4)),
    "B": (_MTOW_INPUT, Variable("fuel_capacity_kg", "kg", ref=2.0e4)),
    "C": (Variable("fuel_capacity_kg", "kg", ref=2.0e4),),
    "design": (
        Variable("design_payload_kg", "kg", ref=1.5e4),
        Variable("design_range_m", "m", ref=5.0e6),
    ),
}
_TOW_REF_KG = 7.5e4


def _outputs(tow_name: str) -> tuple[Variable, ...]:
    return (
        Variable("range_m", "m", ref=5.0e6),
        Variable("payload_kg", "kg", ref=1.5e4),
        Variable(tow_name, "kg", ref=_TOW_REF_KG),
        Variable("landing_weight_kg", "kg", ref=6.5e4),
        Variable("trip_fuel_kg", "kg", ref=1.5e4),
        Variable("reserve_fuel_kg", "kg", ref=5.0e3),
        Variable("toc_weight_kg", "kg", ref=7.5e4),
        Variable("cl_cruise", "1", ref=0.5),
        Variable("block_time_s", "s", ref=2.0e4),
        Variable("range_parameter_m", "m", ref=2.5e7),
    )


class MissionDiscipline(Discipline):
    """One payload-range point (A, B, C) or the design mission of SPECIFICATIONS §2.8.

    Points (TOW, ZFW), fuel = TOW - ZFW: **A** (``mtow_kg``, ``mzfw_kg``), maximum payload;
    **B** (``mtow_kg``, ``mtow_kg - fuel_capacity_kg``), MTOW with full tanks; **C**
    (``oew_kg + fuel_capacity_kg``, ``oew_kg``), zero payload with full tanks; **design**:
    ZFW = ``oew_kg + design_payload_kg`` and TOW from :func:`mission_for_range` at
    ``design_range_m``. K uses the ``lift_to_drag`` input (evaluated by aerodynamics at
    ``cl_cruise``): that loop is closed by the MDA, never here. ``cl_cruise`` is taken at the TOC
    weight and ``altitude_cruise_m`` (initial cruise altitude of the cruise climb). Errors of the
    closed forms (an unreachable mission) propagate as ``ValueError``. Derivatives are left to
    finite differences in the core.

    Parameters
    ----------
    point : {"A", "B", "C", "design"}
    reference_dir : str or os.PathLike
        Directory of ``mission.yaml``; a relative path is resolved against the current working
        directory.
    k_reserve : float
        Factor on the reserve fuel (1: the EASA reserves of the model; calibrated in #28).
    k_short_segments : float
        Factor on the fuel of every short segment, :meth:`MissionFractions.scaled`; applied in
        the trip and in the reserve chain.
    sizes_mtow : bool
        Name the take-off weight output ``mtow_kg`` (remodelled mode); only for ``"design"``.
    name : str or None
        Discipline name; default: the class name.

    Raises
    ------
    ValueError
        Unknown point, ``k_reserve < 0``, ``k_short_segments < 0``, ``sizes_mtow=True`` with a
        point other than ``"design"``.
    """

    def __init__(
        self,
        point: MissionPoint,
        reference_dir: str | os.PathLike[str],
        k_reserve: float = 1.0,
        k_short_segments: float = 1.0,
        sizes_mtow: bool = False,
        name: str | None = None,
    ) -> None:
        super().__init__(name)
        if point not in get_args(MissionPoint):
            raise ValueError(f"point must be one of {get_args(MissionPoint)}, got {point!r}")
        _require_non_negative("k_reserve", k_reserve)
        _require_non_negative("k_short_segments", k_short_segments)
        if sizes_mtow and point != "design":
            raise ValueError(f"sizes_mtow=True needs point 'design', got {point!r}")
        mission = load(Path(reference_dir) / "mission.yaml")
        self.point: MissionPoint = point
        self.k_reserve: float = float(k_reserve)
        self.k_short_segments: float = float(k_short_segments)
        self.sizes_mtow: bool = bool(sizes_mtow)
        self.fractions: MissionFractions = MissionFractions.from_reference(mission).scaled(
            self.k_short_segments
        )
        self.policy: ReservesPolicy = ReservesPolicy.from_reference(mission)

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Airframe, polar and cruise inputs, plus the weights of the point."""
        return (*_COMMON_INPUTS, *_POINT_INPUTS[self.point])

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """Range, payload, weights, fuels, cruise C_L, block time and K."""
        return _outputs(self._tow_name)

    @property
    def _tow_name(self) -> str:
        return "mtow_kg" if self.sizes_mtow else "takeoff_weight_kg"

    def mission(self, inputs: Mapping[str, Value]) -> MissionResult:
        """Return the :class:`MissionResult` of the point at ``inputs``."""
        x = {name: float(value) for name, value in inputs.items()}
        k_m = range_parameter_m(
            x["mach_cruise"], x["altitude_cruise_m"], x["lift_to_drag"], x["tsfc_cruise_kg_ns"]
        )
        tau_s = hold_time_constant_s(
            max_lift_to_drag(x["cd0"], x["oswald"], x["aspect_ratio"]), x["tsfc_cruise_kg_ns"]
        )
        r = reserve_ratio(k_m, tau_s, self.fractions, self.policy)
        common = (k_m, r, self.fractions, self.policy, self.k_reserve)
        if self.point == "design":
            zfw_kg = x["oew_kg"] + x["design_payload_kg"]
            return mission_for_range(x["design_range_m"], zfw_kg, *common)
        if self.point == "A":
            tow_kg, zfw_kg = x["mtow_kg"], x["mzfw_kg"]
        elif self.point == "B":
            tow_kg, zfw_kg = x["mtow_kg"], x["mtow_kg"] - x["fuel_capacity_kg"]
        else:
            tow_kg, zfw_kg = x["oew_kg"] + x["fuel_capacity_kg"], x["oew_kg"]
        return mission_range(tow_kg, zfw_kg, *common)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return the outputs of :meth:`mission` at ``inputs``, with C_L, block time and K."""
        result = self.mission(inputs)
        mach = float(inputs["mach_cruise"])
        altitude_m = float(inputs["altitude_cruise_m"])
        return {
            "range_m": result.range_m,
            "payload_kg": result.zero_fuel_weight_kg - float(inputs["oew_kg"]),
            self._tow_name: result.takeoff_weight_kg,
            "landing_weight_kg": result.landing_weight_kg,
            "trip_fuel_kg": result.trip_fuel_kg,
            "reserve_fuel_kg": result.reserve_fuel_kg,
            "toc_weight_kg": result.toc_weight_kg,
            "cl_cruise": cruise_lift_coefficient(
                result.toc_weight_kg, mach, altitude_m, float(inputs["wing_area_m2"])
            ),
            "block_time_s": block_time_s(result.range_m, mach, altitude_m),
            "range_parameter_m": range_parameter_m(
                mach,
                altitude_m,
                float(inputs["lift_to_drag"]),
                float(inputs["tsfc_cruise_kg_ns"]),
            ),
        }
