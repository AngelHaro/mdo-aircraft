"""Study of the 3D model. CI has no OpenVSP: it reads the committed file."""

import copy
import importlib.util
import json
import math
import os
import re
import struct
from pathlib import Path

import numpy
import pytest
import yaml

from mdo.aircraft.model3d import PARTS
from mdo.aircraft.openvsp_export import Model, OpenVSPError
from mdo.common.data import load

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
    """The keys of the spec, the input files and figures 7.2 in wide at 300 dpi."""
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
    # The hash is that of the inputs of the run. The values are compared with today's geometry in
    # test_committed_against_geometry, so a change of a comment does not ask for OpenVSP.
    assert re.fullmatch("[0-9a-f]{64}", tree["config_hash"])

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


def test_build_failure_exits(study, monkeypatch, tmp_path, capsys):
    """A failed build ends with its message and exit code 1, apart from the 2 of no OpenVSP."""

    def fail(*_):
        raise OpenVSPError("section 2 moved")

    monkeypatch.setattr(study, "load_openvsp", lambda directory: None)
    monkeypatch.setattr(study, "build_model", fail)
    with pytest.raises(SystemExit) as caught:
        study.main(["--out", str(tmp_path)])
    # A text as code: Python prints it to stderr and exits with 1.
    assert caught.value.code == "OpenVSP failed: section 2 moved"
    assert not (tmp_path / "models.json").exists()


def _plate(x0, x1, y0, y1):
    """Horizontal rectangle as two triangles, m."""
    a, b, c, d = (x0, y0, 0.0), (x1, y0, 0.0), (x1, y1, 0.0), (x0, y1, 0.0)
    return numpy.array([[a, b, c], [a, c, d]])


def _model(*plates):
    return Model({}, 0.0, 0.0, {str(i): plate for i, plate in enumerate(plates)})


def _pixels_per_metre(figure):
    figure.draw_without_rendering()  # the aspect is applied when the figure is drawn
    scales = []
    for axes in figure.axes:
        origin, unit = axes.transData.transform([(0.0, 0.0), (1.0, 1.0)])
        scales.extend(abs(unit - origin))
    return scales


def _colour(axes, y_m, x_m):
    """Colour of the image at a point of the top view (right = y, up = -x)."""
    (picture,) = axes.images
    left, right, bottom, top = picture.get_extent()
    rgb = numpy.asarray(picture.get_array())
    row = int((top + x_m) / (top - bottom) * rgb.shape[0])
    return rgb[row, int((y_m - left) / (right - left) * rgb.shape[1])].tolist()


def test_wing_change_figure(study):
    """Neo blue, remodelled red, both grey; the magnified case in the panel that says so."""
    both, neo = _plate(14.0, 16.0, 4.0, 8.0), _plate(12.0, 14.0, 10.0, 12.0)
    remodelled, exaggerated = _plate(18.0, 20.0, 10.0, 12.0), _plate(22.0, 24.0, 10.0, 12.0)
    models = {
        "neo": _model(both, neo),
        "remodelled": _model(both, remodelled),
        "magnified_5": _model(both, exaggerated),
    }
    figure = study.wing_change_figure(models, "magnified_5", 5)
    scale, change = figure.axes
    assert [a.get_title() for a in (scale, change)] == ["To scale", "Change magnified 5 times"]
    (legend,) = figure.legends
    key = {
        text.get_text(): list(patch.get_facecolor()[:3])
        for text, patch in zip(legend.get_texts(), legend.get_patches(), strict=True)
    }
    blue, red = key["Only A320neo"], key["Only remodelled A320"]
    assert blue[2] == max(blue) > min(blue) and red[0] == max(red) > min(red)
    for axes, own_x_m, other_x_m in ((scale, 19.0, 23.0), (change, 23.0, 19.0)):
        assert _colour(axes, 11.0, 13.0) == blue
        assert _colour(axes, 11.0, own_x_m) == red
        assert _colour(axes, 6.0, 15.0) == key["Both"]
        assert _colour(axes, 11.0, other_x_m) == [1.0, 1.0, 1.0]
    scales = _pixels_per_metre(figure)
    assert scales == pytest.approx([scales[0]] * 4, rel=1e-6)


def test_aircraft_figure_at_one_scale(study):
    """Aircraft of different sizes share the scale, in both views and both directions."""
    sizes_m = {"ceo": 10.0, "neo": 20.0, "remodelled": 30.0}
    models = {name: _model(_plate(0.0, 30.0, -s / 2.0, s / 2.0)) for name, s in sizes_m.items()}
    figure = study.aircraft_figure(models, study.oblique(35.0, 28.0))
    titles = [axes.get_title() for axes in figure.axes]
    assert titles == ["A320ceo", "A320neo", "Remodelled A320", "", "", ""]
    scales = _pixels_per_metre(figure)
    assert scales == pytest.approx([scales[0]] * 12, rel=1e-6)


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
