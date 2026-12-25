"""MDF against IDF on question 3, against the reference values of its design.

Oracles: the prototype of the design session for the aircraft, hand-worked toy problems for the
starts that raise and for the optimum at the tropopause, and ``multistart`` for the starts.
"""

import dataclasses
import math
from pathlib import Path

import numpy
import pytest

from mdo.aircraft import question3_architectures as q3a
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft.model import DESIGN_VARIABLES, solve_aircraft
from mdo.aircraft.question3 import (
    TROPOPAUSE_LABEL,
    _neo_design,
    default_settings,
    neo_limits,
)
from mdo.common.atmosphere import H_TROPOPAUSE_M
from mdo.core.discipline import Discipline
from mdo.core.drivers import MDF, DriverOptions, multistart
from mdo.core.errors import DisciplineEvaluationError, MDANotConverged
from mdo.core.mda import GaussSeidel, MDAResult
from mdo.core.problem import Constraint, DesignVariable, Objective, Problem
from mdo.core.variables import Variable

REPO_DIR = Path(__file__).resolve().parents[2]
REFERENCE_DIR = REPO_DIR / "config" / "reference"
CALIBRATION_DIR = REPO_DIR / "config" / "calibration"
# Prototype of the design session, given to 1e-3 kg; objectives reproduce to 1e-6 relative.
NEO_FUEL_KG = 6870.778
OPTIMUM_FUEL_KG = 6778.156
REL_FUEL = 1e-6


@pytest.fixture(scope="module")
def model():
    knobs = load_knobs(CALIBRATION_DIR / "ceo.yaml", neo_path=CALIBRATION_DIR / "neo.yaml")
    return knobs, load_mission_mix(REFERENCE_DIR), default_settings(knobs, REFERENCE_DIR)


@pytest.fixture(scope="module")
def mission(model):
    return q3a.open_mission_problem(*model, REFERENCE_DIR)


def test_open_mission_problem(model, mission):
    """Seven disciplines, 29 couplings, eight variables from the neo and the limits of the neo."""
    _, mix, _ = model
    assert len(mission.disciplines) == 7
    assert len(mission.couplings) == 29
    assert [dv.name for dv in mission.design_variables] == [*DESIGN_VARIABLES, "thrust_toc_n"]
    neo = _neo_design(REFERENCE_DIR)
    assert {dv.name: dv.initial for dv in mission.design_variables} == pytest.approx(neo)
    assert mission.parameters["design_payload_kg"] == mix.requirement_payload_kg
    assert mission.parameters["design_range_m"] == mix.requirement_range_m
    assert mission.objective.name == "trip_fuel_kg"

    limits = neo_limits(*model, REFERENCE_DIR)
    rows = {row.name: row for row in mission.constraints}
    assert len(rows) == 13 and "mtow_kg" not in rows
    assert rows["takeoff_field_length_m"].upper == limits.takeoff_field_length_m
    assert rows["landing_field_length_m"].upper == limits.landing_field_length_m
    assert rows["nacelle_clearance_m"].lower == 0.457
    # The block time is the neo's on this mission, shorter than on the design-range one.
    neo_time_s = solve_aircraft(mission).values["block_time_s"]
    assert rows["block_time_s"].upper == pytest.approx(neo_time_s, rel=1e-12)
    assert neo_time_s < limits.block_time_s


@pytest.mark.parametrize("solver", ["gauss_seidel", "newton"])
def test_neo_mission_fuel(mission, solver):
    """Trip fuel of the neo on the mission; Gauss-Seidel needs 6 iterations (prototype)."""
    result = solve_aircraft(mission, solver=solver)
    assert result.values["trip_fuel_kg"] == pytest.approx(NEO_FUEL_KG, rel=REL_FUEL)
    if solver == "gauss_seidel":
        assert result.iterations == 6


@pytest.mark.slow
def test_aircraft_optimum(mission):
    """One start of each architecture gives the optimum of the prototype."""
    runs = q3a.compare(mission, DriverOptions(fd_step=1e-6), n_starts=1)
    assert tuple(runs) == q3a.ARCHITECTURES
    for run in runs.values():
        assert run.converged == (True,)
        assert run.kkt_residual[0] <= 1e-6
        assert run.objective[0] == pytest.approx(OPTIMUM_FUEL_KG, rel=REL_FUEL)


class _Square(Discipline):
    """``f = (x - 1)**2 / 4``; ``error`` is raised where x < -1.

    The first step of SLSQP, minus the gradient, goes half the way to x = 1: only a start with
    x < -1 meets the error.
    """

    def __init__(self, error=None):
        super().__init__("square")
        self.error = error

    @property
    def inputs(self):
        return (Variable("x", "1"),)

    @property
    def outputs(self):
        return (Variable("f", "1"),)

    def compute(self, inputs):
        if self.error is not None and inputs["x"] < -1.0:
            raise self.error
        return {"f": (inputs["x"] - 1.0) ** 2 / 4.0}


def _square_problem(error=None):
    return Problem([_Square(error)], [DesignVariable("x", -5.0, 5.0, initial=3.0)], Objective("f"))


# Forward differences of (x - 1)**2 / 4: at x = 1 the error is a quarter of the step, 1e-7 here.
SQUARE_OPTIONS = DriverOptions(fd_step=1e-8)


def test_compare_starts():
    """The starts are the initial design and those of ``multistart`` with the same seed."""
    problem = _square_problem()
    runs = q3a.compare(problem, SQUARE_OPTIONS, n_starts=4, seed=3)
    driver = MDF(problem, GaussSeidel(problem), SQUARE_OPTIONS)
    expected = [driver.run(), *multistart(driver, 3, seed=3)]
    for name in ("mdf_gauss_seidel", "mdf_newton"):
        assert runs[name].objective == tuple(result.objective for result in expected)
        assert runs[name].evaluations == tuple(result.n_evaluations for result in expected)
    assert runs["idf"].converged == (True,) * 4
    assert runs["idf"].design["x"] == pytest.approx(1.0, abs=1e-6)
    with pytest.raises(ValueError, match="n_starts"):
        q3a.compare(problem, SQUARE_OPTIONS, n_starts=0)


@pytest.mark.parametrize(
    "error",
    [
        MDANotConverged("no", MDAResult({}, False, 7, (), {})),
        DisciplineEvaluationError("square", "no"),
        ValueError("no"),
    ],
)
def test_start_that_raises_is_kept(error):
    """A start whose run raises stays at its index with NaN, inf and its cost."""
    x0 = [start["x"] for start in q3a._hypercube_starts(_square_problem(), 5, 0)]
    raises = [False, *(x < -1.0 for x in x0)]
    assert any(raises) and not all(raises)
    for run in q3a.compare(_square_problem(error), SQUARE_OPTIONS, n_starts=6).values():
        assert [math.isnan(value) for value in run.objective] == raises
        assert [math.isinf(value) for value in run.kkt_residual] == raises
        assert [not ok for ok in run.converged] == raises
        assert run.design["x"] == pytest.approx(1.0, abs=1e-6)


class _Slope(Discipline):
    """``s = slope z`` with ``z = (h - 11 000)/1000`` and one slope on each side of z = 0."""

    def __init__(self, below, above):
        super().__init__("slope")
        self.slopes = (below, above)

    @property
    def inputs(self):
        return (Variable("altitude_cruise_m", "m", ref=1.0e4),)

    @property
    def outputs(self):
        return (Variable("s", "1"),)

    def compute(self, inputs):
        z = (float(inputs["altitude_cruise_m"]) - H_TROPOPAUSE_M) / 1000.0
        return {"s": self.slopes[z > 0.0] * z}


class _Sum(Discipline):
    """``f = (y - 1)**2 + s`` and ``row = y``."""

    @property
    def inputs(self):
        return (Variable("y", "1"), Variable("s", "1"))

    @property
    def outputs(self):
        return (Variable("f", "1"), Variable("row", "1"))

    def compute(self, inputs):
        return {"f": (inputs["y"] - 1.0) ** 2 + inputs["s"], "row": inputs["y"]}


def _kink_problem(below, above):
    """Minimum at the tropopause with f = 1 (y >= 2) only if ``below <= 0 <= above``."""
    return Problem(
        [_Slope(below, above), _Sum("sum")],
        [
            DesignVariable("altitude_cruise_m", 10_000.0, 12_000.0, initial=H_TROPOPAUSE_M),
            DesignVariable("y", 0.0, 5.0, initial=2.0),
        ],
        Objective("f"),
        [Constraint("row", lower=2.0)],
    )


def test_optimum_at_the_tropopause():
    """From the kink the plain driver has no KKT point; each architecture judges both sides."""
    options = DriverOptions(fd_step=1e-8)
    problem = _kink_problem(-0.3, 0.2)
    plain = MDF(problem, GaussSeidel(problem), options).run()
    assert not plain.converged
    for name, run in q3a.compare(problem, options, n_starts=1).items():
        assert run.converged == (True,), name
        assert run.kkt_residual[0] <= 1e-6
        assert run.objective[0] == pytest.approx(1.0, abs=1e-6)
        assert run.design["altitude_cruise_m"] == pytest.approx(H_TROPOPAUSE_M, abs=1e-3)
        if name == "mdf_gauss_seidel":  # the side runs are paid by the start
            assert sum(run.evaluations[0].values()) > sum(plain.n_evaluations.values())


def test_side_that_does_not_converge(monkeypatch):
    """A side that does not converge or raises: the start stands as it stopped, unconverged."""
    options = DriverOptions(fd_step=1e-8)
    problem = _kink_problem(-0.3, 0.2)
    plain = MDF(problem, GaussSeidel(problem), options).run()

    # The "side" is the whole problem, which has no KKT point at the kink: it runs once more
    # from the same point, and its calls are added to the start.
    monkeypatch.setattr(q3a, "_side_of_tropopause", lambda problem, below: problem)
    run = q3a.compare(problem, options, n_starts=1)["mdf_gauss_seidel"]
    assert run.converged == (False,) and run.design == {}
    assert run.objective == (plain.objective,)
    assert run.evaluations == ({name: 2 * n for name, n in plain.n_evaluations.items()},)

    def no_side(problem, below):
        raise ValueError("no side")

    monkeypatch.setattr(q3a, "_side_of_tropopause", no_side)
    run = q3a.compare(problem, options, n_starts=1)["mdf_gauss_seidel"]
    assert run.converged == (False,)
    assert run.objective == (plain.objective,)
    assert run.evaluations == (plain.n_evaluations,)  # no side ran


def _judge(sides, driver_class=q3a.MDF):
    """Judge a stopped run with chosen results ``(objective, kkt, held, converged)`` per side.

    Returns the judged result, the starts the sides received and the stopped run.
    """
    problem = _kink_problem(-0.3, 0.2)
    options = DriverOptions(fd_step=1e-8)
    stopped = MDF(problem, GaussSeidel(problem), options).run(
        {"altitude_cruise_m": H_TROPOPAUSE_M - 0.5, "y": 2.5}
    )
    received = []

    class Stub(driver_class):
        def run(self, x0=None):
            i = len(received)
            received.append(dict(x0))
            objective, kkt, held, converged = sides[i]
            label = f"altitude_cruise_m:{('ub', 'lb')[i]}"
            return dataclasses.replace(
                stopped,
                objective=objective,
                kkt_residual=kkt,
                converged=converged,
                active=(label,) if held else (),
            )

    def driver_of(side):
        if driver_class is q3a.IDF:
            return Stub(side, options)
        return Stub(side, GaussSeidel(side), options)

    return q3a._judge_both_sides(problem, stopped, driver_of), received, stopped


def test_rule_of_the_two_sides():
    """Each branch of the two-sided rule, with the results of the sides chosen."""
    held = _judge([(1.0, 2e-8, True, True), (1.0, 5e-8, True, True)])[0]
    assert (held.objective, held.kkt_residual) == (1.0, 5e-8)  # the larger residual
    assert held.active == (TROPOPAUSE_LABEL,)
    swapped = _judge([(1.0, 5e-8, True, True), (1.0, 2e-8, True, True)])[0]
    assert swapped.kkt_residual == 5e-8
    # Two held objectives further apart than 1e-9 relative are not one optimum.
    assert _judge([(1.0, 0.0, True, True), (1.0 + 1e-8, 0.0, True, True)])[0] is None
    # An unconverged side, whichever it is.
    assert _judge([(1.0, 0.0, True, False), (1.0, 0.0, True, True)])[0] is None
    assert _judge([(1.0, 0.0, True, True), (1.0, 0.0, True, False)])[0] is None
    # An optimum away from the tropopause is kept, the better of two.
    assert _judge([(1.0, 0.0, True, True), (0.9, 0.0, False, True)])[0].objective == 0.9
    assert _judge([(0.8, 0.0, False, True), (0.9, 0.0, False, True)])[0].objective == 0.8
    assert _judge([(0.9, 0.0, False, True), (0.8, 0.0, False, True)])[0].objective == 0.8


def test_start_of_the_two_sides():
    """Both sides start where the run stopped, at 11 000 m; IDF with its copies at the outputs."""
    sides = [(1.0, 0.0, True, True)] * 2
    _, received, stopped = _judge(sides)
    design = {"altitude_cruise_m": H_TROPOPAUSE_M, "y": stopped.x["y"]}
    assert received == [design] * 2
    _, received, stopped = _judge(sides, q3a.IDF)
    assert received == [{**design, "s": stopped.outputs["s"]}] * 2
    assert stopped.outputs["s"] != 1.0  # the default start of the copy, its ref


PAIR_OPTIONS = DriverOptions(fd_step=1e-5, fd_scheme="central")


def _pair_objective(k, x):
    """Return f at x from the 2 x 2 linear system of the pair."""
    y1, y2 = numpy.linalg.solve([[1.0, -k], [-k, 1.0]], [0.5 + x, 0.3])
    return (x - 1.0) ** 2 + y1**2 + y2**2


def test_pair_exact():
    """The hand optimum is the minimum of the solved pair, and the architectures reach it."""
    assert q3a.coupled_pair_optimum(0.0) == pytest.approx((0.25, 1.215), rel=1e-12)
    for k in q3a.COUPLING_STRENGTHS:
        x, f = q3a.coupled_pair_optimum(k)
        assert -5.0 < x < 5.0
        assert f == pytest.approx(_pair_objective(k, x), rel=1e-10)
        # The central difference of a parabola is exact: zero slope up to round-off.
        above, below = _pair_objective(k, x + 0.1), _pair_objective(k, x - 0.1)
        assert above > f and below > f
        assert above == pytest.approx(below, rel=1e-9)
    for k in (0.0, 0.1, 0.3, 0.5, 0.7):
        x, f = q3a.coupled_pair_optimum(k)
        runs = q3a.compare(q3a.coupled_pair_problem(k), PAIR_OPTIONS, 1, mda_max_iter=2000)
        for run in runs.values():
            assert run.converged == (True,)
            assert run.objective[0] == pytest.approx(f, rel=1e-6)
    for k in (-0.1, 1.0, math.nan):
        with pytest.raises(ValueError, match="k must be"):
            q3a.coupled_pair_problem(k)
        with pytest.raises(ValueError, match="k must be"):
            q3a.coupled_pair_optimum(k)


def test_gauss_seidel_cost_grows():
    """Gauss-Seidel pays for the coupling (more than 5 times from k 0.3 to 0.9); IDF does not."""
    calls = {}
    for k in (0.3, 0.9):
        runs = q3a.compare(q3a.coupled_pair_problem(k), PAIR_OPTIONS, 1, mda_max_iter=2000)
        calls[k] = {name: sum(run.evaluations[0].values()) for name, run in runs.items()}
    assert calls[0.9]["mdf_gauss_seidel"] > 5 * calls[0.3]["mdf_gauss_seidel"]
    assert calls[0.9]["idf"] == calls[0.3]["idf"]
    assert calls[0.9]["mdf_newton"] == calls[0.3]["mdf_newton"]
