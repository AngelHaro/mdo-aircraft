"""Study of question 2 on the stage-length mix (step spec #105).

The pattern is that of ``test_q2_run.py``: one unstubbed run of the study per session.
"""

import dataclasses
import importlib.util
import json
from pathlib import Path

import pytest

REPO_DIR = Path(__file__).resolve().parents[2]
CLEARANCE = "nacelle_clearance_m:lower"
CEILING = "thrust_ceiling_ratio_requirement:lower"
TOFL = "takeoff_field_length_m:upper"
OPTIMUM_FILES = {"optimum.json", "clearance_sweep.json"}
OPTIMUM_KEYS = {
    "commit",
    "config_hash",
    "knobs",
    "mix",
    "takeoff_field_length_limit_m",
    "h_min_m",
    "bpr_bounds",
    "fd_step",
    "starts",
    "best",
    "neo_as_built",
    "neo_required",
    "gain_vs_neo_required_points",
    "tail_ceiling_ratio",
    "bpr_validity_limit_active",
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
    """Return the module of studies/q2_mission_mix/run.py (studies is not a package)."""
    path = REPO_DIR / "studies" / "q2_mission_mix" / "run.py"
    spec = importlib.util.spec_from_file_location("q2_mission_mix_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def all_dir(study, tmp_path_factory):
    """One default run (every part) for the whole session, in a folder that does not exist yet."""
    out = tmp_path_factory.mktemp("q2_mix_all") / "new" / "folder"
    study.main(["--out", str(out)])
    return out


@pytest.fixture(scope="session")
def base_run(study):
    """Return a one-start run of the base problem, for the stubs."""
    calibration = REPO_DIR / "config" / "calibration"
    reference_dir = REPO_DIR / "config" / "reference"
    return study.optimise_mix(
        study.load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml"),
        study.load_mission_mix(reference_dir),
        n_starts=1,
        reference_dir=reference_dir,
    )


def _tree(path):
    def refuse(constant):
        raise AssertionError(f"{constant} is not JSON")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=refuse)


def test_optimum_outputs(all_dir):
    tree = _tree(all_dir / "optimum.json")
    assert set(tree) == OPTIMUM_KEYS
    assert tree["commit"]
    assert len(tree["config_hash"]) == 64
    assert len(tree["starts"]) == 10
    for point in (*tree["starts"], tree["best"], tree["neo_as_built"], tree["neo_required"]):
        assert set(point) == POINT_KEYS
    best = tree["best"]
    assert best in tree["starts"]
    assert tree["neo_as_built"]["h_min_m"] is None  # nan is written as null
    assert (tree["gate_g4_met"], tree["gate_g4_failures"]) == (True, [])
    assert tree["bpr_bounds"] == [5.7, 15.0]
    assert [mission["weight"] for mission in tree["mix"]["missions"]] == pytest.approx(
        [0.59, 0.20, 0.13, 0.01, 0.07], rel=1e-12
    )
    assert tree["mix"]["design_range_m"] == pytest.approx(4_537_400.0, rel=1e-12)
    ratio = best["trip_fuel_kg"] / tree["neo_required"]["trip_fuel_kg"]
    assert tree["gain_vs_neo_required_points"] == pytest.approx(100.0 * (ratio - 1.0), abs=1e-9)
    assert tree["clearance_at_best_m"] == best["outputs"]["nacelle_clearance_m"]
    assert tree["tail_ceiling_ratio"] == best["outputs"]["thrust_ceiling_ratio_missions[4]"]
    assert tree["bpr_validity_limit_active"] is ("bpr:ub" in best["active"])

    sweep = _tree(all_dir / "clearance_sweep.json")
    assert set(sweep) == {"commit", "config_hash", "points", "envelope_checks"}
    assert [point["h_min_m"] for point in sweep["points"]] == pytest.approx(
        [0.44 + 0.01 * i for i in range(13)], abs=1e-12
    )
    assert len(sweep["envelope_checks"]) >= 3
    # The clearance is worth what its multiplier says at the first limit where it is active.
    first = next(point for point in sweep["points"] if CLEARANCE in point["active"])
    kg_per_cm = first["sensitivities"][CLEARANCE] / 100.0
    assert tree["clearance_kg_per_cm"] == pytest.approx(kg_per_cm, rel=1e-12)
    percent = 100.0 * kg_per_cm / first["trip_fuel_kg"]
    assert tree["clearance_points_per_cm"] == pytest.approx(percent, rel=1e-12)


@pytest.mark.parametrize(
    ("failures", "verdict"),
    [([], "met"), (["bpr_spread", "fpr_oracle"], "not met (bpr_spread, fpr_oracle)")],
)
def test_gate_verdict(study, base_run, tmp_path, monkeypatch, capsys, failures, verdict):
    """The printed verdict and ``gate_g4_met`` follow the failures of the gate."""
    used = []

    def optimise(*_, n_starts, **__):
        used.append(n_starts)
        return base_run

    monkeypatch.setattr(study, "optimise_mix", optimise)
    monkeypatch.setattr(study, "clearance_sweep_mix", lambda *_, **__: base_run.starts)
    monkeypatch.setattr(study, "gate_g4_failures", lambda *_: failures)
    study.main(["--out", str(tmp_path), "--only", "optimum", "--n-starts", "2"])
    assert used == [2]
    assert {path.name for path in tmp_path.iterdir()} == OPTIMUM_FILES
    assert f"Gate G4: {verdict}\n" in capsys.readouterr().out
    tree = _tree(tmp_path / "optimum.json")
    assert (tree["gate_g4_met"], tree["gate_g4_failures"]) == (not failures, failures)
    assert tree["clearance_kg_per_cm"] is None  # never active in this one-point sweep


def test_no_starts_is_refused(study, tmp_path, capsys):
    with pytest.raises(SystemExit):
        study.main(["--out", str(tmp_path), "--n-starts", "0"])
    assert "--n-starts must be at least 1" in capsys.readouterr().err


def test_unconverged_sweep_point(study, base_run):
    """The clearance value skips a sweep point that did not converge."""
    bad, good = (
        dataclasses.replace(
            base_run.best, h_min_m=h_min_m, converged=ok, sensitivities={CLEARANCE: kg_per_m}
        )
        for h_min_m, ok, kg_per_m in ((0.51, False, 9999.0), (0.52, True, 1500.0))
    )
    assert study.clearance_value([bad, good])["clearance_kg_per_cm"] == pytest.approx(15.0)
    assert study.clearance_value([bad])["clearance_kg_per_cm"] is None


def test_sizing_limit(study, base_run):
    """The largest multiplier, not the largest sensitivity, names the limit of the figure.

    TOFL 0.5 kg/m x ref 2000 m = 1000 kg beats a ceiling of 900 kg per unit ratio x ref 1.
    """
    point = dataclasses.replace(base_run.best, sensitivities={TOFL: -0.5, CEILING: 900.0})
    assert study.sizing_limit(point) == TOFL
    assert study.sizing_limit(dataclasses.replace(point, sensitivities={})) is None
