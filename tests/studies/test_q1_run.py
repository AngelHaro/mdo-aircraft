"""Study of question 1, prediction half (step spec #32, P3)."""

import importlib.util
import json
import math
import struct
from pathlib import Path

import pytest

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
    study.main(["--out", str(out), "--only", "prediction"])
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


@pytest.mark.parametrize("arguments", [["--only", "decomposition"], []])
def test_decomposition_not_yet(study, tmp_path, arguments):
    """The decomposition belongs to #33; the default (all) includes it. Nothing is written."""
    out = tmp_path / "out"
    with pytest.raises(NotImplementedError, match="#33"):
        study.main(["--out", str(out), *arguments])
    assert not out.exists()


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
