"""Low-speed performance: certification speeds and climb gradients (SPECIFICATIONS §2.8).

Every field quantity is at ISA sea level, where the calibrated airspeeds of the certification
basis equal the true airspeeds. Thrusts are per engine, as the propulsion discipline gives them
(step spec #20); the one-engine-out cases use one engine and the all-engines cases two.
OEI windmilling drag and trim drag are not modelled (form of AAF tema 7; step spec #26).

Two disciplines split the chain so that the MDA sees no false cycle: :class:`SpeedsDiscipline`
gives V2 and its Mach number to propulsion, whose ``thrust_v2_n`` feeds the gradients of
:class:`PerformanceDiscipline`.
"""

import math
from collections.abc import Mapping

from mdo.aircraft.aero.highlift import APPROACH_FACTOR
from mdo.aircraft.mission import true_airspeed_mps
from mdo.common.atmosphere import isa
from mdo.common.constants import G0_M_S2
from mdo.common.units import M_PER_FT, S_PER_MIN
from mdo.core.discipline import Discipline
from mdo.core.variables import Value, Variable

V2_FACTOR_MIN: float = 1.13  # V2 >= 1.13 V_SR, CS 25.107(b)(1); V_SR = VS1g (CS 25.103)
APPROACH_CLIMB_FACTOR: float = 1.41  # approach climb at 1.41 VS1g, Airbus GtG §E.3.3.1
SCHOLZ_OSWALD_EXTENDED: float = 0.7  # e with flaps and slats out, Scholz ch. 5.4
FLAP_DRAG_SLOPE: float = 0.05  # dC_D,flap = 0.05 C_L - 0.055, Scholz eq. 5.21b (Loftin 1980)
FLAP_DRAG_OFFSET: float = 0.055
GEAR_DRAG: float = 0.015  # dC_D,gear with the gear down, Scholz ch. 5.4
CEILING_CLIMB_RATE_MPS: float = 300.0 * M_PER_FT / S_PER_MIN  # 1.524 m/s; Airbus GtG §G.2.1.3
BUFFET_LOAD_FACTOR: float = 1.3  # 1.3 g margin (primer Table tab:crucero; Airbus GtG §F.3.3.2.3)

_SEA_LEVEL = isa(0.0)
_RHO0_KG_M3: float = float(_SEA_LEVEL.density_kg_m3)
_A0_M_S: float = float(_SEA_LEVEL.speed_of_sound_m_s)


def _require_positive(name: str, value: float) -> None:
    if not (math.isfinite(value) and value > 0.0):
        raise ValueError(f"{name} must be positive and finite, got {value!r}")


def stall_speed_mps(weight_kg: float, wing_area_m2: float, cl_max: float) -> float:
    """1-g stall speed ``VS1g = sqrt(2 W g0 / (rho0 S C_L,max))``, ISA sea level (CAS = TAS).

    Parameters
    ----------
    weight_kg : float
    wing_area_m2 : float
    cl_max : float
        Maximum lift coefficient on the VS1g basis (step spec #22).

    Returns
    -------
    float
        VS1g in m/s.

    Raises
    ------
    ValueError
        Non-positive or non-finite argument.
    """
    _require_positive("weight_kg", weight_kg)
    _require_positive("wing_area_m2", wing_area_m2)
    _require_positive("cl_max", cl_max)
    return math.sqrt(2.0 * weight_kg * G0_M_S2 / (_RHO0_KG_M3 * wing_area_m2 * cl_max))


def low_speed_drag_coefficient(
    cl: float, cd0_low_speed: float, aspect_ratio: float, gear_down: bool
) -> float:
    """Drag coefficient with the high-lift devices out (Scholz, HAW Aircraft Design ch. 5.4).

    ``C_D = C_D0 + (0.05 C_L - 0.055) + 0.015 [gear down] + C_L**2 / (pi A 0.7)``: the clean C_D0
    (eq. 5.19), the flap increment of eq. 5.21b (after Loftin 1980), the gear increment and the
    induced drag with e = 0.7 for the extended configuration.

    Parameters
    ----------
    cl : float
        Lift coefficient at the climb point.
    cd0_low_speed : float
        Clean zero-lift drag at the field condition.
    aspect_ratio : float
    gear_down : bool

    Returns
    -------
    float

    Raises
    ------
    ValueError
        ``0.05 C_L - 0.055 < 0`` (C_L < 1.1, outside the correlation), or a non-positive
        ``cd0_low_speed`` or ``aspect_ratio``.
    """
    _require_positive("cd0_low_speed", cd0_low_speed)
    _require_positive("aspect_ratio", aspect_ratio)
    flap = FLAP_DRAG_SLOPE * cl - FLAP_DRAG_OFFSET
    if not flap >= 0.0:
        raise ValueError(
            f"cl = {cl!r} gives a negative flap drag increment: Scholz eq. 5.21b needs C_L >= 1.1"
        )
    gear = GEAR_DRAG if gear_down else 0.0
    induced = cl**2 / (math.pi * aspect_ratio * SCHOLZ_OSWALD_EXTENDED)
    return cd0_low_speed + flap + gear + induced


def climb_gradient(thrust_n: float, weight_kg: float, lift_to_drag: float) -> float:
    """Climb gradient ``gamma = T / (W g0) - 1 / E`` (small angles; AAF tema 7, primer eq. 2seg).

    Parameters
    ----------
    thrust_n : float
        Total thrust of the engines that run.
    weight_kg : float
    lift_to_drag : float

    Returns
    -------
    float
        Gradient as a fraction (0.024 = 2.4 %).

    Raises
    ------
    ValueError
        Non-positive or non-finite argument.
    """
    _require_positive("thrust_n", thrust_n)
    _require_positive("weight_kg", weight_kg)
    _require_positive("lift_to_drag", lift_to_drag)
    return thrust_n / (weight_kg * G0_M_S2) - 1.0 / lift_to_drag


def takeoff_field_length_m(
    mtow_kg: float,
    wing_area_m2: float,
    cl_max_takeoff: float,
    thrust_takeoff_total_n: float,
    k_takeoff: float,
    density_ratio: float = 1.0,
) -> float:
    """Take-off field length ``s_TO = K_TO (W/S) / (sigma C_L,max,TO (T/W))`` (AAF tema 7).

    Parameters
    ----------
    mtow_kg : float
    wing_area_m2 : float
    cl_max_takeoff : float
    thrust_takeoff_total_n : float
        Static take-off thrust of all engines.
    k_takeoff : float
        K_TO in m**3/N (W in N); calibrated in #30.
    density_ratio : float
        sigma = rho / rho0 at the airport.

    Returns
    -------
    float
        Length in m.

    Raises
    ------
    ValueError
        Non-positive or non-finite argument.
    """
    for name, value in (
        ("mtow_kg", mtow_kg),
        ("wing_area_m2", wing_area_m2),
        ("cl_max_takeoff", cl_max_takeoff),
        ("thrust_takeoff_total_n", thrust_takeoff_total_n),
        ("k_takeoff", k_takeoff),
        ("density_ratio", density_ratio),
    ):
        _require_positive(name, value)
    weight_n = mtow_kg * G0_M_S2
    return (
        k_takeoff
        * (weight_n / wing_area_m2)
        / (density_ratio * cl_max_takeoff * (thrust_takeoff_total_n / weight_n))
    )


def landing_field_length_m(
    mlw_kg: float,
    wing_area_m2: float,
    cl_max_landing: float,
    k_landing: float,
    density_ratio: float = 1.0,
) -> float:
    """Landing field length ``s_L = K_L (W_L/S) / (sigma C_L,max,L)`` (AAF tema 7).

    Parameters
    ----------
    mlw_kg : float
    wing_area_m2 : float
    cl_max_landing : float
    k_landing : float
        K_L in m**3/N (W in N); calibrated in #30.
    density_ratio : float
        sigma = rho / rho0 at the airport.

    Returns
    -------
    float
        Length in m.

    Raises
    ------
    ValueError
        Non-positive or non-finite argument.
    """
    for name, value in (
        ("mlw_kg", mlw_kg),
        ("wing_area_m2", wing_area_m2),
        ("cl_max_landing", cl_max_landing),
        ("k_landing", k_landing),
        ("density_ratio", density_ratio),
    ):
        _require_positive(name, value)
    return k_landing * (mlw_kg * G0_M_S2 / wing_area_m2) / (density_ratio * cl_max_landing)


def thrust_ceiling_ratio(
    thrust_max_climb_total_n: float,
    weight_kg: float,
    lift_to_drag: float,
    true_airspeed_mps: float,
) -> float:
    """Ratio of the available thrust to the thrust a 300 ft/min climb needs.

    ``T / (W g0 (1/E + CEILING_CLIMB_RATE_MPS / V))``: the climb rate is ``V (T/(W g0) - 1/E)``
    (small angles), so a ratio >= 1 means the 300 ft/min of Airbus's climb ceiling are available
    (Airbus, Getting to Grips with Aircraft Performance, §G.2.1.3).

    Parameters
    ----------
    thrust_max_climb_total_n : float
        Maximum climb thrust of all engines at the point.
    weight_kg : float
    lift_to_drag : float
    true_airspeed_mps : float

    Returns
    -------
    float

    Raises
    ------
    ValueError
        Non-positive or non-finite argument.
    """
    for name, value in (
        ("thrust_max_climb_total_n", thrust_max_climb_total_n),
        ("weight_kg", weight_kg),
        ("lift_to_drag", lift_to_drag),
        ("true_airspeed_mps", true_airspeed_mps),
    ):
        _require_positive(name, value)
    required_n = (
        weight_kg * G0_M_S2 * (1.0 / lift_to_drag + CEILING_CLIMB_RATE_MPS / true_airspeed_mps)
    )
    return thrust_max_climb_total_n / required_n


def buffet_margin_ratio(cl_buffet: float, cl_cruise: float) -> float:
    """``cl_buffet / (1.3 cl_cruise)``; >= 1 means the 1.3 g buffet margin holds.

    Parameters
    ----------
    cl_buffet : float
        1.0 g buffet-onset lift coefficient at the cruise Mach.
    cl_cruise : float

    Returns
    -------
    float

    Raises
    ------
    ValueError
        Non-positive or non-finite argument.
    """
    _require_positive("cl_buffet", cl_buffet)
    _require_positive("cl_cruise", cl_cruise)
    return cl_buffet / (BUFFET_LOAD_FACTOR * cl_cruise)


_SPEEDS_INPUTS: tuple[Variable, ...] = (
    Variable("mtow_kg", "kg", ref=7.5e4),
    Variable("mlw_kg", "kg", ref=6.5e4),
    Variable("wing_area_m2", "m**2", ref=120.0),
    Variable("cl_max_takeoff", "1", ref=2.0),
    Variable("cl_max_approach", "1", ref=2.5),
    Variable("cl_max_landing", "1", ref=2.7),
)

_SPEEDS_OUTPUTS: tuple[Variable, ...] = (
    Variable("v2_mps", "m/s", ref=80.0),
    Variable("mach_v2", "1", ref=0.2),
    Variable("cl_v2", "1", ref=1.6),
    Variable("v_approach_climb_mps", "m/s", ref=85.0),
    Variable("cl_approach_climb", "1", ref=1.2),
    Variable("approach_speed_mps", "m/s", ref=70.0),
    Variable("cl_landing_climb", "1", ref=1.8),
)


class SpeedsDiscipline(Discipline):
    """Take-off safety speed, approach-climb speed and V_REF with their lift coefficients.

    ``v2_mps = v2_factor VS1g(MTOW, C_L,max,TO)``, ``mach_v2 = v2 / a0``,
    ``cl_v2 = C_L,max,TO / v2_factor**2``; ``v_approach_climb_mps = 1.41 VS1g(MLW, C_L,max,app)``,
    ``cl_approach_climb = C_L,max,app / 1.41**2``; ``approach_speed_mps = 1.23 VS1g(MLW,
    C_L,max,L)`` (CS 25.125(b)(2)(i)), ``cl_landing_climb = C_L,max,L / 1.23**2``. ISA sea level.

    Parameters
    ----------
    v2_factor : float
        V2 / VS1g; calibrated in #28/#30.
    name : str or None
        Discipline name; default: the class name.

    Raises
    ------
    ValueError
        ``v2_factor`` below ``V2_FACTOR_MIN`` (the CS 25.107 minimum) or not finite.
    """

    def __init__(self, v2_factor: float = V2_FACTOR_MIN, name: str | None = None) -> None:
        super().__init__(name)
        if not (math.isfinite(v2_factor) and v2_factor >= V2_FACTOR_MIN):
            raise ValueError(
                f"v2_factor must be >= {V2_FACTOR_MIN} (CS 25.107(b)(1)), got {v2_factor!r}"
            )
        self.v2_factor: float = float(v2_factor)

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """MTOW, MLW, wing area and the take-off, approach and landing C_L,max."""
        return _SPEEDS_INPUTS

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """The three speeds, the Mach number of V2 and the C_L at each climb point."""
        return _SPEEDS_OUTPUTS

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return the speeds and lift coefficients of the three climb points."""
        area_m2 = float(inputs["wing_area_m2"])
        mtow_kg = float(inputs["mtow_kg"])
        mlw_kg = float(inputs["mlw_kg"])
        cl_to = float(inputs["cl_max_takeoff"])
        cl_app = float(inputs["cl_max_approach"])
        cl_land = float(inputs["cl_max_landing"])
        v2_mps = self.v2_factor * stall_speed_mps(mtow_kg, area_m2, cl_to)
        return {
            "v2_mps": v2_mps,
            "mach_v2": v2_mps / _A0_M_S,
            "cl_v2": cl_to / self.v2_factor**2,
            "v_approach_climb_mps": APPROACH_CLIMB_FACTOR
            * stall_speed_mps(mlw_kg, area_m2, cl_app),
            "cl_approach_climb": cl_app / APPROACH_CLIMB_FACTOR**2,
            "approach_speed_mps": APPROACH_FACTOR * stall_speed_mps(mlw_kg, area_m2, cl_land),
            "cl_landing_climb": cl_land / APPROACH_FACTOR**2,
        }


_PERFORMANCE_INPUTS: tuple[Variable, ...] = (
    Variable("mtow_kg", "kg", ref=7.5e4),
    Variable("mlw_kg", "kg", ref=6.5e4),
    Variable("wing_area_m2", "m**2", ref=120.0),
    Variable("aspect_ratio", "1", ref=10.0),
    Variable("cd0_low_speed", "1", ref=0.02),
    Variable("cl_v2", "1", ref=1.6),
    Variable("cl_approach_climb", "1", ref=1.2),
    Variable("cl_landing_climb", "1", ref=1.8),
    Variable("cl_max_takeoff", "1", ref=2.0),
    Variable("cl_max_landing", "1", ref=2.7),
    Variable("thrust_v2_n", "N", ref=1.0e5),
    Variable("thrust_takeoff_static_n", "N", ref=1.2e5),
    Variable("thrust_max_climb_cruise_n", "N", ref=2.5e4),
    Variable("lift_to_drag", "1", ref=18.0),
    Variable("toc_weight_kg", "kg", ref=7.5e4),
    Variable("mach_cruise", "1", ref=1.0),
    Variable("altitude_cruise_m", "m", ref=1.0e4),
    Variable("cl_cruise", "1", ref=0.5),
    Variable("cl_buffet", "1", ref=0.9),
    Variable("trip_fuel_kg", "kg", ref=1.5e4),
    Variable("reserve_fuel_kg", "kg", ref=5.0e3),
    Variable("fuel_capacity_kg", "kg", ref=2.0e4),
    Variable("landing_weight_kg", "kg", ref=6.5e4),
)

_PERFORMANCE_OUTPUTS: tuple[Variable, ...] = (
    Variable("gradient_second_segment", "1", ref=0.03),
    Variable("gradient_approach_climb", "1", ref=0.03),
    Variable("gradient_landing_climb", "1", ref=0.03),
    Variable("takeoff_field_length_m", "m", ref=2.0e3),
    Variable("landing_field_length_m", "m", ref=1.5e3),
    Variable("thrust_ceiling_ratio", "1", ref=1.0),
    Variable("buffet_margin_ratio", "1", ref=1.0),
    Variable("fuel_volume_ratio", "1", ref=1.0),
    Variable("landing_weight_ratio", "1", ref=1.0),
)

_ENGINES: int = 2  # A320 family: two engines (SPECIFICATIONS §1.5 class A)
_ENGINES_OEI: int = _ENGINES - 1


class PerformanceDiscipline(Discipline):
    """Climb gradients, field lengths, thrust ceiling, buffet margin, fuel and landing checks.

    Thrusts are per engine. ``gradient_second_segment`` = climb_gradient(1 x ``thrust_v2_n``,
    MTOW, E(``cl_v2``, gear up)); ``gradient_approach_climb`` = climb_gradient(1 x
    ``thrust_v2_n``, MLW, E(``cl_approach_climb``, gear up)); ``gradient_landing_climb`` =
    climb_gradient(2 x ``thrust_v2_n``, MLW, E(``cl_landing_climb``, gear down)), with E of
    :func:`low_speed_drag_coefficient`; the go-around thrust is the take-off rating at V2 (step
    spec #26, Decisions). Field lengths at MTOW with 2 x ``thrust_takeoff_static_n`` and at MLW,
    sigma = 1. ``thrust_ceiling_ratio`` with 2 x ``k_climb_thrust`` x
    ``thrust_max_climb_cruise_n`` at ``toc_weight_kg``, ``lift_to_drag`` and the cruise TAS.
    ``fuel_volume_ratio`` = (trip + reserve) / ``fuel_capacity_kg``; ``landing_weight_ratio`` =
    ``landing_weight_kg`` / ``mlw_kg``.

    Parameters
    ----------
    k_takeoff, k_landing : float
        K_TO and K_L of AAF tema 7, m**3/N; calibrated in #30 (no default).
    k_climb_thrust : float
        Factor on the climb thrust of the ceiling only (question 3, margin check of
        ``2.11-question3.md``); 1 by default.
    name : str or None
        Discipline name; default: the class name.

    Raises
    ------
    ValueError
        Non-positive or non-finite ``k_takeoff``, ``k_landing`` or ``k_climb_thrust``.
    """

    def __init__(
        self,
        k_takeoff: float,
        k_landing: float,
        name: str | None = None,
        k_climb_thrust: float = 1.0,
    ) -> None:
        super().__init__(name)
        _require_positive("k_takeoff", k_takeoff)
        _require_positive("k_landing", k_landing)
        _require_positive("k_climb_thrust", k_climb_thrust)
        self.k_takeoff: float = float(k_takeoff)
        self.k_landing: float = float(k_landing)
        self.k_climb_thrust: float = float(k_climb_thrust)

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Weights, wing, low-speed aerodynamics, thrusts, cruise point and fuel quantities."""
        return _PERFORMANCE_INPUTS

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """The three gradients, the two field lengths and the four ratios."""
        return _PERFORMANCE_OUTPUTS

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return the performance quantities bounded by the constraint set."""
        x = {name: float(value) for name, value in inputs.items()}
        aspect_ratio = x["aspect_ratio"]
        cd0 = x["cd0_low_speed"]

        def lift_to_drag(cl: float, gear_down: bool) -> float:
            return cl / low_speed_drag_coefficient(cl, cd0, aspect_ratio, gear_down)

        thrust_v2_n = x["thrust_v2_n"]
        climb_n = x["thrust_max_climb_cruise_n"]
        if self.k_climb_thrust != 1.0:  # 1: the product is skipped, every digit kept
            climb_n *= self.k_climb_thrust
        _require_positive("fuel_capacity_kg", x["fuel_capacity_kg"])
        _require_positive("mlw_kg", x["mlw_kg"])
        return {
            "gradient_second_segment": climb_gradient(
                _ENGINES_OEI * thrust_v2_n, x["mtow_kg"], lift_to_drag(x["cl_v2"], False)
            ),
            "gradient_approach_climb": climb_gradient(
                _ENGINES_OEI * thrust_v2_n,
                x["mlw_kg"],
                lift_to_drag(x["cl_approach_climb"], False),
            ),
            "gradient_landing_climb": climb_gradient(
                _ENGINES * thrust_v2_n, x["mlw_kg"], lift_to_drag(x["cl_landing_climb"], True)
            ),
            "takeoff_field_length_m": takeoff_field_length_m(
                x["mtow_kg"],
                x["wing_area_m2"],
                x["cl_max_takeoff"],
                _ENGINES * x["thrust_takeoff_static_n"],
                self.k_takeoff,
            ),
            "landing_field_length_m": landing_field_length_m(
                x["mlw_kg"], x["wing_area_m2"], x["cl_max_landing"], self.k_landing
            ),
            "thrust_ceiling_ratio": thrust_ceiling_ratio(
                _ENGINES * climb_n,
                x["toc_weight_kg"],
                x["lift_to_drag"],
                true_airspeed_mps(x["mach_cruise"], x["altitude_cruise_m"]),
            ),
            "buffet_margin_ratio": buffet_margin_ratio(x["cl_buffet"], x["cl_cruise"]),
            "fuel_volume_ratio": (x["trip_fuel_kg"] + x["reserve_fuel_kg"]) / x["fuel_capacity_kg"],
            "landing_weight_ratio": x["landing_weight_kg"] / x["mlw_kg"],
        }
