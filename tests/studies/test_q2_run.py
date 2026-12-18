"""Study of question 2 (step spec #36)."""

import importlib.util
import json
import struct
from pathlib import Path

import pytest

REPO_DIR = Path(__file__).resolve().parents[2]
CLEARANCE = "nacelle_clearance_m:lower"
OPTIMUM_FILES = {"optimum.json", "clearance_sweep.json", "clearance_value.png"}
OPTIMUM_KEYS = {
    "commit",
    "config_hash",
    "knobs",
    "mission",
    "takeoff_field_length_limit_m",
    "h_min_m",
    "fd_step",
    "starts",
    "best",
    "neo_as_built",
    "neo_required",
    "gain_vs_neo_required_points",
    "clearance_at_best_m",
    "clearance_kg_per_cm",
    "clearance_points_per_cm",
    "gate_g4_failures",
    "gate_g4_met",
}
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


@pytest.fixture(scope="session")
def study():
    """Return the module of studies/q2_bpr/run.py (studies is not a package)."""
    path = REPO_DIR / "studies" / "q2_bpr" / "run.py"
    spec = importlib.util.spec_from_file_location("q2_bpr_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def optimum_dir(study, tmp_path_factory):
    """One ``--only optimum`` run for the whole session, in a folder that does not exist yet."""
    out = tmp_path_factory.mktemp("q2") / "new" / "folder"
    study.main(["--out", str(out), "--only", "optimum"])
    return out


def _tree(path):
    def refuse(constant):
        raise AssertionError(f"{constant} is not JSON")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=refuse)


def _assert_png_150_dpi(path):
    png = path.read_bytes()
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    # pHYs chunk (PNG specification, 11.3.5.3): pixels per metre; 150 dpi = 150 / 0.0254.
    start = png.index(b"pHYs") + 4
    assert struct.unpack(">I", png[start : start + 4])[0] == round(150 / 0.0254)


def test_optimum_outputs(optimum_dir):
    assert {path.name for path in optimum_dir.iterdir()} == OPTIMUM_FILES
    tree = _tree(optimum_dir / "optimum.json")
    assert set(tree) == OPTIMUM_KEYS
    assert tree["commit"]
    assert len(tree["config_hash"]) == 64
    assert len(tree["starts"]) == 10
    for point in (*tree["starts"], tree["best"], tree["neo_as_built"], tree["neo_required"]):
        assert set(point) == POINT_KEYS
    assert tree["best"] in tree["starts"]
    assert tree["neo_as_built"]["h_min_m"] is None  # nan is written as null
    assert tree["neo_as_built"]["kkt_residual"] is None
    assert (tree["gate_g4_met"], tree["gate_g4_failures"]) == (True, [])
    ratio = tree["best"]["trip_fuel_kg"] / tree["neo_required"]["trip_fuel_kg"]
    assert tree["gain_vs_neo_required_points"] == pytest.approx(100.0 * (ratio - 1.0), abs=1e-9)
    assert tree["clearance_at_best_m"] == tree["best"]["outputs"]["nacelle_clearance_m"]

    sweep = _tree(optimum_dir / "clearance_sweep.json")
    assert set(sweep) == {"commit", "config_hash", "points", "envelope_checks"}
    assert len(sweep["points"]) == 13
    assert len(sweep["envelope_checks"]) >= 3
    # The clearance is worth what its multiplier says at the first limit where it is active.
    first = next(point for point in sweep["points"] if CLEARANCE in point["active"])
    kg_per_cm = first["sensitivities"][CLEARANCE] / 100.0
    assert tree["clearance_kg_per_cm"] == pytest.approx(kg_per_cm, rel=1e-12)
    percent = 100.0 * kg_per_cm / first["trip_fuel_kg"]
    assert tree["clearance_points_per_cm"] == pytest.approx(percent, rel=1e-12)
    _assert_png_150_dpi(optimum_dir / "clearance_value.png")


@pytest.mark.parametrize(
    ("failures", "verdict"),
    [([], "met"), (["bpr_spread", "fpr_oracle"], "not met (bpr_spread, fpr_oracle)")],
)
def test_gate_verdict(study, tmp_path, monkeypatch, capsys, failures, verdict):
    """The printed verdict and ``gate_g4_met`` follow the failures of the gate."""
    short = study.optimise(
        study.load_knobs(
            REPO_DIR / "config" / "calibration" / "ceo.yaml",
            neo_path=REPO_DIR / "config" / "calibration" / "neo.yaml",
        ),
        n_starts=1,
        reference_dir=REPO_DIR / "config" / "reference",
    )
    monkeypatch.setattr(study, "optimise", lambda *_, **__: short)
    monkeypatch.setattr(study, "clearance_sweep", lambda *_, **__: short.starts)
    monkeypatch.setattr(study, "gate_g4_failures", lambda *_: failures)
    study.main(["--out", str(tmp_path), "--only", "optimum"])
    assert f"Gate G4: {verdict}\n" in capsys.readouterr().out
    tree = _tree(tmp_path / "optimum.json")
    assert (tree["gate_g4_met"], tree["gate_g4_failures"]) == (not failures, failures)
    assert tree["clearance_kg_per_cm"] is None  # never active in this one-point sweep
