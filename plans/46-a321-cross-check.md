# 46 — A321ceo/neo cross-check with the A320 calibration

Implementation: S10 · Issue: #46 · Branch: created by the queue
Type: measurement
Smoke: python studies/x_a321/run.py --out {run}
Status: queued

## Goal
Every knob of the model was fitted on the A320. This step predicts the range of the A321ceo and
A321neo and their fuel on the four Lido routes **without retuning anything**, and reports the error.
One number of the model changes: the fuselage length (37.57 → 44.51 m). Weights and points are those
Airbus publishes. It tests the scaling of the parasite drag with the fuselage and the polar, wave
drag and buffet at higher lift (TOC C_L up to 0.64 against 0.62 on the A320 charts; 0.73 at FL350). The report (#49) uses the
table and the figure. No target: the error is the result.

## Done when
`python studies/x_a321/run.py` writes `cross_check.json` and `payload_range.png` in
`results/x_a321/`, the committed JSON equals a fresh run (commit apart), and the full suite is green
with no file changed in `config/reference/`, `config/calibration/` or another study's results.

## Context to read
- `src/mdo/aircraft/model.py` (`build_aircraft`, `solve_aircraft`, `ModelKnobs`, `Variant`)
- `src/mdo/aircraft/calibration.py` (`load_knobs`, `sharklet_ratio`, `chart_weights`, `CHARTS`)
- `src/mdo/aircraft/weights.py` (`CertificateWeights`)
- `src/mdo/common/data.py` (`load`), `src/mdo/common/units.py`, `src/mdo/common/provenance.py`
- `docs/knowledge/spec/2.10-calibration.md` §Weights of each Airbus chart, §Fence-to-sharklet ratio r_s
- `docs/knowledge/spec/2.8-mission.md` §Closed form
- `studies/q1_mission_mix/run.py`, `studies/q1_mission_mix/study.yaml`,
  `tests/studies/test_q1_mix_run.py` (pattern: CLI, JSON, provenance, reproducibility test)
- `results/q1_validation/prediction_stage2.json` (`chart_ranges_nm`: oracle of P1)

## Interfaces
```python
# src/mdo/aircraft/a321.py
FLIGHT_LEVELS_M: tuple[float, ...]  # FL350, FL330, FL310, FL290 = fl * M_PER_FL, highest first


@dataclass(frozen=True)
class ChartPoint:
    """One point of an Airbus payload-range chart, kg and m."""

    name: str  # "ceo_89_A", "ceo_93.5_C", ...
    variant: Variant
    tow_kg: float  # min(MTOW, ZFW + MFW)
    zfw_kg: float  # OEW of the variant + payload
    payload_kg: float
    range_m: float  # Airbus


@dataclass(frozen=True)
class PointResult:
    """The model at one chart point and one initial cruise altitude."""

    altitude_m: float
    range_m: float
    error: float  # model / Airbus - 1
    cl_cruise: float
    lift_to_drag: float
    buffet_margin_ratio: float
    thrust_ceiling_ratio: float


@dataclass(frozen=True)
class RouteResult:
    """The model on one Lido route."""

    altitude_m: float
    trip_fuel_kg: float
    block_fuel_lido_kg: float
    buffet_margin_ratio: float


@dataclass(frozen=True)
class CrossCheck:
    """All the comparisons at one wing area."""

    wing_area_m2: float
    charts: Mapping[str, PointResult]  # buffet rule, by ChartPoint.name
    charts_fl350: Mapping[str, PointResult]
    rms_error: float  # of charts
    rms_error_fl350: float
    lido: Mapping[str, Mapping[str, RouteResult]]  # variant -> route
    lido_ratio_error: Mapping[str, float]  # by route: (neo/ceo model) / (neo/ceo Lido) - 1
    lido_difference_error: Mapping[str, Mapping[str, float]]  # variant -> route except JFK-ORD


@contextmanager
def a321_reference_dir(
    fuselage_length_m: float, base_dir: str | os.PathLike[str] = "config/reference"
) -> Iterator[Path]:
    """Temporary copy of ``base_dir`` whose a320_identity.yaml has class_a.fuselage.length_m =
    ``fuselage_length_m``; nothing else changes. Deleted on exit, also after an exception.
    ValueError: length not positive and finite."""


def chart_points(data: Any) -> tuple[ChartPoint, ...]:
    """The nine points of the loaded a321.yaml, in file order (ceo then neo, 89 t then 93.5 t)."""


def highest_feasible(evaluate: Callable[[float], Mapping[str, Value]]) -> tuple[float, Mapping[str, Value]]:
    """(altitude, state) of the first of FLIGHT_LEVELS_M with buffet_margin_ratio >= 1.
    ValueError naming the four ratios when none has it."""


def chart_state(
    variant: Variant,
    tow_kg: float,
    zfw_kg: float,
    altitude_m: float,
    knobs: ModelKnobs,
    reference_dir: str | os.PathLike[str],
    wing_area_m2: float | None = None,
) -> Mapping[str, Value]:
    """Converged fixed-mode state at point "A" with MTOW = TOW and MZFW = ZFW. wing_area_m2 None:
    the A320 wing; else that area at the A320 span (AR = 9.40 * 122.4 / S, read from the identity)."""


def cross_check(
    data: Any,
    knobs: ModelKnobs,
    wing_area_m2: float,
    base_dir: str | os.PathLike[str] = "config/reference",
) -> CrossCheck:
    """All the comparisons. MDANotConverged propagates: no partial result."""
```
Semantics:
- **MFW** = `data.fuel.<variant>.usable_fuel_m3 * data.fuel.density_kg_m3` (ceo 18 879.25 kg, neo
  18 439.65 kg). The model's own `fuel_capacity_kg` stays the A320's: it enters no range or fuel here
  and is not reported.
- **OEW** (one per variant) = MTOW − MFW − payload_B, from the ceo 89 t and the neo 93.5 t charts:
  48 780.75 and 50 740.35 kg. ZFW = OEW + payload at every point, C included.
- **Chart point**: `chart_state`; CertificateWeights(mtow = TOW, mlw = ZFW, mzfw = ZFW) (MLW does not
  enter the range). `wing_area_m2` equal to the identity area is passed as None.
- **Lido route**: `build_aircraft(variant, "fixed", "design", ...)` with range = ESAD and payload =
  Lido OEW + Lido payload − model OEW (model `oew_kg` from `chart_state` at that ZFW, TOW 93 500 kg).
- **Fence** (`sharklets: false`): `k_tsfc * r_s`, r_s = `sharklet_ratio(base_dir)` = 1.04648. In
  Breguet, hold and reserves only (L/D)/TSFC enters, so this equals L/D / r_s.
- **Altitude**: `altitude_cruise_m` through `fixed_values`.
- Lido differences: (trip_i − trip_ORD)_model / (block_i − block_ORD)_Lido − 1 (taxi cancels).
- **Cache quirk:** `model._reference_values` and `calibration._load` cache by directory path, not by content: each
  `a321_reference_dir` call uses a new unique folder (`tempfile`), never a fixed name, or a second length reads the first one.

### Data contracts
- `config/a321/a321.yaml` is created verbatim (checked with `mdo.common.data.load` on 21 Dec 2026: it loads):
```yaml
# A321ceo / A321neo data of the cross-check (#46). Kept out of config/reference/ on purpose: a file
# there would change the configuration hash of every committed result. Only `fuselage` changes the
# model; everything else is the operating condition or the published value it is compared with.
# Units in the key suffix (loader of mdo.common.data): _m, _m2, _l, _t, _nm, _lb, _kg_m3, _nd.

source:
  document: "Airbus, A321 Aircraft Characteristics - Airport and Maintenance Planning (AC), rev. Jul 01/26"
  read_on: 2026-12-21
  url: https://mediaassets.airbus.com/pm_38_916_916230-7u6neg4lfg.pdf?fileName=aca32101-jul-2026.pdf

fuselage:
  source:
    document: "Airbus, A321 AC, rev. Jul 01/26"
    read_on: 2026-12-21
    locator: "section 2-2-0, FIGURE-2-2-0-991-005-A01 (ceo) and -010-A01 (neo), PDF pp. 70 and 72; width 3.95 m and horizontal-tail span 12.45 m as on the A320"
  length_m: 44.51

wing_area:
  # Baseline: same wing as the A320 (Jenkinson, Data A, A321-200: 122.40 m2, span 33.91 m).
  # Sensitivity: the A321 trailing edge was extended; FlightGlobal gives 124 -> 128 m2 for the family.
  baseline:
    source:
      document: "Jenkinson, Simpkin and Rhodes, Civil Jet Aircraft Design, Data A, Table 1 (Airbus), A321-200"
      read_on: 2026-12-21
      url: https://booksite.elsevier.com/9780340741528/appendices/data-a/table-1/table.htm
    area_m2: 122.4
  extended:
    source:
      document: "FlightGlobal, Analysis: how Airbus is redesigning the A321XLR high-lift system"
      read_on: 2026-12-21
      url: https://www.flightglobal.com/news/articles/analysis-how-airbus-is-redesigning-the-a321xlr-hig-459156
    status: to_check
    area_m2: 128.0

fuel:
  source:
    document: "Airbus, A321 AC, rev. Jul 01/26"
    read_on: 2026-12-21
    locator: "section 2-1-1, p. 5: wing + centre tank, no additional centre tank; A321CEO CFM 15 850 + 8 200 l, A321NEO 15 290 + 8 200 l; density 0.785 kg/l"
  ceo: {usable_fuel_l: 24050}
  neo: {usable_fuel_l: 23490}
  density_kg_m3: 785.0

# Payload-range, ISA, no additional centre tank. Points: A = max payload, B = MTOW with full tanks,
# C = zero payload with full tanks. The ceo 93.5 t chart has no B: at A the tanks are already full
# below MTOW. Read from the vector paths of the figures (range from the NM axis).
payload_range:
  source:
    document: "Airbus, A321 AC, rev. Jul 01/26"
    read_on: 2026-12-21
    locator: "section 3-2-1, FIGURE-3-2-1-991-020-A01 (ceo, sharklet, PDF p. 203) and -021-A01 (neo, PDF p. 204)"
  note: "given for information only (Airbus); the NM and km axes of the figures disagree by up to 1.5 % above 2 000 km; engine not named"
  ceo:
    mtow_89000:
      A: {payload_t: 22.72, range_nm: 2126}
      B: {payload_t: 21.34, range_nm: 2371}
    mtow_93500:
      A: {payload_t: 25.00, range_nm: 2252}
      C: {payload_t: 0.0, range_nm: 3259}
  neo:
    mtow_89000:
      A: {payload_t: 23.00, range_nm: 2246}
      B: {payload_t: 19.75, range_nm: 2815}
    mtow_93500:
      A: {payload_t: 25.01, range_nm: 2498}
      B: {payload_t: 24.32, range_nm: 2688}
      C: {payload_t: 0.0, range_nm: 3747}

# Same flight plans as lido_flight_plans of config/reference/a320_design_data.yaml (LRC, 85 % June
# winds, taxi out 20 min). Lists in route order. block_fuel = the article's USG x 6.55 lb/USG:
# 2017, 2753, 3906, 5481 (A321-211) and 1670, 2281, 3241, 4755 (A321-251N).
lido_flight_plans:
  source:
    document: "Aircraft Commerce no. 123 (2019), A320 family flight operations analysis"
    read_on: 2026-12-21
    url: https://www.aircraft-commerce.com/wp-content/uploads/aircraft-commerce-docs/General%20Articles/2019/123_FLTOPS_A.pdf
    locator: "p. 28, specifications table (row Fitted winglets: A321-211 without, A320-214 with); p. 31, A321-211 not equipped with sharklets; fuel-burn table"
  routes: [JFK-ORD, JFK-MCI, JFK-DEN, JFK-LAX]
  ceo:                           # A321-211, CFM56-5B3/3
    sharklets: false
    oew_lb: 110000
    esad_nm: [759, 1082, 1599, 2385]
    payload_lb: [42504, 42504, 42504, 33942]
    block_fuel_lb: [13211.35, 18032.15, 25584.3, 35900.55]
  neo:                           # A321-251N, LEAP-1A32
    sharklets: true
    oew_lb: 116161
    esad_nm: [760, 1088, 1607, 2385]
    payload_lb: [44352, 44352, 44352, 44352]
    block_fuel_lb: [10938.5, 14940.55, 21228.55, 31145.25]
```
- No join with another file. `routes` and every Lido list have 4 entries — checked.
- "Every chart has A": yes. B is missing in ceo 93.5 t (tanks full at A, 92 660 kg < MTOW); C is
  missing at 89 t (same point as the 93.5 t one). `chart_points` takes the points present.
- Chart OEW + payload_A against the certified MZFW (AC 2-1-1): ceo 89 t 71 500.75 vs 71 500 kg
  (WV000); ceo 93.5 t 73 780.75 vs 73 800 (WV011); neo 93.5 t 75 750.35 vs 75 600 (WV053).
- Known limits of the data, to be written in the doc: NM and km axes disagree by up to 1.5 %; the
  neo A–B slopes are 5.71 kg/NM (89 t) and 3.63 kg/NM (93.5 t), which cannot both be right.

### Run
- Command (as in COMMANDS.md): `PY studies/x_a321/run.py`
- Duration: expected < 1 min (prototype: 5 s), maximum 5 min
- Mini-run first: None (the full run is the mini-run).
- Gate: none on the errors (gate G6 asks only for the report); the *Validation* values must hold ·
  Fallback: PR with the breakdown.
- Committed: `results/x_a321/cross_check.json`, `results/x_a321/payload_range.png` · Data facts accepted without blocking: any.

### Measurement
- Reference: design-session prototype on `main` at 229d096, numbers in *Validation*.
- Comparison key: chart point name; variant and route.
- Conditions that must match: clean tree; knobs of `config/calibration/ceo.yaml` and `neo.yaml`.
- Calibration: None.
- Re-run rule: None.
- Near-limit rule: None (the ratio closest to 1 is 1.0020, neo JFK-LAX; the MDA is converged to 1e-8).
- Premises: the A320 charts give the committed ranges through `chart_state` and the rule returns FL350 for all of them, `check:` P1 `test_a320_through_overlay`, `if violated:` block; every A321 case has a feasible level, `check:` P2 `test_cross_check_charts` and `test_cross_check_lido`, `if violated:` block
- Recalibration: none — because the step exists to test the calibration as it is.
- Comparable subsets: None.
- Gate: reproduction of the *Validation* values within their tolerance · if not met: PR with the breakdown, no tuning.
- Noise band: None.
- Generalisation: None.
- Excluded from the gate: every error against Airbus and Lido, and `thrust_ceiling_ratio` (below 1 at
  every neo chart point; the LEAP climb thrust is the #20 prediction); all are reported.
- Baseline: None — there is no earlier A321 result.

## Files
- Create: `config/a321/a321.yaml` — the data above
- Create: `src/mdo/aircraft/a321.py` — the interfaces above
- Create: `studies/x_a321/run.py`, `studies/x_a321/study.yaml`
- Create: `results/x_a321/cross_check.json`, `results/x_a321/payload_range.png`
- Create: `docs/knowledge/spec/2.11-a321.md` — method, results, limits
- Modify: `SPECIFICATIONS.md` — §2.3 (the A321 data live in the new folder of this step, not in the reference one; reason: hash), §2.10
  ("A321 variants in #46" → "the A321 runs through `mdo.aircraft.a321`, #46"), §2.11 studies contract
- Modify: `COMMANDS.md` — row of the A321 cross-check
- Modify: `STRATEGY.md` — row #46
- Tests: `tests/aircraft/test_a321.py`, `tests/studies/test_x_a321_run.py` (none marked `slow`: seconds)
- Must not change: `config/reference/`, `config/calibration/`, `config/question3/`,
  `src/mdo/aircraft/model.py`, `src/mdo/aircraft/calibration.py`, `results/q1_validation/` — the claim
  is "same model"; `tests/aircraft/test_model.py` keeps rejecting `a321neo`

## Plan steps

### P1 — One chart point end to end
- **What:** `config/a321/a321.yaml`, `a321_reference_dir`, `chart_points`, `highest_feasible`, `chart_state`.
- **Acceptance criterion:** with `a321_reference_dir(37.57)` the A and B points of the four A320
  charts (weights of `chart_weights`) give the model ranges of `prediction_stage2.json` within 1e-6
  relative, at FL350 by the rule; the nine A321 points give the *Validation* weights; ceo 89 t A gives
  2 104.706 NM at FL330; the temporary folder is gone after the block.
- **Tests:** `tests/aircraft/test_a321.py::test_a320_through_overlay`, `::test_overlay_one_value`
  (the loaded trees of the overlay equal the base ones except that length), `::test_overlay_removed`,
  `::test_chart_points`, `::test_chart_mzfw_against_certificate` (within 160 kg),
  `::test_highest_feasible` (fake `evaluate`: first level ≥ 1, ratio exactly 1 accepted, none → ValueError),
  `::test_one_point`
- **Still failing after this step (owned by later steps):** `tests/aircraft/test_a321.py::test_cross_check_*` (P2), `tests/studies/test_x_a321_run.py` (P3)

### P2 — `cross_check`: nine points and four routes
- **What:** `CrossCheck` at one wing area: charts by the rule and at FL350, Lido fuels, ratios and differences.
- **Acceptance criterion:** the *Validation* tables at 122.4 and 128 m² hold; the negative control moves
  the errors as stated.
- **Tests:** `tests/aircraft/test_a321.py::test_cross_check_charts`, `::test_cross_check_wing_area`,
  `::test_cross_check_lido`, `::test_cross_check_fuselage_control`
- **Still failing after this step (owned by later steps):** `tests/studies/test_x_a321_run.py` (P3)

### P3 — Study, committed results and documents
- **What:**
  - `run.py [--out DIR]` and `study.yaml` (reference_dir, calibration, neo_calibration, a321_data,
    outputs). `config_hash` over `config/reference/*.yaml`, both calibration files and
    `config/a321/a321.yaml`. JSON keys: `commit`, `config_hash`, `knobs`, `sharklet_ratio`,
    `points` (name → tow_kg, zfw_kg, payload_kg, airbus_range_nm), `baseline`, `extended_wing` (both:
    the `CrossCheck` fields, ranges as `range_nm`, altitudes as `flight_level_fl`).
  - `payload_range.png` (150 dpi), one panel per variant: Airbus points and model points at the same
    payload (baseline, rule), the FL350 model points hollow, each model point labelled with its error in %.
  - `2.11-a321.md`: what changes and why one number is enough; the altitude rule and its reason; tables
    of errors (rule, FL350, 128 m²) and Lido; what the check supports and what it does not (*Limits*
    of *Decisions*).
  - Standard output: one line per point and per route.
- **Acceptance criterion:** the run writes exactly the two files; the committed JSON equals a fresh
  run at 1e-6 relative (errors 1e-6 absolute), commit apart; strict docs build green.
- **Tests:** `tests/studies/test_x_a321_run.py::test_outputs`, `::test_committed_reproducible`
  (negative controls: a range × (1 + 1e-5), an error + 1e-5, a removed point, an extra key → each reported)
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Initial cruise altitude = highest of FL350/330/310/290 with `buffet_margin_ratio` ≥ 1 (1.3 g) — because
  at FL350 seven of the nine points violate the margin (0.87–0.92) and could not be flown; the rule gives FL350 on
  every A320 chart, so it is consistent with the calibration. FL350 is reported next to it. The rule
  was proposed after seeing both results in the design session, and `2.11-a321.md` says so. (AH)
- The thrust ceiling does not enter the rule — because it is below 1 for the A320neo too (0.88, known
  limitation of #20); it is reported. (AH)
- Baseline wing 122.4 m² (Jenkinson); 128 m² at the same span as sensitivity — because the sources
  disagree and the chart errors move by less than 1.2 points and the Lido errors by less than 1.7 points. With 128 m² the tail and the wing weight stay
  the A320's: only the wing drag and C_L change. (AH)
- Compared: the nine points without additional centre tanks and the four Lido routes. (AH)
- A321 data in `config/a321/` and an overlay of the reference folder, without touching the model —
  because it proves the model is the same and keeps the hash of the committed results. (AH)
- One OEW per variant, neo from the 93.5 t chart — because Airbus draws one aircraft; the 89 t chart gives
  70 kg more, below its reading accuracy.
- Same engine data as the A320 (CFM56-5B4, LEAP-1A26) — because "nothing retuned" is the test and the
  ratings of each family share the fan diameter. The -5B3 of the A321 (CFM fact sheet: BPR 5.4, OPR 35.9 at
  max climb, 6 420 lbf; the -5B4: 5.7, 32.6, 5 630 lbf) has a slightly different TSFC that is not modelled.
- Stage-2 knobs (`k_tsfc_leap` of `neo.yaml`) — because they are the knobs of questions 2 and 3; the
  A320 Lido data fitted it, the A321 data did not.
- Limits, written in the doc: the empty weight is an input, not a prediction; Lido fuel includes taxi
  and the model's does not, so only ratios and differences are compared; the neo chart is not
  self-consistent; the engine ratings of the A321 are not modelled; Airbus states no reserves or cruise speed.
- Free: private helpers, figure styling, wording of the printed lines.
- The 128 m² wing area stays `to_check` and `2.11-a321.md` says it is unverified — because it feeds only the
  sensitivity run, never the baseline. (AH, preflight)

## Out of scope
- Any change of a knob, or a verdict pass/fail on the errors.
- Field lengths, approach speed, C_L,max — the A321 has double-slotted flaps and the model's C_L,max is
  calibrated on the A320's single-slotted ones.
- Charts with additional centre tanks, A321neo-ACF, LR and XLR.
- `build_aircraft("a321ceo")` or new variants; an A321 empty-weight model.
- Optimising the A321.

## Validation
- **Independent data:** certified MZFW of the AC against chart OEW + payload_A (*Data contracts*).
- **Oracle of the overlay (P1):** from #97: `results/q1_validation/prediction_stage2.json#chart_ranges_nm`,
  model values of `chart_{ceo_78,ceo_73.5,neo_79,neo_73.5}_{A,B}`, 1e-6 relative (prototype: 0).
- Prototype, 122.4 m² (ranges and fuels ± 1e-5 relative; errors ± 0.002 points):

| Point | TOW (kg) | ZFW (kg) | Rule: FL | Range (NM) | Error (%) | FL350 error (%) |
|---|---|---|---|---|---|---|
| ceo_89_A | 89 000.00 | 71 500.75 | 330 | 2104.706 | −1.0016 | −2.7958 |
| ceo_89_B | 89 000.00 | 70 120.75 | 330 | 2339.627 | −1.3232 | −3.0982 |
| ceo_93.5_A | 92 660.00 | 73 780.75 | 310 | 2228.589 | −1.0396 | −4.4190 |
| ceo_93.5_C | 67 660.00 | 48 780.75 | 350 | 3324.680 | +2.0153 | +2.0153 |
| neo_89_A | 89 000.00 | 73 740.35 | 330 | 2158.367 | −3.9017 | −5.4706 |
| neo_89_B | 88 930.00 | 70 490.35 | 330 | 2798.937 | −0.5706 | −2.1570 |
| neo_93.5_A | 93 500.00 | 75 750.35 | 310 | 2499.297 | +0.0519 | −3.2636 |
| neo_93.5_B | 93 500.00 | 75 060.35 | 310 | 2632.455 | −2.0664 | −5.3020 |
| neo_93.5_C | 69 180.00 | 50 740.35 | 350 | 3836.551 | +2.3899 | +2.3899 |

  RMS 1.9273 % (rule), 3.6524 % (FL350).
- Prototype, 128 m², rule, in the same order: FL 330, 330, 330, 350, 330, 330, 310, 310, 350; errors
  −1.2546, −1.5674, −2.1818, +1.3639, −4.1420, −0.8040, −0.2997, −2.4069, +1.7955 %; RMS 2.0429 %.
- Prototype, Lido at 122.4 m² (ORD, MCI, DEN, LAX): ceo trip fuel 5229.152, 7369.784, 10859.825,
  15622.122 kg at FL 350, 350, 330, 330; neo 4421.502, 6180.796, 9052.164, 13577.765 kg at FL 350,
  330, 330, 330; ratio errors +2.1240, +1.2210, +0.4576, +0.1838 %; difference errors ceo −2.1058,
  +0.3278, +0.9845 %, neo −3.0852, −0.7890, −0.1022 %.
- **Negative control:** with the A320 length (37.57 m) in the overlay and the rule, the nine errors are
  +2.14, +1.76, +2.23, +5.59, −0.90, +2.42, +3.24, +1.03, +5.82 % (± 0.01 points): the check
  sees the fuselage.
- Prototype, Lido at 128 m² (ORD, MCI, DEN, LAX; same tolerances): ceo trip fuel 5244.620, 7387.355, 10965.381,
  15800.488 kg at FL 350, 350, 350, 350; neo 4430.871, 6215.260, 9137.917, 13603.002 kg at FL 350, 350, 350,
  330; ratio errors +2.0386, +1.5433, +0.4331, −0.7630 %; difference errors ceo −2.0096, +1.9330, +2.5673 %,
  neo −1.7028, +0.8475, +0.0710 %. Source: preflight run of the spec's algorithm.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
