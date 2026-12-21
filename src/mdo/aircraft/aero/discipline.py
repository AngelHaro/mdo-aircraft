"""Aerodynamic discipline: cruise polar and maximum lift of a wing (SPECIFICATIONS §2.6).

Wraps the functions of :mod:`mdo.aircraft.aero.drag`, :mod:`mdo.aircraft.aero.highlift` and
:mod:`mdo.aircraft.aero.buffet` behind
the :class:`mdo.core.discipline.Discipline` contract. The constructor loads the reference files
once and keeps only frozen dataclasses, so the instance can be pickled for parallel evaluation.
Derivatives are left to finite differences in the core (the chain contains a root search).
"""

import math
import os
from collections.abc import Mapping
from pathlib import Path
from typing import get_args

from mdo.aircraft.aero.buffet import BuffetSeed, BuffetWing, buffet_cl
from mdo.aircraft.aero.drag import (
    AirframeAero,
    DragFactorFits,
    drag_coefficient,
    drag_divergence_mach,
    korn_drag_divergence_mach,
    oswald_factor,
    wave_drag,
    zero_lift_drag,
)
from mdo.aircraft.aero.highlift import HighLiftConfig, HighLiftModel, calibrate_high_lift, cl_max
from mdo.aircraft.geometry import (
    AirframeIdentity,
    EngineInstallation,
    EngineName,
    NacelleCalibration,
    calibrate_nacelle_length,
    installation_from_reference,
    nacelle,
    wetted_areas,
    wing,
)
from mdo.common.data import load
from mdo.core.discipline import Discipline
from mdo.core.variables import Value, Variable

# Field condition of the take-off and approach constraints (step spec #26, Interfaces): C_D0 of the
# build-up at M 0.2, ISA sea level (Scholz, HAW Aircraft Design ch. 5.4, takes the clean C_D0 for
# the low-speed polar).
LOW_SPEED_MACH: float = 0.2
LOW_SPEED_ALTITUDE_M: float = 0.0

_INPUTS: tuple[Variable, ...] = (
    Variable("wing_area_m2", "m**2", ref=120.0),
    Variable("aspect_ratio", "1", ref=10.0),
    Variable("sweep_c4_rad", "rad", ref=0.4),
    Variable("thickness_mean", "1", ref=0.12),
    Variable("fan_diameter_m", "m", ref=2.0),
    Variable("mach_cruise", "1", ref=1.0),
    Variable("altitude_cruise_m", "m", ref=1.0e4),
    Variable("cl_cruise", "1", ref=0.5),
)

_OUTPUTS: tuple[Variable, ...] = (
    Variable("cd0", "1", ref=0.02),
    Variable("oswald", "1", ref=1.0),
    Variable("mach_dd", "1", ref=1.0),
    Variable("cd_wave", "1", ref=1.0e-3),
    Variable("cd", "1", ref=0.03),
    Variable("lift_to_drag", "1", ref=18.0),
    Variable("cl_max_clean", "1", ref=1.3),
    Variable("cl_max_takeoff", "1", ref=2.0),
    Variable("cl_max_landing", "1", ref=2.7),
    Variable("cl_buffet", "1", ref=0.9),
    Variable("cl_max_approach", "1", ref=2.5),
    Variable("cd0_low_speed", "1", ref=0.02),
)


class AeroDiscipline(Discipline):
    """Cruise drag polar and maximum lift coefficients of the design wing.

    Inputs: ``wing_area_m2`` (m**2), ``aspect_ratio``, ``sweep_c4_rad`` (rad), ``thickness_mean``,
    ``fan_diameter_m`` (m), ``mach_cruise``, ``altitude_cruise_m`` (m, ISA geopotential),
    ``cl_cruise``. Outputs: ``cd0`` (:class:`~mdo.aircraft.aero.drag.ZeroLiftDrag` total),
    ``oswald``, ``mach_dd`` (at ``thickness_mean`` and ``cl_cruise``; Torenbeek eq. 7-38, or
    Korn's law with ``kappa``), ``cd_wave``, ``cd``,
    ``lift_to_drag`` (``cl_cruise / cd``), ``cl_max_clean``, ``cl_max_takeoff`` and
    ``cl_max_landing`` (in ``takeoff_config`` and ``landing_config``, the latter times
    ``k_cl_max_landing``), ``cl_buffet`` (1.0 g
    buffet-onset C_L at ``mach_cruise``, :func:`~mdo.aircraft.aero.buffet.buffet_cl` from the A320
    FCOM seed), ``cl_max_approach`` (in ``approach_config``) and ``cd0_low_speed`` (C_D0 at
    ``LOW_SPEED_MACH``, ISA sea level). ``ValueError`` of the geometry and aerodynamic functions
    propagates unchanged.

    Parameters
    ----------
    engine : {"cfm56_5b4", "leap_1a26"}
        Engine whose nacelle installation is used.
    reference_dir : str or os.PathLike
        Directory of the reference YAML files (``config/reference``).
    m_star : float
        Technology factor M* of Torenbeek eq. 7-38 (calibrated in #28).
    k_cd0 : float
        Calibration factor on C_D0 (#28).
    takeoff_config, landing_config, approach_config : {"1", "1+F", "2", "3", "FULL"}
        High-lift configurations of the take-off, landing and approach-climb C_L,max.
    kappa : float or None
        Technology factor of :func:`~mdo.aircraft.aero.drag.korn_drag_divergence_mach`; None:
        Torenbeek eq. 7-38 with ``m_star`` (questions 1 and 2).
    k_cl_max_landing : float
        Factor on ``cl_max_landing`` only (question 3, ``2.11-question3.md``).
    name : str or None
        Discipline name; default: the class name.

    Raises
    ------
    ValueError
        Unknown engine or configuration, ``m_star <= 0``, ``k_cd0 <= 0``, ``kappa`` not None
        and not positive and finite, ``k_cl_max_landing`` not positive and finite.
    """

    def __init__(
        self,
        engine: EngineName,
        reference_dir: str | os.PathLike[str],
        m_star: float,
        k_cd0: float = 1.0,
        takeoff_config: str = "1+F",
        landing_config: str = "FULL",
        approach_config: str = "3",
        name: str | None = None,
        kappa: float | None = None,
        k_cl_max_landing: float = 1.0,
    ) -> None:
        super().__init__(name)
        if engine not in get_args(EngineName):
            raise ValueError(f"engine must be one of {get_args(EngineName)}, got {engine!r}")
        for label, config in (
            ("takeoff_config", takeoff_config),
            ("landing_config", landing_config),
            ("approach_config", approach_config),
        ):
            if config not in get_args(HighLiftConfig):
                raise ValueError(
                    f"{label} must be one of {get_args(HighLiftConfig)}, got {config!r}"
                )
        if not m_star > 0.0:
            raise ValueError(f"m_star must be positive, got {m_star!r}")
        if not k_cd0 > 0.0:
            raise ValueError(f"k_cd0 must be positive, got {k_cd0!r}")
        if kappa is not None and not (math.isfinite(kappa) and kappa > 0.0):
            raise ValueError(f"kappa must be positive and finite, got {kappa!r}")
        if not (math.isfinite(k_cl_max_landing) and k_cl_max_landing > 0.0):
            raise ValueError(
                f"k_cl_max_landing must be positive and finite, got {k_cl_max_landing!r}"
            )
        directory = Path(reference_dir)
        identity_tree = load(directory / "a320_identity.yaml")
        design_data = load(directory / "a320_design_data.yaml")
        airbus_ac = load(directory / "a320_airbus_ac.yaml")
        engines = load(directory / "engines.yaml")
        datcom = load(directory / "datcom_drag_factors.yaml")

        self.engine: str = engine
        self.m_star: float = float(m_star)
        self.k_cd0: float = float(k_cd0)
        # Plain values only, so the instance pickles: kappa is nan with Torenbeek's law.
        self.korn: bool = kappa is not None
        self.kappa: float = math.nan if kappa is None else float(kappa)
        self.k_cl_max_landing: float = float(k_cl_max_landing)
        self.takeoff_config: str = takeoff_config
        self.landing_config: str = landing_config
        self.approach_config: str = approach_config
        self.identity: AirframeIdentity = AirframeIdentity.from_reference(identity_tree)
        self.installation: EngineInstallation = installation_from_reference(
            airbus_ac, engines, engine
        )
        self.nacelle_calibration: NacelleCalibration = calibrate_nacelle_length(
            self.identity, engines
        )
        self.fits: DragFactorFits = DragFactorFits.from_reference(datcom)
        self.high_lift: HighLiftModel = calibrate_high_lift(identity_tree, design_data)
        self.buffet_seed: BuffetSeed = BuffetSeed.from_reference(design_data, identity_tree)
        # Tip t/c moves in proportion to the design mean t/c (step spec #73, Decisions).
        self.tip_to_mean_thickness: float = float(
            identity_tree.wing.thickness_tip_nd / identity_tree.wing.thickness_mean_nd
        )
        # The tails are class A: their wetted areas do not depend on the design wing or engine,
        # so the reference wing and the engine's own fan give the airframe data once.
        w = identity_tree.wing
        reference_wing = wing(
            w.area_m2, w.aspect_ratio_nd, w.sweep_c4_rad, w.thickness_mean_nd, self.identity
        )
        reference_nacelle = nacelle(
            getattr(engines, engine).fan_diameter_m, self.installation, self.nacelle_calibration
        )
        self.airframe: AirframeAero = AirframeAero.from_reference(
            identity_tree,
            design_data,
            engines,
            wetted_areas(reference_wing, reference_nacelle, self.identity),
        )

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Wing planform and thickness, fan diameter and the cruise condition."""
        return _INPUTS

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """Polar terms, cruise C_D and L/D, the C_L,max, buffet-onset C_L and low-speed C_D0."""
        return _OUTPUTS

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return the cruise polar, the maximum and buffet-onset C_L and the low-speed C_D0."""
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
        wetted = wetted_areas(design_wing, engine_nacelle, self.identity)
        mach = float(inputs["mach_cruise"])
        cl = float(inputs["cl_cruise"])
        cd0 = zero_lift_drag(
            design_wing,
            engine_nacelle,
            wetted,
            self.airframe,
            self.fits,
            mach,
            float(inputs["altitude_cruise_m"]),
            self.k_cd0,
        ).total
        cd0_low_speed = zero_lift_drag(
            design_wing,
            engine_nacelle,
            wetted,
            self.airframe,
            self.fits,
            LOW_SPEED_MACH,
            LOW_SPEED_ALTITUDE_M,
            self.k_cd0,
        ).total
        oswald = oswald_factor(design_wing, self.airframe.fuselage_width_m)
        if not self.korn:
            mach_dd = drag_divergence_mach(
                design_wing.thickness_mean, cl, design_wing.sweep_c4_rad, self.m_star
            )
        else:
            mach_dd = korn_drag_divergence_mach(
                design_wing.thickness_mean, cl, design_wing.sweep_c4_rad, self.kappa
            )
        cl_max_landing = cl_max(self.high_lift, design_wing, self.landing_config)
        if self.k_cl_max_landing != 1.0:  # 1: the product is skipped, every digit kept
            cl_max_landing *= self.k_cl_max_landing
        cd_wave = wave_drag(mach, mach_dd)
        cd = drag_coefficient(cl, cd0, oswald, design_wing.aspect_ratio, cd_wave)
        return {
            "cd0": cd0,
            "oswald": oswald,
            "mach_dd": mach_dd,
            "cd_wave": cd_wave,
            "cd": cd,
            "lift_to_drag": cl / cd,
            "cl_max_clean": cl_max(self.high_lift, design_wing, None),
            "cl_max_takeoff": cl_max(self.high_lift, design_wing, self.takeoff_config),
            "cl_max_landing": cl_max_landing,
            "cl_buffet": buffet_cl(
                self.buffet_seed,
                BuffetWing.from_wing(design_wing, self.tip_to_mean_thickness),
                mach,
            ),
            "cl_max_approach": cl_max(self.high_lift, design_wing, self.approach_config),
            "cd0_low_speed": cd0_low_speed,
        }
