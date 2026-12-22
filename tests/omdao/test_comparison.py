"""Our MDF beside OpenMDAO: the open mission of #41 and the negative controls (step spec #44)."""

import dataclasses
import json
import math
from pathlib import Path

import pytest

pytest.importorskip("openmdao")

from mdo.aircraft.calibration import load_knobs  # noqa: E402 - after importorskip
from mdo.aircraft.mission_set import load_mission_mix  # noqa: E402
from mdo.aircraft.question3 import default_settings  # noqa: E402
from mdo.aircraft.question3_architectures import open_mission_problem  # noqa: E402
from mdo.core import Problem  # noqa: E402
from mdo.core.examples.sellar import SELLAR_YAML, SellarDis1, SellarDis2  # noqa: E402
from mdo.core.examples.sellar import SellarObjective as Objectives  # noqa: E402
from mdo.omdao.comparison import compare, gate_failures  # noqa: E402
from mdo.omdao.mdf import derivative_difference, run_openmdao  # noqa: E402

# Only the CI job of the studies installs openmdao, and it runs `-m slow`.
pytestmark = pytest.mark.slow

REPO_DIR = Path(__file__).resolve().parents[2]
REFERENCE_DIR = REPO_DIR / "config" / "reference"
CALIBRATION_DIR = REPO_DIR / "config" / "calibration"
AIRCRAFT_TOLERANCE = 5e-3  # gate G5


@pytest.fixture(scope="module")
def open_mission():
    knobs = load_knobs(CALIBRATION_DIR / "ceo.yaml", neo_path=CALIBRATION_DIR / "neo.yaml")
    settings = default_settings(knobs, REFERENCE_DIR)
    return open_mission_problem(knobs, load_mission_mix(REFERENCE_DIR), settings, REFERENCE_DIR)


@pytest.fixture(scope="module")
def sellar():
    return compare("sellar", Problem.from_yaml(SELLAR_YAML))


@pytest.fixture(scope="module")
def mission(open_mission):
    return compare("open_mission", open_mission)


def _altered(problem, disciplines=None, constraints=None):
    """Return ``problem`` with other disciplines or constraints."""
    return Problem(
        problem.disciplines if disciplines is None else disciplines,
        problem.design_variables,
        problem.objective,
        problem.constraints if constraints is None else constraints,
        problem.parameters or None,
        name=problem.name,
    )


def test_open_mission(mission):
    """OpenMDAO is the oracle: optimum 1e-6, derivatives 1e-5, multipliers 1e-4 (Validation)."""
    assert mission.name == "open_mission" and set(mission.runs) == {"SLSQP", "COBYLA"}
    for optimizer, run in mission.runs.items():
        difference = run.objective / mission.ours.objective - 1.0
        assert mission.objective_difference[optimizer] == difference
        assert abs(difference) <= 1e-6, optimizer
    assert 0.0 < mission.derivative_difference <= 1e-5
    assert 0.0 < mission.multiplier_difference <= 1e-4
    assert mission.ours_wall_time_s == mission.ours.wall_time_s
    assert gate_failures(mission, AIRCRAFT_TOLERANCE) == []
    # Premise: our run is the committed optimum of #41 within 1e-5 relative.
    path = REPO_DIR / "results" / "q3_mdf_idf" / "comparison.json"
    committed = json.loads(path.read_text(encoding="utf-8"))["aircraft"]["mdf_gauss_seidel"]
    assert mission.ours.objective == pytest.approx(min(committed["objective"]), rel=1e-5)


def test_missing_row_is_caught(open_mission, mission):
    """Without the span row OpenMDAO finds 6 429.83 kg (prototype of the spec): the gate says so."""
    rows = [row for row in open_mission.constraints if row.name != "span_total_m"]
    assert len(rows) == len(open_mission.constraints) - 1
    run = run_openmdao(_altered(open_mission, constraints=rows))
    assert run.success
    assert run.objective == pytest.approx(6429.83, abs=0.01)  # given to 2 decimals
    difference = run.objective / mission.ours.objective - 1.0
    wrong = dataclasses.replace(
        mission,
        runs={**mission.runs, "SLSQP": run},
        objective_difference={**mission.objective_difference, "SLSQP": difference},
    )
    failures = gate_failures(wrong, AIRCRAFT_TOLERANCE)
    assert len(failures) == 1
    assert failures[0].startswith("open_mission SLSQP: objective difference -5.1")


class WrongSign(SellarDis1):
    """Discipline 1 of Sellar with the sign of ``dy1/dy2`` wrong."""

    def compute_partials(self, inputs):
        """Return the partials with one sign changed."""
        partials = super().compute_partials(inputs)
        return {**partials, ("y1", "y2"): -partials["y1", "y2"]}


def test_wrong_partial_is_caught():
    """A wrong sign in one analytic partial shows in the total derivatives; the right one not."""
    problem = Problem.from_yaml(SELLAR_YAML)
    x = {dv.name: dv.initial for dv in problem.design_variables}
    assert derivative_difference(problem, x) <= 1e-5
    wrong = _altered(problem, disciplines=[WrongSign("dis1"), SellarDis2(), Objectives()])
    assert derivative_difference(wrong, x) > 1e-2


def test_gate_failures(sellar):
    """Each defect of the gate is reported alone, with its optimizer."""
    assert gate_failures(sellar, 1e-3) == []

    def with_run(difference=0.0, **changes):
        run = dataclasses.replace(sellar.runs["COBYLA"], **changes)
        return dataclasses.replace(
            sellar,
            runs={**sellar.runs, "COBYLA": run},
            objective_difference={**sellar.objective_difference, "COBYLA": difference},
        )

    unconverged = dataclasses.replace(sellar.ours, converged=False)
    for wrong, reason in (
        (dataclasses.replace(sellar, ours=unconverged), "sellar: ours not converged"),
        (with_run(success=False), "sellar COBYLA: no success"),
        (with_run(max_violation=1e-3), "sellar COBYLA: violation 1.00e-03"),
        (with_run(difference=1.1e-3), "sellar COBYLA: objective difference +1.10e-03"),
        (with_run(difference=-1.1e-3), "sellar COBYLA: objective difference -1.10e-03"),
        (with_run(difference=math.nan), "sellar COBYLA: objective difference +nan"),
    ):
        assert gate_failures(wrong, 1e-3) == [reason]
    assert gate_failures(with_run(difference=0.9e-3, max_violation=0.9e-6), 1e-3) == []
