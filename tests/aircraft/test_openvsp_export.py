"""Export to OpenVSP (step spec #143). The tests that build need the program (``OPENVSP_DIR``)."""

import itertools
import os
import subprocess
import sys
from types import ModuleType, SimpleNamespace

import numpy
import pytest
from test_model3d import DRAWING, GEOMETRY, _parts

from mdo.aircraft.model3d import PARTS, Body, magnified
from mdo.aircraft.openvsp_export import (
    OpenVSPError,
    _export_step,
    _read_stl,
    build_model,
    load_openvsp,
)

needs_openvsp = pytest.mark.skipif(
    not os.environ.get("OPENVSP_DIR"), reason="OPENVSP_DIR is not set"
)
BOX_TOL_M = 2e-3  # Validation: the tables of the spec carry the rounded inputs of the prototype


def test_load_errors(monkeypatch, tmp_path):
    """No variable, a folder without the API and an API that does not import."""
    monkeypatch.delitem(sys.modules, "openvsp", raising=False)
    monkeypatch.delenv("OPENVSP_DIR", raising=False)
    with pytest.raises(OpenVSPError, match="OPENVSP_DIR"):
        load_openvsp()
    with pytest.raises(OpenVSPError, match="no Python API"):
        load_openvsp(tmp_path)
    monkeypatch.setenv("OPENVSP_DIR", str(tmp_path / "missing"))
    with pytest.raises(OpenVSPError, match="no Python API"):
        load_openvsp()

    package = tmp_path / "python" / "openvsp" / "openvsp"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("raise OSError('broken library')\n", encoding="utf-8")
    path, config = list(sys.path), sys.modules.get("openvsp_config")
    with pytest.raises(OpenVSPError, match="broken library"):
        load_openvsp(tmp_path)
    assert sys.path == path and sys.modules.get("openvsp_config") is config


def test_import_is_lazy():
    """Importing the module does not import OpenVSP, whatever the variable says."""
    code = "import sys, mdo.aircraft.openvsp_export; sys.exit('openvsp' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


@pytest.fixture(scope="module")
def wings(tmp_path_factory):
    """Build the wing alone of the neo and of the remodelled A320, and the folder of their files."""
    vsp, folder = load_openvsp(), tmp_path_factory.mktemp("wings")
    models = {}
    for name in ("neo", "remodelled"):
        parts = {"wing": _parts(GEOMETRY[name])["wing"]}
        models[name] = build_model(vsp, parts, DRAWING.airfoil, folder, name)
    return models, folder


# Validation of the spec: box (m), true area (m2, analytic) and projected span (m).
WINGS = {
    "neo": ((12.80423, 22.07104, 0.0, 16.96206, -1.23834, 0.61185), 122.775962, 33.91),
    "remodelled": ((12.68083, 22.31967, 0.0, 17.06151, -1.20257, 0.61426), 124.109851, 34.11),
}


@needs_openvsp
@pytest.mark.parametrize("name", WINGS)
def test_wing_in_openvsp(wings, name):
    """Box, true area and span of the wing that OpenVSP built, and a mesh of both sides."""
    model, (box_m, area_m2, span_m) = wings[0][name], WINGS[name]
    assert model.boxes_m["wing"] == pytest.approx(box_m, abs=BOX_TOL_M)
    assert model.wing_area_m2 == pytest.approx(area_m2, abs=1e-4)
    assert model.wing_span_m == pytest.approx(span_m, abs=1e-4)
    mesh = model.meshes["wing"]
    assert mesh.shape[1:] == (3, 3) and len(mesh) > 1000
    y_m = mesh[..., 1]
    assert (y_m.min(), y_m.max()) == pytest.approx((-box_m[3], box_m[3]), abs=BOX_TOL_M)
    assert numpy.isfinite(mesh).all()
    assert (wings[1] / f"{name}.vsp3").stat().st_size > 0


def _declares_metres(text):
    """Tell whether the STEP gives its length unit once, in metres, as the schema allows."""
    return (
        text.count("SI_UNIT($,.METRE.)") == 1
        and text.count(".METRE.") == 1
        and ".UNSET." not in text
        and "FOOT" not in text.upper()
    )


@needs_openvsp
def test_step_in_metres(wings):
    """Both STEP files say metres; altered texts are refused."""
    for name in WINGS:
        text = (wings[1] / f"{name}.step").read_text(encoding="ascii")
        assert _declares_metres(text), name
        assert "B_SPLINE_SURFACE" in text.upper()
    # Negative controls
    assert not _declares_metres(text.replace("SI_UNIT($,", "SI_UNIT(.UNSET.,"))
    assert not _declares_metres(text + ".UNSET.")
    assert not _declares_metres(text.replace("SI_UNIT($,.METRE.)", ""))


# Validation of the spec: x min, x max, y min, y max, z min, z max of the main surface, m.
COMMON = {
    "fuselage": (0.0, 37.57, -1.975, 1.975, -2.07, 2.07),
    "horizontal_tail": (31.50694, 36.71, 0.0, 6.23094, 0.43805, 1.44274),
    "fin": (29.512, 36.685, -0.31724, 0.31724, 1.67, 7.94),
}
A320 = COMMON | {
    "wing": WINGS["neo"][0],
    "sharklet": (20.57104, 23.45004, 16.955, 17.92083, 0.44120, 2.96436),
}
BOXES = {
    "ceo": A320 | {"nacelle": (11.19, 14.61, 4.700, 6.800, -3.285, -1.185)},
    "neo": A320 | {"nacelle": (11.14, 14.701, 4.48175, 7.01825, -3.36825, -0.83175)},
    "remodelled": COMMON
    | {
        "wing": WINGS["remodelled"][0],
        "sharklet": (20.80987, 23.68887, 17.055, 18.02083, 0.45691, 2.97310),
        "nacelle": (11.14, 14.675, 4.49112, 7.00888, -3.35888, -0.84112),
    },
    "magnified_5": COMMON | {"wing": (12.18723, 23.31420, 0.0, 17.45923, -1.05445, 0.62299)},
}
SPANS_M = {"ceo": 33.91, "neo": 33.91, "remodelled": 34.11, "magnified_5": 34.91}


@needs_openvsp
@pytest.mark.parametrize("name", BOXES)
def test_aircraft_in_openvsp(name, tmp_path):
    """Check every box of the Validation, and eight different meshes inside their boxes."""
    aircraft = (
        magnified(GEOMETRY["neo"], GEOMETRY["remodelled"], 5.0)
        if name == "magnified_5"
        else GEOMETRY[name]
    )
    parts = _parts(aircraft)
    model = build_model(load_openvsp(), parts, DRAWING.airfoil, tmp_path, name)
    assert tuple(model.boxes_m) == tuple(model.meshes) == PARTS
    for part, box_m in BOXES[name].items():
        assert model.boxes_m[part] == pytest.approx(box_m, abs=BOX_TOL_M), part
    assert model.wing_span_m == pytest.approx(SPANS_M[name], abs=1e-4)

    for part, mesh in model.meshes.items():
        box_m = numpy.reshape(model.boxes_m[part], (3, 2))
        points = mesh.reshape(-1, 3).copy()
        if parts[part].mirrored:
            assert points[:, 1].min() < 0.0 < points[:, 1].max(), part  # both sides
            points[:, 1] = numpy.abs(points[:, 1])
        # Inside the box but for round-off; it fills the box but for the facets, that cut a curved
        # surface short (0.6 mm at most, at the fin).
        low, high = points.min(axis=0), points.max(axis=0)
        assert (low > box_m[:, 0] - 1e-6).all() and (high < box_m[:, 1] + 1e-6).all(), part
        assert low == pytest.approx(box_m[:, 0], abs=1e-3), part
        assert high == pytest.approx(box_m[:, 1], abs=1e-3), part
    for one, other in itertools.combinations(PARTS, 2):
        assert not numpy.array_equal(model.meshes[one], model.meshes[other]), (one, other)


class _Altered:
    """The API with some functions replaced."""

    def __init__(self, vsp, **functions):
        self._vsp = vsp
        vars(self).update(functions)

    def __getattr__(self, name):
        return getattr(self._vsp, name)


@needs_openvsp
def test_api_error_raises(tmp_path):
    """The API never raises: a missing section file must, and the next build must not."""
    vsp, parts = load_openvsp(), {"wing": _parts(GEOMETRY["neo"])["wing"]}
    altered = _Altered(
        vsp, ReadFileAirfoil=lambda xsec, path: vsp.ReadFileAirfoil(xsec, path + "x")
    )
    with pytest.raises(OpenVSPError, match="neo, wing"):
        build_model(altered, parts, DRAWING.airfoil, tmp_path, "neo")
    build_model(vsp, parts, DRAWING.airfoil, tmp_path, "neo")


@needs_openvsp
def test_moved_section_raises(tmp_path):
    """OpenVSP clips a section placed beyond the end of the body, without an error of its own."""
    vsp, wing = load_openvsp(), _parts(GEOMETRY["neo"])["wing"]

    def build(name, stations_m):
        body = Body(tuple((x, 0.0, 1.0, 1.0) for x in stations_m), (0.0, 0.0, 0.0))
        return build_model(vsp, {"wing": wing, "body": body}, DRAWING.airfoil, tmp_path, name)

    assert build("good", (0.0, 1.0, 2.0, 3.0, 4.0)).boxes_m["body"][1] == pytest.approx(4.0)
    with pytest.raises(OpenVSPError, match="section 2 has XLocPercent at 4.0"):
        build("beyond", (0.0, 1.0, 5.0, 3.0, 4.0))


def test_wing_is_required(tmp_path):
    with pytest.raises(ValueError, match="no wing"):
        build_model(None, {}, DRAWING.airfoil, tmp_path, "empty")


@needs_openvsp
def test_short_body_raises(tmp_path):
    """A new body has five sections: OpenVSP cannot build one of four."""
    body = Body(tuple((x, 0.0, 1.0, 1.0) for x in (0.0, 1.0, 2.0, 3.0)), (0.0, 0.0, 0.0))
    parts = {"wing": _parts(GEOMETRY["neo"])["wing"], "body": body}
    with pytest.raises(OpenVSPError, match="5 sections instead of 4"):
        build_model(load_openvsp(), parts, DRAWING.airfoil, tmp_path, "short")


def test_other_api_is_refused(monkeypatch, tmp_path):
    """A process holds a single API: that of another folder is not returned as if it were this."""
    package = tmp_path / "python" / "openvsp"
    package.mkdir(parents=True)
    loaded = ModuleType("openvsp")
    monkeypatch.setitem(sys.modules, "openvsp", loaded)
    loaded.__file__ = str(tmp_path / "elsewhere" / "openvsp" / "__init__.py")
    with pytest.raises(OpenVSPError, match="already loaded"):
        load_openvsp(tmp_path)
    loaded.__file__ = str(package / "openvsp" / "__init__.py")
    assert load_openvsp(tmp_path) is loaded


UNIT_WRITTEN = "SI_UNIT(.UNSET.,.METRE.)"


def _step_api(content):
    """Stub with what the STEP export calls; it writes ``content``, or no file for None."""

    def export(path, vsp_set, kind):
        if content is not None:
            with open(path, "w", encoding="ascii") as stream:
                stream.write(content)
        return ""

    return SimpleNamespace(
        FindContainer=lambda *_: "",
        FindParm=lambda *_: "",
        SetParmVal=lambda *_: None,
        Update=lambda: None,
        ExportFile=export,
        LEN_M=2,
        SET_ALL=0,
        EXPORT_STEP=1,
    )


def test_step_export_refusals(tmp_path):
    """The unit is corrected once; no unit, two units, feet or no file are refused."""
    path = tmp_path / "wing.step"
    _export_step(_step_api(f"#1={UNIT_WRITTEN};"), path)
    assert path.read_text(encoding="ascii") == "#1=SI_UNIT($,.METRE.);"
    for content in ("#1=nothing;", UNIT_WRITTEN * 2, "CONVERSION_BASED_UNIT('FOOT',#2)"):
        with pytest.raises(OpenVSPError, match="does not declare its unit"):
            _export_step(_step_api(content), path)
    # The file of the last call is still there: it must not pass for a new one.
    assert path.is_file()
    with pytest.raises(OpenVSPError, match="did not write"):
        _export_step(_step_api(None), path)


def test_empty_stl_is_refused(tmp_path):
    path = tmp_path / "part.stl"
    path.write_text("solid part\nendsolid part\n", encoding="ascii")
    with pytest.raises(OpenVSPError, match="no triangle"):
        _read_stl(path)
    facet = "facet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 2.5 0\nendloop\n"
    path.write_text(f"solid part\n{facet}endfacet\nendsolid part\n", encoding="ascii")
    assert _read_stl(path).tolist() == [[[0, 0, 0], [1, 0, 0], [0, 2.5, 0]]]
