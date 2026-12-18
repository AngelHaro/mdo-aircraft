# 32 — Question 1: neo prediction without retuning, payload–range vs Airbus and K ratio

Implementation: S6 · Issue: #32 · Branch: created by the queue
Type: measurement
Smoke: `.venv\Scripts\python studies/q1_validation/run.py --out {run} --only prediction`
Status: queued

## Goal
The first half of question 1 (SPECIFICATIONS §1, §2.10 *Rules*): the A320neo predicted from the
calibrated ceo with only the data Airbus/EASA publish for the neo (engine, weights, usable fuel,
the MZFW of each neo chart), compared with the Airbus neo charts, the K ratio of the charts, the
implied neo OEW and the Lido neo flight plans; gate G3's prediction half judged and reported, with
no knob changed. Consumers: #33 (decomposition), #35 (question-2 formulation: neo ceiling
finding), the report.

## Done when
`.venv\Scripts\python -m pytest tests/aircraft/test_question1.py tests/common/test_provenance.py`
passes and `.venv\Scripts\python studies/q1_validation/run.py --only prediction` writes
`results/q1_validation/prediction.json` and `results/q1_validation/payload_range.png`, committed,
with the gate G3 verdict and the per-point table in the PR (met or not met: a miss is a result,
#28 option 6a).

## Context to read
- `docs/knowledge/spec/2.10-calibration.md` (whole file), `docs/knowledge/spec/2.10-model.md` (*Interface*)
- `SPECIFICATIONS.md` §1 *How it works in general* (question 1), §2.10 *Rules*, §2 *Studies*, §4 *Module rules*, §6 *Project parameters*, §7 row G3
- `plans/30-calibration.md` (*Interfaces*: `chart_weights`, `chart_range_m`, `chart_apparent_k_m`, `cruise_off_point`, `load_knobs`, `CHARTS`)
- `src/mdo/aircraft/calibration.py` (whole file, from #30), `src/mdo/aircraft/model.py` (`build_aircraft`, `solve_aircraft`, `ModelKnobs`)
- `src/mdo/aircraft/performance.py` lines 135–224 (`takeoff_field_length_m`, `landing_field_length_m`)
- `config/calibration/ceo.yaml`, `config/reference/a320_airbus_ac.yaml` (`payload_range.neo`, `field_performance.*_neo_leap1a`, `final_approach_speed.neo`), `config/reference/a320_design_data.yaml` (`lido_flight_plans`, `operating_empty_weight`)
- `tests/aircraft/test_model.py` lines 440–495 (style of the grid helpers)

## Interfaces

```python
# src/mdo/common/provenance.py  (new; used by every study)
def git_commit(repo_dir: str | os.PathLike[str] = ".") -> str:
    """`git rev-parse HEAD` of repo_dir (subprocess, no shell); "unknown" if git fails.
    "<sha>-dirty" if `git status --porcelain` lists tracked changes."""

def config_hash(paths: Sequence[str | os.PathLike[str]],
                root: str | os.PathLike[str] = ".") -> str:
    """SHA-256 hex of the files' bytes with CRLF replaced by LF, in sorted order of their POSIX
    path relative to root, each file preceded by that path and a NUL byte. Same hash on Windows
    (autocrlf) and on the Linux CI. FileNotFoundError: a missing path."""

# src/mdo/aircraft/question1.py  (new)
NEO_CHART_POINTS: tuple[tuple[float, str], ...] = (
    (79.0, "A"), (79.0, "B"), (79.0, "C"), (73.5, "A"), (73.5, "B"))
GATE_G3_RANGE_TOLERANCE: float = 0.05
GATE_G3_K_RATIO_POINTS: float = 3.0           # percentage points
LIDO_ROUTES: tuple[str, ...] = ("JFK-ORD", "JFK-MCI", "JFK-DEN", "JFK-LAX")

@dataclass(frozen=True)
class NeoPrediction:
    knobs: ModelKnobs                       # exactly load_knobs(); never modified
    chart_residuals: Mapping[str, float]    # "chart_neo_79_A" ... (model/Airbus - 1), chart weights
    chart_ranges_nm: Mapping[str, tuple[float, float]]   # name -> (model, Airbus), NM; also ceo points
    k_app_m: Mapping[str, float]            # "model_ceo", "model_neo", "airbus_ceo", "airbus_neo" (eq. 38, 73.5 t A-B)
    k_ratio_error_points: float             # 100 (K_neo/K_ceo model - K_neo/K_ceo Airbus)
    oew_model_kg: float                     # neo OEW of the model
    oew_implied_kg: Mapping[float, float]   # chart_weights("neo", m).oew_kg for 73.5 and 79.0
    lido: Mapping[str, float]               # names below
    checks: Mapping[str, float]             # names below
    gate_g3_failures: tuple[str, ...]

def predict_neo(knobs: ModelKnobs | None = None,
                reference_dir: str | os.PathLike[str] = "config/reference") -> NeoPrediction:
    """knobs None -> calibration.load_knobs(). Everything at the chart weights of #28."""

def gate_g3_failures(chart_residuals: Mapping[str, float], k_ratio_error_points: float,
                     range_tolerance: float = GATE_G3_RANGE_TOLERANCE,
                     k_ratio_points: float = GATE_G3_K_RATIO_POINTS) -> tuple[str, ...]:
    """Names (chart_neo_* in NEO_CHART_POINTS order, then "k_ratio") outside their tolerance.
    KeyError: a chart_neo_* name missing."""
```

`lido` names: `lido_neo_{JFK-MCI,JFK-DEN,JFK-LAX}` (neo block-fuel difference to JFK-ORD, model
trip-fuel difference / Lido difference − 1, as #30 does for the ceo), and
`lido_ratio_{route}` for the four routes = (model trip fuel neo / ceo) / (Lido block fuel neo /
ceo) − 1, each variant at its own Lido payload and OEW (ZFW = Lido OEW + Lido payload; model
mission `build_aircraft(v, "fixed", "design", knobs=knobs, design_payload_kg=ZFW − model OEW,
design_range_m=ESAD)`). `checks` names: `ceiling_neo_point_A` (thrust_ceiling_ratio − 1, fixed neo
at point A, certificate weights), `buffet_neo_point_A` (buffet_margin_ratio − 1),
`takeoff_neo_sl_{5000,6000,7000}ft` (weight residual √(k_i/k) − 1 with the ceo `k_takeoff`, as
in #30), `landing_neo_sl_{62.5,65,67.4}t` (length residual), `vapp_neo` (approach speed at MLW
67.4 t / 131.5 kt − 1), `oew_neo_vs_{73.5,79}t` (model / implied − 1).

Study (`studies/q1_validation/`):
```text
run.py [--out DIR] [--only {prediction,decomposition,all}]   # default out results/q1_validation, all
study.yaml   # reference_dir, calibration path, outputs; read with yaml.safe_load
```
`prediction.json`: `{"commit", "config_hash" (of config/reference/*.yaml + config/calibration/ceo.yaml),
"knobs", "chart_residuals", "chart_ranges_nm", "k_app_nm" (= k_app_m / 1852, the unit of the *Validation* oracle), "k_ratio_error_points", "oew_model_kg",
"oew_implied_kg", "lido", "checks", "gate_g3_failures", "gate_g3_met"}` (floats as JSON numbers,
`json.dump(..., indent=2, sort_keys=True)`). `payload_range.png`: payload (t) vs range (NM),
Airbus A–B–C polylines (ceo 78 t, neo 79 t; dashed) and the model points at the same weights
(markers), one colour per variant, legend, 150 dpi. `--only decomposition` belongs to #33: until
then it raises `NotImplementedError` with that text.

Traps:
- The neo uses **its** chart MZFW (64 525.9 / 62 735.9 kg) through `chart_range_m`: published neo
  weights, not a retuning (2.10-calibration.md). Point C uses the model neo OEW (prediction).
- K ratio: both K's by `chart_apparent_k_m` on the 73.5 t A–B pair at the chart weights, model
  ranges against Airbus ranges; Airbus ratio ≈ 1.2020 (design session), not the 21 % of the primer.
- `predict_neo` must not call any fitting routine; the test asserts `prediction.knobs == load_knobs()`.
- Studies contain no physics (SPECIFICATIONS §4): `run.py` only calls `predict_neo`, writes JSON
  and plots.

### Data contracts
- Neo charts: `neo.mtow_79000.{A, B, C}`, `neo.mtow_73500.{A, B}` (checked). Ceo charts as in #30.
- `lido_flight_plans.a320_251n`: payload 37 191 lb on all four routes, ESAD 764/1089/1608/2398 NM
  (checked); `operating_empty_weight.a320_251n.oew_lb` 101 400 (checked).
- AC neo field curves at sea level: take-off 5 000–9 000 ft (69.8–87.6 t), landing 62.5/65/67.4 t
  (checked); only 5 000–7 000 ft used (field-limited part, as for the ceo).
- `final_approach_speed.neo`: 131.5 kt at 67 400 kg (checked).

### Run
- Command: `.venv\Scripts\python studies/q1_validation/run.py --only prediction`
- Duration: expected 1–2 min (≈ 20 MDAs), maximum 5 min.
- Mini-run first: `predict_neo` on the neo 79 t A point only (test `::test_single_point`), then the full prediction.
- Gate: G3 prediction half (below) · Fallback: none — a miss is reported (#28 option 6a).
- Committed: `results/q1_validation/prediction.json`, `results/q1_validation/payload_range.png` · Data facts accepted without blocking: any (none changes an interface or a later contract).

### Measurement
- Reference: Airbus AC rev. May 2023 neo charts; Lido neo plans; implied OEW (2.10-calibration.md).
- Comparison key: point name (`chart_neo_79_A` …), route name.
- Conditions that must match: knobs = `config/calibration/ceo.yaml` at the base commit; chart weights of #28.
- Near-limit rule: a chart residual within 0.5 points of ±5 % is flagged "near limit" in the PR table.
- Premises: (1) the calibration of #30 met gate G2 — `from #30`; `check:` `ceo.yaml` `gate_g2: true` read in P1; `if violated:` report-only (the prediction is still made, the PR says it rests on a failed calibration). (2) Design-session prediction: 79 t A/B/C −5.7/−4.9/+0.1 %, 73.5 t A/B −1.7/−4.0 %, K-ratio error ≈ −5 points, neo ceiling ratio 0.88 — `check:` P2 output; `if violated:` continue (it is the measurement).
- Recalibration: none — because no cost per unit changes.
- Comparable subsets: None.
- Gate: every `chart_neo_*` |residual| ≤ 5 % and |`k_ratio_error_points`| ≤ 3 (SPECIFICATIONS §6, G3) · Noise band: chart reading ±10 NM (0.2–0.6 %) · if not met: PR with the per-point table and the K breakdown (model K_ceo, K_neo vs Airbus), **no tuning** (#28 option 6a).
- Generalisation: None.
- Excluded from the gate: Lido, OEW, ceiling, field, V_app (reported in the PR table).
Key names: `chart_residuals` = `chart_neo_79_{A,B,C}`, `chart_neo_73.5_{A,B}` (the pattern of #30's `chart_ceo_73.5_A`); `chart_ranges_nm` = those five plus `chart_ceo_78_{A,B,C}` (figure) and `chart_ceo_73.5_{A,B}` (K ratio). `predict_neo` lets `MDANotConverged` (from `chart_range_m` or `solve_aircraft`) propagate: no NaN or partial result is written.

## Files
- Create: `src/mdo/common/provenance.py`
- Create: `src/mdo/aircraft/question1.py` — `NEO_CHART_POINTS`, constants, `NeoPrediction`, `predict_neo`, `gate_g3_failures`
- Create: `studies/q1_validation/run.py`, `studies/q1_validation/study.yaml`
- Create: `results/q1_validation/prediction.json`, `results/q1_validation/payload_range.png`
- Create: `docs/knowledge/spec/2.11-question1.md` — question-1 contract: what is predicted, inputs that change between ceo and neo, criteria, *Results of #32* (per-point table, K breakdown, OEW, Lido, checks), *Findings*
- Modify: `SPECIFICATIONS.md` — §2 *Studies*: q1 contract line; §2 scope table: row 2.11 (question 1)
- Modify: `STRATEGY.md` — row #32: step spec link
- Tests: `tests/aircraft/test_question1.py`, `tests/common/test_provenance.py`, `tests/studies/test_q1_run.py`
- Must not change: `src/mdo/aircraft/` except the new `question1.py`; `config/`; existing tests

## Plan steps

### P1 — Provenance and single-point prediction (tracer)
- **What:** `git_commit`, `config_hash`; `question1.py` with `predict_neo` computing the neo 79 t A point and the premise-1 read; `run.py --only prediction` writing a JSON with what exists.
- **Acceptance criterion:** `config_hash` is order-independent in its input and changes when one byte of one file changes; `git_commit` returns 40 hex chars (+ "-dirty" when applicable) or "unknown" outside a repository; the neo 79 t A residual is computed at MZFW 64 525.875 kg; `prediction.knobs == load_knobs()`.
- **Tests:** `tests/common/test_provenance.py::test_config_hash_order_and_change`, `::test_git_commit_formats`; `tests/aircraft/test_question1.py::test_single_point`, `::test_knobs_untouched`
- **Still failing after this step (owned by later steps):** `test_question1.py::test_all_points`, `::test_k_ratio_*`, `::test_lido_*`, `::test_checks_*`, `::test_gate_g3_*`; `tests/studies/test_q1_run.py::*` (P2–P3)

### P2 — All points, K ratio, OEW, Lido, checks, gate
- **What:** the five neo points and the ceo points for the figure; K's and ratio error; OEW comparison; Lido differences and ratios; checks; `gate_g3_failures`.
- **Acceptance criterion:** names exactly as in *Interfaces*; Airbus K's equal the *Validation* oracle; `k_ratio_error_points` = 100 (model ratio − Airbus ratio) (1e-12); the negative controls of *Validation* return the expected names.
- **Tests:** `test_question1.py::test_all_points`, `::test_k_ratio_airbus_oracle`, `::test_k_ratio_definition`, `::test_lido_names_and_definition`, `::test_checks_names`, `::test_gate_g3_negative_controls`
- **Still failing after this step (owned by later steps):** `tests/studies/test_q1_run.py::*` (P3)

### P3 — Study script, figure, committed results, documents
- **What:** `run.py` complete for `prediction`, `study.yaml`, the figure, committed results, `2.11-question1.md`, SPECIFICATIONS/STRATEGY edits.
- **Acceptance criterion:** `run.py --out <tmp> --only prediction` writes both files; the JSON has every key of *Interfaces*, `commit` and `config_hash` non-empty, `gate_g3_met == (gate_g3_failures == [])`; `--only decomposition` raises `NotImplementedError`; committed `prediction.json` equals a fresh run except `commit`: same keys, strings and `config_hash` equal, floats within 1e-6 relative (Windows vs Linux CI, MDA tol 1e-8); strict Sphinx build passes (`.venv\Scripts\python tools/build_docs.py --no-open`).
- **Tests:** `tests/studies/test_q1_run.py::test_prediction_outputs`, `::test_decomposition_not_yet`, `::test_committed_prediction_reproducible`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Neo at its own chart weights (MZFW from its chart, model OEW at C) — because published neo weights may change, the airframe knobs may not (#28 option 1a, SPECIFICATIONS §2.10). (AH)
- K ratio compared with the Airbus ratio computed the same way (eq. 38, chart weights, 73.5 t A–B): +20.2 % — because comparing with the primer's 21 % mixes OEW definitions. (AH, #28)
- Gate G3 kept; a miss is reported with its breakdown, no knob or neo datum is tuned (#28 option 6a). (AH)
- Lido compared by differences between routes (taxi cancels) and by neo/ceo ratios per route — because taxi fuel per route is not published. (AH)
- `provenance.py` in `mdo.common` — because every study records commit and configuration hash (SPECIFICATIONS §4) and later studies reuse it. (AH)
- Free: figure styling beyond the listed content; private helpers; JSON key order inside nested maps.
- `config_hash` normalises CRLF to LF and takes paths relative to `root`; the reproducibility test compares floats at 1e-6 relative — because the repository is checked out with autocrlf on Windows and LF on the ubuntu CI, and MDA results differ in the last digits across platforms. (AH, preflight)
- Tests compute the full `predict_neo()` once per module (module-scoped fixture) and run `run.py` once per session (session-scoped fixture into a tmp dir) — because one prediction takes 1–2 min and the CI job has 15 min for the whole suite. (AH, preflight)
- The committed results are produced after the code of P3 is committed (clean tree, `commit` without "-dirty"); `git_commit` checks dirtiness with `git status --porcelain --untracked-files=no` — because the recorded commit must identify the code that produced the file. (AH, preflight)

## Out of scope
- Gain decomposition and its figure — #33.
- Any change of knobs, `calibration.py`, disciplines or reference data — forbidden.
- A321 cross-check — #46. Question-2 use of the neo ceiling — #35.

## Validation
- Airbus apparent K (independent oracle, hand values of the design session from the AC charts at the chart weights): ceo 73.5 t 12 481 ± 1 NM, neo 73.5 t 15 001 ± 1 NM, ratio 1.2020 ± 0.0002.
- Chart weights of the neo (from #30 `chart_weights`): 79 t OEW 45 245.875, MZFW 64 525.875 kg; 73.5 t 45 015.875, 62 735.875 kg.
- Lido observed ratios neo/ceo block fuel: 0.8592, 0.8587, 0.8581, 0.8577 (JFK-ORD … JFK-LAX; 9 628.5/11 207.05 etc., hand values from the YAML).
- Design-session expectation (not asserted): residuals 79 t A/B/C −5.7/−4.9/+0.1 %, 73.5 t A/B −1.7/−4.0 %; model K ratio ≈ +15 %; OEW model ≈ 43 918 kg vs implied 45 016/45 246 kg; neo ceiling ratio ≈ 0.88.
- Negative controls (`gate_g3_failures`): all residuals 0 and K error 0 → `()`; `chart_neo_79_A` = −0.051 → `("chart_neo_79_A",)`; K error −3.01 → `("k_ratio",)`; both → `("chart_neo_79_A", "k_ratio")`; missing `chart_neo_73.5_B` → `KeyError`.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
