"""Study of question 2 (step spec #36)."""

import dataclasses
import importlib.util
import json
import math
import struct
from pathlib import Path

import pytest

pytestmark = pytest.mark.slow  # repeats the whole study (CI job "studies")

REPO_DIR = Path(__file__).resolve().parents[2]
CLEARANCE = "nacelle_clearance_m:lower"
COMMITTED_DIR = REPO_DIR / "results" / "q2_bpr"
JSON_FILES = ("optimum.json", "clearance_sweep.json", "bpr_sweep.json", "sensitivities.json")
# The trip fuel and the plain numbers of a fresh run hold 1e-6. The position of the optimum gets
# 1e-5, the smallest power of ten that passes on Windows (19 Dec 2026, fresh run against the
# committed files). Largest relative differences: ceiling multiplier 1.3e-6 (starts 5 and 8, not
# the best one), second-segment gradient 6.2e-7, nacelle clearance 5.9e-7, bypass ratio 5.1e-7.
# The best start of the committed run (6) agrees at ~3e-8. The fresh run picks start 3, and the two
# `best` blocks agree at 1.4e-8 (multiplier) and 1.1e-8 (bypass ratio).
# See decisions/D-AH-20261219-1406-1-q2-rel-position.md.
REL_VALUE = 1e-6
REL_POSITION = 1e-5
POSITION_KEYS = {"bpr", "thrust_toc_n", "outputs", "sensitivities", "clearance_at_best_m"}
# Residuals and small differences of nearly equal numbers are compared in their own units.
ABS_TOL = {"kkt_residual": 1e-6, "relative_error": 1e-5, "gain_vs_neo_required_points": 1e-5}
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


def test_optimum_outputs(all_dir):
    assert {path.name for path in all_dir.iterdir()} >= OPTIMUM_FILES
    tree = _tree(all_dir / "optimum.json")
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

    sweep = _tree(all_dir / "clearance_sweep.json")
    assert set(sweep) == {"commit", "config_hash", "points", "envelope_checks"}
    assert len(sweep["points"]) == 13
    assert len(sweep["envelope_checks"]) >= 3
    # The clearance is worth what its multiplier says at the first limit where it is active.
    first = next(point for point in sweep["points"] if CLEARANCE in point["active"])
    kg_per_cm = first["sensitivities"][CLEARANCE] / 100.0
    assert tree["clearance_kg_per_cm"] == pytest.approx(kg_per_cm, rel=1e-12)
    percent = 100.0 * kg_per_cm / first["trip_fuel_kg"]
    assert tree["clearance_points_per_cm"] == pytest.approx(percent, rel=1e-12)
    _assert_png_150_dpi(all_dir / "clearance_value.png")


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
    assert {path.name for path in tmp_path.iterdir()} == OPTIMUM_FILES
    assert f"Gate G4: {verdict}\n" in capsys.readouterr().out
    tree = _tree(tmp_path / "optimum.json")
    assert (tree["gate_g4_met"], tree["gate_g4_failures"]) == (not failures, failures)
    assert tree["clearance_kg_per_cm"] is None  # never active in this one-point sweep


@pytest.fixture(scope="session")
def base_run(study):
    """Return a one-start run of the base problem, for the stubs."""
    calibration = REPO_DIR / "config" / "calibration"
    knobs = study.load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml")
    return study.optimise(knobs, n_starts=1, reference_dir=REPO_DIR / "config" / "reference")


@pytest.fixture(scope="session")
def all_dir(study, tmp_path_factory):
    """One default run (every part) for the whole session, in a folder that does not exist yet."""
    out = tmp_path_factory.mktemp("q2_all") / "new" / "folder"
    study.main(["--out", str(out)])
    return out


def test_all_outputs(all_dir):
    """The default writes the six files of study.yaml."""
    assert {path.name for path in all_dir.iterdir()} == {
        *JSON_FILES,
        "clearance_value.png",
        "bpr_trade.png",
    }
    _assert_png_150_dpi(all_dir / "bpr_trade.png")
    optimum = _tree(all_dir / "optimum.json")
    sweeps = _tree(all_dir / "bpr_sweep.json")
    assert set(sweeps) == {"commit", "config_hash", "rubber", "fixed_thrust"}
    for points in (sweeps["rubber"], sweeps["fixed_thrust"]):
        assert [point["bpr"] for point in points] == [round(5.7 + 0.3 * i, 1) for i in range(22)]
        assert all(set(point) == POINT_KEYS for point in points)
        assert all(point["converged"] for point in points)  # premise 3 of the spec
    # P4: the lowest fuel of the grid is within one step (0.3) of the optimum with the BPR free.
    lowest = min(sweeps["rubber"], key=lambda point: point["trip_fuel_kg"])
    assert abs(lowest["bpr"] - optimum["best"]["bpr"]) <= 0.3
    sensitivities = _tree(all_dir / "sensitivities.json")
    assert set(sensitivities) == {"commit", "config_hash", "stage_lengths", "stage1"}
    stages = sensitivities["stage_lengths"]
    assert set(stages) == {"800", "2500"}
    best = optimum["best"]
    # 800 NM < JFK-DEN (1 608 NM) < 2 500 NM at the same payload: the fuel follows the distance.
    fuels_kg = [stages["800"]["trip_fuel_kg"], best["trip_fuel_kg"], stages["2500"]["trip_fuel_kg"]]
    assert fuels_kg == sorted(fuels_kg)
    # Stage 1 has no LEAP TSFC credit (k_tsfc_leap 1 against 0.96): more fuel.
    assert sensitivities["stage1"]["trip_fuel_kg"] > best["trip_fuel_kg"]
    assert all(point["converged"] for point in (*stages.values(), sensitivities["stage1"]))


@pytest.mark.parametrize(
    ("part", "files", "n_starts"),
    [
        ("bpr", {"bpr_sweep.json", "bpr_trade.png"}, [1]),  # one start: only its step is needed
        ("sensitivities", {"sensitivities.json"}, [10, 10, 10]),
    ],
)
def test_single_parts(study, base_run, tmp_path, monkeypatch, capsys, part, files, n_starts):
    """``--only`` runs and writes its part alone (the optimiser and the sweeps are stubbed)."""
    used = []

    def optimise(*_, n_starts=10, **__):
        used.append(n_starts)
        return base_run

    monkeypatch.setattr(study, "optimise", optimise)
    monkeypatch.setattr(study, "bpr_sweep", lambda *_, **__: base_run.starts)
    monkeypatch.setattr(study, "fixed_thrust_sweep", lambda *_, **__: base_run.starts)
    study.main(["--out", str(tmp_path), "--only", part])
    assert {path.name for path in tmp_path.iterdir()} == files
    assert used == n_starts
    assert "Gate G4" not in capsys.readouterr().out


def _differences(expected, actual, path="", key="", rel=REL_VALUE):
    """Paths where two JSON trees differ beyond the tolerance of their key."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected) != set(actual):
            return [f"{path}: keys"]
        return [
            difference
            for name in expected
            for difference in _differences(
                expected[name],
                actual[name],
                f"{path}/{name}",
                name,
                REL_POSITION if name in POSITION_KEYS else rel,
            )
        ]
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: length"]
        pairs = enumerate(zip(expected, actual, strict=True))
        return [d for i, (a, b) in pairs for d in _differences(a, b, f"{path}/{i}", key, rel)]
    if isinstance(expected, float) and isinstance(actual, float):
        absolute = ABS_TOL.get(key)
        tolerance = {"rel_tol": rel} if absolute is None else {"rel_tol": 0, "abs_tol": absolute}
        return [] if math.isclose(expected, actual, **tolerance) else [path]
    return [] if type(expected) is type(actual) and expected == actual else [path]


def test_committed_reproducible(all_dir):
    """The committed files equal a fresh run, the commit apart, and they carry gate G4."""
    for name in JSON_FILES:
        committed, fresh = _tree(COMMITTED_DIR / name), _tree(all_dir / name)
        assert len(committed.pop("commit")) == 40, "the results must come from a clean tree"
        fresh.pop("commit")
        assert _differences(committed, fresh) == [], name
    for name in ("clearance_value.png", "bpr_trade.png"):
        _assert_png_150_dpi(COMMITTED_DIR / name)

    tree = _tree(COMMITTED_DIR / "optimum.json")
    assert (tree["gate_g4_met"], tree["gate_g4_failures"]) == (True, [])

    # Negative controls: a moved fuel, BPR, residual, label and key are all seen.
    def moved(key, value):
        return _differences(tree, {**tree, "best": {**tree["best"], key: value}})

    best = tree["best"]
    assert moved("trip_fuel_kg", best["trip_fuel_kg"] * (1.0 + 1e-5)) == ["/best/trip_fuel_kg"]
    assert moved("bpr", best["bpr"] * (1.0 + 1e-4)) == ["/best/bpr"]
    assert moved("kkt_residual", 1e-4) == ["/best/kkt_residual"]
    assert moved("active", ["bpr:ub"]) == ["/best/active/0"]
    assert _differences(tree, {**tree, "config_hash": "0" * 64}) == ["/config_hash"]
    assert _differences(tree, {**tree, "extra": 1.0}) == [": keys"]


def test_unconverged_sweep_point(study, base_run):
    """Review R1: the clearance value skips a sweep point that did not converge."""
    bad, good = (
        dataclasses.replace(
            base_run.best, h_min_m=h_min_m, converged=ok, sensitivities={CLEARANCE: kg_per_m}
        )
        for h_min_m, ok, kg_per_m in ((0.51, False, 9999.0), (0.52, True, 1500.0))
    )
    assert study.clearance_value([bad, good])["clearance_kg_per_cm"] == pytest.approx(15.0)
    assert study.clearance_value([bad])["clearance_kg_per_cm"] is None
