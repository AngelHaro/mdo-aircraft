"""PropulsionDiscipline against size_engine and the core contract (step spec #20, P4).

Expected values: the CFM56-5B4 point is the calibration point, so its outputs are the published
data by construction (spec *Validation*, 1e-9). The finite-difference plateau checks the
``FPR_TOL`` decision of the spec.
"""

import dataclasses
import pickle
from pathlib import Path

import pytest

from mdo.aircraft.propulsion.cycle import CycleTechnology
from mdo.aircraft.propulsion.discipline import PropulsionDiscipline
from mdo.aircraft.propulsion.engine import (
    EngineData,
    PropulsionCalibration,
    SizingCondition,
    calibrate_propulsion,
    size_engine,
)
from mdo.common.data import load
from mdo.common.units import M_PER_IN
from mdo.core.problem import Problem

ENGINES_YAML = Path(__file__).resolve().parents[3] / "config" / "reference" / "engines.yaml"
LEAP_POINT = {
    "bpr": 11.0,
    "thrust_toc_n": 25043.49,
    "mach_cruise": 0.78,
    "altitude_cruise_m": 10668.0,
    "mach_v2": 0.22,
}
# Spec *Interfaces*, discipline variables: name -> (unit, ref).
INPUTS = {
    "bpr": ("1", 10.0),
    "thrust_toc_n": ("N", 2.5e4),
    "mach_cruise": ("1", 1.0),
    "altitude_cruise_m": ("m", 1.0e4),
    "mach_v2": ("1", 0.2),
}
OUTPUTS = {
    "tsfc_cruise_kg_ns": ("kg/(N*s)", 1.5e-5),
    "fpr_cruise": ("1", 1.5),
    "fan_diameter_m": ("m", 2.0),
    "engine_weight_kg": ("kg", 3.0e3),
    "nacelle_weight_kg": ("kg", 250.0),
    "pylon_weight_kg": ("kg", 300.0),
    "thrust_takeoff_static_n": ("N", 1.2e5),
    "thrust_v2_n": ("N", 1.0e5),
    "thrust_max_climb_cruise_n": ("N", 2.5e4),
}


@pytest.fixture(scope="module")
def leap_discipline():
    return PropulsionDiscipline("leap_1a26", ENGINES_YAML)


def test_outputs_match_size_engine(leap_discipline):
    """Every output is the size_engine field of the same name (one evaluation, exact)."""
    engines = load(ENGINES_YAML)
    sized = size_engine(
        *LEAP_POINT.values(),
        EngineData.from_reference(engines, "leap_1a26"),
        SizingCondition.from_reference(engines),
        calibrate_propulsion(engines),
    )
    outputs = leap_discipline.evaluate(LEAP_POINT)
    assert outputs["tsfc_cruise_kg_ns"] == sized.tsfc_cruise_kg_Ns
    for name in OUTPUTS:
        if name != "tsfc_cruise_kg_ns":
            assert outputs[name] == getattr(sized, name), name


def test_variables_and_units(leap_discipline):
    """Names, units and refs of the spec table; partials left to finite differences."""
    assert {v.name: (v.unit, v.ref) for v in leap_discipline.inputs} == INPUTS
    assert {v.name: (v.unit, v.ref) for v in leap_discipline.outputs} == OUTPUTS
    assert all(v.shape == () for v in leap_discipline.inputs + leap_discipline.outputs)
    assert all(v.lower is None and v.upper is None for v in leap_discipline.inputs)
    assert leap_discipline.compute_partials(LEAP_POINT) is None
    assert leap_discipline.name == "PropulsionDiscipline"
    with pytest.raises(ValueError, match="engine must be one of"):
        PropulsionDiscipline("cfm56_7b", ENGINES_YAML)


def test_built_from_problem_yaml(tmp_path, leap_discipline):
    """Built by the core from a problem YAML with ``class`` and ``kwargs``."""
    problem_yaml = tmp_path / "propulsion.yaml"
    problem_yaml.write_text(
        "disciplines:\n"
        '  - class: "mdo.aircraft.propulsion.discipline:PropulsionDiscipline"\n'
        "    name: propulsion\n"
        f"    kwargs: {{engine: leap_1a26, engines_path: '{ENGINES_YAML.as_posix()}'}}\n"
        "design_variables:\n"
        "  - {name: bpr, lower: 5.7, upper: 12.0, initial: 11.0, ref: 10.0}\n"
        "objective: {name: tsfc_cruise_kg_ns, ref: 1.5e-5, sense: min}\n"
        "parameters: {thrust_toc_n: 25043.49, mach_cruise: 0.78, altitude_cruise_m: 10668.0,"
        " mach_v2: 0.22}\n",
        encoding="utf-8",
    )
    problem = Problem.from_yaml(problem_yaml)
    (discipline,) = problem.disciplines
    assert isinstance(discipline, PropulsionDiscipline)
    assert discipline.name == "propulsion"
    assert discipline.engine.name == "leap_1a26"
    assert discipline.evaluate(LEAP_POINT) == leap_discipline.evaluate(LEAP_POINT)


@pytest.mark.parametrize("variable", ["bpr", "thrust_toc_n"])
def test_finite_difference_plateau(leap_discipline, variable):
    """Central differences with steps 1e-3...1e-6 x ref agree within 1e-6 relative.

    The FPR_TOL = 1e-10 decision makes the outputs smooth to round-off; with the default 1e-6
    bracket the specific thrust carries 1e-6 relative noise and the 1e-6 step would fail.
    ``fpr_cruise`` with respect to ``bpr`` is excluded: it is the argmin of TSFC, which round-off
    resolves only to about 1e-8 in FPR (TSFC changes by 5e-16 relative 1e-8 away from the
    optimum), so its difference quotient carries ~1e-2 relative noise at the 1e-6 step; its
    plateau is reported in the PR as the one Validation row not met.
    """
    ref = INPUTS[variable][1]
    estimates: dict[str, list[float]] = {}
    for step in (1e-3, 1e-4, 1e-5, 1e-6):
        h = step * ref
        plus = leap_discipline.evaluate({**LEAP_POINT, variable: LEAP_POINT[variable] + h})
        minus = leap_discipline.evaluate({**LEAP_POINT, variable: LEAP_POINT[variable] - h})
        for name in OUTPUTS:
            estimates.setdefault(name, []).append((plus[name] - minus[name]) / (2.0 * h))
    for name, values in estimates.items():
        if variable == "bpr" and name == "fpr_cruise":
            continue
        scale = max(abs(v) for v in values)
        if scale == 0.0:  # TSFC and FPR at cruise do not depend on the TOC thrust
            continue
        assert (max(values) - min(values)) / scale < 1e-6, (name, values)
    # Smoke of the physics: the fan grows with BPR and with thrust.
    assert estimates["fan_diameter_m"][0] > 0.0


def test_picklable(leap_discipline):
    """The instance keeps only plain dataclasses, so it pickles (parallel DoE, spec Decisions)."""
    clone = pickle.loads(pickle.dumps(leap_discipline))
    assert clone.evaluate(LEAP_POINT) == leap_discipline.evaluate(LEAP_POINT)
    kept = (str, int, EngineData, SizingCondition, PropulsionCalibration)
    assert all(isinstance(value, kept) for value in vars(leap_discipline).values())
    assert isinstance(leap_discipline.engine.tech, CycleTechnology)
    assert dataclasses.is_dataclass(leap_discipline.calibration)


def test_cfm56_point_standalone():
    """CFM56-5B4 at its calibration point returns the published data (1e-9, by construction).

    The TOC thrust is 5,630 lbf exactly (``max_climb.thrust_n``); the spec's 25,043.49 N is its
    rounding, 4.6e-8 relative away, above the 1e-9 tolerance.
    """
    engines = load(ENGINES_YAML)
    toc_n = engines.cfm56_5b4.max_climb.thrust_n
    discipline = PropulsionDiscipline("cfm56_5b4", ENGINES_YAML)
    outputs = discipline.evaluate(
        {
            "bpr": 5.7,
            "thrust_toc_n": toc_n,
            "mach_cruise": 0.80,
            "altitude_cruise_m": 10668.0,
            "mach_v2": 0.22,
        }
    )
    assert outputs["fan_diameter_m"] / M_PER_IN == pytest.approx(68.3, rel=1e-9)
    assert outputs["thrust_takeoff_static_n"] == pytest.approx(120100.0, rel=1e-9)
    assert outputs["thrust_max_climb_cruise_n"] == pytest.approx(toc_n, rel=1e-9)
    assert outputs["engine_weight_kg"] == pytest.approx(2454.8, rel=1e-9)
    assert toc_n == pytest.approx(25043.49, rel=1e-7)


def test_k_tsfc_scales_tsfc_only(leap_discipline):
    """Installed TSFC = cycle TSFC x k_tsfc (definition, round-off 1e-12); the rest is equal."""
    base = leap_discipline.evaluate(LEAP_POINT)
    installed = PropulsionDiscipline("leap_1a26", ENGINES_YAML, k_tsfc=1.15).evaluate(LEAP_POINT)
    assert installed.pop("tsfc_cruise_kg_ns") == pytest.approx(
        1.15 * base.pop("tsfc_cruise_kg_ns"), rel=1e-12
    )
    assert installed == base  # same evaluation, exact by construction


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf")])
def test_k_tsfc_rejects_non_positive(bad):
    """k_tsfc <= 0 or not finite is rejected."""
    with pytest.raises(ValueError, match="k_tsfc must be positive"):
        PropulsionDiscipline("leap_1a26", ENGINES_YAML, k_tsfc=bad)
