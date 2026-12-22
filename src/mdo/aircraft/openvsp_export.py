"""Builds the parts of :mod:`mdo.aircraft.model3d` in OpenVSP and exports them.

OpenVSP 3.57.1 is a program outside the Python environment, found by ``OPENVSP_DIR``; this module
imports it only inside :func:`load_openvsp`. The API never raises: its errors are read from a queue.
The calls and their order are those of the step spec #143, *Interfaces*. Lengths in m; no number of
the model comes from here.
"""

import importlib
import math
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy

from mdo.aircraft.model3d import Body, Part, Surface, section_points

OPENVSP_VARIABLE = "OPENVSP_DIR"
# Read by the package ``openvsp`` when it is imported: no window, no second process.
_API_CONFIG = {
    "LOAD_GRAPHICS": False,
    "LOAD_FACADE": False,
    "LOAD_MULTI_FACADE": False,
    "_IGNORE_IMPORTS": True,
    "FACADE_PORT": -1,
}
_POINTS_AROUND = 65  # Tess_W
_POINTS_PER_PANEL = 12  # SectTess_U of a surface
_POINTS_PER_SEGMENT = 4  # SectTess_U of a body
_DEFAULT_BODY_SECTIONS = 5  # of a new FUSELAGE
_STATION_TOLERANCE_M = 1e-6
_FIRST_USER_SET = 5  # the sets before it belong to OpenVSP
# OpenVSP writes a prefix that is not in the STEP schema; "$" is the empty value (metre).
_STEP_UNIT_WRITTEN = "SI_UNIT(.UNSET.,.METRE.)"
_STEP_UNIT = "SI_UNIT($,.METRE.)"


class OpenVSPError(RuntimeError):
    """OpenVSP is missing, does not load, or did not do what it was asked."""


def load_openvsp(directory: str | os.PathLike[str] | None = None) -> ModuleType:
    """Return the API, without graphics.

    Parameters
    ----------
    directory : str or os.PathLike, optional
        Folder with ``vsp.exe``; None: the variable ``OPENVSP_DIR``.

    Returns
    -------
    ModuleType
        The module ``openvsp``. A process holds a single one.

    Raises
    ------
    OpenVSPError
        No folder, no ``python/openvsp`` in it, the import fails, or the process already holds the
        API of another folder.
    """
    chosen = directory or os.environ.get(OPENVSP_VARIABLE)
    if not chosen:
        raise OpenVSPError(
            f"OpenVSP not found: set {OPENVSP_VARIABLE} to the folder that holds vsp.exe"
        )
    package_dir = Path(chosen).resolve() / "python" / "openvsp"
    if not package_dir.is_dir():
        raise OpenVSPError(f"no Python API of OpenVSP in {package_dir} ({OPENVSP_VARIABLE})")
    loaded = sys.modules.get("openvsp")
    if loaded is not None:
        if not Path(loaded.__file__ or "").resolve().is_relative_to(package_dir):
            raise OpenVSPError(f"the API of {loaded.__file__} is already loaded")
        return loaded

    config = ModuleType("openvsp_config")
    vars(config).update(_API_CONFIG)
    previous = sys.modules.get(config.__name__)
    sys.modules[config.__name__] = config
    sys.path.append(str(package_dir))
    try:
        return importlib.import_module("openvsp")
    except Exception as error:  # a broken binary raises more than ImportError
        sys.path.remove(str(package_dir))
        del sys.modules[config.__name__]
        if previous is not None:
            sys.modules[config.__name__] = previous
        raise OpenVSPError(f"the API of {package_dir} does not load: {error}") from error


@dataclass(frozen=True)
class Model:
    """What OpenVSP built; lengths in m."""

    # part -> x min, x max, y min, y max, z min, z max of the main surface
    boxes_m: dict[str, tuple[float, ...]]
    wing_area_m2: float  # true area, both wings
    wing_span_m: float  # projected
    meshes: dict[str, numpy.ndarray]  # part -> triangles (n, 3, 3), m, both sides


def _raise_errors(vsp: ModuleType, where: str) -> None:
    """Empty the error queue of the API; raise if it held anything."""
    manager = vsp.ErrorMgrSingleton.getInstance()
    messages = []
    while manager.GetNumTotalErrors() > 0:
        messages.append(manager.PopLastError().GetErrorString())
    if messages:
        raise OpenVSPError(f"{where}: {'; '.join(messages)}")


def _write_section(path: Path, points: tuple[numpy.ndarray, ...]) -> None:
    """Write a section on a unit chord as an OpenVSP ``.af`` file."""
    x, upper, lower = points
    rows = [
        "DEMO GEOM AIRFOIL FILE",
        path.stem,
        "0\tSym Flag (0 - No, 1 - Yes)",
        f"{len(x)}\tNum Pnts Upper",
        f"{len(x)}\tNum Pnts Lower",
        *(f"{a:.8f}\t{b:.8f}" for a, b in zip(x, upper, strict=True)),
        "",
        *(f"{a:.8f}\t{b:.8f}" for a, b in zip(x, lower, strict=True)),
    ]
    path.write_text("\n".join(rows) + "\n", encoding="ascii", newline="\n")


def _place(vsp: ModuleType, geom: str, part: Part) -> None:
    """Tessellation around, symmetry and position, common to every part."""
    vsp.SetParmVal(geom, "Tess_W", "Shape", _POINTS_AROUND)
    vsp.SetParmVal(geom, "Sym_Planar_Flag", "Sym", vsp.SYM_XZ if part.mirrored else 0)
    for axis, value_m in zip("XYZ", part.position, strict=True):
        vsp.SetParmVal(geom, f"{axis}_Rel_Location", "XForm", value_m)
    vsp.Update()


def _add_surface(
    vsp: ModuleType, surface: Surface, airfoil: Any, section_dir: Path, name: str
) -> str:
    """Add a lifting surface and return its id; its sections go through ``section_dir``."""
    geom = vsp.AddGeom("WING", "")
    panels = len(surface.stations) - 1
    for _ in range(panels - 1):
        vsp.InsertXSec(geom, 1, vsp.XS_FILE_AIRFOIL)
    vsp.SetParmVal(geom, "RotateAirfoilMatchDideralFlag", "WingGeom", 1.0)
    vsp.Update()
    for i in range(1, panels + 1):
        (y0, x0, z0, chord0), (y1, x1, z1, chord1) = surface.stations[i - 1 : i + 1]
        span_m = math.hypot(y1 - y0, z1 - z0)
        vsp.SetDriverGroup(
            geom, i, vsp.SPAN_WSECT_DRIVER, vsp.ROOTC_WSECT_DRIVER, vsp.TIPC_WSECT_DRIVER
        )
        for parameter, value in (
            ("Span", span_m),
            ("Root_Chord", chord0),
            ("Tip_Chord", chord1),
            ("Sweep_Location", 0.0),
            ("Sweep", math.degrees(math.atan2(x1 - x0, span_m))),
            ("Dihedral", math.degrees(math.atan2(z1 - z0, y1 - y0))),
            ("SectTess_U", _POINTS_PER_PANEL),
        ):
            vsp.SetParmVal(geom, parameter, f"XSec_{i}", value)
        vsp.Update()
    sections = vsp.GetXSecSurf(geom, 0)
    for i in range(panels + 1):
        path = section_dir / f"{name}_{i}.af"
        _write_section(path, section_points(surface, i, airfoil))
        vsp.ChangeXSecShape(sections, i, vsp.XS_FILE_AIRFOIL)
        vsp.ReadFileAirfoil(vsp.GetXSec(sections, i), str(path))
        vsp.Update()
    if surface.vertical:
        vsp.SetParmVal(geom, "X_Rel_Rotation", "XForm", 90.0)
    _place(vsp, geom, surface)
    return geom


def _add_body(vsp: ModuleType, body: Body, name: str) -> str:
    """Add a body of elliptic sections and return its id."""
    geom = vsp.AddGeom("FUSELAGE", "")
    first_x_m = body.sections[0][0]
    length_m = body.sections[-1][0] - first_x_m
    vsp.SetParmVal(geom, "Length", "Design", length_m)
    vsp.SetParmVal(geom, "OrderPolicy", "Design", vsp.FUSE_FREE)
    for _ in range(len(body.sections) - _DEFAULT_BODY_SECTIONS):
        vsp.InsertXSec(geom, 2, vsp.XS_ELLIPSE)
    vsp.Update()
    sections = vsp.GetXSecSurf(geom, 0)
    if vsp.GetNumXSec(sections) != len(body.sections):
        raise OpenVSPError(
            f"{name}: {vsp.GetNumXSec(sections)} sections instead of {len(body.sections)}"
        )
    for i, (_, _, width_m, _) in enumerate(body.sections):
        vsp.ChangeXSecShape(sections, i, vsp.XS_ELLIPSE if width_m > 0.0 else vsp.XS_POINT)
    vsp.Update()  # the parameters of the new shapes do not exist before it
    for i, (x_m, z_m, width_m, height_m) in enumerate(body.sections):
        section = vsp.GetXSec(sections, i)
        vsp.ResetXSecSkinParms(section)
        if width_m > 0.0:
            vsp.SetXSecWidthHeight(section, width_m, height_m)
        for parameter, value in (
            ("XLocPercent", (x_m - first_x_m) / length_m),
            ("ZLocPercent", z_m / length_m),
            ("SectTess_U", _POINTS_PER_SEGMENT),
        ):
            vsp.SetParmVal(vsp.GetXSecParm(section, parameter), value)
    _place(vsp, geom, body)
    _check_stations(vsp, sections, body, name)
    return geom


def _check_stations(vsp: ModuleType, sections: str, body: Body, name: str) -> None:
    """Refuse a body with a section that OpenVSP moved: it clips one beyond the end, silently."""
    first_x_m = body.sections[0][0]
    length_m = body.sections[-1][0] - first_x_m
    for i, (x_m, z_m, _, _) in enumerate(body.sections):
        section = vsp.GetXSec(sections, i)
        for parameter, wanted_m in (("XLocPercent", x_m - first_x_m), ("ZLocPercent", z_m)):
            built_m = length_m * vsp.GetParmVal(vsp.GetXSecParm(section, parameter))
            if abs(built_m - wanted_m) > _STATION_TOLERANCE_M:
                raise OpenVSPError(
                    f"{name}: section {i} has {parameter} at {built_m:.6f} m, not {wanted_m:.6f} m"
                )


def _box_m(vsp: ModuleType, geom: str) -> tuple[float, ...]:
    """Box of the main surface: x min, x max, y min, y max, z min, z max."""
    low, high = vsp.GetGeomBBoxMin(geom, 0, True), vsp.GetGeomBBoxMax(geom, 0, True)
    return (low.x(), high.x(), low.y(), high.y(), low.z(), high.z())


def _export(vsp: ModuleType, path: Path, vsp_set: int, kind: int) -> str:
    """Export a set to a new file; return the id of the mesh left in the model, or ''."""
    path.unlink(missing_ok=True)  # a file of an earlier run would hide a failed export
    mesh = vsp.ExportFile(str(path), vsp_set, kind)
    if not path.is_file():
        raise OpenVSPError(f"OpenVSP did not write {path}")
    return mesh


def _export_step(vsp: ModuleType, path: Path) -> None:
    """Export the whole model as STEP surfaces in metres."""
    unit = vsp.FindParm(vsp.FindContainer("Vehicle", 0), "LenUnit", "STEPSettings")
    vsp.SetParmVal(unit, vsp.LEN_M)  # the default is feet
    vsp.Update()
    _export(vsp, path, vsp.SET_ALL, vsp.EXPORT_STEP)
    text = path.read_text(encoding="ascii")
    if text.count(_STEP_UNIT_WRITTEN) != 1:
        raise OpenVSPError(f"{path} does not declare its unit as {_STEP_UNIT_WRITTEN} once")
    path.write_text(text.replace(_STEP_UNIT_WRITTEN, _STEP_UNIT), encoding="ascii", newline="\n")


def _read_stl(path: Path) -> numpy.ndarray:
    """Triangles (n, 3, 3) of a text STL."""
    with open(path, encoding="ascii") as stream:
        rows = [line.split()[1:] for line in stream if line.lstrip().startswith("vertex")]
    if not rows:
        raise OpenVSPError(f"{path} holds no triangle")
    return numpy.array(rows, dtype=float).reshape(-1, 3, 3)


def _export_meshes(
    vsp: ModuleType, geoms: Mapping[str, str], folder: Path, name: str
) -> dict[str, numpy.ndarray]:
    """Export one STL per part, each from its own set, and read it back."""
    for i, geom in enumerate(geoms.values()):
        vsp.SetSetFlag(geom, _FIRST_USER_SET + i, True)
    vsp.Update()
    meshes = {}
    for i, part in enumerate(geoms):
        path = folder / f"{name}_{part}.stl"
        mesh = _export(vsp, path, _FIRST_USER_SET + i, vsp.EXPORT_STL)
        if mesh:
            vsp.DeleteGeom(mesh)  # else every later file repeats this part
        vsp.Update()
        meshes[part] = _read_stl(path)
    return meshes


def build_model(
    vsp: ModuleType, parts: Mapping[str, Part], airfoil: Any, folder: Path, name: str
) -> Model:
    """Build, check and export one aircraft: folder/name.vsp3 and folder/name.step (metres).

    The sections go to ``folder/sections`` and one STL per part to ``folder``.

    Parameters
    ----------
    vsp : ModuleType
        The API of :func:`load_openvsp`; its current model is cleared.
    parts : Mapping[str, Part]
        Parts of :func:`mdo.aircraft.model3d.aircraft_parts`; ``wing`` is required.
    airfoil : Any
        ``airfoil`` of the loaded ``a320_drawing.yaml``.
    folder : Path
        Created if missing.
    name : str
        Name of the aircraft in the files.

    Returns
    -------
    Model

    Raises
    ------
    ValueError
        ``parts`` without ``wing``.
    OpenVSPError
        Any error in the API's queue, a body section off its station by over 1e-6 m, or a file that
        OpenVSP did not write as expected.
    """
    if "wing" not in parts:
        raise ValueError(f"the parts of {name} have no wing")
    section_dir = folder / "sections"
    section_dir.mkdir(parents=True, exist_ok=True)
    vsp.ClearVSPModel()
    geoms = {}
    for key, part in parts.items():
        if isinstance(part, Body):
            geoms[key] = _add_body(vsp, part, f"{name}, {key}")
        else:
            geoms[key] = _add_surface(vsp, part, airfoil, section_dir, f"{name}_{key}")
        vsp.SetGeomName(geoms[key], key)
        _raise_errors(vsp, f"{name}, {key}")
    boxes_m = {key: _box_m(vsp, geom) for key, geom in geoms.items()}
    area_m2 = vsp.GetParmVal(geoms["wing"], "TotalArea", "WingGeom")
    span_m = vsp.GetParmVal(geoms["wing"], "TotalProjectedSpan", "WingGeom")
    vsp.WriteVSPFile(str(folder / f"{name}.vsp3"), vsp.SET_ALL)
    _export_step(vsp, folder / f"{name}.step")
    meshes = _export_meshes(vsp, geoms, folder, name)
    _raise_errors(vsp, f"{name}, export")
    return Model(boxes_m=boxes_m, wing_area_m2=area_m2, wing_span_m=span_m, meshes=meshes)
