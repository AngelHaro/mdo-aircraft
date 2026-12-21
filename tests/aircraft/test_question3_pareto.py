"""Fuel-time front of question 3 against step spec #42 *Validation*.

Oracles: a two-variable problem whose front is known by hand, the mean time by hand from the
mission mix, the envelope theorem and the prototype of the design session.
"""

import math
from pathlib import Path

import pytest
import yaml

from mdo.aircraft import question3
from mdo.aircraft import question3_pareto as pareto
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import MissionMix, MixMission, load_mission_mix
from mdo.core.discipline import Discipline
from mdo.core.drivers import MDF, DriverOptions
from mdo.core.mda import GaussSeidel
from mdo.core.problem import Constraint, DesignVariable, Objective, Problem
from mdo.core.variables import Variable

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
REFERENCE_DIR = CONFIG_DIR / "reference"
NEO_BLOCK_TIME_S = 19617.15  # step spec #42, Validation
REL_FUEL = 1e-5  # step spec #42, Validation and Measurement
REL_PROTOTYPE_COST_INDEX = 5e-3
FRONT = {  # prototype: time factor -> fuel (kg), cost index (kg/min)
    0.985: (3287.374, 24.72),
    1.000: (3260.570, 16.00),
    1.015: (3240.180, 13.22),
}

REFERENCE = {0.975: 3385.525, 1.000: 3300.875, 1.030: 3256.580}  # prototype: fuel (kg)


@pytest.fixture(scope="module")
def knobs():
    calibration = CONFIG_DIR / "calibration"
    return load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml")


@pytest.fixture(scope="module")
def mix():
    return load_mission_mix(REFERENCE_DIR)


@pytest.fixture(scope="module")
def settings(knobs):
    return question3.default_settings(knobs, REFERENCE_DIR)


@pytest.fixture(scope="module")
def problem(knobs, mix, settings):
    return question3.question3_problem(knobs, mix, settings, reference_dir=REFERENCE_DIR)


class Toy(Discipline):
    """Fuel x² + y² + 1 and time (x - 1)² + y² + 1: front sqrt(f - 1) + sqrt(t - 1) = 1, y = 0."""

    inputs = (Variable("x", "1"), Variable("y", "1"))
    outputs = (Variable("weighted_trip_fuel_kg", "kg"), Variable("block_time_s", "s"))

    def compute(self, inputs):
        """Return the two objectives."""
        x, y = inputs["x"], inputs["y"]
        return {
            "weighted_trip_fuel_kg": x**2 + y**2 + 1.0,
            "block_time_s": (x - 1.0) ** 2 + y**2 + 1.0,
        }


def _toy(rows, objective_ref=1.0, discipline=None):
    variables = [DesignVariable("x", -1.0, 2.0, 0.8), DesignVariable("y", -1.0, 1.0, 0.3)]
    objective = Objective("weighted_trip_fuel_kg", ref=objective_ref)
    return Problem([discipline or Toy()], variables, objective, rows)


def _toy_mix():
    """Missions of 1 000 and 2 000 km, 3 : 1; mean 1 250 km, a quarter of the design range."""
    missions = (MixMission("a", 1.0e6, 0.0, 0.75), MixMission("b", 2.0e6, 0.0, 0.25))
    return MissionMix(missions, 0.0, 1.0e6, 0.0, 5.0e6)


def test_with_time_factor():
    """Only the upper time limit moves; the given problem is not changed."""
    rows = [
        Constraint("weighted_trip_fuel_kg", upper=5.0),
        Constraint("block_time_s", upper=1.5, lower=0.5, ref=2.0, source="s"),
    ]
    toy = _toy(rows)
    faster = pareto.with_time_factor(toy, 0.9)
    assert faster.constraints[0] == toy.constraints[0]
    moved = faster.constraints[1]
    assert moved.upper == pytest.approx(1.35, rel=1e-15)
    assert (moved.lower, moved.ref, moved.source) == (0.5, 2.0, "s")
    assert toy.constraints[1].upper == 1.5
    assert faster.design_variables == toy.design_variables
    for factor in (0.0, -1.0, math.nan, math.inf):
        with pytest.raises(ValueError, match="time factor"):
            pareto.with_time_factor(toy, factor)
    for rows in ([], [Constraint("block_time_s", lower=0.5)]):
        with pytest.raises(ValueError, match="block_time_s:upper"):
            pareto.with_time_factor(_toy(rows), 1.0)


def test_mean_time(mix):
    """Weighted mean over the departures: 1 250 of 5 000 km by hand, and the neo's 90.813 min."""
    assert pareto.mean_time_min(_toy_mix(), 2400.0) == pytest.approx(10.0, rel=1e-12)
    assert pareto.mean_time_min(mix, NEO_BLOCK_TIME_S) == pytest.approx(90.813, abs=1e-3)
    assert pareto.TIME_FACTORS[0] == 0.97 and pareto.TIME_FACTORS[-1] == 1.03
    assert len(pareto.TIME_FACTORS) == 13 and 1.0 in pareto.TIME_FACTORS


def test_cost_index_sign_and_units():
    """On the toy front at t = 1.25: df/dt = -(1 - 0.5) / 0.5 = -1 kg/s, whatever the scaling.

    Then 60 kg per minute of the design mission, 240 per minute of the mean one (a quarter as long).
    """

    def cost_index(limit_s, objective_ref, ref_s):
        rows = [
            Constraint("weighted_trip_fuel_kg", upper=5.0),
            Constraint("block_time_s", upper=limit_s, ref=ref_s),
        ]
        toy = _toy(rows, objective_ref)
        options = DriverOptions(fd_step=1e-6, fd_scheme="central")
        result = MDF(toy, GaussSeidel(toy), options).run()
        assert result.converged
        return pareto.cost_index_kg_per_min(toy, result, _toy_mix()), toy, result

    for objective_ref, ref_s in ((1.0, 1.0), (5.0, 1.0), (1.0, 2.0)):
        value, _, _ = cost_index(1.25, objective_ref, ref_s)
        assert value == pytest.approx(240.0, rel=1e-4)  # KKT tolerance 1e-6 on the scaled slope
    value, _, result = cost_index(3.0, 1.0, 1.0)  # the least fuel, x = 0, already takes 2 s
    assert value == 0.0
    with pytest.raises(KeyError, match="block_time_s:upper"):
        pareto.cost_index_kg_per_min(_toy([]), result, _toy_mix())


@pytest.mark.slow
def test_front_prototype(problem, mix):
    """Three points of the front against the prototype, and the envelope theorem at 1."""
    front = pareto.pareto_front(problem, mix, tuple(FRONT))
    for point, (fuel_kg, cost_index) in zip(front, FRONT.values(), strict=True):
        assert point.point.converged and point.point.kkt_residual <= 1e-6
        assert point.point.weighted_trip_fuel_kg == pytest.approx(fuel_kg, rel=REL_FUEL)
        assert point.cost_index_kg_per_min == pytest.approx(
            cost_index, rel=REL_PROTOTYPE_COST_INDEX
        )
    assert front[1].mean_time_min == pytest.approx(90.813, abs=1e-3)
    slope = pareto.front_slopes(problem, mix, (1.0,))[1.0]
    assert front[1].cost_index_kg_per_min == pytest.approx(slope, rel=1e-2)  # gate of Run


@pytest.mark.slow
def test_reference_front(knobs, mix, settings):
    """The fixed aircraft against the prototype; at the neo's time it is the engine-only optimum.

    0.975 does not converge from the neo: it needs the hypercube starts.
    """
    front = pareto.reference_front(knobs, mix, settings, tuple(REFERENCE), REFERENCE_DIR)
    for point, fuel_kg in zip(front, REFERENCE.values(), strict=True):
        assert point.point.converged and point.point.kkt_residual <= 1e-6
        assert point.point.weighted_trip_fuel_kg == pytest.approx(fuel_kg, rel=REL_FUEL)
    fixed = [name for name in question3.Q3_VARIABLES if name not in pareto.OPERATION_VARIABLES]
    for name in fixed:
        assert len({point.point.design[name] for point in front}) == 1, name
    assert front[1].point.design["mach_cruise"] == pytest.approx(0.78, abs=1e-3)


def _front_point(factor, fuel_kg, cost_index, converged=True, kkt=0.0):
    design = {"mach_cruise": 0.78 / factor}
    point = question3.Q3Point(design, fuel_kg, converged, kkt, (), {}, "")
    return pareto.FrontPoint(factor, 90.0 * factor, point, cost_index)


def test_operating_point():
    """By hand: a quarter of the way from 40 to 20 kg/min; None outside the front."""
    front = [
        _front_point(0.98, 3300.0, 40.0),
        _front_point(1.00, 3260.0, 20.0),
        _front_point(1.02, 3240.0, 10.0),
    ]
    point = pareto.operating_point(front, 35.0)
    assert point["time_factor"] == pytest.approx(0.985, rel=1e-12)
    assert point["mean_time_min"] == pytest.approx(88.65, rel=1e-12)
    assert point["weighted_trip_fuel_kg"] == pytest.approx(3290.0, rel=1e-12)
    assert point["mach_cruise"] == pytest.approx(0.75 * 0.78 / 0.98 + 0.25 * 0.78, rel=1e-12)
    assert pareto.operating_point(front, 10.0)["time_factor"] == pytest.approx(1.02, rel=1e-12)
    assert pareto.operating_point(front, 40.0)["time_factor"] == pytest.approx(0.98, rel=1e-12)
    assert pareto.operating_point(front, 40.1) is None
    assert pareto.operating_point(front, 9.9) is None
    assert pareto.operating_point([], 20.0) is None


def test_airline_cost_index():
    """From the data file, by hand: 2.2 / 0.7, 13.4 / 0.6 and 25.6 / 0.5 kg/min."""
    path = CONFIG_DIR.parent / "studies" / "q3_pareto" / "airline_cost_index.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    index = pareto.airline_cost_index(data["beacon_2021"])
    assert index == pytest.approx({"low": 3.1, "base": 22.3, "high": 51.2}, abs=0.05)
    econ = data["airbus_1998"]["econ_mach"]
    assert len(econ["mach"]) == len(econ["cost_index_kg_per_min"])
    assert all(len(row) == len(econ["gross_weight_kg"]) for row in econ["mach"])


@pytest.mark.slow
def test_mach_cost_index(knobs, mix, settings):
    """The prototype at FL350: faster costs more fuel per minute saved."""
    index = pareto.mach_cost_index(
        knobs, mix, settings, (0.775, 0.790), reference_dir=REFERENCE_DIR
    )
    assert index == pytest.approx((18.604, 34.425), rel=REL_PROTOTYPE_COST_INDEX)
