"""Study of the two drag-divergence laws (step spec #145): file, reproducibility, documents."""

import copy
import importlib.util
import json
import math
from pathlib import Path

import pytest

REPO_DIR = Path(__file__).resolve().parents[2]
COMMITTED = REPO_DIR / "results" / "x_drag_law" / "drag_law.json"
# Step spec #145, Decisions: Windows and Linux differ in the last digits, more in the position
# of an optimum (D-AH-20261220-2135-1).
ABS_ERROR = 1e-6
REL_POSITION = 1e-5
REL_VALUE = 1e-6
ABSOLUTE_KEYS = {
    "chart_errors",
    "errors",
    "k_ratio_error_points",
    "kkt_residual",
    "rms_error",
    "sweep_slope_per_10deg",
    "sweep_slope_se",
}
POSITION_KEYS = {"bpr", "thrust_toc_n", "outputs", "sensitivities"}
LAWS = {"torenbeek", "korn", "torenbeek_1988"}
HEAD_KEYS = {"commit", "config_hash", "kappa", "m_star"}
FIT_KEYS = {"constants", "rms_error", "sweep_slope_per_10deg", "sweep_slope_se", "errors"}
STAGE_KEYS = {"chart_errors", "k_ratio_error_points", "gate_g3_failures", "jfk_den_gain_percent"}
POINT_KEYS = {
    "h_min_m",
    "bpr",
    "thrust_toc_n",
    "trip_fuel_kg",
    "converged",
    "kkt_residual",
    "active",
    "sensitivities",
    "outputs",
    "message",
}


@pytest.fixture(scope="module")
def study():
    """Return the module of studies/x_drag_law/run.py (studies is not a package)."""
    path = REPO_DIR / "studies" / "x_drag_law" / "run.py"
    spec = importlib.util.spec_from_file_location("x_drag_law_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tree(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _differences(expected, actual, path="", tolerance=None):
    """Paths where two JSON trees differ, each number with the tolerance of its key."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected) != set(actual):
            return [f"{path}: keys"]
        found = []
        for key in expected:
            inner = tolerance
            if key in ABSOLUTE_KEYS:
                inner = {"rel_tol": 0.0, "abs_tol": ABS_ERROR}
            elif key in POSITION_KEYS:
                inner = {"rel_tol": REL_POSITION}
            found += _differences(expected[key], actual[key], f"{path}/{key}", inner)
        return found
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: length"]
        return [
            difference
            for i, pair in enumerate(zip(expected, actual, strict=True))
            for difference in _differences(*pair, f"{path}[{i}]", tolerance)
        ]
    if isinstance(expected, float) and isinstance(actual, float):
        close = math.isclose(expected, actual, **(tolerance or {"rel_tol": REL_VALUE}))
        return [] if close else [path]
    return [] if type(expected) is type(actual) and expected == actual else [path]


def test_keys(study, tmp_path, capsys):
    """Keys of the committed file and of a partial run; a partial run needs its own folder."""
    tree = _tree(COMMITTED)
    assert set(tree) == HEAD_KEYS | {"fit", "trend", "questions"}
    assert len(tree["commit"]) == 40, "the results must come from a clean tree"
    assert len(tree["config_hash"]) == 64
    assert set(tree["fit"]) == LAWS
    for fit in tree["fit"].values():
        assert set(fit) == FIT_KEYS
        assert len(fit["errors"]) == 29
    assert set(tree["trend"]) == LAWS | {"sweep_deg"}
    assert tree["trend"]["sweep_deg"] == list(range(20, 31))
    assert {len(values) for values in tree["trend"].values()} == {11}
    assert set(tree["questions"]) == {"torenbeek", "korn"}
    for law in tree["questions"].values():
        assert set(law) == {"stage1", "stage2", "question2"}
        assert set(law["question2"]) == POINT_KEYS
        for stage in ("stage1", "stage2"):
            assert set(law[stage]) == STAGE_KEYS
            assert len(law[stage]["chart_errors"]) == 10

    out = tmp_path / "new" / "folder"
    study.main(["--only", "fit", "--out", str(out)])
    partial = _tree(out / "drag_law.json")
    assert set(partial) == HEAD_KEYS | {"fit", "trend"}
    for key in ("fit", "trend", "kappa", "m_star", "config_hash"):
        assert _differences(tree[key], partial[key], f"/{key}") == []

    before = COMMITTED.read_bytes()
    for only in ("fit", "questions"):
        for arguments in ([], ["--out", str(COMMITTED.parent)]):
            with pytest.raises(SystemExit) as error:
                study.main(["--only", only, *arguments])
            assert error.value.code == 2
            assert "partial file" in capsys.readouterr().err
    assert COMMITTED.read_bytes() == before


@pytest.mark.slow
def test_committed_reproducible(study, tmp_path):
    """The committed file equals a fresh run, the commit apart."""
    study.main(["--out", str(tmp_path)])
    committed, fresh = _tree(COMMITTED), _tree(tmp_path / "drag_law.json")
    committed.pop("commit")
    fresh.pop("commit")
    assert _differences(committed, fresh) == []


def test_changed_result_is_seen():
    """Negative controls: each change is reported, and only it."""
    committed = _tree(COMMITTED)
    assert _differences(committed, copy.deepcopy(committed)) == []

    def altered(change):
        tree = copy.deepcopy(committed)
        change(tree)
        return _differences(committed, tree)

    def move_chart_error(tree):
        tree["questions"]["korn"]["stage1"]["chart_errors"]["chart_neo_79_A"] += 1e-4

    def move_bpr(tree):
        tree["questions"]["torenbeek"]["question2"]["bpr"] += 1e-3

    def move_fit_error(tree):
        tree["fit"]["korn"]["errors"][3] += 1e-5

    def move_gain(tree):
        tree["questions"]["korn"]["stage2"]["jfk_den_gain_percent"] *= 1.0 + 1e-5

    def move_kkt(tree):
        tree["questions"]["korn"]["question2"]["kkt_residual"] += 1e-5

    def move_trend(tree):
        tree["trend"]["torenbeek"][0] *= 1.0 + 1e-5

    def drop_failure(tree):
        tree["questions"]["korn"]["stage1"]["gate_g3_failures"].pop()

    def drop_point(tree):
        tree["questions"]["korn"]["stage2"]["chart_errors"].pop("chart_ceo_78_C")

    korn, torenbeek = "/questions/korn", "/questions/torenbeek"
    assert altered(move_chart_error) == [f"{korn}/stage1/chart_errors/chart_neo_79_A"]
    assert altered(move_bpr) == [f"{torenbeek}/question2/bpr"]
    assert altered(move_fit_error) == ["/fit/korn/errors[3]"]
    assert altered(move_gain) == [f"{korn}/stage2/jfk_den_gain_percent"]
    assert altered(move_kkt) == [f"{korn}/question2/kkt_residual"]
    assert altered(move_trend) == ["/trend/torenbeek[0]"]
    assert altered(drop_failure) == [f"{korn}/stage1/gate_g3_failures: length"]
    assert altered(drop_point) == [f"{korn}/stage2/chart_errors: keys"]
