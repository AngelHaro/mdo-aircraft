"""Question 2 against step spec #36 *Validation*.

Reference numbers are those of the design-session prototype (18 Dec 2026, throw-away scripts on
``main`` at f33953d, ``docs/knowledge/spec/2.11-question2.md``), each with the tolerance the spec
gives; conversions and verdicts are checked against hand values.
"""

import math
from pathlib import Path

import numpy
import pytest

from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.model import toc_thrust_n
from mdo.aircraft.question2 import (
    H_MIN_BASE_M,
    Q2_CONSTRAINTS,
    REPORTED_OUTPUTS,
    point_from_result,
    question2_problem,
    resolve,
    takeoff_field_length_limit_m,
)
from mdo.core.result import OptResult

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
REFERENCE_DIR = CONFIG_DIR / "reference"
LEAP_TOC_N = toc_thrust_n("leap_1a26", REFERENCE_DIR)
CEILING = "thrust_ceiling_ratio:lower"
CLEARANCE = "nacelle_clearance_m:lower"
FD_STEP = 1e-6


@pytest.fixture(scope="module")
def knobs():
    calibration = CONFIG_DIR / "calibration"
    return load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml")


def test_takeoff_field_length_limit(knobs):
    """2 008.6 m: the modelled neo at 79 t (2.11-question2.md, *Constraints*; 1 decimal)."""
    assert takeoff_field_length_limit_m(knobs, REFERENCE_DIR) == pytest.approx(2008.6, abs=0.05)


def test_problem_structure(knobs):
    free = question2_problem(knobs, 0.52, reference_dir=REFERENCE_DIR)
    assert [dv.name for dv in free.design_variables] == ["bpr", "thrust_toc_n"]
    bpr, thrust = free.design_variables
    assert (bpr.lower, bpr.upper) == (5.7, 12.0)
    assert thrust.lower == pytest.approx(0.85 * LEAP_TOC_N, rel=1e-12)
    assert thrust.upper == pytest.approx(1.25 * LEAP_TOC_N, rel=1e-12)
    assert len(free.constraints) == len(Q2_CONSTRAINTS) == 9
    limits = {c.name: (c.lower, c.upper) for c in free.constraints}
    assert limits["nacelle_clearance_m"] == (0.52, None)
    assert limits["takeoff_field_length_m"][1] == pytest.approx(2008.6, abs=0.05)
    assert limits["thrust_ceiling_ratio"] == (1.0, None)
    assert (free.objective.name, free.objective.sense) == ("trip_fuel_kg", "min")
    # Lido JFK-DEN, A320-214 (spec *Data contracts*).
    assert free.parameters["design_range_m"] == pytest.approx(2_978_016.0, abs=1e-3)
    assert free.parameters["design_payload_kg"] == pytest.approx(16_031.31513291, abs=1e-6)

    fixed = question2_problem(knobs, math.nan, bpr=9.0, reference_dir=REFERENCE_DIR)
    assert [dv.name for dv in fixed.design_variables] == ["thrust_toc_n"]
    assert fixed.parameters["bpr"] == 9.0
    assert {c.name for c in fixed.constraints} == set(limits) - {"nacelle_clearance_m"}


def test_problem_errors(knobs):
    for h_min_m in (math.nan, math.inf, 0.0, -0.1):
        with pytest.raises(ValueError, match="h_min_m must be finite and positive"):
            question2_problem(knobs, h_min_m, reference_dir=REFERENCE_DIR)
    for bpr in (5.69, 12.01, math.nan):
        with pytest.raises(ValueError, match="bpr must be in"):
            question2_problem(knobs, bpr=bpr, reference_dir=REFERENCE_DIR)


def test_base_point_prototype(knobs):
    """Premise 1 of the spec: the base optimum of the prototype, from the LEAP point."""
    x0 = {"bpr": 11.0, "thrust_toc_n": LEAP_TOC_N}
    point = resolve(knobs, H_MIN_BASE_M, x0, FD_STEP, reference_dir=REFERENCE_DIR)
    print(f"\n{point}")
    assert point.converged
    assert point.bpr == pytest.approx(10.790, abs=0.01)
    assert point.thrust_toc_n / LEAP_TOC_N == pytest.approx(1.0078, abs=0.0005)
    assert point.trip_fuel_kg == pytest.approx(7380.35, abs=0.5)
    assert point.active == (CEILING,)
    # Prototype multiplier 0.0831 x 1.5e4 kg / 1.0: kg of trip fuel per unit of ceiling ratio.
    assert point.sensitivities == {CEILING: pytest.approx(1247.0, rel=0.01)}
    assert set(point.outputs) == set(REPORTED_OUTPUTS)
    # Primer eq. 44 by hand: axis 0.465 + 2.60 / 2 m (Airbus AC), nacelle 2.60 m on a 78-in fan.
    nacelle_m = 2.60 / (78.0 * 0.0254) * point.outputs["fan_diameter_m"]
    clearance_m = 0.465 + 2.60 / 2.0 - nacelle_m / 2.0
    assert point.outputs["nacelle_clearance_m"] == pytest.approx(clearance_m, abs=5e-4)


def _result(active, multipliers):
    """Return a driver result with the given optimality report and dummy numbers."""
    return OptResult(
        formulation="MDF",
        x={"bpr": 5.7, "thrust_toc_n": 2.0e4},
        objective=7000.0,
        outputs=dict.fromkeys(REPORTED_OUTPUTS, 1.0),
        g=numpy.zeros(0),
        h=numpy.zeros(0),
        active=active,
        multipliers=multipliers,
        kkt_residual=0.0 if multipliers else math.inf,
        converged=bool(multipliers),
        message="",
        n_evaluations={},
        n_mda_iterations=0,
        wall_time_s=0.0,
        fd_step=FD_STEP,
    )


def test_sensitivity_conversion(knobs):
    """Hand values with ref_f 1.5e4 kg: sign by side, divided by the ref of the row or variable."""
    problem = question2_problem(knobs, reference_dir=REFERENCE_DIR)
    multipliers = {
        CLEARANCE: 0.05,
        "takeoff_field_length_m:upper": 0.1,
        "bpr:lb": 0.02,
        "thrust_toc_n:ub": 0.2,
    }
    result = _result(tuple(multipliers), multipliers | {CEILING: 0.0})
    point = point_from_result(result, problem, 0.457)
    assert point.sensitivities == pytest.approx(
        {
            CLEARANCE: 1500.0,  # 0.05 x 1.5e4 / 0.5 m
            "takeoff_field_length_m:upper": -0.75,  # 0.1 x 1.5e4 / 2000 m
            "bpr:lb": 30.0,  # 0.02 x 1.5e4 / 10
            "thrust_toc_n:ub": -0.12,  # 0.2 x 1.5e4 / 2.5e4 N
        },
        rel=1e-12,
    )
    failed = point_from_result(_result((CLEARANCE,), {}), problem, 0.457)
    assert failed.sensitivities == {}
    assert failed.active == (CLEARANCE,)
    assert not failed.converged
