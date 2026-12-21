"""Coupled A320 model: the seven disciplines in one core ``Problem`` (SPECIFICATIONS §2.10).

:func:`build_aircraft` wires propulsion (#20), geometry (this module), aerodynamics (#22, #26),
weights (#23), mission (#25), speeds and performance (#26) into one
:class:`~mdo.core.problem.Problem` for the ceo and the neo in the **fixed** mode (certificate
weights; questions 1-2), for the **remodelled** A320 (wing weight and MZFW follow the wing,
MTOW from the design mission; #23) and in the **anchored** mode of question 3 (wing weight and
MZFW follow the wing from the neo certificate, MTOW fixed; :class:`RemodelSettings`).
:func:`solve_aircraft` runs its MDA.
:class:`DesignBox` and :func:`grid_levels` give the 5-level grid of gate G2.

The defaults of :class:`ModelKnobs` are provisional; the calibrated knobs are read by
:func:`mdo.aircraft.calibration.load_knobs`.
"""

from __future__ import annotations

import functools
import itertools
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, get_args

import numpy

from mdo.aircraft.aero.discipline import AeroDiscipline
from mdo.aircraft.constraints import Limit, constraints
from mdo.aircraft.geometry import (
    AirframeIdentity,
    EngineInstallation,
    EngineName,
    FuelTanks,
    NacelleCalibration,
    calibrate_nacelle_length,
    fuel_capacity_kg,
    installation_from_reference,
    nacelle,
    wing,
)
from mdo.aircraft.mission import MissionDiscipline, MissionPoint
from mdo.aircraft.performance import PerformanceDiscipline, SpeedsDiscipline
from mdo.aircraft.propulsion.discipline import PropulsionDiscipline
from mdo.aircraft.propulsion.engine import (
    EngineData,
    SizingCondition,
    calibrate_propulsion,
    size_engine,
)
from mdo.aircraft.weights import CertificateWeights, WeightsDiscipline
from mdo.common.data import load
from mdo.core.discipline import Discipline
from mdo.core.mda import GaussSeidel, MDAResult, Newton
from mdo.core.problem import DesignVariable, Objective, Problem
from mdo.core.variables import Value, Variable

Variant = Literal["ceo", "neo"]
ModelMode = Literal["fixed", "remodelled", "anchored"]

ENGINE_OF_VARIANT: Mapping[Variant, EngineName] = MappingProxyType(
    {"ceo": "cfm56_5b4", "neo": "leap_1a26"}
)
"""Engine of each variant (SPECIFICATIONS §1.5)."""

DESIGN_VARIABLES: tuple[str, ...] = (
    "bpr",
    "wing_area_m2",
    "aspect_ratio",
    "sweep_c4_rad",
    "thickness_mean",
    "mach_cruise",
    "altitude_cruise_m",
)
"""The class-B design variables, in the order of :meth:`DesignBox.point`."""

AR_LOWER: float = 8.4  # A320 9.4 - 1 (AH, design session 17 Dec 2026); upper = b_max**2 / S

# Any valid cruise point and V2 Mach for the engine-only helpers: the static take-off thrust, the
# TOC / take-off ratio and the weights of size_engine do not depend on them (step spec #29,
# Measurement; the same point as tests/aircraft/propulsion/test_engine.py).
_HELPER_MACH_CRUISE = 0.78
_HELPER_ALTITUDE_M = 10668.0
_HELPER_MACH_V2 = 0.22


@dataclass(frozen=True)
class ModelKnobs:
    """Calibration knobs. The defaults are the PROVISIONAL values of #29.

    The calibrated values are in ``config/calibration/ceo.yaml``, read by
    :func:`mdo.aircraft.calibration.load_knobs`.

    Parameters
    ----------
    k_cd0 : float
        Factor on C_D0 (#22).
    m_star : float
        Technology factor M* of Torenbeek eq. 7-38; 1.219 gives M_DD 0.80 at C_L 0.5 with the
        A320 mean t/c (``2.6-aerodynamics.md`` *Findings*).
    w_rest_kg : float
        OEW minus wing and propulsion group: 42 950 kg (chart-implied ceo OEW, #25) - 7 432.43 kg
        (reference wing) - 5 818.11 kg (ceo propulsion group).
    k_reserve : float
        Factor on the reserve fuel (#25).
    k_short_segments : float
        Factor on the fuel of the short segments (#25); default: Roskam fractions unscaled.
    v2_factor : float
        V2 / VS1g; default: the CS 25.107 minimum (#26).
    k_takeoff : float
        K_TO of the take-off field length, m**3/N (AAF tema 7, N_e = 2).
    k_landing : float
        K_L of the landing field length, m**3/N: 1 / (g0 0.107) (Scholz eq. 5.5).
    k_tsfc : float
        Installed over cycle cruise TSFC (``2.10-calibration.md``, block 2).
    k_tsfc_leap : float
        Extra factor on the installed cruise TSFC of the LEAP-1A26 only, on top of ``k_tsfc``:
        1.0 is the pure prediction of question 1 (stage 1); stage 2 fits it on the Lido neo / ceo
        fuel ratios (#97, ``config/calibration/neo.yaml``).
    """

    k_cd0: float = 1.0
    m_star: float = 1.219
    w_rest_kg: float = 29_699.46
    k_reserve: float = 1.0
    k_short_segments: float = 1.0
    v2_factor: float = 1.13
    k_takeoff: float = 0.260
    k_landing: float = 0.953006
    k_tsfc: float = 1.0
    k_tsfc_leap: float = 1.0


@dataclass(frozen=True)
class RemodelSettings:
    """What question 3 changes in the model. The defaults are the model of questions 1 and 2.

    Kept apart from :class:`ModelKnobs`, which the committed results write out (step spec #116,
    *Decisions*). Contract: ``docs/knowledge/spec/2.11-question3.md``.

    Parameters
    ----------
    kappa : float or None
        Technology factor of Korn's drag-divergence law; None: Torenbeek eq. 7-38 with
        ``knobs.m_star``.
    k_cl_max_landing : float
        Factor on ``cl_max_landing`` only.
    k_wing_weight : float
        Factor on the wing-weight change from the A320 wing (remodelled and anchored modes).
    k_climb_thrust : float
        Factor on the climb thrust of the ceiling only.
    """

    kappa: float | None = None
    k_cl_max_landing: float = 1.0
    k_wing_weight: float = 1.0
    k_climb_thrust: float = 1.0


_GEOMETRY_INPUTS: tuple[Variable, ...] = (
    Variable("wing_area_m2", "m**2", ref=120.0),
    Variable("aspect_ratio", "1", ref=10.0),
    Variable("sweep_c4_rad", "rad", ref=0.4),
    Variable("thickness_mean", "1", ref=0.12),
    Variable("fan_diameter_m", "m", ref=2.0),
)

_GEOMETRY_OUTPUTS: tuple[Variable, ...] = (
    Variable("span_m", "m", ref=34.0),
    Variable("span_total_m", "m", ref=36.0),
    Variable("nacelle_clearance_m", "m", ref=0.5),
    Variable("fuel_capacity_kg", "kg", ref=2.0e4),
)


def _check_variant(variant: str) -> EngineName:
    if variant not in ENGINE_OF_VARIANT:
        raise ValueError(f"variant must be one of {tuple(ENGINE_OF_VARIANT)}, got {variant!r}")
    return ENGINE_OF_VARIANT[variant]  # type: ignore[index]


def _usable_fuel_m3(variant: Variant, directory: Path) -> float:
    """Usable fuel of the variant: the ceo's largest TCDS tank set (24.209 m**3), the neo's."""
    if variant == "ceo":
        return float(max(load(directory / "a320ceo.yaml").usable_fuel_m3))
    return float(load(directory / "a320neo.yaml").usable_fuel_m3)


class GeometryDiscipline(Discipline):
    """Spans, nacelle ground clearance and wing fuel capacity of the design wing.

    Inputs: ``wing_area_m2`` (m**2), ``aspect_ratio``, ``sweep_c4_rad`` (rad),
    ``thickness_mean``, ``fan_diameter_m`` (m). Outputs: ``span_m`` and ``span_total_m`` (m,
    :func:`~mdo.aircraft.geometry.wing`), ``nacelle_clearance_m`` (m, primer eq. 44 in the
    installation of the variant's engine) and ``fuel_capacity_kg`` (kg,
    :func:`~mdo.aircraft.geometry.fuel_capacity_kg`, Torenbeek eq. 7.35 on the wing tanks).
    ``ValueError`` of the geometry functions propagates unchanged.

    Parameters
    ----------
    variant : {"ceo", "neo"}
        Engine installation of ``ENGINE_OF_VARIANT[variant]``; fuel tanks with the variant's
        usable volume (ceo 24.209 m**3, neo 23.725 m**3).
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.
    name : str or None
        Discipline name; default: the class name.

    Raises
    ------
    ValueError
        Unknown variant.
    """

    def __init__(
        self,
        variant: Variant,
        reference_dir: str | os.PathLike[str],
        name: str | None = None,
    ) -> None:
        super().__init__(name)
        engine = _check_variant(variant)
        directory = Path(reference_dir)
        identity_tree = load(directory / "a320_identity.yaml")
        design_data = load(directory / "a320_design_data.yaml")
        airbus_ac = load(directory / "a320_airbus_ac.yaml")
        engines = load(directory / "engines.yaml")
        self.variant: Variant = variant
        self.identity: AirframeIdentity = AirframeIdentity.from_reference(identity_tree)
        self.installation: EngineInstallation = installation_from_reference(
            airbus_ac, engines, engine
        )
        self.nacelle_calibration: NacelleCalibration = calibrate_nacelle_length(
            self.identity, engines
        )
        self.tanks: FuelTanks = FuelTanks.from_reference(
            identity_tree, design_data, airbus_ac, _usable_fuel_m3(variant, directory)
        )

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Wing planform, mean thickness and fan diameter."""
        return _GEOMETRY_INPUTS

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """Spans, nacelle clearance and fuel capacity."""
        return _GEOMETRY_OUTPUTS

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return the spans, the nacelle clearance and the fuel capacity at ``inputs``."""
        design_wing = wing(
            float(inputs["wing_area_m2"]),
            float(inputs["aspect_ratio"]),
            float(inputs["sweep_c4_rad"]),
            float(inputs["thickness_mean"]),
            self.identity,
        )
        engine_nacelle = nacelle(
            float(inputs["fan_diameter_m"]), self.installation, self.nacelle_calibration
        )
        return {
            "span_m": design_wing.span_m,
            "span_total_m": design_wing.span_total_m,
            "nacelle_clearance_m": engine_nacelle.ground_clearance_m,
            "fuel_capacity_kg": fuel_capacity_kg(design_wing, self.tanks),
        }


@functools.lru_cache(maxsize=8)
def _engine_at_own_bpr(engine: EngineName, engines_file: str) -> tuple[float, float, Any]:
    """Return (TOC thrust N, TO thrust N, engine sized at that TOC thrust); cached by file."""
    engines = load(engines_file)
    data = EngineData.from_reference(engines, engine)
    sizing = SizingCondition.from_reference(engines)
    calibration = calibrate_propulsion(engines)
    bpr = float(getattr(engines, engine).bpr_nd)

    def sized_at(thrust_n: float) -> Any:
        return size_engine(
            bpr,
            thrust_n,
            _HELPER_MACH_CRUISE,
            _HELPER_ALTITUDE_M,
            _HELPER_MACH_V2,
            data,
            sizing,
            calibration,
        )

    cfm_toc_n = float(engines.cfm56_5b4.max_climb.thrust_n)
    if engine == "cfm56_5b4":
        toc_n = cfm_toc_n
    else:
        # Every rated thrust is linear in the sizing flow (#20), so TOC / TO does not depend on
        # the thrust used here: the published take-off thrust gives the TOC thrust.
        probe = sized_at(cfm_toc_n)
        toc_n = (
            float(getattr(engines, engine).takeoff.thrust_n)
            * probe.thrust_toc_n
            / probe.thrust_takeoff_static_n
        )
    sized = sized_at(toc_n)
    return toc_n, sized.thrust_takeoff_static_n, sized


def _engines_file(reference_dir: str | os.PathLike[str]) -> str:
    return str((Path(reference_dir) / "engines.yaml").resolve())


def toc_thrust_n(engine: EngineName, reference_dir: str | os.PathLike[str]) -> float:
    """Installed TOC thrust per engine at the sizing condition (FL350, M 0.80, ISA).

    cfm56_5b4: ``engines.yaml`` ``max_climb.thrust_n`` (5 630 lbf). leap_1a26: take-off thrust x
    ``thrust_toc_n / thrust_takeoff_static_n`` of :func:`size_engine` at its BPR (the #20
    prediction).

    Parameters
    ----------
    engine : {"cfm56_5b4", "leap_1a26"}
    reference_dir : str or os.PathLike
        Directory of ``engines.yaml``.

    Returns
    -------
    float
        Thrust in N.

    Raises
    ------
    ValueError
        Unknown engine.
    """
    if engine not in get_args(EngineName):
        raise ValueError(f"engine must be one of {get_args(EngineName)}, got {engine!r}")
    return _engine_at_own_bpr(engine, _engines_file(reference_dir))[0]


def propulsion_group_weight_kg(engine: EngineName, reference_dir: str | os.PathLike[str]) -> float:
    """2 (engine + nacelle + pylon) of the engine at its own BPR and :func:`toc_thrust_n`.

    Parameters
    ----------
    engine : {"cfm56_5b4", "leap_1a26"}
    reference_dir : str or os.PathLike
        Directory of ``engines.yaml``.

    Returns
    -------
    float
        Mass of both engines with nacelles and pylons, kg.

    Raises
    ------
    ValueError
        Unknown engine.
    """
    if engine not in get_args(EngineName):
        raise ValueError(f"engine must be one of {get_args(EngineName)}, got {engine!r}")
    sized = _engine_at_own_bpr(engine, _engines_file(reference_dir))[2]
    return 2.0 * (sized.engine_weight_kg + sized.nacelle_weight_kg + sized.pylon_weight_kg)


@dataclass(frozen=True)
class DesignBox:
    """Class-B bounds of a320_identity.yaml, SI; AR from AR_LOWER to wing_span_max**2 / S."""

    bpr: tuple[float, float]
    wing_area_m2: tuple[float, float]
    sweep_c4_rad: tuple[float, float]
    thickness_mean: tuple[float, float]
    mach_cruise: tuple[float, float]
    altitude_cruise_m: tuple[float, float]
    wing_span_max_m: float

    @classmethod
    def from_reference(cls, identity: Any) -> DesignBox:
        """From the loaded ``a320_identity.yaml`` (``class_b``, ``class_a.airport``).

        Parameters
        ----------
        identity : Any
            The tree returned by :func:`mdo.common.data.load`.

        Returns
        -------
        DesignBox
        """
        b = identity.class_b

        def pair(bounds: Sequence[float]) -> tuple[float, float]:
            low, high = bounds
            return (float(low), float(high))

        return cls(
            bpr=pair(b.bpr.bounds_nd),
            wing_area_m2=pair(b.wing_area.bounds_m2),
            sweep_c4_rad=pair(b.sweep_c4.bounds_rad),
            thickness_mean=pair(b.thickness_mean.bounds_nd),
            mach_cruise=pair(b.cruise_mach.bounds_nd),
            altitude_cruise_m=pair(b.cruise_altitude.bounds_m),
            wing_span_max_m=float(identity.class_a.airport.wing_span_max_m),
        )

    def aspect_ratio_max(self, wing_area_m2: float) -> float:
        """Upper AR bound at the wing area: ``wing_span_max_m**2 / S``."""
        return self.wing_span_max_m**2 / wing_area_m2

    def bounds(self, name: str) -> tuple[float, float]:
        """Bounds of a design variable; AR's upper bound at the smallest wing area."""
        if name == "aspect_ratio":
            return (AR_LOWER, self.aspect_ratio_max(self.wing_area_m2[0]))
        if name not in DESIGN_VARIABLES:
            raise ValueError(f"{name!r} is not one of {DESIGN_VARIABLES}")
        return getattr(self, name)

    def point(self, u: Sequence[float]) -> dict[str, float]:
        """Return x for u in [0, 1]**7 in DESIGN_VARIABLES order.

        Every variable is ``lower + u (upper - lower)``; AR = AR_LOWER + u_AR (wing_span_max**2 /
        S - AR_LOWER) with S of the same point.

        Parameters
        ----------
        u : Sequence[float]
            Seven fractions, in ``DESIGN_VARIABLES`` order.

        Returns
        -------
        dict[str, float]
            The design point by name.

        Raises
        ------
        ValueError
            ``u`` without seven entries or with an entry outside [0, 1].
        """
        values = [float(v) for v in u]
        if len(values) != len(DESIGN_VARIABLES):
            raise ValueError(f"u needs {len(DESIGN_VARIABLES)} entries, got {len(values)}")
        if not all(0.0 <= v <= 1.0 for v in values):
            raise ValueError(f"every entry of u must be in [0, 1], got {values!r}")
        fraction = dict(zip(DESIGN_VARIABLES, values, strict=True))
        x: dict[str, float] = {}
        for name in DESIGN_VARIABLES:
            if name == "aspect_ratio":
                continue
            low, high = getattr(self, name)
            x[name] = low + fraction[name] * (high - low)
        ar_max = self.aspect_ratio_max(x["wing_area_m2"])
        x["aspect_ratio"] = AR_LOWER + fraction["aspect_ratio"] * (ar_max - AR_LOWER)
        return {name: x[name] for name in DESIGN_VARIABLES}


GRID_LEVELS: tuple[float, ...] = (0.0, 0.25, 0.5, 0.75, 1.0)
"""The five levels of the gate-G2 grid, as fractions of each range."""

_LHS_REPEATS = 25  # 125 points / 5 levels


def grid_levels(seed: int = 0) -> list[tuple[float, ...]]:
    """Return the 5-level grid of gate G2 (levels 0, 0.25, 0.5, 0.75, 1).

    One-at-a-time around the centre (29 distinct points), the 2**7 corners (128) and a 125-point
    Latin hypercube on the levels (each variable takes each level 25 times, permuted
    independently by ``numpy.random.default_rng(seed)``). 282 tuples, centre first, then OAT,
    corners, LHS.

    Parameters
    ----------
    seed : int
        Seed of the Latin-hypercube permutations.

    Returns
    -------
    list[tuple[float, ...]]
        Fractions u in ``DESIGN_VARIABLES`` order, for :meth:`DesignBox.point`.
    """
    n = len(DESIGN_VARIABLES)
    centre = (0.5,) * n
    points: list[tuple[float, ...]] = [centre]
    for j in range(n):
        for level in GRID_LEVELS:
            if level != 0.5:
                points.append(centre[:j] + (level,) + centre[j + 1 :])
    points.extend(tuple(float(v) for v in c) for c in itertools.product((0.0, 1.0), repeat=n))
    rng = numpy.random.default_rng(seed)
    columns = [rng.permutation(numpy.repeat(GRID_LEVELS, _LHS_REPEATS)) for _ in range(n)]
    points.extend(tuple(float(column[i]) for column in columns) for i in range(len(columns[0])))
    return points


@functools.lru_cache(maxsize=4)
def _reference_values(reference_dir: str) -> tuple[Any, dict[str, float], DesignBox]:
    """(identity tree, A320 values by design variable without BPR, design box); cached."""
    directory = Path(reference_dir)
    identity = load(directory / "a320_identity.yaml")
    cruise = load(directory / "mission.yaml").reference_cruise
    w = identity.wing
    a320 = {
        "wing_area_m2": float(w.area_m2),
        "aspect_ratio": float(w.aspect_ratio_nd),
        "sweep_c4_rad": float(w.sweep_c4_rad),
        "thickness_mean": float(w.thickness_mean_nd),
        "mach_cruise": float(cruise.mach_nd),
        "altitude_cruise_m": float(cruise.altitude_m),
    }
    return identity, a320, DesignBox.from_reference(identity)


def _checked_thrust_bounds(bounds_n: tuple[float, float], initial_n: float) -> tuple[float, float]:
    """Return the TOC thrust bounds (N) as floats, or raise ``ValueError``."""
    lower, upper = (float(value) for value in bounds_n)
    if not (math.isfinite(lower) and math.isfinite(upper)):
        raise ValueError(f"thrust_toc_bounds_n must be finite, got {bounds_n!r}")
    if not 0.0 < lower < upper:
        raise ValueError(f"thrust_toc_bounds_n needs 0 < lower < upper, got {bounds_n!r}")
    if not lower <= initial_n <= upper:
        raise ValueError(f"the initial TOC thrust {initial_n} N is outside {bounds_n!r}")
    return lower, upper


def _checked_fixed_values(values: Mapping[str, float], chosen: Sequence[str]) -> dict[str, float]:
    """Return the fixed class-B values as floats, or raise ``ValueError``."""
    unknown = [name for name in values if name not in DESIGN_VARIABLES]
    if unknown:
        raise ValueError(f"fixed_values {unknown} are not in {DESIGN_VARIABLES}")
    both = [name for name in values if name in chosen]
    if both:
        raise ValueError(f"fixed_values {both} are design variables")
    fixed = {name: float(value) for name, value in values.items()}
    not_finite = [name for name, value in fixed.items() if not math.isfinite(value)]
    if not_finite:
        raise ValueError(f"fixed_values {not_finite} must be finite")
    return fixed


def build_aircraft(
    variant: Variant,
    mode: ModelMode = "fixed",
    point: MissionPoint = "A",
    reference_dir: str | os.PathLike[str] = "config/reference",
    knobs: ModelKnobs | None = None,
    design_variables: Sequence[str] | None = None,
    design_payload_kg: float | None = None,
    design_range_m: float | None = None,
    constraint_names: Sequence[str] = (),
    constraint_limits: Mapping[str, Limit] | None = None,
    weights: CertificateWeights | None = None,
    thrust_toc_bounds_n: tuple[float, float] | None = None,
    fixed_values: Mapping[str, float] | None = None,
    settings: RemodelSettings | None = None,
) -> Problem:
    """Build the coupled problem of the variant in the given mode and mission point.

    Disciplines, in order: propulsion, geometry, aerodynamics, weights, mission, speeds,
    performance. Fixed mode: certificate weights of the variant (``mtow_kg`` from weights).
    Remodelled mode: wing weight and MZFW follow the wing, ``mtow_kg`` comes from the design
    mission. Anchored mode: wing weight and MZFW follow the wing with the LEAP-1A26 group as
    reference, MZFW and MLW move from the variant's certificate, ``mtow_kg`` is the certificate's
    (an output of weights, as in the fixed mode). Every design variable not chosen is a
    parameter at its A320 value (BPR of the variant, identity wing, ``reference_cruise``) or at
    its value in ``fixed_values``;
    ``thrust_toc_n`` = :func:`toc_thrust_n`, or a design variable with ``thrust_toc_bounds_n``.

    Parameters
    ----------
    variant : {"ceo", "neo"}
    mode : {"fixed", "remodelled", "anchored"}
    point : {"A", "B", "C", "design"}
        Payload-range point or design mission; the remodelled mode needs ``"design"``.
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.
    knobs : ModelKnobs or None
        Calibration knobs; default the provisional :class:`ModelKnobs`.
    design_variables : Sequence[str] or None
        Names of ``DESIGN_VARIABLES``; ``None``: none in the fixed mode, all seven in the
        remodelled mode. Bounds from :class:`DesignBox`, initial values the A320 ones.
    design_payload_kg, design_range_m : float or None
        Design mission; required for point ``"design"`` and only there.
    constraint_names : Sequence[str]
        Keys of :data:`mdo.aircraft.constraints.CONSTRAINT_SPECS`.
    constraint_limits : Mapping[str, float or (float, float)] or None
        Limits by key, as :func:`mdo.aircraft.constraints.constraints` takes them.
    weights : CertificateWeights or None
        Fixed mode only: MTOW, MLW and MZFW that replace the variant's ``weights_max``.
    thrust_toc_bounds_n : (float, float) or None
        Lower and upper bound of the TOC thrust per engine, N. When given, ``thrust_toc_n`` is
        not a parameter but the last design variable, with initial value
        ``toc_thrust_n(engine)`` and the ``ref`` of its Variable (question 2, rubber engine).
    fixed_values : Mapping[str, float] or None
        Values (SI) of names of ``DESIGN_VARIABLES`` that are not design variables, replacing
        their A320 value.
    settings : RemodelSettings or None
        The options of question 3; None: ``RemodelSettings()``, the model of questions 1 and 2.

    Returns
    -------
    Problem
        Objective ``range_m`` (max) at A, B, C; ``trip_fuel_kg`` (min) for ``"design"``.

    Raises
    ------
    ValueError
        Unknown variant, mode or point; remodelled mode with ``point != "design"``; point
        ``"design"`` without ``design_payload_kg`` and ``design_range_m``, or either given at
        another point; a design variable not in ``DESIGN_VARIABLES`` or repeated; ``weights`` in
        the remodelled or anchored mode; the anchored mode with the ceo;
        ``settings.k_wing_weight`` != 1 in the fixed mode;
        ``thrust_toc_bounds_n`` not finite, with lower <= 0 or lower >= upper, or without the
        initial thrust inside; a ``fixed_values`` key that is not
        in ``DESIGN_VARIABLES`` or is a design variable, or a value that is not finite.
    """
    engine = _check_variant(variant)
    if mode not in get_args(ModelMode):
        raise ValueError(f"mode must be one of {get_args(ModelMode)}, got {mode!r}")
    if point not in get_args(MissionPoint):
        raise ValueError(f"point must be one of {get_args(MissionPoint)}, got {point!r}")
    if mode == "remodelled" and point != "design":
        raise ValueError(f"the remodelled mode needs point 'design', got {point!r}")
    if mode == "anchored" and variant != "neo":
        raise ValueError(f"the anchored mode is the neo's (question 3), got variant {variant!r}")
    if mode != "fixed" and weights is not None:
        raise ValueError("weights is only for the fixed mode")
    if point == "design":
        if design_payload_kg is None or design_range_m is None:
            raise ValueError("point 'design' needs design_payload_kg and design_range_m")
    elif design_payload_kg is not None or design_range_m is not None:
        raise ValueError(
            f"design_payload_kg and design_range_m are only for 'design', not {point!r}"
        )
    if design_variables is None:
        chosen: tuple[str, ...] = DESIGN_VARIABLES if mode == "remodelled" else ()
    else:
        chosen = tuple(design_variables)
        unknown = [name for name in chosen if name not in DESIGN_VARIABLES]
        if unknown:
            raise ValueError(f"design variables {unknown} are not in {DESIGN_VARIABLES}")
        if len(set(chosen)) != len(chosen):
            raise ValueError(f"design variables repeated in {list(chosen)}")
    knobs = ModelKnobs() if knobs is None else knobs
    settings = RemodelSettings() if settings is None else settings
    directory = Path(reference_dir)
    identity, a320, box = _reference_values(str(directory.resolve()))
    a320_values: dict[str, float] = {
        "bpr": float(getattr(identity.class_b.bpr, f"{variant}_nd")),
        **a320,
    }

    if mode == "fixed":
        weights_discipline = WeightsDiscipline(
            "fixed",
            directory,
            w_rest_kg=knobs.w_rest_kg,
            variant=variant,
            certificate=weights,
            k_wing_weight=settings.k_wing_weight,
        )
    else:
        reference_engine: EngineName = "cfm56_5b4" if mode == "remodelled" else "leap_1a26"
        weights_discipline = WeightsDiscipline(
            mode,
            directory,
            w_rest_kg=knobs.w_rest_kg,
            variant=variant,
            prop_weight_ref_kg=propulsion_group_weight_kg(reference_engine, directory),
            k_wing_weight=settings.k_wing_weight,
        )
    disciplines: list[Discipline] = [
        PropulsionDiscipline(
            engine,
            directory / "engines.yaml",
            k_tsfc=knobs.k_tsfc * (knobs.k_tsfc_leap if engine == "leap_1a26" else 1.0),
        ),
        GeometryDiscipline(variant, directory),
        AeroDiscipline(
            engine,
            directory,
            m_star=knobs.m_star,
            k_cd0=knobs.k_cd0,
            kappa=settings.kappa,
            k_cl_max_landing=settings.k_cl_max_landing,
        ),
        weights_discipline,
        MissionDiscipline(
            point,
            directory,
            k_reserve=knobs.k_reserve,
            k_short_segments=knobs.k_short_segments,
            sizes_mtow=(mode == "remodelled"),
        ),
        SpeedsDiscipline(knobs.v2_factor),
        PerformanceDiscipline(
            knobs.k_takeoff, knobs.k_landing, k_climb_thrust=settings.k_climb_thrust
        ),
    ]

    parameters: dict[str, Value] = {
        name: a320_values[name] for name in DESIGN_VARIABLES if name not in chosen
    }
    parameters.update(_checked_fixed_values(fixed_values or {}, chosen))
    thrust_toc_n = toc_thrust_n(engine, directory)
    if thrust_toc_bounds_n is None:
        parameters["thrust_toc_n"] = thrust_toc_n
    if point == "design":
        assert design_payload_kg is not None and design_range_m is not None  # checked above
        parameters["design_payload_kg"] = float(design_payload_kg)
        parameters["design_range_m"] = float(design_range_m)
    variables = [
        DesignVariable(name, *box.bounds(name), initial=a320_values[name]) for name in chosen
    ]
    if thrust_toc_bounds_n is not None:
        bounds_n = _checked_thrust_bounds(thrust_toc_bounds_n, thrust_toc_n)
        variables.append(DesignVariable("thrust_toc_n", *bounds_n, initial=thrust_toc_n))
    if point == "design":
        objective = Objective("trip_fuel_kg", ref=1.5e4)
    else:
        objective = Objective("range_m", ref=5e6, sense="max")
    return Problem(
        disciplines,
        variables,
        objective,
        constraints(constraint_names, constraint_limits),
        parameters,
        name=f"a320{variant}_{mode}_{point}",
    )


def solve_aircraft(
    problem: Problem,
    x: Mapping[str, Value] | None = None,
    solver: Literal["gauss_seidel", "newton"] = "gauss_seidel",
    tol: float = 1e-8,
    max_iter: int = 100,
) -> MDAResult:
    """MDA of ``problem`` at ``x``.

    Parameters
    ----------
    problem : Problem
        From :func:`build_aircraft`.
    x : Mapping[str, Value] or None
        Design point; default: the initial values of the problem's design variables.
    solver : {"gauss_seidel", "newton"}
        :class:`~mdo.core.mda.GaussSeidel` or :class:`~mdo.core.mda.Newton`.
    tol : float
        Relative tolerance on the coupling variables (SPECIFICATIONS §6: 1e-8).
    max_iter : int
        Iteration limit per iterated block.

    Returns
    -------
    MDAResult
        The converged state.

    Raises
    ------
    ValueError
        Unknown solver.
    MDANotConverged
        The MDA does not converge; discipline errors propagate unchanged.
    """
    solvers = {"gauss_seidel": GaussSeidel, "newton": Newton}
    if solver not in solvers:
        raise ValueError(f"solver must be one of {tuple(solvers)}, got {solver!r}")
    if x is None:
        x = {dv.name: dv.initial for dv in problem.design_variables}
    return solvers[solver](problem, tol=tol, max_iter=max_iter).solve(x)
