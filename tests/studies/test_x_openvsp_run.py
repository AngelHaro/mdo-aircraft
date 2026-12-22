"""Study of the 3D model (step spec #143). CI has no OpenVSP: it reads the committed file."""

import copy
import importlib.util
import json
import math
import os
import re
import struct
from pathlib import Path

import pytest
import yaml

from mdo.aircraft.model3d import PARTS
from mdo.common.data import load
from mdo.common.provenance import config_hash

REPO_DIR = Path(__file__).resolve().parents[2]
COMMITTED = REPO_DIR / "results" / "x_openvsp" / "models.json"
FIGURES = ("aircraft.png", "wing_change.png")
AIRCRAFT = ("ceo", "neo", "remodelled")
BOX_TOL_M = 2e-3  # Validation of the spec
AREA_TOL_M2 = 1e-4
FRESH_TOL_M = 1e-6  # P4: committed against a fresh run


def _tree(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def study():
    """``run.py`` as a module (studies is not a package)."""
    path = REPO_DIR / "studies" / "x_openvsp" / "run.py"
    spec = importlib.util.spec_from_file_location("x_openvsp_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def geometry():
    return _tree(REPO_DIR / "results" / "x_geometry" / "geometry.json")["aircraft"]


def test_keys(study):
    """The keys of the spec, the inputs of today and figures 7.2 in wide at 300 dpi."""
    tree = _tree(COMMITTED)
    assert set(tree) == {"commit", "config_hash", "openvsp_version", "aircraft"}
    assert re.fullmatch("[0-9a-f]{40}", tree["commit"]), "the results must come from a clean tree"
    assert "3.57.1" in tree["openvsp_version"]
    files = study.input_files(yaml.safe_load(study.STUDY_FILE.read_text(encoding="utf-8")))
    names = {path.relative_to(REPO_DIR).as_posix() for path in files}
    assert {
        "config/geometry/a320_drawing.yaml",
        "config/model3d/a320_3d.yaml",
        "config/question3/a320_balance.yaml",
        "config/reference/a320_design_data.yaml",
        "results/x_geometry/geometry.json",
    } <= names
    assert tree["config_hash"] == config_hash(files, REPO_DIR), "an input changed: run it again"

    assert set(tree["aircraft"]) == {*AIRCRAFT, "magnified_5"}
    for values in tree["aircraft"].values():
        assert set(values) == {"boxes_m", "wing_area_m2", "wing_span_m", "triangles"}
        assert set(values["boxes_m"]) == set(values["triangles"]) == set(PARTS)
        assert all(len(box) == 6 for box in values["boxes_m"].values())
        assert all(type(n) is int and n > 0 for n in values["triangles"].values())
    spans_m = [tree["aircraft"][name]["wing_span_m"] for name in (*AIRCRAFT, "magnified_5")]
    assert spans_m == pytest.approx((33.91, 33.91, 34.11, 34.91), abs=1e-4)

    for name in FIGURES:
        png = (COMMITTED.parent / name).read_bytes()
        assert struct.unpack(">I", png[16:20]) == (2160,)  # width in IHDR
        start = png.index(b"pHYs") + 4  # pixels per metre (PNG specification, 11.3.5.3)
        assert struct.unpack(">II", png[start : start + 8]) == (round(300 / 0.0254),) * 2


def _wing_box_m(aircraft):
    """Box of a wing by hand: its stations, the extremes of the NASA table and the dihedral.

    The box reaches the leading edge of the root and the trailing edge of the tip; the lowest point
    is under the root and the highest over the tip, whose section leans outwards with the dihedral.
    """
    wing, (side, _, tip) = aircraft["wing"], aircraft["section_thickness"]
    airfoil = load(REPO_DIR / "config" / "geometry" / "a320_drawing.yaml").airfoil
    up, down = max(airfoil.upper_nd) / 0.12, -min(airfoil.lower_nd) / 0.12
    dihedral, half_span_m = math.radians(5.0), wing["y_m"][-1]
    root_m, tip_m = wing["chord_m"][0] * side, wing["chord_m"][-1] * tip  # thicknesses
    return (
        wing["leading_edge_x_m"][0],
        wing["leading_edge_x_m"][-1] + wing["chord_m"][-1],
        0.0,
        half_span_m + down * tip_m * math.sin(dihedral),
        -0.78 - down * root_m,
        -0.78 + math.tan(dihedral) * (half_span_m - 1.975) + up * tip_m * math.cos(dihedral),
    )


def test_committed_against_geometry(geometry):
    """The wings that OpenVSP built are those of geometry.json; two altered cases are refused."""
    models = _tree(COMMITTED)["aircraft"]

    def agrees(box_m, name):
        return box_m == pytest.approx(_wing_box_m(geometry[name]), abs=BOX_TOL_M)

    for name in AIRCRAFT:
        assert agrees(models[name]["boxes_m"]["wing"], name), name
        assert models[name]["wing_span_m"] == pytest.approx(
            geometry[name]["wing"]["span_m"], abs=1e-4
        )
    # Negative controls: each side of the box 0.01 m off, and the other wing.
    for side in range(6):
        moved = list(models["neo"]["boxes_m"]["wing"])
        moved[side] += 0.01
        assert not agrees(moved, "neo"), side
    assert not agrees(models["neo"]["boxes_m"]["wing"], "remodelled")


def test_true_area(geometry):
    """True area, analytic: S + (S - 2 c_side r)(1/cos 5 deg - 1), the dihedral outside only."""
    models = _tree(COMMITTED)["aircraft"]
    for name in AIRCRAFT:
        wing, built_m2 = geometry[name]["wing"], models[name]["wing_area_m2"]
        outside_m2 = wing["area_m2"] - 2.0 * wing["chord_m"][1] * 1.975
        expected_m2 = wing["area_m2"] + outside_m2 * (1.0 / math.cos(math.radians(5.0)) - 1.0)
        assert built_m2 == pytest.approx(expected_m2, abs=AREA_TOL_M2), name
        # Negative control: the area without the dihedral.
        assert built_m2 != pytest.approx(wing["area_m2"], abs=AREA_TOL_M2), name


def test_no_openvsp_exits(study, monkeypatch, tmp_path, capsys):
    """Without OpenVSP: exit code 2, the name of the variable, and nothing written."""
    monkeypatch.delenv("OPENVSP_DIR", raising=False)
    out = tmp_path / "out"
    for arguments in ([], ["--openvsp", str(tmp_path)]):
        with pytest.raises(SystemExit) as caught:
            study.main([*arguments, "--out", str(out)])
        assert caught.value.code == 2
        assert "OPENVSP_DIR" in capsys.readouterr().err
    assert not out.exists()


def test_page_figures():
    """Page 2.4 shows the two committed figures."""
    page = REPO_DIR / "docs" / "knowledge" / "spec" / "2.4-geometry.md"
    links = re.findall(r"!\[[^\]]+\]\(([^)]+)\)", page.read_text(encoding="utf-8"))
    shown = [(page.parent / link).resolve() for link in links]
    own = [path for path in shown if path.parent == COMMITTED.parent]
    assert own == [COMMITTED.parent / name for name in FIGURES]
    assert all(path.is_file() for path in own)


def _differences(expected, actual, path=""):
    """Paths where two JSON trees differ: numbers by over 1e-6 (m, m2), the rest at all."""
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
        return [] if math.isclose(expected, actual, rel_tol=0.0, abs_tol=FRESH_TOL_M) else [path]
    return [] if type(expected) is type(actual) and expected == actual else [path]


@pytest.mark.slow
@pytest.mark.skipif(not os.environ.get("OPENVSP_DIR"), reason="OPENVSP_DIR is not set")
def test_committed_reproducible(study, tmp_path):
    """The committed file equals a fresh run, the commit apart; altered trees are refused."""
    out = tmp_path / "new" / "folder"
    study.main(["--out", str(out)])
    assert {path.name for path in out.iterdir()} == {"models.json", "raw", *FIGURES}
    files = {path.name for path in (out / "raw").iterdir() if path.suffix in (".vsp3", ".step")}
    assert files == {f"{name}{suffix}" for name in AIRCRAFT for suffix in (".vsp3", ".step")}

    committed, fresh = _tree(COMMITTED), _tree(out / "models.json")
    committed.pop("commit")
    fresh.pop("commit")
    assert _differences(committed, fresh) == []

    # Negative controls: each change is reported, and only it.
    moved, missing = copy.deepcopy(committed), copy.deepcopy(committed)
    moved["aircraft"]["neo"]["boxes_m"]["fin"][4] += 1e-5
    missing["aircraft"]["ceo"].pop("wing_span_m")
    assert _differences(committed, moved) == ["/aircraft/neo/boxes_m/fin/4"]
    assert _differences(committed, missing) == ["/aircraft/ceo: keys"]
