"""Study of question 1 (step specs #32 and #33, P3)."""

import dataclasses
import importlib.util
import json
import math
import struct
from pathlib import Path

import pytest

pytestmark = pytest.mark.slow  # repeats the whole study (CI job "studies")

REPO_DIR = Path(__file__).resolve().parents[2]
COMMITTED = REPO_DIR / "results" / "q1_validation" / "prediction.json"
REL_PLATFORM = 1e-6  # Windows and Linux differ in the last digits; the MDA tolerance is 1e-8
KEYS = {
    "commit",
    "config_hash",
    "knobs",
    "chart_residuals",
    "chart_ranges_nm",
    "k_app_nm",
    "k_ratio_error_points",
    "oew_model_kg",
    "oew_implied_kg",
    "lido",
    "checks",
    "gate_g3_failures",
    "gate_g3_met",
}

COMMITTED_DECOMPOSITION = COMMITTED.with_name("decomposition.json")
DECOMPOSITION_KEYS = {
    "commit",
    "config_hash",
    "mission",
    "trip_fuel_kg",
    "total_points",
    "shapley_points",
    "one_at_a_time_points",
    "nacelle_proportions_points",
    "breguet_points",
    "breguet_sum_error_points",
    "total_log_points",
    "states",
    "totals_by_route_points",
}
ABS_POINTS = 1e-5  # small differences of trip fuels converged to 1e-8, in points


@pytest.fixture(scope="session")
def study():
    """Return the module of studies/q1_validation/run.py (studies is not a package)."""
    path = REPO_DIR / "studies" / "q1_validation" / "run.py"
    spec = importlib.util.spec_from_file_location("q1_validation_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def out_dir(study, tmp_path_factory):
    """One run of the study for the whole session (spec *Decisions*)."""
    out = tmp_path_factory.mktemp("q1") / "new" / "folder"
    study.main(["--out", str(out), "--only", "prediction", "--stage", "1"])
    return out


def _tree(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_prediction_outputs(out_dir):
    tree = _tree(out_dir / "prediction.json")
    assert set(tree) == KEYS
    assert tree["commit"]
    assert len(tree["config_hash"]) == 64
    assert tree["gate_g3_met"] == (tree["gate_g3_failures"] == [])
    assert set(tree["oew_implied_kg"]) == {"73.5", "79.0"}
    # In NM: hand values of the design session from the Airbus charts.
    assert tree["k_app_nm"]["airbus_ceo"] == pytest.approx(12481.0, abs=1.0)
    assert tree["k_app_nm"]["airbus_neo"] == pytest.approx(15001.0, abs=1.0)

    png = (out_dir / "payload_range.png").read_bytes()
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    # pHYs chunk (PNG specification, 11.3.5.3): pixels per metre; 150 dpi = 150 / 0.0254.
    start = png.index(b"pHYs") + 4
    assert struct.unpack(">I", png[start : start + 4])[0] == round(150 / 0.0254)


def _differences(expected, actual, path=""):
    """Paths where two JSON trees differ (floats beyond REL_PLATFORM)."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected) != set(actual):
            return [f"{path}: keys"]
        return [d for k in expected for d in _differences(expected[k], actual[k], f"{path}/{k}")]
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: length"]
        pairs = enumerate(zip(expected, actual, strict=True))
        return [d for i, (a, b) in pairs for d in _differences(a, b, f"{path}/{i}")]
    if isinstance(expected, float) and isinstance(actual, float):
        return [] if math.isclose(expected, actual, rel_tol=REL_PLATFORM) else [path]
    return [] if type(expected) is type(actual) and expected == actual else [path]


def test_committed_prediction_reproducible(out_dir):
    """The committed file equals a fresh run, the commit apart."""
    committed, fresh = _tree(COMMITTED), _tree(out_dir / "prediction.json")
    sha = committed.pop("commit")
    assert len(sha) == 40, "the committed results must come from a clean tree"
    fresh.pop("commit")
    assert _differences(committed, fresh) == []
    # Negative controls: the comparison sees a changed float, string and key.
    moved = committed["oew_model_kg"] * (1.0 + 1e-5)
    assert _differences(committed, {**fresh, "oew_model_kg": moved}) == ["/oew_model_kg"]
    assert _differences(committed, {**fresh, "config_hash": "0" * 64}) == ["/config_hash"]
    assert _differences(committed, {**fresh, "extra": 1.0}) == [": keys"]


@pytest.fixture(scope="session")
def decomposition_dir(study, tmp_path_factory):
    """One run of the decomposition for the whole session."""
    out = tmp_path_factory.mktemp("q1_decomposition") / "new"
    study.main(["--out", str(out), "--only", "decomposition", "--stage", "1"])
    return out


def test_decomposition_outputs(decomposition_dir):
    assert {path.name for path in decomposition_dir.iterdir()} == {
        "decomposition.json",
        "decomposition.png",
    }
    tree = _tree(decomposition_dir / "decomposition.json")
    assert set(tree) == DECOMPOSITION_KEYS
    assert tree["commit"]
    assert len(tree["config_hash"]) == 64
    assert len(tree["trip_fuel_kg"]) == 11
    terms = sum(tree["shapley_points"].values()) + tree["nacelle_proportions_points"]
    assert terms == pytest.approx(tree["total_points"], abs=1e-9)
    # The route of the decomposition is one of the Lido routes, solved again on its own.
    routes = tree["totals_by_route_points"]
    assert set(routes) == {"JFK-ORD", "JFK-MCI", "JFK-DEN", "JFK-LAX"}
    assert routes["JFK-DEN"] == pytest.approx(tree["total_points"], abs=ABS_POINTS)

    png = (decomposition_dir / "decomposition.png").read_bytes()
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    start = png.index(b"pHYs") + 4  # 150 dpi, as in test_prediction_outputs
    assert struct.unpack(">I", png[start : start + 4])[0] == round(150 / 0.0254)


def _points_apart(tree):
    """Split a decomposition into its values in points (compared in points) and the rest."""
    points, rest = {}, {}
    for name, value in tree.items():
        if not name.endswith("_points"):
            rest[name] = value
        elif isinstance(value, dict):
            points |= {f"{name}/{key}": number for key, number in value.items()}
        else:
            points[name] = value
    return points, rest


def test_committed_decomposition_reproducible(decomposition_dir):
    """The committed file equals a fresh run, the commit apart."""
    committed = _tree(COMMITTED_DECOMPOSITION)
    fresh = _tree(decomposition_dir / "decomposition.json")
    assert len(committed.pop("commit")) == 40, "the results must come from a clean tree"
    fresh.pop("commit")
    committed_points, committed_rest = _points_apart(committed)
    fresh_points, fresh_rest = _points_apart(fresh)
    assert _differences(committed_rest, fresh_rest) == []
    assert fresh_points == pytest.approx(committed_points, abs=ABS_POINTS)
    # Negative control: a term moved by 1e-4 points is seen.
    moved = {**fresh_points, "total_points": fresh_points["total_points"] + 1e-4}
    assert moved != pytest.approx(committed_points, abs=ABS_POINTS)


def test_all_outputs(study, tmp_path):
    """The default (all, both stages) writes both halves of both stages (#97)."""
    study.main(["--out", str(tmp_path)])
    assert {path.name for path in tmp_path.iterdir()} == {
        "prediction.json",
        "payload_range.png",
        "decomposition.json",
        "decomposition.png",
        "prediction_stage2.json",
        "payload_range_stage2.png",
        "decomposition_stage2.json",
        "decomposition_stage2.png",
    }


@pytest.fixture(scope="module")
def decomposition(study):
    """Return the decomposition itself, for the verdicts of altered copies."""
    return study.decompose_gain()


@pytest.mark.parametrize(
    ("changes", "verdict"),
    [
        ({}, "met; Breguet sum error -0.103 points"),
        ({"breguet_sum_error_points": 0.51}, "not met (breguet_sum); Breguet sum error +0.510"),
        ({"nacelle_proportions_points": 0.0}, "not met (closure); Breguet sum error -0.103"),
    ],
)
def test_decomposition_verdict(
    study, tmp_path, monkeypatch, capsys, decomposition, changes, verdict
):
    """The printed verdict follows the result: met, and each failure alone."""
    result = dataclasses.replace(decomposition, **changes)
    monkeypatch.setattr(study, "decompose_gain", lambda *_: result)
    study.main(["--out", str(tmp_path), "--only", "decomposition", "--stage", "1"])
    assert f"Decomposition gate: {verdict}" in capsys.readouterr().out


COMMITTED_STAGE2 = COMMITTED.with_name("prediction_stage2.json")
COMMITTED_DECOMPOSITION_STAGE2 = COMMITTED.with_name("decomposition_stage2.json")


@pytest.fixture(scope="session")
def stage2_dir(study, tmp_path_factory):
    """One stage-2 run (prediction and decomposition) for the whole session (#97)."""
    out = tmp_path_factory.mktemp("q1_stage2") / "new"
    study.main(["--out", str(out), "--stage", "2"])
    return out


def test_stage2_outputs(stage2_dir):
    """#97 P3: stage 2 uses the neo.yaml knob, keeps every key, and gate G3 holds on the charts."""
    assert {path.name for path in stage2_dir.iterdir()} == {
        "prediction_stage2.json",
        "payload_range_stage2.png",
        "decomposition_stage2.json",
        "decomposition_stage2.png",
    }
    tree = _tree(stage2_dir / "prediction_stage2.json")
    assert set(tree) == KEYS
    assert set(_tree(stage2_dir / "decomposition_stage2.json")) == DECOMPOSITION_KEYS
    assert tree["knobs"]["k_tsfc_leap"] < 1.0
    stage1 = _tree(COMMITTED)
    assert stage1["knobs"]["k_tsfc_leap"] == 1.0
    assert tree["config_hash"] != stage1["config_hash"]  # neo.yaml is an input of stage 2 only
    # The ceo is untouched by the LEAP knob: every ceo chart range equals stage 1.
    for name, (model_nm, _airbus_nm) in tree["chart_ranges_nm"].items():
        if name.startswith("chart_ceo"):
            assert model_nm == pytest.approx(stage1["chart_ranges_nm"][name][0], rel=REL_PLATFORM)
    assert tree["gate_g3_met"] is True
    assert tree["gate_g3_failures"] == []
    # Review R6: the model ceo K and the ceo state of the decomposition equal stage 1 too.
    assert tree["k_app_nm"]["model_ceo"] == pytest.approx(
        stage1["k_app_nm"]["model_ceo"], rel=REL_PLATFORM
    )
    ceo_1 = _tree(COMMITTED_DECOMPOSITION)["states"]["ceo"]
    ceo_2 = _tree(stage2_dir / "decomposition_stage2.json")["states"]["ceo"]
    assert _differences(ceo_1, ceo_2) == []


def test_committed_stage2_reproducible(stage2_dir):
    """#97 P3: the committed stage-2 files equal a fresh run, the commit apart."""
    for committed_path, name in (
        (COMMITTED_STAGE2, "prediction_stage2.json"),
        (COMMITTED_DECOMPOSITION_STAGE2, "decomposition_stage2.json"),
    ):
        committed, fresh = _tree(committed_path), _tree(stage2_dir / name)
        assert len(committed.pop("commit")) == 40, (
            "the committed results must come from a clean tree"
        )
        fresh.pop("commit")
        assert _differences(committed, fresh) == [], name


@pytest.fixture(scope="module")
def stage2_prediction(study):
    """Return the stage-2 prediction, for the verdicts of altered copies (review R4)."""
    from mdo.aircraft.calibration import load_knobs

    calibration = REPO_DIR / "config" / "calibration"
    knobs = load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml")
    return study.predict_neo(knobs, REPO_DIR / "config" / "reference")


@pytest.mark.parametrize(
    ("failures", "verdict"),
    [((), "met"), (("chart_neo_79_C",), "not met (chart_neo_79_C)")],
)
def test_stage2_verdict(study, tmp_path, monkeypatch, capsys, stage2_prediction, failures, verdict):
    """#97 review R4: the printed stage-2 verdict follows gate_g3_failures."""
    result = dataclasses.replace(stage2_prediction, gate_g3_failures=failures)
    monkeypatch.setattr(study, "predict_neo", lambda *_: result)
    study.main(["--out", str(tmp_path), "--only", "prediction", "--stage", "2"])
    assert f"Gate G3 (stage 2), prediction half: {verdict}\n" in capsys.readouterr().out
