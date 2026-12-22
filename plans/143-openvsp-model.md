# 143 — OpenVSP model of the A320ceo, A320neo and remodelled A320, STEP files and 3D views

Implementation: S10 · Issue: #143 · Branch: created by the queue
Type: code
Smoke: python studies/x_openvsp/run.py --out {run}
Status: queued

## Goal
#142 draws the three aircraft in 2D. This step builds them in 3D with OpenVSP from its `geometry.json`,
gives Ángel STEP files for CATIA, and draws the two 3D figures of the report (#49): the three aircraft, and
the change of the wing to scale and magnified five times. OpenVSP only builds; Python draws the views.

## Done when
`python studies/x_openvsp/run.py` builds the ceo, the neo and the remodelled A320 in OpenVSP, writes
their `.vsp3` and a STEP in metres, and commits `models.json`, `aircraft.png` and `wing_change.png`; the
wings agree with `results/x_geometry/geometry.json`, and the full suite is green with and without OpenVSP.

## Context to read
- `src/mdo/aircraft/planform.py` (`CrankedWing`)
- `config/geometry/a320_drawing.yaml`, `results/x_geometry/geometry.json`
- `config/reference/a320_design_data.yaml` (lines 1–40, `horizontal_tail`)
- `config/question3/a320_balance.yaml` (`tail_position`)
- `studies/x_geometry/run.py`, `tests/studies/test_x_geometry_run.py` (pattern: CLI, provenance, figures)
- `docs/knowledge/spec/2.4-geometry.md`, `SPECIFICATIONS.md#5-technology-stack`

## Interfaces
Axes in the three modules: x from the nose aft, y to the right, z up from the fuselage centre line; metres, radians.
```python
# src/mdo/aircraft/model3d.py — pure Python, no OpenVSP
@dataclass(frozen=True)
class Surface:
    """Lifting surface by panels. stations: (y, x, z, chord) from the leading edge of the first one."""

    stations: tuple[tuple[float, float, float, float], ...]
    thickness: tuple[float, ...]  # t/c, one per station
    position: tuple[float, float, float]
    cambered: bool  # NASA section; False: symmetric
    mirrored: bool = True
    vertical: bool = False  # rotated 90 deg about x: local y becomes z


@dataclass(frozen=True)
class Body:
    """Body of elliptic sections: (x, z of the centre, width, height). Width 0: a point."""

    sections: tuple[tuple[float, float, float, float], ...]
    position: tuple[float, float, float]
    mirrored: bool = False


Part = Surface | Body
PARTS = ("wing", "sharklet", "fuselage", "horizontal_tail", "fin", "nacelle", "core", "pylon")


def aircraft_parts(
    aircraft: Mapping[str, Any], shapes: Any, drawing: Any, tail: Any, tail_tip_x_m: float
) -> dict[str, Part]:
    """Parts of one entry of geometry.json#aircraft, in the order of PARTS."""


def magnified(base: Mapping[str, Any], other: Mapping[str, Any], factor: float) -> dict[str, Any]:
    """base + factor (other - base) for the wing (y_m, leading_edge_x_m, chord_m), section_thickness,
    nacelle_width_m and nacelle_length_m; the rest from base."""


def section_points(surface: Surface, index: int, airfoil: Any) -> tuple[ndarray, ndarray, ndarray]:
    """x, upper and lower ordinates of a station on a unit chord."""


# src/mdo/aircraft/openvsp_export.py — imports OpenVSP only inside load_openvsp
class OpenVSPError(RuntimeError): ...


def load_openvsp(directory: str | os.PathLike[str] | None = None) -> ModuleType:
    """The API, without graphics. directory: folder with vsp.exe; None: variable OPENVSP_DIR.
    OpenVSPError: no folder, no python/openvsp in it, or the import fails."""


@dataclass(frozen=True)
class Model:
    # part -> x min, x max, y min, y max, z min, z max of the main surface
    boxes_m: dict[str, tuple[float, ...]]
    wing_area_m2: float  # true area, both wings
    wing_span_m: float  # projected
    meshes: dict[str, ndarray]  # part -> triangles (n, 3, 3), m, both sides


def build_model(
    vsp: ModuleType, parts: Mapping[str, Part], airfoil: Any, folder: Path, name: str
) -> Model:
    """Build, check and export one aircraft: folder/name.vsp3 and folder/name.step (metres).
    OpenVSPError: any error in the API's queue, or a body section off its station by over 1e-6 m."""


# src/mdo/aircraft/render3d.py — numpy only
@dataclass(frozen=True)
class View:
    right: tuple[float, float, float]
    up: tuple[float, float, float]
    towards: tuple[float, float, float]  # to the observer


TOP: View  # nose up, right wing to the right
FRONT: View  # seen from ahead


def oblique(azimuth_deg: float, elevation_deg: float) -> View: ...


def extent(
    triangles: Sequence[ndarray], view: View, margin_m: float = 0.5
) -> tuple[float, float, float, float]: ...


def shade(
    triangles: ndarray, view: View, extent_m: tuple[float, float, float, float], width_px: int
) -> ndarray:
    """Orthographic z-buffer image: flat shade in (0, 1], NaN where nothing is drawn."""


def overlay(first: ndarray, second: ndarray) -> ndarray:
    """RGB: blue only in first, red only in second, grey in both, white in none."""
```

Geometry of the parts (`s` = `a320_3d.yaml`, `w` = `aircraft.wing`, `z_w(y)` = side_z + tan(dihedral) max(y − w.y_m[1], 0)):

| Part | Definition |
|---|---|
| wing | the four stations of `w`, z from `z_w`; thickness: side, side, kink, tip; NASA section |
| sharklet | tip of `w`, then the bend and the top of `s.sharklet` as offsets from the tip; thickness: wing tip, bend, top |
| fuselage | at `section_x_m`: upper, lower and half width by PCHIP in √x; centre (upper + lower)/2, width 2 half, height upper − lower |
| horizontal_tail | Jenkinson's trapezoid (S, b, taper, sweep), tip trailing edge at `tail_position.tip_trailing_edge_to_nose_m`, z and dihedral of `s.tails` |
| fin | trapezoid of `s.tails`, lengthened `fin_sunk_m` below z 2.07 along its own edges; vertical, not mirrored |
| nacelle, core | `s.engine_shape` × nacelle length and width; at `inlet_x_m`, y 5.75, z = ground_z + `nacelle_axis_height_m`; mirrored |
| pylon | vertical, mirrored, y 5.75: from the inlet + 1.3 m and axis + 0.42 width, to `z_w(5.75)` and 0.3 m behind the wing's leading edge there |

- Symmetric section: NACA four-digit thickness law with −0.1015 x⁴, 61 cosine points. NASA section: the
  table of `a320_drawing.yaml` × t / 0.12.

How the API behaves (3.57.1, Windows, Python 3.13; every point run on 22 Dec 2026):
- Import without installing: `DIR/python/openvsp` in `sys.path`, and in `sys.modules` an `openvsp_config` module with
  `LOAD_GRAPHICS`, `LOAD_FACADE`, `LOAD_MULTI_FACADE` False, `_IGNORE_IMPORTS` True, `FACADE_PORT` −1. It needs numpy only.
- Errors never raise: read `vsp.ErrorMgrSingleton.getInstance()` (`GetNumTotalErrors`, `PopLastError().GetErrorString()`).
- Wing: `AddGeom("WING")`; `InsertXSec(g, 1, XS_FILE_AIRFOIL)` once per extra panel; `RotateAirfoilMatchDideralFlag`
  (group `WingGeom`) = 1; per panel `XSec_i` from 1: `SetDriverGroup(g, i, SPAN_WSECT_DRIVER, ROOTC_WSECT_DRIVER, TIPC_WSECT_DRIVER)`,
  `Span` = √(Δy² + Δz²), `Root_Chord`, `Tip_Chord`, `Sweep_Location` 0, `Sweep` = atan2(Δx, Span) and `Dihedral` = atan2(Δz, Δy) in
  degrees, `SectTess_U` 12, then `Update()`. `Tess_W` (group `Shape`) 65.
- Sections: `ChangeXSecShape(surf, i, XS_FILE_AIRFOIL)`, `ReadFileAirfoil(GetXSec(surf, i), path)`, `Update()`. File `.af`: line
  `DEMO GEOM AIRFOIL FILE`, a name, `0\tSym Flag (0 - No, 1 - Yes)`, `n\tNum Pnts Upper`, `n\tNum Pnts Lower`, the upper points, a blank line, the lower points.
- Vertical: `X_Rel_Rotation` 90 (group `XForm`). Mirror: `Sym_Planar_Flag` (group `Sym`) `SYM_XZ` or 0; a WING is mirrored by default, a FUSELAGE is not.
- Body: `AddGeom("FUSELAGE")` has 5 sections; `Length` and `OrderPolicy` = `FUSE_FREE` (group `Design`); `InsertXSec(g, 2, XS_ELLIPSE)` for
  the rest; all the `ChangeXSecShape` (`XS_POINT` or `XS_ELLIPSE`), then `Update()`, and only then, per section, `ResetXSecSkinParms`,
  `SetXSecWidthHeight` and `XLocPercent`, `ZLocPercent` (shares of the length), `SectTess_U` 4 through `GetXSecParm`. Before that `Update()` the names are not found.
- STEP: `LenUnit` of `STEPSettings` in `FindContainer("Vehicle", 0)` = `LEN_M` (the default is feet, with no warning). The file then says
  `SI_UNIT(.UNSET.,.METRE.)`: replace that single text by `SI_UNIT($,.METRE.)`. It holds surfaces, not solids.
- STL: one user set per part (`SetSetFlag(g, 5 + i, True)`, `Update()`), after the STEP. `ExportFile(..., EXPORT_STL)` leaves a mesh in the
  model and returns its id: `DeleteGeom(id)` before the next one, or every file repeats the first part. The text holds both sides.
- Measures: `GetGeomBBoxMin(g, 0, True)` and `GetGeomBBoxMax(g, 0, True)` (`.x()`, `.y()`, `.z()`) give the box of the main surface;
  `TotalArea` and `TotalProjectedSpan` (group `WingGeom`) the true area and the projected span. `ClearVSPModel()` before each aircraft;
  `WriteVSPFile(path, SET_ALL)`. `ReadFileAirfoil` on a missing file returns None and adds one error to the queue.
- Never call `StartGUI` or `ScreenGrab`: the first blocks and the second ended the process.
- Working prototype on Ángel's PC, for reference only: `C:/Users/Angel/Documents/Apps/OpenVSP-3.57.1-win64-Python3.13/prueba_api/prueba_avion.py`. This spec rules.

`studies/x_openvsp/run.py [--openvsp DIR] [--out DIR]`; no OpenVSP → message with the variable and exit 2.
- `raw/` (ignored by git): `ceo`, `neo`, `remodelled` as `.vsp3` and `.step`, the sections and the STL files.
- `models.json`: `commit`, `config_hash`, `openvsp_version`, `aircraft` (`ceo`, `neo`, `remodelled`, `magnified_5`: `boxes_m`,
  `wing_area_m2`, `wing_span_m`, `triangles` per part). `config_hash` over `config/geometry/*.yaml`, `config/model3d/*.yaml`,
  `config/question3/*.yaml`, `config/reference/a320_design_data.yaml` and `geometry.json`.
- `aircraft.png`: the three aircraft at one scale, `oblique(35, 28)` above and `FRONT` below.
- `wing_change.png`: `TOP`, neo against remodelled, "To scale" and "Change magnified 5 times", with the key of the three colours.
- 7.2 in wide, 300 dpi, English labels, equal axes.
- Views: `right` × `up` = `towards`, unit vectors. `TOP`: right (0, 1, 0), up (−1, 0, 0). `FRONT`: right (0, −1, 0), up (0, 0, 1).
  `oblique(a, e)`: towards = (−cos e cos a, cos e sin a, sin e), right = (−sin a, −cos a, 0); `oblique(0, 0)` equals `FRONT`, a > 0 moves
  the observer to the right wing and e > 0 upwards.
- `extent` and `extent_m`: (right min, right max, up min, up max), m, the order of matplotlib. `shade`: row 0 is the top of the image; square
  pixels, so the number of rows follows from `width_px` and the extent.

### Data contracts
- `config/model3d/a320_3d.yaml`, verbatim (loaded with `mdo.common.data.load` on 22 Dec 2026):
```yaml
# Shapes of the 3D model that the drawing data (a320_drawing.yaml) and the balance do not hold.
# No model reads this file. x from the nose, z from the fuselage centre line, positive up.

wing_position:
  source:
    document: "Airbus A320 AC, rev. May 01/23"
    read_on: 2026-12-22
    locator: "FIGURE-2-2-0-991-009-A01 sheet 1 (neo, p. 45 of the PDF), measured on the front view, +-0.1 m, +-0.3 deg"
    url: https://www.airbus.com/sites/default/files/2023-05/Airbus-techdata-AC-A320_0523.pdf
  status: estimate
  side_z_m: -0.78                # wing at the side of the fuselage
  dihedral_deg: 5.0              # no official value found
  ground_z_m: -3.865

sharklet:                        # schematic; height and lateral reach are printed, the bend is not
  source:
    document: "Airbus A320 AC, rev. May 01/23"
    read_on: 2026-12-22
    locator: "FIGURE-2-2-0-991-009-A01 sheets 1 and 2: 2.43 m high, 35.80 m span, trailing edge at 23.45 m; top chord measured"
  status: estimate
  # Offsets from the leading edge of the wing tip; the first bend chord is a share of the tip chord.
  bend_y_m: 0.55
  bend_x_m: 0.55
  bend_z_m: 0.25
  bend_chord_ratio_nd: 0.80
  top_y_m: 0.945
  top_x_m: 2.409
  top_z_m: 2.43
  top_chord_m: 0.47
  bend_thickness_nd: 0.10
  top_thickness_nd: 0.09

fuselage:
  source:
    document: "Airbus A320 AC, rev. May 01/23"
    read_on: 2026-12-22
    locator: "FIGURE-2-2-0-991-009-A01 sheets 1 and 2, measured on the drawing, +-0.1 m; 4.14 m high, 3.95 m wide and 37.57 m long are printed"
  status: estimate
  upper_x_m: [0.0, 0.37, 1.42, 2.35, 3.87, 5.85, 29.97, 34.87, 37.57]
  upper_z_m: [-0.72, -0.12, 0.42, 1.28, 1.86, 2.07, 2.07, 1.82, 1.45]
  lower_x_m: [0.0, 0.61, 1.77, 3.87, 5.85, 23.0, 26.48, 29.04, 31.84, 35.1, 37.57]
  lower_z_m: [-0.72, -1.45, -1.89, -2.07, -2.07, -2.07, -1.86, -1.33, -0.75, 0.16, 0.86]
  half_x_m: [0.0, 0.86, 1.90, 3.30, 4.70, 5.60, 28.0, 29.40, 32.05, 35.60, 37.10, 37.57]
  half_width_m: [0.0, 0.72, 1.31, 1.75, 1.93, 1.975, 1.975, 1.75, 1.33, 0.82, 0.45, 0.30]
  section_x_m: [0.0, 0.06, 0.2, 0.45, 0.86, 1.42, 1.9, 2.35, 3.0, 3.87, 4.7, 5.85, 14.0, 23.0, 25.0, 26.5,
    28.0, 29.4, 30.7, 32.05, 33.5, 35.1, 36.4, 37.57]

tails:
  source:
    document: "Airbus A320 AC, rev. May 01/23"
    read_on: 2026-12-22
    locator: "FIGURE-2-2-0-991-009-A01 sheet 1, measured, +-0.1 m, +-1 deg; fin 5.87 m high above the fuselage is printed"
  status: estimate
  horizontal_z_m: 0.63
  horizontal_dihedral_deg: 7.0
  horizontal_thickness_nd: 0.096 # 0.81 of the wing's mean t/c (Scholz, tail sizing)
  fin_thickness_nd: 0.109        # 0.92 of the wing's mean t/c (Scholz, tail sizing)
  # Fin trapezoid at the top of the fuselage (z 2.07 m) and at its tip.
  fin_base_z_m: 2.07
  fin_height_m: 5.87
  fin_base_leading_edge_m: 29.857
  fin_base_chord_m: 5.558
  fin_tip_leading_edge_m: 34.917
  fin_tip_chord_m: 1.768
  fin_sunk_m: 0.40               # length of the fin inside the fuselage, along the same lines

engine_shape:                    # schematic: fractions of the nacelle length and width
  source:
    document: "Shape drawn by the author; no source"
    read_on: 2026-12-22
  status: estimate
  nacelle_x_nd: [0.0, 0.03, 0.12, 0.35, 0.55, 0.8, 1.0]
  nacelle_width_nd: [0.84, 0.91, 0.97, 1.0, 0.99, 0.88, 0.72]
  core_x_nd: [0.0, 0.3, 0.6, 0.8, 1.0]
  core_width_nd: [0.46, 0.42, 0.35, 0.28, 0.18]
  core_length_m: 1.2
  core_start_nd: 0.98            # share of the nacelle length
  pylon_start_m: 1.3             # behind the inlet
  pylon_low_chord_m: 3.6
  pylon_top_chord_m: 2.6
  pylon_low_width_nd: 0.42       # share of the nacelle width, above the engine axis
  pylon_top_behind_edge_m: 0.3   # behind the leading edge of the wing
  pylon_low_thickness_nd: 0.09
  pylon_top_thickness_nd: 0.10
```
- `geometry.json#aircraft.<name>`: `wing.{y_m, leading_edge_x_m, chord_m}` (4 values each), `section_thickness` (3), `nacelle_width_m`,
  `nacelle_length_m`, `nacelle_axis_height_m`, `inlet_x_m` — by contract from #142, not verified (it has not run) → a missing key blocks the step.
- No join between files.

### Measurement
- Reference: the values of *Validation* (prototype of 22 Dec 2026 on Ángel's PC)
- Comparison key: aircraft, then part
- Conditions that must match: OpenVSP 3.57.1; clean tree
- Calibration: None.
- Re-run rule: none
- Near-limit rule: None.
- Premises: `geometry.json` holds the wings of the table of #142, `check:` P1 `test_wing_stations`, `if violated:` block; from #142
- Recalibration: none — because it is geometry
- Comparable subsets: None.
- Gate: *Validation* within its tolerances · if not met: PR with the differences
- Noise band: None.
- Generalisation: None.
- Excluded from the gate: the schematic parts (core, pylon, bend of the sharklet)
- Baseline: None — there is no earlier 3D model

## Files
- Create: `config/model3d/a320_3d.yaml`
- Create: `src/mdo/aircraft/model3d.py`
- Create: `src/mdo/aircraft/openvsp_export.py`
- Create: `src/mdo/aircraft/render3d.py`
- Create: `studies/x_openvsp/run.py`, `studies/x_openvsp/study.yaml`
- Create: `results/x_openvsp/models.json`, `results/x_openvsp/aircraft.png`, `results/x_openvsp/wing_change.png`
- Modify: `docs/knowledge/spec/2.4-geometry.md`
- Modify: `SPECIFICATIONS.md`
- Modify: `COMMANDS.md`
- Modify: `STRATEGY.md`
- Tests: `tests/aircraft/test_model3d.py`, `tests/aircraft/test_openvsp_export.py`, `tests/aircraft/test_render3d.py`, `tests/studies/test_x_openvsp_run.py`
- Must not change: `config/reference/`, `config/question3/`, `config/geometry/a320_drawing.yaml`, `src/mdo/aircraft/planform.py`, `pyproject.toml`, every committed result

## Plan steps
Tests that need OpenVSP are skipped when `OPENVSP_DIR` is not set (CI); the PR shows them passing on Ángel's PC.

### P1 — One wing from geometry.json to OpenVSP and back
- **What:** the data file, `Surface`, the wing of `aircraft_parts`, `load_openvsp` and `build_model` for one surface, with `.vsp3`, STEP and mesh.
- **Acceptance criterion:** neo and remodelled wing of *Validation*; the STEP declares metres once and no `.UNSET.`.
- **Tests:** `tests/aircraft/test_model3d.py::test_wing_stations`, `::test_section_points` (thickness of the table; NACA 0012 maximum 0.12 ± 1e-3 near x 0.30),
  `tests/aircraft/test_openvsp_export.py::test_load_errors` (no variable, folder without the API; runs in CI), `::test_import_is_lazy` (runs in CI), `::test_wing_in_openvsp`, `::test_step_in_metres`
- **Still failing after this step (owned by later steps):** None.

### P2 — The whole aircraft
- **What:** the other seven parts, `Body`, `magnified`, one mesh per part.
- **Acceptance criterion:** every box of *Validation*; the eight meshes of an aircraft are different and each lies inside its box or its mirror.
- **Tests:** `tests/aircraft/test_model3d.py::test_parts_of_the_neo`, `::test_ceo_has_the_wing_of_the_neo` (wing and sharklet equal, nacelle not),
  `::test_fuselage_sections` (3.95 × 4.14 m between x 5.85 and 23 m), `::test_magnified` (factors 0, 1 and 5), `::test_fin_area`,
  `tests/aircraft/test_openvsp_export.py::test_aircraft_in_openvsp`, `::test_api_error_raises` (a missing section file)
- **Still failing after this step (owned by later steps):** None.

### P3 — Views in Python
- **What:** `render3d.py`.
- **Acceptance criterion:** silhouettes and occlusion right on solids with a known answer.
- **Tests:** `tests/aircraft/test_render3d.py::test_square_area` (area of a 2 × 1 m rectangle within 1 %, right place), `::test_nearest_wins` (two
  overlapping triangles in both orders), `::test_views` (the nose is up in `TOP`; right-handed axes), `::test_overlay_colours` (the four cases), `::test_empty_is_nan`
- **Still failing after this step (owned by later steps):** None.

### P4 — Study, figures and documents
- **What:** `run.py`; section "3D model" in `2.4-geometry.md` (the two figures, what is measured on the drawing and what is schematic, no twist,
  how to open the STEP in CATIA); SPECIFICATIONS §5 (row OpenVSP 3.57.1, NASA Open Source Agreement, not a Python dependency, not in CI) and the
  studies contract; COMMANDS (`OPENVSP_DIR` and the command); a new row for #143 in the S10 table of STRATEGY, after #142 (it has none yet).
- **Acceptance criterion:** the run writes the outputs (its duration is reported in the PR, not a criterion; the prototype took 21 s on 22 Dec 2026); committed `models.json` equals a fresh run (1e-6 m); strict docs build green.
- **Tests:** `tests/studies/test_x_openvsp_run.py::test_keys`, `::test_committed_against_geometry` (wing boxes against `geometry.json`; runs in CI),
  `::test_true_area` (runs in CI), `::test_no_openvsp_exits` (runs in CI), `::test_page_figures`, `::test_committed_reproducible`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- OpenVSP builds and Python draws — because its screenshots end the process on this PC and Python's are the same on any machine.
- OpenVSP is a program on Ángel's PC found by `OPENVSP_DIR`, not a dependency — because it is not on PyPI and the CI does not need it. (AH, #137)
- The three aircraft carry the same sharklets — because the ceo of the model is the sharklet version and the wing is the same. (AH)
- Two views of the change, to scale and magnified five times, the second labelled so — because 0.24 m at the tip hardly shows. (AH)
- Simplified sharklets and schematic pylons; no landing gear, belly fairing or windows. (AH)
- No twist or incidence — because there is no source.
- Dihedral 5.0° and tail dihedral 7° measured on the drawing — because no official value was found.
- `.vsp3`, STEP and STL stay out of git — because they are up to 4 MB each and are made again in a minute.
- Colours of the change: blue neo, red remodelled, with position and key — because red and green are not told apart by everybody.
- Free: private helpers, layout of the figures, shading constants, wording.
- The 3D shapes live in `config/model3d/`, not in `config/geometry/` — because #142 hashes every file of `config/geometry/` and a new one there would invalidate its committed `geometry.json`. (AH, preflight)

## Out of scope
- Aerodynamic runs in VSPAERO, or any number of the model taken from OpenVSP.
- Solids, CATIA parts or renders in CATIA.
- The 2D figures of #142 and the report (#49).

## Validation
- **Independent oracle, analytic:** true area of the wing = S + (S − 2 c_side r)(1/cos 5° − 1), r = 1.975 m: 122.775962 and 124.109851 m²;
  OpenVSP gave 122.775960 and 124.109851 (tolerance 1e-4 m²).
- **Independent oracle, published:** area of the fin above the fuselage 21.50 m² (± 0.05), Jenkinson 21.50, not used to draw it.
- STEP opened by Ángel in CATIA V5 on 22 Dec 2026 with the unit fixed as here: wing span 33 910 mm.
- Boxes of the main surface (± 2e-3 m; y max of the wing exceeds the half span because its tip section leans with the dihedral):

| Aircraft, part | x min | x max | y min | y max | z min | z max |
|---|---|---|---|---|---|---|
| ceo and neo, wing | 12.80423 | 22.07104 | 0 | 16.96206 | −1.23834 | 0.61185 |
| ceo and neo, sharklet | 20.57104 | 23.45004 | 16.955 | 17.92083 | 0.44120 | 2.96436 |
| remodelled, wing | 12.68083 | 22.31967 | 0 | 17.06151 | −1.20257 | 0.61426 |
| remodelled, sharklet | 20.80987 | 23.68887 | 17.055 | 18.02083 | 0.45691 | 2.97310 |
| magnified_5, wing | 12.18723 | 23.31420 | 0 | 17.45923 | −1.05445 | 0.62299 |
| all, fuselage | 0 | 37.57 | −1.975 | 1.975 | −2.07 | 2.07 |
| all, horizontal_tail | 31.50694 | 36.71 | 0 | 6.23094 | 0.43805 | 1.44274 |
| all, fin | 29.512 | 36.685 | −0.31724 | 0.31724 | 1.67 | 7.94 |
| ceo, nacelle | 11.19 | 14.61 | 4.700 | 6.800 | −3.285 | −1.185 |
| neo, nacelle | 11.14 | 14.701 | 4.48175 | 7.01825 | −3.36825 | −0.83175 |
| remodelled, nacelle | 11.14 | 14.675 | 4.49112 | 7.00888 | −3.35888 | −0.84112 |

- Projected span: 33.91, 33.91, 34.11 and 34.91 m (`magnified_5`), ± 1e-4.
- The ceo with sharklets was built with the prototype in the preflight (22 Dec 2026): its boxes are those of the table.
- **Negative controls**, each must be rejected: in `test_committed_against_geometry`, a wing box moved 0.01 m and the neo's box against the
  remodelled wing; in `test_true_area`, the plain area S without the dihedral term; in `test_step_in_metres`, a text with `.UNSET.` or without the metre unit;
  in `test_committed_reproducible`, a box value moved 1e-5 m and a missing key.

## Pre-approved
Pre-approved: packages: OpenVSP 3.57.1 (program already installed on Ángel's PC, found by `OPENVSP_DIR`, not a Python dependency); downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
- P4: done
