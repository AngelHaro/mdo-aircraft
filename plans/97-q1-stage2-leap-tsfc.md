# 97 — Question 1 stage 2: LEAP installed cruise TSFC fitted on the Lido flight plans

Implementation: S6 · Issue: #97 · Branch: s06-97-q1-stage2-leap-tsfc (built by AH-agent in session, not by the queue)
Type: measurement
Smoke: None.
Status: in review

## Goal
Option B of `decisions/D-AH-20261218-1400-1-g3-gap-location.md` (chosen by AH, 18 Dec 2026). Question 1
gets two stages. Stage 1 is the pure prediction of #32/#33, unchanged. Stage 2 adds one engine knob,
`k_tsfc_leap`, the installed cruise TSFC of the LEAP-1A26 relative to its cycle, fitted only on the
Lido neo / ceo fuel ratios; the Airbus neo charts stay out of the fit and validate it (gate G3). The
stage-2 neo is the calibrated starting point of question 2 (#35).

## Done when
`python studies/q1_validation/run.py` writes both stages and prints the stage-2 gate G3 verdict, the
committed `config/calibration/neo.yaml` equals a fresh fit within 1e-9, and the full suite is green.

## Context to read
- `decisions/D-AH-20261218-1400-1-g3-gap-location.md`, `decisions/D-AH-20261218-1330-1-eedb-engine-check.md`
- `docs/knowledge/spec/2.11-question1.md` (whole), `docs/knowledge/spec/2.10-calibration.md` (block 2, `k_tsfc`)
- `src/mdo/aircraft/model.py` (`ModelKnobs`, `build_aircraft`), `src/mdo/aircraft/calibration.py`
  (`load_knobs`, `write_calibration`), `src/mdo/aircraft/question1.py` (`_lido_fuel_kg`, `_lido`,
  `predict_neo`, `gate_g3_failures`, `decompose_gain`), `studies/q1_validation/run.py`, `study.yaml`

## Interfaces
```python
# src/mdo/aircraft/model.py
@dataclass(frozen=True)
class ModelKnobs:
    ...
    k_tsfc_leap: float = 1.0  # extra factor on the installed cruise TSFC of the LEAP-1A26 only

# src/mdo/aircraft/calibration.py
def load_knobs(
    path: str | os.PathLike[str] = "config/calibration/ceo.yaml",
    neo_path: str | os.PathLike[str] | None = None,
) -> ModelKnobs:
    """ceo knobs from ``path`` (every field but ``k_tsfc_leap``); ``k_tsfc_leap`` from ``neo_path``
    (key ``knobs.k_tsfc_leap``), 1.0 when ``neo_path`` is None. Raises ValueError as before, and for
    a ``neo_path`` whose ``knobs`` mapping is not exactly {k_tsfc_leap: finite number > 0}."""

# src/mdo/aircraft/question1.py
LEAP_FIT_BRACKET: tuple[float, float] = (0.85, 1.15)
LEAP_FIT_TOL: float = 1e-10  # width of the final bracket of k_tsfc_leap

@dataclass(frozen=True)
class LeapTsfcFit:
    k_tsfc_leap: float
    lido_ratio_residuals: Mapping[str, float]  # "lido_ratio_<route>" at the fitted value
    mean_residual: float                       # their mean (≈ 0 by construction)
    cruise_tsfc_ratio: float                   # installed cruise TSFC neo / ceo, JFK-DEN mission

def fit_leap_tsfc(knobs: ModelKnobs, reference_dir: str | os.PathLike[str] = "config/reference") -> LeapTsfcFit:
    """Bisection on k_tsfc_leap in LEAP_FIT_BRACKET so that the mean of the four lido_ratio residuals
    is zero; the ceo side is evaluated once at ``knobs``. Raises ValueError if the root is not
    bracketed; MDANotConverged from the model."""

def write_neo_calibration(fit: LeapTsfcFit, path: str | os.PathLike[str] = "config/calibration/neo.yaml", commit: str = "unknown") -> None:
    """YAML: source (document, commit, read_on), knobs {k_tsfc_leap}, lido_ratio_residuals,
    mean_residual, cruise_tsfc_ratio."""
```
`run.py`: new flag `--stage {1,2,both}` (default `both`). Stage 1 writes the files of #32/#33 with the
knobs of `ceo.yaml` (unchanged behaviour). Stage 2 uses `load_knobs(ceo, neo_path)` and writes
`prediction_stage2.json`, `payload_range_stage2.png`, `decomposition_stage2.json`,
`decomposition_stage2.png` (names in `study.yaml`), printing
`Gate G3 (stage 2), prediction half: met|not met (...)`.
The stage-2 configuration hash covers the reference files, `ceo.yaml` and `neo.yaml`.

### Data contracts
- Lido plans: `a320_design_data.yaml`, `lido_flight_plans`, routes JFK-ORD/MCI/DEN/LAX for both
  variants (as used by `_lido` since #32; key sets equal, 4 = 4).
- The ratio compares model trip fuel with Lido block fuel. Assumed: taxi + APU fuel has the same
  neo / ceo ratio as the trip fuel (0.858); the ICAO idle fuel flows give 0.875 for the engine part,
  the APU part is equal. With that split the knob is 0.958–0.959 at the low end of the article's
  635–2 111 lb and 0.942–0.945 at the high end if 580–710 kg of it is APU fuel (then 79 t C leaves
  the ±5 % band) — reported in 2.11 *Stage 2* (review of #97), not fitted.

### Run
- Command: `python studies/q1_validation/run.py` (both stages) after fitting `neo.yaml`
  (`python -m mdo.aircraft.question1 --fit-leap-tsfc`).
- Duration: expected 2 min, maximum 10 min.
- Gate: stage-2 G3 (blueprint: neo points within ±5 %, K ratio within 3 points of Airbus) · if not met:
  report, no further tuning.
- Committed: `config/calibration/neo.yaml`, the four stage-2 result files, stage-1 files regenerated
  (hash only).

### Measurement
- Reference: the diagnosis of the decision record (f = 0.9599 → K −0.32 points; 79 t A −1.12, B −0.39,
  C +4.70 %; 73.5 t A +3.40, B +0.50 %).
- Conditions that must match: `ceo.yaml` unchanged (`git diff --stat` empty), clean tree for the
  committed runs.
- Premises: (1) the fitted value agrees with the diagnosis, 0.9599 ± 0.0005; check: P2 test; if
  violated: report-only. (2) Stage 1 unchanged: stage-1 JSON equal to main within 1e-9 apart from
  commit/hash; check: P1 test; if violated: block.
- Gate: G3 stage 2 as above; 79 t C (+4.7 %) is within 0.3 points of the limit and is reported as near
  the limit (chart reading noise ±10 NM, 0.2 %).
- Recalibration: none — the ceo knobs are untouched.
- Comparable subsets: None. · Excluded from the gate: none.

## Files
- Modify: `src/mdo/aircraft/model.py` — knob and its use in `build_aircraft` (LEAP engine only)
- Modify: `src/mdo/aircraft/calibration.py` — `load_knobs(neo_path)`
- Modify: `src/mdo/aircraft/question1.py` — `LeapTsfcFit`, `fit_leap_tsfc`, `write_neo_calibration`, `__main__`
- Create: `config/calibration/neo.yaml`
- Modify: `studies/q1_validation/run.py`, `studies/q1_validation/study.yaml`
- Create: `results/q1_validation/prediction_stage2.json`, `payload_range_stage2.png`,
  `decomposition_stage2.json`, `decomposition_stage2.png`; regenerate the stage-1 files
- Modify: `docs/knowledge/spec/2.11-question1.md`, `SPECIFICATIONS.md` (§2.11 row, studies),
  `docs/blueprint/blueprint.md` (G3 rows), `STRATEGY.md` (#97 row)
- Tests: `tests/aircraft/test_question1.py`, `tests/aircraft/test_calibration.py`,
  `tests/aircraft/test_model.py`, `tests/studies/test_q1_run.py`
- Must not change: `config/calibration/ceo.yaml`, `config/reference/` — the ceo calibration and the data

## Plan steps

### P1 — Knob `k_tsfc_leap` and the neo calibration file reader
- **What:** `ModelKnobs.k_tsfc_leap` (default 1.0); `build_aircraft` passes
  `k_tsfc * k_tsfc_leap` to the propulsion discipline when the engine is `leap_1a26`, `k_tsfc` otherwise;
  `load_knobs(path, neo_path)` as in *Interfaces*.
- **Acceptance criterion:** ceo states are bitwise unchanged for any `k_tsfc_leap`; the neo cruise TSFC
  scales exactly with it; `load_knobs()` reads today's `ceo.yaml` unchanged.
- **Tests:** `test_model.py::test_k_tsfc_leap_only_scales_leap`, `test_calibration.py::test_load_knobs_neo`,
  `test_calibration.py::test_load_knobs_neo_errors`
- **Still failing after this step:** P2 and P3 tests.

### P2 — Fit on Lido and `neo.yaml`
- **What:** `fit_leap_tsfc`, `write_neo_calibration`, `python -m mdo.aircraft.question1 --fit-leap-tsfc
  [--out PATH]`; committed `config/calibration/neo.yaml` from a clean tree.
- **Acceptance criterion:** mean residual |·| < 1e-8 at the fit; fitted value 0.9599 ± 0.0005; the
  committed file equals a fresh fit within 1e-9.
- **Tests:** `test_question1.py::test_fit_leap_tsfc`, `test_question1.py::test_neo_calibration_matches`
- **Still failing after this step:** P3 tests.

### P3 — Two-stage study, results and documents
- **What:** `run.py --stage`, stage-2 outputs, results committed from a clean tree; docs.
- **Acceptance criterion:** stage-2 G3 verdict printed and equal to `gate_g3_failures` of the committed
  JSON; stage-1 files equal to main apart from commit/hash.
- **Tests:** `test_q1_run.py::test_stage2_outputs`, `test_q1_run.py::test_committed_stage2_reproducible`
- **Still failing after this step:** None.

## Decisions
- One knob on the LEAP only, multiplying the installed cruise TSFC on top of `k_tsfc` — because the gap
  is located in the LEAP's cruise TSFC relative to the CFM56 (decision 1400-1), and the ceo
  calibration must stay as fitted in #30. (AH, 18 Dec 2026)
- Fitted on the four Lido neo / ceo ratios (mean residual zero, equal weights), the Airbus neo charts
  never used — because the charts must stay an out-of-sample validation. This reverses the #28 rule
  "neo Lido data for validation only"; the report declares it post-hoc. (AH, 18 Dec 2026, option B)
- The knob goes in its own file `config/calibration/neo.yaml`; `ceo.yaml` is not rewritten — because
  its provenance (commit of the ceo calibration) must stay. (AH-agent, obvious)
- Stage 1 stays the default meaning of `load_knobs()` (`k_tsfc_leap` = 1) — because #32/#33 results and
  tests remain the pure prediction. (AH-agent, obvious)
- How the knob extends to other bypass ratios in question 2 is decided in #35. (AH)
- Free: names of private helpers; figure titles of the stage-2 figures.

## Out of scope
- Neo OEW gap (model 43.9 t vs charts 45.0–45.2 t) — stays open in #93.
- Neo landing C_L,max (follow-up of #32) — #35.
- Any change to the cycle model (cooling flows, off-design matching) — not planned.

## Validation
- Lido mean residual zero at the fit (construction), fitted value 0.9599 ± 0.0005 — source: decision
  1400-1 diagnosis.
- Independent check: Airbus neo charts with the fitted knob, gate G3 (±5 %, K ±3 points) — source: Airbus
  A320 AC rev. May 2023 §3-2-1 (charts not used in the fit).
- Plausibility: implied installed cruise TSFC LEAP / CFM ≈ 0.824, i.e. ≈ 15 % fuel at aircraft level after
  the +2.6 points of installation in #33, consistent with the manufacturer's 15 % (CFM International).

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
