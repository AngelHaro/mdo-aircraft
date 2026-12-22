"""Study of MDF against IDF (step spec #41): the committed ``comparison.json`` and its gate."""

import copy
import importlib.util
import json
import math
from pathlib import Path

import pytest

from mdo.aircraft.question3_architectures import ARCHITECTURES, COUPLING_STRENGTHS

REPO_DIR = Path(__file__).resolve().parents[2]
COMMITTED_DIR = REPO_DIR / "results" / "q3_mdf_idf"
REL_OBJECTIVE = 1e-6  # step spec #41: objectives only; designs, counts and times are not compared
TOP_KEYS = {"commit", "config_hash", "aircraft", "pair", "mda_iterations_at_neo", "gate"}
RUN_KEYS = {
    "architecture",
    "objective",
    "converged",
    "kkt_residual",
    "evaluations",
    "mda_iterations",
    "wall_time_s",
    "design",
    "median",
}
MEDIAN_KEYS = {"calls", "evaluations", "mda_iterations", "wall_time_s"}


def _tree(directory):
    return json.loads((directory / "comparison.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def study():
    """Return the module of studies/q3_mdf_idf/run.py (studies is not a package)."""
    path = REPO_DIR / "studies" / "q3_mdf_idf" / "run.py"
    spec = importlib.util.spec_from_file_location("q3_mdf_idf_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _groups(tree):
    """Return the runs by architecture of the aircraft and of every k of the pair, by label."""
    return {"aircraft": tree["aircraft"], **{f"pair {k}": v for k, v in tree["pair"].items()}}


def _differences(committed, fresh):
    """Labels of the first starts whose objective differs, and of a different configuration."""
    found = [] if committed["config_hash"] == fresh["config_hash"] else ["config_hash"]
    ours, theirs = _groups(committed), _groups(fresh)
    if set(ours) != set(theirs):
        return [*found, "keys"]
    for label, runs in ours.items():
        for name in ARCHITECTURES:
            a, b = runs[name]["objective"][0], theirs[label][name]["objective"][0]
            if a is None or b is None or not math.isclose(a, b, rel_tol=REL_OBJECTIVE):
                found.append(f"{label} {name}")
    return found


@pytest.mark.slow
def test_committed_reproducible(study, tmp_path, capsys):
    """One start of everything gives the committed objectives, and misses the gate of ten."""
    study.main(["--out", str(tmp_path), "--n-starts", "1"])
    committed, fresh = _tree(COMMITTED_DIR), _tree(tmp_path)
    assert len(committed["commit"]) == 40, "the results must come from a clean tree"
    assert _differences(committed, fresh) == []
    assert fresh["gate"] == "missed"
    assert capsys.readouterr().out.endswith("Gate: missed\n")
    assert (tmp_path / "coupling.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    # Negative controls of the comparison.
    moved = copy.deepcopy(fresh)
    moved["pair"]["0.3"]["idf"]["objective"][0] *= 1.0 + 2e-6
    moved["config_hash"] = "0" * 64
    assert _differences(committed, moved) == ["config_hash", "pair 0.3 idf"]


def test_keys():
    """comparison.json holds the keys of the spec, ten starts each and the medians of its runs."""
    tree = _tree(COMMITTED_DIR)
    assert set(tree) == TOP_KEYS
    assert set(tree["pair"]) == {str(k) for k in COUPLING_STRENGTHS}
    assert set(tree["mda_iterations_at_neo"]) == {"gauss_seidel", "newton"}
    for runs in _groups(tree).values():
        assert set(runs) == set(ARCHITECTURES)
        for name, run in runs.items():
            assert set(run) == RUN_KEYS and set(run["median"]) == MEDIAN_KEYS
            assert run["architecture"] == name
            for key in RUN_KEYS - {"architecture", "design", "median"}:
                assert len(run[key]) == 10
            calls = sorted(sum(counts.values()) for counts in run["evaluations"])
            assert run["median"]["calls"] == (calls[4] + calls[5]) / 2
    assert (COMMITTED_DIR / "coupling.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def _altered(tree, change):
    aircraft = copy.deepcopy(tree["aircraft"])
    change(aircraft["idf"])
    return aircraft


def test_gate(study):
    """The committed gate is met, and each defect of the spec makes it missed."""
    tree = _tree(COMMITTED_DIR)
    assert study.gate_failures(tree["aircraft"]) == []
    assert tree["gate"] == "met"

    def move_objective(run):
        run["objective"][3] *= 1.0 + 2e-6

    def unconverge(run):
        run["converged"][3] = False

    def loosen(run):
        run["kkt_residual"][3] = 2e-6

    def raised(run):
        run["objective"][3], run["kkt_residual"][3], run["converged"][3] = None, None, False

    def drop_start(run):
        for value in run.values():
            if isinstance(value, list):
                value.pop()

    for change, reason in (
        (move_objective, "idf[3]: objective"),
        (unconverge, "idf[3]: not converged"),
        (loosen, "idf[3]: KKT residual"),
        (raised, "idf[3]: not converged"),
        (drop_start, "idf: 9 of 10 starts"),
    ):
        failures = study.gate_failures(_altered(tree, change))
        assert len(failures) == 1 and failures[0].startswith(reason)


def test_partial_runs(study, tmp_path, capsys):
    """``--only pair`` gives no verdict: the gate is the aircraft's."""
    study.main(["--out", str(tmp_path), "--only", "pair", "--n-starts", "1"])
    tree = _tree(tmp_path)
    assert tree["aircraft"] is None and tree["gate"] is None
    assert "Gate: not evaluated" in capsys.readouterr().out


def test_no_starts_refused(study, tmp_path):
    """``--n-starts 0`` is a usage error and writes nothing."""
    out = tmp_path / "out"
    with pytest.raises(SystemExit) as error:
        study.main(["--out", str(out), "--n-starts", "0"])
    assert error.value.code == 2 and not out.exists()


def test_pair_converged():
    """Step spec #129, P4: with ftol 1e-12 only Gauss-Seidel at strong coupling misses a start."""
    pair = _tree(COMMITTED_DIR)["pair"]
    for k in COUPLING_STRENGTHS:
        runs = pair[str(k)]
        assert runs["idf"]["converged"] == [True] * 10, k
        assert runs["mdf_newton"]["converged"] == [True] * 10, k
        if k <= 0.7:
            assert runs["mdf_gauss_seidel"]["converged"] == [True] * 10, k
