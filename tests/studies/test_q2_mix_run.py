"""Study of question 2 on the stage-length mix (step spec #105).

The pattern is that of ``test_q2_run.py``: one unstubbed run of the study per session.
"""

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
CEILING = "thrust_ceiling_ratio_requirement:lower"
TOFL = "takeoff_field_length_m:upper"
COMMITTED_DIR = REPO_DIR / "results" / "q2_mission_mix"
JSON_FILES = ("optimum.json", "clearance_sweep.json", "bpr_sweep.json", "sensitivities.json")
# The trip fuel and the plain numbers of a fresh run hold the 1e-6 of step spec #105. The position
# of the optimum gets 1e-5, the smallest power of ten that passes on Linux, as in test_q2_run.py
# (answers to the blocks of #104 and #105). Linux run of 20 Dec 2026 against the committed
# (Windows) files: only `sensitivities.json`, case `ceiling_all_missions` (one active row, KKT
# residual 2e-8 to 6e-8), differs at 1e-6: ceiling multiplier 1.6e-6, nacelle clearance 1.3e-6,
# second-segment gradient 1.2e-6, bypass ratio 1.1e-6. The optimum, both sweeps and the other three
# cases agree at 1e-6. See decisions/D-AH-20261220-2135-1-q2-mix-rel-position.md.
REL_VALUE = 1e-6
REL_POSITION = 1e-5
POSITION_KEYS = {"bpr", "thrust_toc_n", "outputs", "sensitivities", "clearance_at_best_m"}
# Residuals and small differences of nearly equal numbers are compared in their own units.
ABS_TOL = {"kkt_residual": 1e-6, "relative_error": 1e-5, "gain_vs_neo_required_points": 1e-5}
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


def test_all_outputs(all_dir):
    """The default writes the five files of study.yaml."""
    assert {path.name for path in all_dir.iterdir()} == {*JSON_FILES, "bpr_trade.png"}
    _assert_png_150_dpi(all_dir / "bpr_trade.png")
    best = _tree(all_dir / "optimum.json")["best"]
    sweep = _tree(all_dir / "bpr_sweep.json")
    assert set(sweep) == {"commit", "config_hash", "rubber"}
    rubber = sweep["rubber"]
    assert [point["bpr"] for point in rubber] == [9.0 + 0.25 * i for i in range(17)]
    assert all(set(point) == POINT_KEYS and point["converged"] for point in rubber)
    # The optimum with the BPR free is no worse than the grid, whose lowest point is beside it.
    lowest = min(rubber, key=lambda point: point["trip_fuel_kg"])
    assert best["trip_fuel_kg"] <= lowest["trip_fuel_kg"] * (1.0 + 1e-9)
    assert abs(lowest["bpr"] - best["bpr"]) <= 0.25

    cases = _tree(all_dir / "sensitivities.json")
    assert set(cases) - {"commit", "config_hash"} == {
        "tail_1750",
        "tail_3000",
        "ceiling_all_missions",
        "ceiling_up_to_1400",
    }
    points = {name: cases[name] for name in cases if name not in ("commit", "config_hash")}
    assert all(set(point) == POINT_KEYS and point["converged"] for point in points.values())
    fuel_kg = {name: point["trip_fuel_kg"] for name, point in points.items()}
    # 7 % of the departures fly 1 750, 2 397 (base) or 3 000 NM: the fuel follows the distance.
    assert fuel_kg["tail_1750"] < best["trip_fuel_kg"] < fuel_kg["tail_3000"]
    # A ceiling asked of longer flights is a tighter limit: it cannot lower the optimum fuel.
    assert fuel_kg["ceiling_up_to_1400"] < best["trip_fuel_kg"] < fuel_kg["ceiling_all_missions"]


@pytest.mark.parametrize(
    ("part", "files", "n_starts"),
    [
        ("bpr", {"bpr_sweep.json", "bpr_trade.png"}, [1]),  # one start: only its step is needed
        ("sensitivities", {"sensitivities.json"}, [10, 10, 10, 10]),
    ],
)
def test_single_parts(study, base_run, tmp_path, monkeypatch, capsys, part, files, n_starts):
    """``--only`` runs and writes its part alone (the optimiser and the sweep are stubbed)."""
    used = []

    def optimise(*_, n_starts, **__):
        used.append(n_starts)
        return base_run

    monkeypatch.setattr(study, "optimise_mix", optimise)
    monkeypatch.setattr(study, "bpr_sweep_mix", lambda *_, **__: base_run.starts)
    study.main(["--out", str(tmp_path), "--only", part])
    assert {path.name for path in tmp_path.iterdir()} == files
    assert used == n_starts
    assert "Gate G4" not in capsys.readouterr().out


def _assert_png_150_dpi(path):
    png = path.read_bytes()
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    # pHYs chunk (PNG specification, 11.3.5.3): pixels per metre; 150 dpi = 150 / 0.0254.
    start = png.index(b"pHYs") + 4
    assert struct.unpack(">I", png[start : start + 4])[0] == round(150 / 0.0254)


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
    _assert_png_150_dpi(COMMITTED_DIR / "bpr_trade.png")

    tree = _tree(COMMITTED_DIR / "optimum.json")
    assert (tree["gate_g4_met"], tree["gate_g4_failures"]) == (True, [])

    # Negative controls: a moved fuel, BPR, residual, label, hash and key are all seen.
    def moved(key, value):
        return _differences(tree, {**tree, "best": {**tree["best"], key: value}})

    best = tree["best"]
    assert moved("trip_fuel_kg", best["trip_fuel_kg"] * (1.0 + 1e-5)) == ["/best/trip_fuel_kg"]
    assert moved("bpr", best["bpr"] * (1.0 + 1e-4)) == ["/best/bpr"]
    assert moved("kkt_residual", 1e-4) == ["/best/kkt_residual"]
    assert moved("active", ["bpr:ub", CEILING]) == ["/best/active/0"]
    assert _differences(tree, {**tree, "config_hash": "0" * 64}) == ["/config_hash"]
    assert _differences(tree, {**tree, "extra": 1.0}) == [": keys"]


def test_prototype_values():
    """The design-session prototype (spec #105 *Validation*), an independent implementation."""
    optimum = _tree(COMMITTED_DIR / "optimum.json")
    cases = _tree(COMMITTED_DIR / "sensitivities.json")
    leap_n = optimum["neo_as_built"]["thrust_toc_n"]
    best = optimum["best"]
    for point, bpr, bpr_tol, thrust, thrust_tol, fuel_kg, fuel_rel, active in (
        (best, 10.9321, 0.005, 1.00194, 5e-4, 3306.38, 5e-4, {TOFL, CEILING}),
        (cases["ceiling_up_to_1400"], 11.106, 0.01, 0.99699, 5e-4, 3303.73, 5e-4, {TOFL, CEILING}),
        (cases["ceiling_all_missions"], 10.2297, 0.02, 1.0595, 2e-3, 3334.96, 1e-3, {CEILING}),
    ):
        assert point["bpr"] == pytest.approx(bpr, abs=bpr_tol)
        assert point["thrust_toc_n"] / leap_n == pytest.approx(thrust, abs=thrust_tol)
        assert point["trip_fuel_kg"] == pytest.approx(fuel_kg, rel=fuel_rel)
        assert set(point["active"]) == active
    assert best["outputs"]["fpr_cruise"] == pytest.approx(1.5601, abs=0.002)
    assert best["outputs"]["design_range_tow_ratio"] == pytest.approx(0.981, abs=0.002)
    assert optimum["clearance_at_best_m"] == pytest.approx(0.4987, abs=0.001)
    assert optimum["tail_ceiling_ratio"] == pytest.approx(0.9482, abs=0.002)
    assert optimum["bpr_validity_limit_active"] is False
