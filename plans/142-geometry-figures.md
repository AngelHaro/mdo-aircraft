# 142 — Geometry of the A320ceo, A320neo and remodelled A320: cranked wing, figures and page 2.4

Implementation: S10 · Issue: #142 · Branch: created by the queue
Type: code
Smoke: python studies/x_geometry/run.py --out {run}
Status: queued

## Goal
Question 3 moves the wing by centimetres, and nobody has seen it. This step draws the three aircraft to
scale for the report (#49): planform, wing sections and nacelles. The model optimises a trapezoid; the
drawing uses the real cranked wing, rebuilt from sourced dimensions and scaled to the optimum. It also
writes the only missing theory page, 2.4 Geometry. The OpenVSP model is a later step and reads `geometry.json`.

## Done when
`python studies/x_geometry/run.py` writes `geometry.json`, `planform.png`, `sections.png` and
`nacelles.png` in `results/x_geometry/`, the drawn A320 wing agrees with the printed Airbus dimensions,
the page `2.4-geometry.md` is in the site, and the full suite is green.

## Context to read
- `src/mdo/aircraft/geometry.py` (`wing`, `installation_from_reference`, `nacelle`)
- `src/mdo/aircraft/question3.py` (`_neo_values`, `_neo_design`, `default_settings`)
- `src/mdo/aircraft/balance.py` (`HorizontalTail`, `BalanceReference.from_reference`)
- `config/reference/a320_identity.yaml`, `config/question3/a320_balance.yaml`
- `results/q3_remodelled/optimum.json#best` (`design`, `outputs`)
- `studies/q3_remodelled/run.py` (pattern: CLI, provenance, figures), `tests/studies/test_q3_remodelled_run.py`
- `SPECIFICATIONS.md#geometry`; `docs/knowledge/spec/2.7-weights.md` (style of a page)

## Interfaces
```python
# src/mdo/aircraft/planform.py
@dataclass(frozen=True)
class CrankedReference:
    """What the drawn wing keeps from the A320, m."""

    side_y_m: float  # side of the fuselage, width / 2
    kink_y_m: float
    kink_chord_ratio: float  # kink / side chord
    tip_chord_ratio: float  # tip / side chord
    quarter_chord_x_m: float  # MAC quarter chord from the nose, fixed

    @classmethod
    def from_reference(cls, identity: Any, balance: Any) -> "CrankedReference": ...


@dataclass(frozen=True)
class CrankedWing:
    """Drawn wing: chord constant and unswept inside the fuselage, straight leading edge outside.
    x from the nose, m; angles in rad."""

    area_m2: float
    span_m: float
    y_m: tuple[float, float, float, float]  # 0, side, kink, tip
    leading_edge_x_m: tuple[float, float, float, float]
    chord_m: tuple[float, float, float, float]
    mac_m: float
    sweep_le_rad: float
    sweep_c4_rad: float  # of the outer panel

    def chord_at(self, y_m: float) -> float: ...
    def leading_edge_at(self, y_m: float) -> float: ...


def kink_station_m(
    area_m2: float, span_m: float, side_y_m: float, side_chord_m: float, kink_chord_m: float, tip_chord_m: float
) -> float: ...


def cranked_wing(area_m2: float, span_m: float, sweep_c4_rad: float, reference: CrankedReference) -> CrankedWing: ...


def section_thickness(thickness_mean: float, identity: Any) -> tuple[float, float, float]:
    """t/c at side, kink and tip: the A320's times thickness_mean / 0.119."""


def section(airfoil: Any, chord_m: float, thickness: float) -> tuple[numpy.ndarray, numpy.ndarray, numpy.ndarray]:
    """x, upper z and lower z in m: ordinates times thickness / airfoil.thickness_nd."""


# src/mdo/aircraft/question3.py: _neo_values becomes public, same arguments and result
def neo_values(knobs, mix, settings, reference_dir="config/reference") -> dict[str, Value]: ...
```
Formulas (exact integrals of piecewise-linear chords; r = side_y, k = kink_y, h = span/2):
- Area: S/2 = c_s r + (c_s + c_k)/2 (k − r) + (c_k + c_t)/2 (h − k). `kink_station_m` solves it for k;
  `cranked_wing` solves it for c_s at the fixed k and chord ratios.
- Leading edge: tan Λ_LE = tan Λ_c/4 + (c_k − c_t)/(4 (h − k)); x_LE = x_side + tan Λ_LE max(y − r, 0).
- MAC = (2/S) ∫ c² dy; x_side places MAC/4 behind the mean leading edge (2/S) ∫ c x_LE dy at `quarter_chord_x_m`
  = 17.8015 + 4.1935/4 − 2.53 = 16.319875 m.
- Errors: ValueError for a non-positive or non-finite argument, a kink outside (side, tip), taper ratios outside (0, 1].

Aircraft drawn:

| | Wing | Fan, m | Nacelle width, m | Axis height, m |
|---|---|---|---|---|
| ceo | A320 | 1.7348 (real) | 2.10 | 1.630 |
| neo | A320 | `neo_values(...)["fan_diameter_m"]` | fan × 1.31234 | 1.765 |
| remodelled | `best.design` | `best.outputs.fan_diameter_m` | fan × 1.31234 | 1.765 |

Width ratio and axis height from `installation_from_reference`.

### Data contracts
- `config/geometry/a320_drawing.yaml`, verbatim (loaded with `mdo.common.data.load` on 22 Dec 2026; the
  103 rows of the section give a maximum thickness of exactly 0.1200, at x/c 0.37):
```yaml
# Drawing data of the geometry step. Outside config/reference/ on purpose: a file there would change
# the configuration hash of every committed result. No model reads this file.
# Units in the key suffix: _m metres, _nd dimensionless. Stations from the nose.

stations:
  source:
    document: "Airbus A320 AC, rev. May 01/23"
    read_on: 2026-12-22
    locator: "FIGURE-2-2-0-991-004-A01 sheet 2 (ceo, p. 42 of the PDF) and -009-A01 sheet 2 (neo, p. 46), printed dimensions"
    url: https://www.airbus.com/sites/default/files/2023-05/Airbus-techdata-AC-A320_0523.pdf
  status: verified
  engine_lateral_m: 5.75
  inlet_ceo_m: 11.19             # CFM56
  inlet_neo_m: 11.14             # LEAP-1A

wing_check:                      # printed dimensions of the wing, used only as a check
  source:
    document: "Airbus A320 AC, rev. May 01/23"
    read_on: 2026-12-22
    locator: "same two figures: 1.64 m and 23.45 - 3.22 m at 16.29 m (neo); 1.50 m and 22.40 - 1.82 m at the tip (ceo)"
  status: verified
  outer_lateral_m: 16.29
  outer_chord_m: 1.64
  outer_leading_edge_m: 20.23
  tip_chord_m: 1.50
  tip_leading_edge_m: 20.58

outline:                         # schematic shapes, no printed dimension: background of the planform
  source:
    document: "Airbus A320 AC, rev. May 01/23"
    read_on: 2026-12-22
    locator: "FIGURE-2-2-0-991-009-A01 and -004-A01 sheet 2, measured on the drawing, +-0.1 m"
  status: estimate
  fuselage_station_m: [0.0, 0.86, 1.90, 3.30, 4.70, 5.60, 28.0, 29.40, 32.05, 35.60, 37.10, 37.57]
  fuselage_half_width_m: [0.0, 0.72, 1.31, 1.75, 1.93, 1.975, 1.975, 1.75, 1.33, 0.82, 0.28, 0.0]
  nacelle_length_ceo_m: 3.42
  nacelle_length_neo_m: 3.65

airfoil:                         # drawing hypothesis: the A320 sections are not public
  source:
    document: "Harris, NASA Supercritical Airfoils: A Matrix of Family-Related Airfoils, NASA TP-2969, 1990"
    read_on: 2026-12-22
    locator: "Table XVII, SC(2)-0612"
    url: https://ntrs.nasa.gov/citations/19900007394
  status: verified
  thickness_nd: 0.12
  x_nd: [
    0.000, 0.002, 0.005, 0.010, 0.020, 0.030, 0.040, 0.050, 0.060, 0.070, 0.080, 0.090, 0.100,
    0.110, 0.120, 0.130, 0.140, 0.150, 0.160, 0.170, 0.180, 0.190, 0.200, 0.210, 0.220, 0.230,
    0.240, 0.250, 0.260, 0.270, 0.280, 0.290, 0.300, 0.310, 0.320, 0.330, 0.340, 0.350, 0.360,
    0.370, 0.380, 0.390, 0.400, 0.410, 0.420, 0.430, 0.440, 0.450, 0.460, 0.470, 0.480, 0.490,
    0.500, 0.510, 0.520, 0.530, 0.540, 0.550, 0.560, 0.570, 0.580, 0.590, 0.600, 0.610, 0.620,
    0.630, 0.640, 0.650, 0.660, 0.670, 0.680, 0.690, 0.700, 0.710, 0.720, 0.730, 0.740, 0.750,
    0.760, 0.770, 0.780, 0.790, 0.800, 0.810, 0.820, 0.830, 0.840, 0.850, 0.860, 0.870, 0.880,
    0.890, 0.900, 0.910, 0.920, 0.930, 0.940, 0.950, 0.960, 0.970, 0.980, 0.990, 1.000]
  upper_nd: [
    0.0000, 0.0092, 0.0141, 0.0190, 0.0252, 0.0296, 0.0329, 0.0355, 0.0378, 0.0398, 0.0416,
    0.0432, 0.0447, 0.0460, 0.0472, 0.0484, 0.0495, 0.0505, 0.0514, 0.0523, 0.0531, 0.0538,
    0.0545, 0.0551, 0.0557, 0.0563, 0.0568, 0.0573, 0.0577, 0.0581, 0.0585, 0.0588, 0.0591,
    0.0593, 0.0595, 0.0597, 0.0599, 0.0600, 0.0601, 0.0602, 0.0602, 0.0602, 0.0602, 0.0602,
    0.0601, 0.0600, 0.0599, 0.0598, 0.0596, 0.0594, 0.0592, 0.0589, 0.0586, 0.0583, 0.0580,
    0.0576, 0.0572, 0.0568, 0.0563, 0.0558, 0.0553, 0.0547, 0.0541, 0.0534, 0.0527, 0.0520,
    0.0512, 0.0504, 0.0495, 0.0486, 0.0476, 0.0466, 0.0456, 0.0445, 0.0434, 0.0422, 0.0410,
    0.0397, 0.0384, 0.0371, 0.0357, 0.0343, 0.0328, 0.0313, 0.0297, 0.0281, 0.0265, 0.0248,
    0.0231, 0.0213, 0.0195, 0.0176, 0.0157, 0.0137, 0.0117, 0.0096, 0.0075, 0.0053, 0.0031,
    0.0008, -0.0016, -0.0041, -0.0067]
  lower_nd: [
    0.0000, -0.0092, -0.0141, -0.0190, -0.0252, -0.0296, -0.0329, -0.0355, -0.0378, -0.0398,
    -0.0416, -0.0432, -0.0447, -0.0460, -0.0473, -0.0485, -0.0496, -0.0506, -0.0515, -0.0524,
    -0.0532, -0.0540, -0.0547, -0.0554, -0.0560, -0.0565, -0.0570, -0.0575, -0.0579, -0.0583,
    -0.0586, -0.0589, -0.0592, -0.0594, -0.0595, -0.0596, -0.0597, -0.0598, -0.0598, -0.0598,
    -0.0598, -0.0597, -0.0596, -0.0594, -0.0592, -0.0589, -0.0586, -0.0582, -0.0578, -0.0573,
    -0.0567, -0.0561, -0.0554, -0.0546, -0.0538, -0.0529, -0.0519, -0.0509, -0.0497, -0.0485,
    -0.0472, -0.0458, -0.0444, -0.0429, -0.0414, -0.0398, -0.0382, -0.0365, -0.0348, -0.0330,
    -0.0312, -0.0294, -0.0276, -0.0258, -0.0240, -0.0222, -0.0204, -0.0186, -0.0168, -0.0150,
    -0.0133, -0.0117, -0.0102, -0.0087, -0.0073, -0.0060, -0.0048, -0.0037, -0.0028, -0.0021,
    -0.0016, -0.0012, -0.0010, -0.0010, -0.0013, -0.0018, -0.0025, -0.0035, -0.0048, -0.0063,
    -0.0081, -0.0102, -0.0125]
```
- `optimum.json`: `best.design` in SI (`wing_area_m2`, `aspect_ratio`, `sweep_c4_rad`,
  `thickness_mean`), span = sqrt(S AR); `best.outputs.fan_diameter_m`. Checked.
- `quarter_chord_x_m` uses the balance stations, which start 2.53 m ahead of the nose
  (`engine_position.nose_station_m`); the tail comes from `BalanceReference.tail` (from #141).
- No join between files.

### Measurement
- Reference: the values of *Validation* (design session, `main` at 8ab3d29)
- Comparison key: aircraft, then field
- Conditions that must match: clean tree
- Calibration: None.
- Re-run rule: none
- Near-limit rule: None.
- Premises: from #141: `results/q3_remodelled/optimum.json#best.design` keeps the design of #40 (drawn wing within 1e-4 m), `check:` P2 `test_remodelled_wing`, `if violated:` block
- Recalibration: none — because it is geometry
- Comparable subsets: None.
- Gate: *Validation* within its tolerances · if not met: PR with the differences
- Noise band: None.
- Generalisation: None.
- Excluded from the gate: the schematic outlines
- Baseline: None — there is no earlier geometry result

## Files
- Create: `config/geometry/a320_drawing.yaml` — the data above
- Create: `src/mdo/aircraft/planform.py` — the interfaces above
- Create: `studies/x_geometry/run.py`, `studies/x_geometry/study.yaml`
- Create: `results/x_geometry/geometry.json`, `planform.png`, `sections.png`, `nacelles.png`
- Create: `docs/knowledge/spec/2.4-geometry.md`
- Modify: `src/mdo/aircraft/question3.py` — `_neo_values` → `neo_values`, callers included; the local variable `neo_values` of `question3_problem` is renamed (`neo_outputs`), or it would shadow the function (UnboundLocalError)
- Modify: `SPECIFICATIONS.md` (§Geometry: the drawn wing; §2.11 studies contract), `COMMANDS.md`, `STRATEGY.md`
- Tests: `tests/aircraft/test_planform.py`, `tests/studies/test_x_geometry_run.py`; `tests/aircraft/test_question3.py` (one test)
- Must not change: `src/mdo/aircraft/geometry.py`, `config/reference/`, `config/question3/`, every committed result — the model keeps its trapezoid

## Plan steps

### P1 — The A320 wing against Airbus
- **What:** the data file, `CrankedReference`, `kink_station_m`, `cranked_wing`.
- **Acceptance criterion:** the A320 column of *Validation* within 1e-5 m; the printed Airbus dimensions within 0.02 m.
- **Tests:** `tests/aircraft/test_planform.py::test_kink_station`, `::test_a320_wing`,
  `::test_a320_against_airbus` (with the negative control of *Validation*: chord on the centreline, side_y 1e-9 m, rejected by the 0.02 m check on the leading edge at 16.29 m), `::test_trapezoid_limit` (kink on the straight line between side and tip:
  area, MAC and quarter chord equal a hand-integrated trapezoid plus the rectangle), `::test_numeric_integration` (area, MAC
  and mean leading edge against 200 000 strips, 1e-8), `::test_bad_arguments_raise`
- **Still failing after this step (owned by later steps):** `tests/aircraft/test_planform.py::test_remodelled_wing`, `::test_sections` (P2), `tests/studies/test_x_geometry_run.py` (P3)

### P2 — The remodelled wing, the sections and the neo fan
- **What:** `section_thickness`, `section`, `neo_values`.
- **Acceptance criterion:** the remodelled column of *Validation* within 1e-4 m (kink y and half span included), thicknesses and sections within 0.1 mm.
- **Tests:** `tests/aircraft/test_planform.py::test_remodelled_wing`, `::test_sections`, `::test_section_thickness`,
  `tests/aircraft/test_question3.py::test_neo_values_public`
- **Still failing after this step (owned by later steps):** `tests/studies/test_x_geometry_run.py` (P3)

### P3 — Study and figures
- **What:** `run.py [--out DIR]`, `study.yaml` (paths of the inputs and outputs). `config_hash` over
  `config/reference/*.yaml`, `config/question3/*.yaml`, `config/geometry/a320_drawing.yaml`, both calibration files and `optimum.json`.
  - `geometry.json`: `commit`, `config_hash`, `aircraft` (`ceo`, `neo`, `remodelled`: `wing` with every
    `CrankedWing` field, `section_thickness`, `fan_diameter_m`, `nacelle_width_m`, `nacelle_axis_height_m`,
    `nacelle_clearance_m`, `nacelle_length_m`, `inlet_x_m`), `differences` (remodelled − neo at side, kink and tip:
    leading and trailing edge, chord, thickness in m), `airbus_check` (drawn, printed, difference), `real_neo_fan_m`.
  - `planform.png`: top view to scale, three panels: whole aircraft with the A320 wing filled and the
    remodelled one as an outline; tip; leading edge at the side. Dimensions on the detail panels.
  - `sections.png`: side, kink and tip, same scale in the three, A320 filled and remodelled as an outline,
    thickness in mm on each.
  - `nacelles.png`: front view of the three nacelles side by side on the ground line, with the minimum
    clearance (0.457 m), fan and clearance on each, and the real LEAP fan (1.981 m) as a dashed circle on the neo.
  - Nacelle length: drawing value × fan / real fan (1.7348 or 1.9812 m). Fuselage, tail and nacelle
    outlines are labelled "schematic" in the caption of the page.
  - 150 dpi, equal axes, the same colour for the same aircraft in the three figures, English labels.
- **Acceptance criterion:** the run writes exactly the four files in < 1 min; the committed JSON equals a fresh run
  (1e-9 relative, 1e-6 for the neo fan, 1e-5 for the neo `nacelle_width_m`, `nacelle_length_m` and `nacelle_clearance_m`, which derive from it), commit apart.
- **Tests:** `tests/studies/test_x_geometry_run.py::test_outputs`, `::test_keys`, `::test_committed_reproducible`
  (negative controls: a chord × (1 + 1e-6), a missing key), `::test_equal_axes`
- **Still failing after this step (owned by later steps):** None.

### P4 — Page 2.4 and documents
- **What:** `2.4-geometry.md`: the reference trapezoid of the model (equations of `geometry.py`, wetted
  areas, nacelle clearance) and why it is enough; the drawn wing, its hypotheses, the check against Airbus; table
  and figures of the three aircraft; what is schematic. SPECIFICATIONS, COMMANDS and the STRATEGY row.
- **Acceptance criterion:** strict docs build green; the three figures appear in the page.
- **Tests:** `tests/studies/test_x_geometry_run.py::test_page_figures` (the page links the three figures and they exist), and `tools/build_docs.py --no-open`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Three aircraft: ceo, neo, remodelled — because the visible change is the engine from ceo to neo, and the wing is the one of question 3. (AH)
- Cranked wing in the drawing, trapezoid in the model — because the drawing must look like an A320 and the results must not change. (AH)
- 6.07 m is the chord at the side of the fuselage — because the Airbus figure dimensions it there.
- Leading edge straight outside the fuselage, no sweep inside — because with it two printed dimensions that were not used come out within 4 mm.
- Remodelled wing: kink at the same y, same chord ratios, MAC quarter chord fixed — because SPECIFICATIONS §1.5 keeps kink and taper, and #39 (10a, 13a) fixes the quarter chord.
- Neo drawn with the fan of the model, the real one noted — because the difference shown must be the redesign (14 mm), not the 48 mm by which the model misses the real fan. (AH, 2a)
- Section NASA SC(2)-0612 scaled in thickness, no twist — because the A320 sections and twist are not public; it is a drawing hypothesis and the page says so. (AH)
- Free: colours, layout of the panels, private helpers, wording.
- `config_hash` reads `config/geometry/a320_drawing.yaml`, not the whole folder — because #143 adds `a320_3d.yaml` there, which this study does not read, and must not change this result. (AH, preflight)
- Remodelled wing checked to 1e-4 m, the A320 to 1e-5 m — because #141 solves the optimum again and its starts already scatter by 2e-6 m at KKT residuals below 1e-7, while the gate accepts 1e-6. (AH, preflight)
- `inlet_x_m`: `inlet_ceo_m` for the ceo, `inlet_neo_m` for the neo and the remodelled aircraft — because the remodelled aircraft keeps the engine position of the neo. (AH, preflight)

## Out of scope
- OpenVSP, STEP, any 3D view — next step, on Ángel's laptop.
- Feeding the cranked wing, its MAC or its sections back into the model.
- Sharklets, flaps, landing gear, windows; twist and dihedral.
- The report (#49).

## Validation
- **Independent oracle, Airbus AC** (printed dimensions, none used to build the wing): at y 16.29 m chord 1.6407 m
  against 1.64 and leading edge 20.2263 m against 20.23; tip leading edge 20.5710 m against 20.58. MAC
  4.1976 m against 4.19 (ATA 57) and 4.1935 (weight and balance).
- **Negative control:** with the 6.07 m chord on the centreline (side_y → 0 with the same kink equation)
  the leading edge at 16.29 m is 20.319 m, 0.089 m off the printed one: the check sees it (MAC 4.084 m).
- Values of the design session (22 Dec 2026), m:

| | A320 | Remodelled |
|---|---|---|
| kink y | 6.270120 | 6.270120 |
| half span | 16.955000 | 17.055000 |
| chord side / kink / tip | 6.070000 / 3.760000 / 1.500000 | 6.109672 / 3.784574 / 1.509804 |
| MAC | 4.197563 | 4.218943 |
| leading-edge sweep, deg | 27.405779 | 28.327369 |
| leading edge side / kink / tip | 12.804230 / 15.031158 / 20.571041 | 12.680831 / 14.996163 / 20.809869 |
| trailing edge side / kink / tip | 18.874230 / 18.791158 / 22.071041 | 18.790503 / 18.780737 / 22.319673 |
| thickness side / kink / tip, mm | 919.605 / 441.800 / 162.600 | 847.832 / 407.319 / 149.910 |

- Nacelles, m: neo fan 1.932794, clearance 0.496763 (`neo_values`, 1e-5); remodelled fan 1.918539, width 2.517768,
  clearance 0.506116 (equal to `best.outputs.nacelle_clearance_m`); ceo clearance 0.580.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
- P4: done
