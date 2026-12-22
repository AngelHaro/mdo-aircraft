"""Export to OpenVSP (step spec #143). The tests that build need the program (``OPENVSP_DIR``)."""

import os
import subprocess
import sys

import numpy
import pytest
from test_model3d import DRAWING, GEOMETRY, _parts

from mdo.aircraft.openvsp_export import OpenVSPError, build_model, load_openvsp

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
