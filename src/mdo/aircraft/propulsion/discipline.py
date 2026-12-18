"""Propulsion discipline: one engine sized from BPR and its TOC thrust (SPECIFICATIONS §2.5).

Wraps :func:`mdo.aircraft.propulsion.engine.size_engine` behind the :class:`mdo.core.discipline.
Discipline` contract. The constructor loads ``engines.yaml`` once and calibrates once; the
instance keeps only plain frozen dataclasses, so it can be pickled for parallel evaluation.
Derivatives are left to finite differences in the core (the chain contains a golden-section
search).
"""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass

from mdo.aircraft.geometry import EngineName
from mdo.aircraft.propulsion.engine import (
    EngineData,
    PropulsionCalibration,
    SizingCondition,
    calibrate_propulsion,
    size_engine,
)
from mdo.common.data import load
from mdo.core.discipline import Discipline
from mdo.core.variables import Value, Variable

_INPUTS: tuple[Variable, ...] = (
    Variable("bpr", "1", ref=10.0),
    Variable("thrust_toc_n", "N", ref=2.5e4),
    Variable("mach_cruise", "1", ref=1.0),
    Variable("altitude_cruise_m", "m", ref=1.0e4),
    Variable("mach_v2", "1", ref=0.2),
)

# Output name -> EngineSizing field.
_OUTPUT_FIELDS: dict[str, str] = {
    "tsfc_cruise_kg_ns": "tsfc_cruise_kg_Ns",
    "fpr_cruise": "fpr_cruise",
    "fan_diameter_m": "fan_diameter_m",
    "engine_weight_kg": "engine_weight_kg",
    "nacelle_weight_kg": "nacelle_weight_kg",
    "pylon_weight_kg": "pylon_weight_kg",
    "thrust_takeoff_static_n": "thrust_takeoff_static_n",
    "thrust_v2_n": "thrust_v2_n",
    "thrust_max_climb_cruise_n": "thrust_max_climb_cruise_n",
}

_OUTPUTS: tuple[Variable, ...] = (
    Variable("tsfc_cruise_kg_ns", "kg/(N*s)", ref=1.5e-5),
    Variable("fpr_cruise", "1", ref=1.5),
    Variable("fan_diameter_m", "m", ref=2.0),
    Variable("engine_weight_kg", "kg", ref=3.0e3),
    Variable("nacelle_weight_kg", "kg", ref=250.0),
    Variable("pylon_weight_kg", "kg", ref=300.0),
    Variable("thrust_takeoff_static_n", "N", ref=1.2e5),
    Variable("thrust_v2_n", "N", ref=1.0e5),
    Variable("thrust_max_climb_cruise_n", "N", ref=2.5e4),
)


@dataclass(frozen=True)
class InstalledCalibration(PropulsionCalibration):
    """Engine calibration plus the installed over cycle cruise TSFC factor of the discipline."""

    k_tsfc: float


class PropulsionDiscipline(Discipline):
    """One engine: inputs BPR, TOC thrust and flight conditions; outputs TSFC, size and thrusts.

    Inputs: ``bpr``, ``thrust_toc_n`` (N), ``mach_cruise``, ``altitude_cruise_m`` (m),
    ``mach_v2``. Outputs: ``tsfc_cruise_kg_ns`` (kg/(N s)), ``fpr_cruise``, ``fan_diameter_m``,
    ``engine_weight_kg``, ``nacelle_weight_kg``, ``pylon_weight_kg`` and the rated thrusts
    ``thrust_takeoff_static_n``, ``thrust_v2_n``, ``thrust_max_climb_cruise_n`` (N).
    ``ValueError`` and ``InfeasibleCycleError`` of :func:`size_engine` propagate unchanged.

    Parameters
    ----------
    engine : {"cfm56_5b4", "leap_1a26"}
        Technology and weight factor of the engine.
    engines_path : str or os.PathLike
        Path of ``engines.yaml``.
    k_tsfc : float
        Installed over cycle cruise TSFC (``2.10-calibration.md``, block 2): multiplies
        ``tsfc_cruise_kg_ns`` only.
    name : str or None
        Discipline name; default: the class name.

    Raises
    ------
    ValueError
        ``engine`` is not one of :data:`mdo.aircraft.geometry.EngineName`, the calibration
        fails, or ``k_tsfc`` is not finite or not positive.
    """

    def __init__(
        self,
        engine: EngineName,
        engines_path: str | os.PathLike[str],
        k_tsfc: float = 1.0,
        name: str | None = None,
    ) -> None:
        super().__init__(name)
        if not (math.isfinite(k_tsfc) and k_tsfc > 0.0):
            raise ValueError(f"k_tsfc must be positive and finite, got {k_tsfc!r}")
        engines = load(engines_path)
        self.engine: EngineData = EngineData.from_reference(engines, engine)
        self.sizing: SizingCondition = SizingCondition.from_reference(engines)
        calibration = calibrate_propulsion(engines)
        self.calibration: InstalledCalibration = InstalledCalibration(
            **vars(calibration), k_tsfc=float(k_tsfc)
        )

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """``bpr``, ``thrust_toc_n``, ``mach_cruise``, ``altitude_cruise_m``, ``mach_v2``."""
        return _INPUTS

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """TSFC, FPR and fan diameter at cruise/TOC, the three weights, the three thrusts."""
        return _OUTPUTS

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return the outputs of :func:`size_engine` at ``inputs``, TSFC times ``k_tsfc``."""
        sized = size_engine(
            float(inputs["bpr"]),
            float(inputs["thrust_toc_n"]),
            float(inputs["mach_cruise"]),
            float(inputs["altitude_cruise_m"]),
            float(inputs["mach_v2"]),
            self.engine,
            self.sizing,
            self.calibration,
        )
        outputs = {name: getattr(sized, field) for name, field in _OUTPUT_FIELDS.items()}
        outputs["tsfc_cruise_kg_ns"] *= self.calibration.k_tsfc
        return outputs
