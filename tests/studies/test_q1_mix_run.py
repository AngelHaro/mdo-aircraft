"""Study of question 1 on the stage-length mix (step spec #106)."""

import copy
import importlib.util
import json
import math
import struct
from pathlib import Path

import pytest

pytestmark = pytest.mark.slow  # repeats the whole study (CI job "studies")

REPO_DIR = Path(__file__).resolve().parents[2]
COMMITTED = REPO_DIR / "results" / "q1_mission_mix" / "decomposition_mix.json"
REL_PLATFORM = 1e-6  # Windows and Linux differ in the last digits; the MDA tolerance is 1e-8
ABS_POINTS = 1e-5  # small differences of trip fuels converged to 1e-8, in points
KEYS = {
    "commit",
    "config_hash",
    "knobs",
    "mix",
    "by_mission",
    "trip_fuel_kg",
    "total_points",
    "shapley_points",
    "nacelle_proportions_points",
    "closure_error_points",
    "jfk_den_total_points",
}
MISSION_KEYS = {
    "name",
    "range_nm",
    "weight",
    "total_points",
    "shapley_points",
    "nacelle_proportions_points",
    "trip_fuel_kg",
}


@pytest.fixture(scope="session")
def out_dir(tmp_path_factory):
    """One run of the study for the whole session (studies is not a package)."""
    path = REPO_DIR / "studies" / "q1_mission_mix" / "run.py"
    spec = importlib.util.spec_from_file_location("q1_mission_mix_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    out = tmp_path_factory.mktemp("q1_mix") / "new" / "folder"
    module.main(["--out", str(out)])
    return out


def _tree(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_outputs(out_dir):
    """The run writes the two files, with the keys of the spec."""
    assert {path.name for path in out_dir.iterdir()} == {
        "decomposition_mix.json",
        "decomposition_mix.png",
    }
    tree = _tree(out_dir / "decomposition_mix.json")
    assert set(tree) == KEYS
    assert tree["commit"]
    assert len(tree["config_hash"]) == 64
    assert tree["knobs"]["k_tsfc_leap"] < 1.0  # stage 2 (#97)
    assert len(tree["trip_fuel_kg"]) == 11
    assert abs(tree["closure_error_points"]) <= 1e-9  # gate: round-off only

    missions = tree["by_mission"]
    assert all(set(mission) == MISSION_KEYS for mission in missions)
    assert [mission["name"] for mission in missions] == [m["name"] for m in tree["mix"]["missions"]]
    assert sum(mission["weight"] for mission in missions) == pytest.approx(1.0, abs=1e-12)
    for name in ("ceo", "neo"):  # the weighted table is the mean over the departures
        mean_kg = sum(mission["weight"] * mission["trip_fuel_kg"][name] for mission in missions)
        assert tree["trip_fuel_kg"][name] == pytest.approx(mean_kg, rel=1e-12)
    stage2 = REPO_DIR / "results" / "q1_validation" / "decomposition_stage2.json"
    assert tree["jfk_den_total_points"] == _tree(stage2)["total_points"]  # copied, not computed

    png = (out_dir / "decomposition_mix.png").read_bytes()
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    start = png.index(b"pHYs") + 4  # pixels per metre (PNG specification, 11.3.5.3): 150 dpi
    assert struct.unpack(">I", png[start : start + 4])[0] == round(150 / 0.0254)


def _differences(expected, actual, path="", points=False):
    """Paths where two JSON trees differ: ``*_points`` in points, other floats relative."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected) != set(actual):
            return [f"{path}: keys"]
        return [
            d
            for k in expected
            for d in _differences(
                expected[k], actual[k], f"{path}/{k}", points or k.endswith("_points")
            )
        ]
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: length"]
        pairs = enumerate(zip(expected, actual, strict=True))
        return [d for i, (a, b) in pairs for d in _differences(a, b, f"{path}/{i}", points)]
    if isinstance(expected, float) and isinstance(actual, float):
        tolerance = {"rel_tol": 0.0, "abs_tol": ABS_POINTS} if points else {"rel_tol": REL_PLATFORM}
        return [] if math.isclose(expected, actual, **tolerance) else [path]
    return [] if type(expected) is type(actual) and expected == actual else [path]


def test_committed_reproducible(out_dir):
    """The committed file equals a fresh run, the commit apart."""
    committed, fresh = _tree(COMMITTED), _tree(out_dir / "decomposition_mix.json")
    assert len(committed.pop("commit")) == 40, "the results must come from a clean tree"
    fresh.pop("commit")
    assert _differences(committed, fresh) == []

    def altered(change):
        tree = copy.deepcopy(fresh)
        change(tree)
        return _differences(committed, tree)

    # Negative controls: each change is reported, and only it.
    def move_total(tree):
        tree["total_points"] += 1e-4

    def move_shapley(tree):
        tree["by_mission"][2]["shapley_points"]["nacelle_drag"] -= 1e-4

    def move_fuel(tree):
        tree["trip_fuel_kg"]["neo"] *= 1.0 + 1e-5

    def add_key(tree):
        tree["extra"] = 1.0

    def drop_mission(tree):
        tree["by_mission"].pop()

    assert altered(move_total) == ["/total_points"]
    assert altered(move_shapley) == ["/by_mission/2/shapley_points/nacelle_drag"]
    assert altered(move_fuel) == ["/trip_fuel_kg/neo"]
    assert altered(add_key) == [": keys"]
    assert altered(drop_mission) == ["/by_mission: length"]


def test_prototype_values(out_dir):
    """Design-session prototype (step spec #106, Validation), printed to 4 decimals of a point."""
    tree = _tree(out_dir / "decomposition_mix.json")
    by_mission = {mission["name"]: mission["total_points"] for mission in tree["by_mission"]}
    assert by_mission == pytest.approx(
        {
            "0-600": -12.9004,
            "600-900": -14.4115,
            "900-1400": -15.0906,
            "1400-1500": -15.5083,
            "1500+": -16.4163,
        },
        abs=1e-4,
    )
    assert tree["by_mission"][-1]["range_nm"] == pytest.approx(2397.0, rel=1e-12)
    assert tree["total_points"] == pytest.approx(-14.5619, abs=1e-4)
    assert tree["shapley_points"] == pytest.approx(
        {"tsfc": -16.9803, "nacelle_drag": 0.7700, "propulsion_weight": 1.2573}, abs=1e-4
    )
    # Derived from four rounded values, hence the wider tolerance.
    assert tree["nacelle_proportions_points"] == pytest.approx(0.3911, abs=3e-4)
    assert tree["trip_fuel_kg"]["ceo"] == pytest.approx(3868.680, rel=1e-6)
    assert tree["trip_fuel_kg"]["neo"] == pytest.approx(3305.326, rel=1e-6)
