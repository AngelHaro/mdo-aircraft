"""Mission mix: the aircraft on the stage-length distribution of its class (SPECIFICATIONS §2.11).

:func:`load_mission_mix` reads the representative missions of
``config/reference/stage_length_distribution.yaml`` and :class:`MissionSet` solves one coupled
aircraft per mission inside a single discipline, so an optimiser sees the trip fuel averaged over
the departures. Contract: ``docs/knowledge/spec/2.11-question2.md``, *Mission mix*.
"""

from __future__ import annotations

import dataclasses
import itertools
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy

from mdo.aircraft.model import (
    ModelKnobs,
    ModelMode,
    RemodelSettings,
    Variant,
    build_aircraft,
    solve_aircraft,
)
from mdo.common.data import load
from mdo.common.units import M_PER_NM
from mdo.core.discipline import Discipline
from mdo.core.variables import Value, Variable

REFERENCE_FILE: str = "stage_length_distribution.yaml"

SHARED_OUTPUTS: tuple[str, ...] = (
    "fpr_cruise",
    "tsfc_cruise_kg_ns",
    "fan_diameter_m",
    "nacelle_clearance_m",
    "propulsion_weight_kg",
    "oew_kg",
    "thrust_takeoff_static_n",
    "thrust_max_climb_cruise_n",
    "gradient_second_segment",
    "gradient_approach_climb",
    "gradient_landing_climb",
    "takeoff_field_length_m",
    "landing_field_length_m",
    "approach_speed_mps",
)
"""Outputs equal on every mission at a given (bpr, thrust): taken from the design-range one."""

PER_MISSION_OUTPUTS: tuple[str, ...] = (
    "trip_fuel_kg",
    "thrust_ceiling_ratio",
    "buffet_margin_ratio",
    "fuel_volume_ratio",
    "landing_weight_ratio",
    "lift_to_drag",
    "takeoff_weight_kg",
)
"""Outputs given per mission of the mix, as ``"<name>_missions"``, in mix order."""

_PCT_DECIMALS = 9  # undoes the round-off of the loader's % to fraction conversion
_PCT_TOL = 1e-6  # of the sum of the shares, %
_WEIGHT_REF_KG = 5.0e3  # weighted trip fuel: about 3.3 t


@dataclass(frozen=True)
class MixMission:
    """One representative mission of the stage-length mix. SI units.

    ``weight`` is its fraction of the departures; the weights of a mix sum to 1.
    """

    name: str
    range_m: float
    payload_kg: float
    weight: float


@dataclass(frozen=True)
class MissionMix:
    """The missions of the objective and the two requirement missions. SI units.

    ``requirement_*``: the mission of the ceiling, at the edge of the coverage. ``design_*``: the
    design range the aircraft must keep (Airbus AC, neo point A at MTOW 79 t).
    """

    missions: tuple[MixMission, ...]
    requirement_payload_kg: float
    requirement_range_m: float
    design_payload_kg: float
    design_range_m: float


def _lido_plan(route: str, directory: Path) -> tuple[float, float]:
    """Payload (kg) and still-air distance (m) of the A320-214 on a Lido route."""
    plans = load(directory / "a320_design_data.yaml").lido_flight_plans
    i = list(plans.routes).index(route)
    return float(plans.a320_214.payload_kg[i]), float(plans.a320_214.esad_m[i])


def _group_shares(groups: Any) -> list[float]:
    """Check the groups and return the % of the departures in each, the open group last."""
    names, edges_m, means_m = groups.names, groups.upper_edges_m, groups.mean_range_m
    shares_pct = [round(100.0 * share, _PCT_DECIMALS) for share in groups.share_nd]
    if not len(names) == len(set(names)) == len(shares_pct) == len(edges_m) + 1:
        raise ValueError(f"the groups need {len(edges_m) + 1} different names and shares")
    if len(means_m) != len(edges_m):
        raise ValueError(f"the closed groups need {len(edges_m)} mean ranges")
    if any(after <= before for before, after in itertools.pairwise(edges_m)):
        raise ValueError("the group edges do not increase")
    for name, low_m, mean_m, high_m in zip(names, (0.0, *edges_m), means_m, edges_m, strict=False):
        if not low_m < mean_m <= high_m:
            raise ValueError(f"the mean range of the group {name} is outside it")
    if not all(share > 0.0 for share in shares_pct):
        raise ValueError("a group has no departures")
    if abs(math.fsum(shares_pct) - 100.0) > _PCT_TOL:
        raise ValueError(f"the shares add up to {math.fsum(shares_pct):g} %, not to 100 %")
    return shares_pct


def load_mission_mix(
    reference_dir: str | os.PathLike[str] = "config/reference",
    tail_range_nm: float | None = None,
    ceiling_coverage_nm: float | None = None,
) -> MissionMix:
    """Return the representative missions of ``stage_length_distribution.yaml``.

    The weight of a group is its fraction of the departures and its range the mean of its
    flights. Every mission, the requirement one too, has the Lido payload.

    Parameters
    ----------
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.
    tail_range_nm : float or None
        Range of the open group, NM; None: the ESAD of its Lido route.
    ceiling_coverage_nm : float or None
        Range of the requirement mission, NM; None: the value of the file (1 500 NM).

    Returns
    -------
    MissionMix

    Raises
    ------
    ValueError
        Groups that do not match in number, repeat a name, do not increase, have no departures or
        a mean range outside them, or whose shares do not add up to 100 %; ``tail_range_nm`` not
        finite or not above the closed groups; ``ceiling_coverage_nm`` not finite, not positive or
        above the range of the open group.
    """
    directory = Path(reference_dir)
    tree = load(directory / REFERENCE_FILE)
    groups = tree.groups
    shares_pct = _group_shares(groups)

    last_m = groups.upper_edges_m[-1]
    if tail_range_nm is None:
        tail_m = _lido_plan(groups.open_group_route, directory)[1]
    else:
        tail_m = float(tail_range_nm) * M_PER_NM
    if not (math.isfinite(tail_m) and tail_m > last_m):
        raise ValueError(
            f"the open group needs a finite range above {last_m / M_PER_NM:g} NM, "
            f"got tail_range_nm = {tail_range_nm!r}"
        )
    if ceiling_coverage_nm is None:
        coverage_m = float(tree.ceiling_coverage_m)
    else:
        coverage_m = float(ceiling_coverage_nm) * M_PER_NM
    if not 0.0 < coverage_m <= tail_m:  # also refuses nan
        raise ValueError(
            f"ceiling_coverage_nm must be in (0, {tail_m / M_PER_NM:g}], "
            f"got {ceiling_coverage_nm!r}"
        )

    payload_kg = _lido_plan(tree.payload_route, directory)[0]
    missions = tuple(
        MixMission(name=name, range_m=range_m, payload_kg=payload_kg, weight=share / 100.0)
        for name, share, range_m in zip(
            groups.names, shares_pct, (*groups.mean_range_m, tail_m), strict=True
        )
    )
    design = tree.design_range_mission
    charts = getattr(load(directory / "a320_airbus_ac.yaml").payload_range, design.variant)
    point = getattr(getattr(charts, design.mtow), design.point)
    return MissionMix(
        missions=missions,
        requirement_payload_kg=payload_kg,
        requirement_range_m=coverage_m,
        design_payload_kg=float(point.payload_kg),
        design_range_m=float(point.range_m),
    )


class MissionSet(Discipline):
    """Solve the aircraft on every mission of a mix and on its two requirement missions.

    One coupled problem per mission, in ``mode`` and without constraints, built once: ``problems``
    holds those of the mix in order, then the requirement mission (ceiling) and the design-range
    mission. An exception of :func:`~mdo.aircraft.model.solve_aircraft` (``MDANotConverged``, an
    unreachable mission) propagates unchanged.

    Inputs: ``design_variables`` and ``thrust_toc_n`` (N per engine); question 2 has ``bpr`` only.
    Outputs, with the unit and ``ref`` of the aircraft's own variable unless stated:

    - ``weighted_trip_fuel_kg``: trip fuel averaged over the departures (``ref`` 5.0e3 kg);
    - ``<name>_missions`` for each of :data:`PER_MISSION_OUTPUTS`, shape ``(n,)``, in mix order;
    - ``thrust_ceiling_ratio_requirement``: ceiling ratio of the requirement mission;
    - ``design_range_tow_ratio``: take-off weight of the design-range mission over the MTOW;
    - each of :data:`SHARED_OUTPUTS`, then each of ``extra_outputs``, from the design-range
      mission.

    Parameters
    ----------
    mix : MissionMix
    knobs : ModelKnobs
        Calibrated knobs.
    thrust_toc_bounds_n : (float, float)
        Bounds of the TOC thrust per engine, N, as ``build_aircraft`` takes them.
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.
    variant : {"ceo", "neo"}
    mode : {"fixed", "remodelled", "anchored"}
        Model mode of every mission (:func:`~mdo.aircraft.model.build_aircraft`).
    design_variables : Sequence[str]
        Names of ``DESIGN_VARIABLES`` that are inputs; the others stay at their A320 value.
    settings : RemodelSettings or None
        Options of question 3, passed to every mission; None: the model of questions 1 and 2.
    extra_outputs : Sequence[str]
        Further outputs of the aircraft, taken from the design-range mission.
    inner_tol, inner_max_iter : float, int
        Tolerance and iteration limit of the MDA of each mission.
    name : str or None
        Discipline name.

    Raises
    ------
    ValueError
        ``mix`` has no missions; an ``extra_outputs`` name that is not an output of the aircraft,
        is already an output of the set, or is repeated. ``build_aircraft`` errors propagate.
    """

    def __init__(
        self,
        mix: MissionMix,
        knobs: ModelKnobs,
        thrust_toc_bounds_n: tuple[float, float],
        reference_dir: str | os.PathLike[str] = "config/reference",
        variant: Variant = "neo",
        inner_tol: float = 1e-8,
        inner_max_iter: int = 100,
        name: str | None = None,
        mode: ModelMode = "fixed",
        design_variables: Sequence[str] = ("bpr",),
        settings: RemodelSettings | None = None,
        extra_outputs: Sequence[str] = (),
    ) -> None:
        super().__init__(name)
        if not mix.missions:
            raise ValueError("the mix has no missions")
        self.mix = mix
        self.inner_tol = inner_tol
        self.inner_max_iter = inner_max_iter
        self.extra_outputs: tuple[str, ...] = tuple(extra_outputs)
        self.problems = tuple(
            build_aircraft(
                variant,
                mode,
                "design",
                reference_dir=reference_dir,
                knobs=knobs,
                design_variables=tuple(design_variables),
                design_payload_kg=payload_kg,
                design_range_m=range_m,
                thrust_toc_bounds_n=thrust_toc_bounds_n,
                settings=settings,
            )
            for payload_kg, range_m in (
                *((mission.payload_kg, mission.range_m) for mission in mix.missions),
                (mix.requirement_payload_kg, mix.requirement_range_m),
                (mix.design_payload_kg, mix.design_range_m),
            )
        )
        variables = self.problems[0].variables
        self._inputs = tuple(
            variables[dv.name] for dv in self.problems[0].design_variables
        )  # design_variables, then thrust_toc_n
        shape = (len(mix.missions),)
        self._outputs = (
            Variable("weighted_trip_fuel_kg", "kg", ref=_WEIGHT_REF_KG),
            *(
                dataclasses.replace(variables[base], name=f"{base}_missions", shape=shape)
                for base in PER_MISSION_OUTPUTS
            ),
            Variable("thrust_ceiling_ratio_requirement", "1"),
            Variable("design_range_tow_ratio", "1"),
            *(variables[base] for base in SHARED_OUTPUTS),
        )
        own = {variable.name for variable in self._outputs}
        outputs_of_aircraft = {
            variable.name
            for discipline in self.problems[0].disciplines
            for variable in discipline.outputs
        }
        for extra in self.extra_outputs:
            if extra not in outputs_of_aircraft or extra in own:
                raise ValueError(
                    f"extra output {extra!r} is not a new output of the aircraft or is repeated"
                )
            own.add(extra)
        self._outputs = (*self._outputs, *(variables[extra] for extra in self.extra_outputs))

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """``design_variables`` and ``thrust_toc_n``."""
        return self._inputs

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """The outputs of the class docstring."""
        return self._outputs

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Solve every mission at the engine ``inputs`` and gather the outputs."""
        *missions, requirement, design = (
            solve_aircraft(problem, inputs, tol=self.inner_tol, max_iter=self.inner_max_iter).values
            for problem in self.problems
        )
        outputs: dict[str, Value] = {
            f"{base}_missions": numpy.array([values[base] for values in missions])
            for base in PER_MISSION_OUTPUTS
        }
        outputs["weighted_trip_fuel_kg"] = math.fsum(
            mission.weight * float(values["trip_fuel_kg"])
            for mission, values in zip(self.mix.missions, missions, strict=True)
        )
        outputs["thrust_ceiling_ratio_requirement"] = requirement["thrust_ceiling_ratio"]
        outputs["design_range_tow_ratio"] = design["takeoff_weight_kg"] / design["mtow_kg"]
        outputs.update({base: design[base] for base in (*SHARED_OUTPUTS, *self.extra_outputs)})
        return outputs
