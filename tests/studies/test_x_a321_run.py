"""Study of the A321 cross-check (step spec #46). Not marked slow: the study takes seconds."""

import copy
import importlib.util
import json
import math
import struct
from pathlib import Path

import pytest

REPO_DIR = Path(__file__).resolve().parents[2]
COMMITTED = REPO_DIR / "results" / "x_a321" / "cross_check.json"
REL_PLATFORM = 1e-6  # Windows and Linux differ in the last digits; the MDA tolerance is 1e-8
ABS_ERROR = 1e-6  # the errors are ratios minus 1: the same tolerance on the ratio
KEYS = {
    "commit",
    "config_hash",
    "knobs",
    "sharklet_ratio",
    "points",
    "baseline",
    "extended_wing",
}
CHECK_KEYS = {
    "wing_area_m2",
    "charts",
    "charts_fl350",
    "rms_error",
    "rms_error_fl350",
    "lido",
    "lido_ratio_error",
    "lido_difference_error",
}
POINT_KEYS = {
    "flight_level_fl",
    "range_nm",
    "error",
    "cl_cruise",
    "lift_to_drag",
    "buffet_margin_ratio",
    "thrust_ceiling_ratio",
}
ROUTE_KEYS = {"flight_level_fl", "trip_fuel_kg", "block_fuel_lido_kg", "buffet_margin_ratio"}
ROUTES = {"JFK-ORD", "JFK-MCI", "JFK-DEN", "JFK-LAX"}


@pytest.fixture(scope="module")
def out_dir(tmp_path_factory):
    """One run of the study for the whole module (studies is not a package)."""
    path = REPO_DIR / "studies" / "x_a321" / "run.py"
    spec = importlib.util.spec_from_file_location("x_a321_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    out = tmp_path_factory.mktemp("x_a321") / "new" / "folder"
    module.main(["--out", str(out)])
    return out


def _tree(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_outputs(out_dir):
    """The run writes the two files, with the keys of the spec."""
    assert {path.name for path in out_dir.iterdir()} == {"cross_check.json", "payload_range.png"}
    tree = _tree(out_dir / "cross_check.json")
    assert set(tree) == KEYS
    assert tree["commit"]
    assert len(tree["config_hash"]) == 64
    assert tree["sharklet_ratio"] == pytest.approx(1.04648, abs=5e-6)  # step spec #46, Interfaces
    assert tree["knobs"]["k_tsfc_leap"] < 1.0  # stage 2 (#97)
    assert len(tree["points"]) == 9
    for point in tree["points"].values():
        assert set(point) == {"tow_kg", "zfw_kg", "payload_kg", "airbus_range_nm"}
    for name, area_m2 in (("baseline", 122.4), ("extended_wing", 128.0)):
        check = tree[name]
        assert set(check) == CHECK_KEYS
        assert check["wing_area_m2"] == area_m2
        for charts in (check["charts"], check["charts_fl350"]):
            assert set(charts) == set(tree["points"])
            for key, result in charts.items():
                assert set(result) == POINT_KEYS
                airbus_nm = tree["points"][key]["airbus_range_nm"]
                error = result["range_nm"] / airbus_nm - 1.0  # units of both ranges agree
                assert result["error"] == pytest.approx(error, abs=1e-12)
        assert {r["flight_level_fl"] for r in check["charts_fl350"].values()} == {350}
        for variant in ("ceo", "neo"):
            assert set(check["lido"][variant]) == ROUTES
            assert all(set(route) == ROUTE_KEYS for route in check["lido"][variant].values())
            assert set(check["lido_difference_error"][variant]) == ROUTES - {"JFK-ORD"}
        assert set(check["lido_ratio_error"]) == ROUTES

    png = (out_dir / "payload_range.png").read_bytes()
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    start = png.index(b"pHYs") + 4  # pixels per metre (PNG specification, 11.3.5.3): 150 dpi
    assert struct.unpack(">I", png[start : start + 4])[0] == round(150 / 0.0254)


def _differences(expected, actual, path="", error=False):
    """Paths where two JSON trees differ: ``*error*`` keys absolute, other floats relative."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected) != set(actual):
            return [f"{path}: keys"]
        return [
            d
            for k in expected
            for d in _differences(expected[k], actual[k], f"{path}/{k}", error or "error" in k)
        ]
    if isinstance(expected, float) and isinstance(actual, float):
        tolerance = {"rel_tol": 0.0, "abs_tol": ABS_ERROR} if error else {"rel_tol": REL_PLATFORM}
        return [] if math.isclose(expected, actual, **tolerance) else [path]
    return [] if type(expected) is type(actual) and expected == actual else [path]


def test_committed_reproducible(out_dir):
    """The committed file equals a fresh run, the commit apart."""
    committed, fresh = _tree(COMMITTED), _tree(out_dir / "cross_check.json")
    assert len(committed.pop("commit")) == 40, "the results must come from a clean tree"
    fresh.pop("commit")
    assert _differences(committed, fresh) == []

    def altered(change):
        tree = copy.deepcopy(fresh)
        change(tree)
        return _differences(committed, tree)

    # Negative controls: each change is reported, and only it.
    def move_range(tree):
        tree["baseline"]["charts"]["neo_89_A"]["range_nm"] *= 1.0 + 1e-5

    def move_error(tree):
        tree["extended_wing"]["charts_fl350"]["ceo_89_B"]["error"] += 1e-5

    def move_ratio_error(tree):
        tree["baseline"]["lido_ratio_error"]["JFK-LAX"] -= 1e-5

    def move_level(tree):
        tree["baseline"]["lido"]["ceo"]["JFK-DEN"]["flight_level_fl"] = 350

    def drop_point(tree):
        tree["baseline"]["charts"].pop("ceo_93.5_C")

    def add_key(tree):
        tree["extra"] = 1.0

    assert altered(move_range) == ["/baseline/charts/neo_89_A/range_nm"]
    assert altered(move_error) == ["/extended_wing/charts_fl350/ceo_89_B/error"]
    assert altered(move_ratio_error) == ["/baseline/lido_ratio_error/JFK-LAX"]
    assert altered(move_level) == ["/baseline/lido/ceo/JFK-DEN/flight_level_fl"]
    assert altered(drop_point) == ["/baseline/charts: keys"]
    assert altered(add_key) == [": keys"]
