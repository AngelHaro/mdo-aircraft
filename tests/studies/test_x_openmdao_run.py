"""Study of the OpenMDAO check (step spec #44): the committed ``comparison.json`` and its gate."""

import copy
import importlib.util
import json
import math
from pathlib import Path

import pytest

pytest.importorskip("openmdao")

# Only the CI job of the studies installs openmdao, and it runs `-m slow`.
pytestmark = pytest.mark.slow

REPO_DIR = Path(__file__).resolve().parents[2]
COMMITTED_DIR = REPO_DIR / "results" / "x_openmdao"
REL_OBJECTIVE = 1e-6  # step spec #44: objectives only; designs, counts, times and differences not
PROBLEMS = {"sellar", "open_mission", "question3"}
OPTIMIZERS = {"SLSQP", "COBYLA"}
TOP_KEYS = {"commit", "config_hash", "openmdao_version", "problems", "gate"}
PROBLEM_KEYS = {
    "name",
    "ours",
    "ours_wall_time_s",
    "runs",
    "objective_difference",
    "derivative_difference",
    "multiplier_difference",
}
COMMITTED_KEYS = {"committed_objective", "committed_difference"}
OUR_KEYS = {
    "objective",
    "design",
    "converged",
    "kkt_residual",
    "active",
    "multipliers",
    "evaluations",
}
RUN_KEYS = {
    "optimizer",
    "objective",
    "design",
    "success",
    "max_violation",
    "evaluations",
    "wall_time_s",
}


def _tree(directory):
    return json.loads((directory / "comparison.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def study():
    """Return the module of studies/x_openmdao/run.py (studies is not a package)."""
    path = REPO_DIR / "studies" / "x_openmdao" / "run.py"
    spec = importlib.util.spec_from_file_location("x_openmdao_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _objectives(tree):
    """Return every objective of the file by label."""
    found = {}
    for name, problem in tree["problems"].items():
        found[f"{name} ours"] = problem["ours"]["objective"]
        found |= {f"{name} {key}": run["objective"] for key, run in problem["runs"].items()}
    return found


def _differences(committed, fresh):
    """Labels of the objectives that differ, and of a different configuration."""
    found = [] if committed["config_hash"] == fresh["config_hash"] else ["config_hash"]
    ours, theirs = _objectives(committed), _objectives(fresh)
    if set(ours) != set(theirs):
        return [*found, "keys"]
    return found + [
        label
        for label, value in ours.items()
        if not math.isclose(value, theirs[label], rel_tol=REL_OBJECTIVE)
    ]


def test_committed_reproducible(study, tmp_path, capsys):
    """A fresh run gives the committed objectives and meets the gate."""
    study.main(["--out", str(tmp_path)])
    committed, fresh = _tree(COMMITTED_DIR), _tree(tmp_path)
    assert len(committed["commit"]) == 40, "the results must come from a clean tree"
    assert _differences(committed, fresh) == []
    assert fresh["gate"] == {"met": True, "failures": []}
    assert capsys.readouterr().out.endswith("Gate: met\n")
    # Negative controls of the comparison.
    moved = copy.deepcopy(fresh)
    moved["problems"]["question3"]["runs"]["COBYLA"]["objective"] *= 1.0 + 2e-6
    moved["config_hash"] = "0" * 64
    assert _differences(committed, moved) == ["config_hash", "question3 COBYLA"]


def test_gate(study):
    """The committed numbers meet gate G5, recomputed here, and the bounds of the step spec."""
    tree = _tree(COMMITTED_DIR)
    assert tree["gate"] == {"met": True, "failures": []}
    assert study.TOLERANCES == {"sellar": 1e-3, "open_mission": 5e-3, "question3": 5e-3}
    for problem in tree["problems"].values():
        ours = problem["ours"]
        assert ours["converged"] and ours["kkt_residual"] <= 1e-6
        for optimizer, run in problem["runs"].items():
            assert run["success"] and 0.0 <= run["max_violation"] <= 1e-6
            difference = run["objective"] / ours["objective"] - 1.0
            assert problem["objective_difference"][optimizer] == pytest.approx(
                difference, abs=1e-15
            )
            assert abs(difference) <= 1e-6
        assert problem["derivative_difference"] <= 1e-5
        assert problem["multiplier_difference"] <= 1e-4
    assert tree["problems"]["sellar"]["ours"]["objective"] == pytest.approx(3.18339, abs=1e-5)
    # Premise of the spec: our run is the committed optimum of #40 and #41 within 1e-5.
    for name in ("open_mission", "question3"):
        assert abs(tree["problems"][name]["committed_difference"]) <= 1e-5


def test_keys(study):
    """comparison.json holds the keys of the spec, and the committed optima are those files' own."""
    tree = _tree(COMMITTED_DIR)
    assert set(tree) == TOP_KEYS and tree["openmdao_version"].startswith("3.45.")
    assert set(tree["problems"]) == PROBLEMS
    for name, problem in tree["problems"].items():
        assert set(problem) == PROBLEM_KEYS | (COMMITTED_KEYS if name != "sellar" else set())
        assert problem["name"] == name
        assert set(problem["ours"]) == OUR_KEYS
        assert set(problem["runs"]) == set(problem["objective_difference"]) == OPTIMIZERS
        for optimizer, run in problem["runs"].items():
            assert set(run) == RUN_KEYS and run["optimizer"] == optimizer
            assert set(run["design"]) == set(problem["ours"]["design"])
            assert set(run["evaluations"]) == set(problem["ours"]["evaluations"])

    def committed(path, *keys):
        value = json.loads((REPO_DIR / "results" / path).read_text(encoding="utf-8"))
        for key in keys:
            value = value[key]
        return value

    problems = tree["problems"]
    starts = committed("q3_mdf_idf/comparison.json", "aircraft", "mdf_gauss_seidel", "objective")
    assert problems["open_mission"]["committed_objective"] == min(starts)
    fuel_kg = committed("q3_remodelled/optimum.json", "best", "weighted_trip_fuel_kg")
    assert problems["question3"]["committed_objective"] == fuel_kg


def test_partial_run(study, tmp_path, capsys):
    """``--only sellar`` holds Sellar alone and gives no verdict."""
    study.main(["--out", str(tmp_path / "new"), "--only", "sellar"])
    tree = _tree(tmp_path / "new")
    assert set(tree["problems"]) == {"sellar"} and tree["gate"] is None
    assert capsys.readouterr().out.endswith("Gate: not evaluated\n")


def test_failures_are_reported(study, tmp_path, capsys, monkeypatch):
    """A tolerance that no run meets: the failures are printed, with and without a verdict."""
    monkeypatch.setattr(study, "TOLERANCES", {"sellar": -1.0})
    study.main(["--out", str(tmp_path), "--only", "sellar"])
    printed = capsys.readouterr().out
    assert "  sellar SLSQP: objective difference" in printed
    assert printed.endswith("Gate: not evaluated\n")
    study.main(["--out", str(tmp_path)])
    assert capsys.readouterr().out.endswith("Gate: not met\n")
    gate = _tree(tmp_path)["gate"]
    assert not gate["met"] and [f.split(":")[0] for f in gate["failures"]] == [
        "sellar SLSQP",
        "sellar COBYLA",
    ]
