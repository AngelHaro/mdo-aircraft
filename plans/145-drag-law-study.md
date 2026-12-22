# 145 — Why two drag-divergence laws: Torenbeek and Korn compared on questions 1 and 2

Implementation: S10 · Issue: #145 · Branch: created by the queue
Type: code
Smoke: python studies/x_drag_law/run.py --only fit --out {run}
Status: queued

## Goal
Questions 1 and 2 use Torenbeek's M_DD and question 3 uses Korn's. The report (#49) must say why, with
numbers from a committed script. Today the fit to 29 aircraft is only quoted in `2.11-question3.md` and
nobody has committed questions 1 and 2 with Korn. This study does both. It changes no result.

## Done when
`python studies/x_drag_law/run.py` writes `results/x_drag_law/drag_law.json`, its Torenbeek column equals
the committed results of questions 1 and 2, its values are those of *Validation*, and the full suite is green.

## Context to read
- `src/mdo/aircraft/aero/drag.py` (`drag_divergence_mach`, `korn_drag_divergence_mach`, `korn_kappa`)
- `src/mdo/aircraft/calibration.py#chart_weights` (also `CHARTS`, `chart_weights`, `chart_range_m`, `load_knobs`)
- `src/mdo/aircraft/model.py` (`RemodelSettings`, `build_aircraft`, `solve_aircraft`, `toc_thrust_n`)
- `src/mdo/aircraft/question2_mix.py` (`mix_problem`, `optimise_mix`, `mix_point_from_result`)
- `src/mdo/aircraft/question1.py` (`decomposition_mission`, `gate_g3_failures`)
- `studies/x_a321/run.py`, `studies/x_a321/study.yaml`, `tests/studies/test_x_a321_run.py` (pattern)
- `docs/knowledge/spec/2.11-question3.md` (*Drag-divergence law*)
- `docs/report/outline.md` (*The two drag-divergence laws*)

## Interfaces
```python
# src/mdo/aircraft/drag_law.py
Law = Literal["torenbeek", "korn", "torenbeek_1988"]  # the third one only in fit_law and sweep_trend


@dataclass(frozen=True)
class LawFit:
    """One law fitted to the 29 aircraft, one constant per airfoil class."""

    constants: Mapping[str, float]  # airfoil class -> M* or kappa
    rms_error: float  # of M_DD, law - data
    sweep_slope_per_10deg: float  # within-class slope of the error
    sweep_slope_se: float
    errors: tuple[float, ...]  # law - data, in the order of the file


def fit_law(law: Law, aircraft: Any) -> LawFit:
    """Least squares of M_DD per airfoil class. ValueError: lists of different length."""


def sweep_trend(law: Law, constant: float, thickness_mean: float, cl: float, sweeps_rad: Sequence[float]) -> tuple[float, ...]:
    """M_DD at each sweep."""


def chart_errors(knobs: ModelKnobs, settings: RemodelSettings, reference_dir="config/reference") -> dict[str, float]:
    """Relative range error at every point of CHARTS, keys "chart_ceo_78_A" as in prediction.json."""


def jfk_den_gain(knobs: ModelKnobs, settings: RemodelSettings, reference_dir="config/reference") -> float:
    """neo / ceo - 1 of the trip fuel on decomposition_mission(), percent."""


def question2_optimum(knobs: ModelKnobs, mix: MissionMix, settings: RemodelSettings, reference_dir="config/reference") -> Q2Point:
    """Question 2 on the mix, 10 starts, seed 0, with the settings in every mission."""
```
- `torenbeek_1988`: Torenbeek's law as Ciornei (2005) writes it (eq. 2.6 with x = 0.5, 3.2 to 3.4), M_DD the root of
  t/c = 0.30 cos Λ {[1 − ((5 + x²)/(5 + p²))^3.5] sqrt(1 − x²)/x²}^(2/3), x = M_DD sqrt(cos Λ), p = M* − C_L/4.
  Its M_DD function is private to `drag_law.py`; `aero/drag.py` does not change. It appears in `fit` and `trend`
  (its `trend` constant: M* that gives M_DD 0.82 at C_L 0.46 on the A320 wing, 1.195436), never in `questions`.
- Slope: d = sweep/10° minus its class mean, r = error minus its class mean; b = Σdr/Σd²,
  se = sqrt(Σ(r − b d)²/(29 − 5)/Σd²).
- `fit_law`: own scalar search per class (golden section or similar) on constants in [0.75, 1.60], no `scipy.optimize`
  (SPECIFICATIONS §4, `tests/test_environment.py`).
- `settings`: Torenbeek is `RemodelSettings()`; Korn is `RemodelSettings(kappa=korn_kappa(...))` at the
  `drag_divergence` datum on the A320 wing, 0.9306121. Every other factor stays 1.
- `question2_optimum`: `mix_problem(knobs, mix)` with its discipline replaced by
  `MissionSet(mix, knobs, bounds, reference_dir, settings=settings)`; bounds = `THRUST_TOC_BOUNDS` × the
  LEAP TOC thrust; same MDA, driver options and `best_start` as `optimise_mix`.
- `chart_errors`: as `chart_range_m` (fixed mode, chart weights, certificate MLW), with `settings`.
- `run.py [--out DIR] [--only {fit,questions,all}]`; `fit` or `questions` without `--out` is a usage error (a partial
  file never replaces the committed one). `drag_law.json`: `commit`, `config_hash`, `kappa`,
  `m_star`, `fit.<law>` (fields of `LawFit`), `trend` (`sweep_deg` 20 to 30 in steps of 1, plus one list
  per law, at t/c 0.119 and C_L 0.46, with the A320 constants `m_star` and `kappa`, not those of a class), `questions.<law>` with `stage1` and `stage2` (`chart_errors`,
  `k_ratio_error_points`, `gate_g3_failures`, `jfk_den_gain_percent`) and `question2` (fields of `Q2Point`).

### Data contracts
- `config/drag_law/ciornei_2005.yaml`, verbatim (loaded with `mdo.common.data.load` on 22 Dec 2026: 29
  entries in each list; the loader turns `sweep_c4_deg` into `sweep_c4_rad`):
```yaml
source:
  document: "Ciornei, S., Mach number, relative thickness, sweep and lift coefficient of the wing, HAW Hamburg, 2005"
  read_on: 2026-12-22
  locator: "appendix C, tables C.1 to C.4; M_DD taken there as M_MO where it is known"
  url: https://www.fzt.haw-hamburg.de/pers/Scholz/arbeiten/TextCiornei.pdf
status: verified
# One entry per aircraft in the five lists, in the order of the tables.
aircraft: ["IAI 1124A Westwind", "Sud Caravelle", "VFW 614", "HFB 320", "Learjet 23",
  "Lockheed C-141", "Lockheed JetStar II", "Dassault Falcon 20", "BAC One-Eleven 500",
  "DC-9-30", "Vickers Super VC10", "DC-8-63", "DC-10-10", "Lockheed C-5A",
  "Mitsubishi Diamond I", "Airbus A300-600", "Boeing 767-200", "Cessna Citation VI",
  "Airbus A310-300", "Hawker 800XP", "Beechjet 400A", "Beriev Be-40",
  "Bombardier Global Express", "Bombardier CRJ200 LR", "Tupolev Tu-204-300", "Avro RJ85",
  "Embraer EMB-145", "Airbus A321-200", "Airbus A340-300"]
airfoil_class: [conventional, conventional, conventional, conventional, conventional,
  conventional, conventional, conventional, peaky, peaky, peaky, peaky, peaky, peaky,
  older_supercritical, older_supercritical, older_supercritical, older_supercritical,
  older_supercritical, older_supercritical, older_supercritical, older_supercritical,
  modern_supercritical, modern_supercritical, modern_supercritical, modern_supercritical,
  modern_supercritical, modern_supercritical, modern_supercritical]
thickness_mean_nd: [0.120, 0.120, 0.128, 0.115, 0.090, 0.115, 0.115, 0.099, 0.114, 0.106,
  0.104, 0.106, 0.110, 0.115, 0.118, 0.105, 0.115, 0.134, 0.119, 0.126, 0.118, 0.121, 0.110,
  0.108, 0.110, 0.130, 0.110, 0.119, 0.118]
sweep_c4_deg: [4.5, 20, 15, 15, 13, 25, 30, 30, 20, 24, 32.5, 30.5, 35, 25, 20, 28, 31.3, 23,
  28, 20, 20, 23, 35, 24.5, 28, 15, 22.7, 25, 29.7]
cl_cruise_nd: [0.19, 0.20, 0.23, 0.33, 0.16, 0.34, 0.29, 0.20, 0.26, 0.31, 0.37, 0.35, 0.43,
  0.33, 0.42, 0.46, 0.47, 0.30, 0.47, 0.37, 0.22, 0.26, 0.51, 0.46, 0.73, 0.48, 0.43, 0.46,
  0.54]
mach_dd_nd: [0.76, 0.72, 0.65, 0.78, 0.77, 0.74, 0.81, 0.77, 0.78, 0.84, 0.86, 0.88, 0.88,
  0.83, 0.71, 0.82, 0.85, 0.82, 0.82, 0.80, 0.78, 0.70, 0.89, 0.79, 0.78, 0.73, 0.75, 0.82,
  0.86]
```
- The A321-200 row is the datum `drag_divergence` (0.82 at C_L 0.46, sweep 25°).
- `config/reference/` is not touched: a file there changes the hash of every committed result.
- No join between files.

### Measurement
- Reference: `results/q1_validation/prediction.json`, `prediction_stage2.json`, `decomposition.json`, `decomposition_stage2.json`, `results/q2_mission_mix/optimum.json` on the base branch
- Comparison key: chart point; optimum field
- Conditions that must match: clean tree; both calibration files
- Calibration: None.
- Re-run rule: none
- Near-limit rule: None.
- Premises: the public functions with `settings=RemodelSettings()` reproduce questions 1 and 2, `check:` P2 `test_torenbeek_is_committed`, `if violated:` block
- Recalibration: none — because the knobs are frozen, and the question is what the law alone changes
- Comparable subsets: None.
- Gate: *Validation* within its tolerances · if not met: PR with the differences
- Noise band: None.
- Generalisation: None.
- Excluded from the gate: None.
- Baseline: None — there is no earlier result of this study

## Files
- Create: `config/drag_law/ciornei_2005.yaml`, `src/mdo/aircraft/drag_law.py`
- Create: `studies/x_drag_law/run.py`, `studies/x_drag_law/study.yaml`, `results/x_drag_law/drag_law.json`
- Modify: `docs/knowledge/spec/2.11-question3.md` (*Drag-divergence law*: source of the numbers and the table of questions 1 and 2)
- Modify: `SPECIFICATIONS.md`
- Modify: `COMMANDS.md`
- Modify: `STRATEGY.md`
- Tests: `tests/aircraft/test_drag_law.py`, `tests/studies/test_x_drag_law_run.py`
- Must not change: `config/reference/`, `config/calibration/`, every committed result, `question1.py`, `question2_mix.py`, `calibration.py` — questions 1 and 2 are frozen

## Plan steps

### P1 — The laws against the 29 aircraft
- **What:** the data file, `fit_law`, `sweep_trend`, and `run.py --only fit`.
- **Acceptance criterion:** the fit table of *Validation* within 1e-5; from 20° to 30° M_DD falls with `torenbeek` and rises with `korn` and `torenbeek_1988`.
- **Tests:** `tests/aircraft/test_drag_law.py::test_data_file` (29 per list, classes 8/6/8/7),
  `::test_fit_values`, `::test_fit_recovers_constant` (M_DD generated by each law with known constants:
  error 0, slope 0), `::test_published_fit`, `::test_korn_closed_form`, `::test_trend_signs`, `::test_bad_lists_raise`
- **Still failing after this step (owned by later steps):** `tests/aircraft/test_drag_law.py::test_torenbeek_is_committed`, `::test_korn_values` (P2), `tests/studies/test_x_drag_law_run.py` (P2)

### P2 — Questions 1 and 2 with each law
- **What:** `chart_errors`, `jfk_den_gain`, `question2_optimum`, the whole `run.py`, the committed JSON.
- **Acceptance criterion:** Torenbeek equals the committed results; Korn gives *Validation*. Expected run about 2 min (100 s measured), not a criterion.
- **Tests:** `tests/aircraft/test_drag_law.py::test_torenbeek_is_committed`, `::test_korn_values` (both
  `slow`), `tests/studies/test_x_drag_law_run.py::test_keys`, `::test_committed_reproducible` (`slow`; tolerances in *Decisions*; commit apart),
  `::test_changed_result_is_seen` (a chart error moved by 1e-4 and a BPR moved by 1e-3 are both reported)
- **Still failing after this step (owned by later steps):** None.

### P3 — Documents
- **What:** `2.11-question3.md` points to the study, gains the table of questions 1 and 2 and the row of `torenbeek_1988`, and says that the falling trend belongs to the form of the course notes; SPECIFICATIONS §2.11, COMMANDS and the STRATEGY row.
- **Acceptance criterion:** strict docs build green.
- **Tests:** `tools/build_docs.py --no-open`; `tests/studies/test_x_drag_law_run.py::test_documented_values` (RMS, slopes, BPR and gain quoted in the page are those of the JSON)
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Frozen knobs with both laws — because the question is whether the choice of law changes the conclusions, not whether each law can be tuned. (AH, 22 Dec 2026: the report must defend the two laws)
- Korn anchored on the datum that calibrated M* — because both laws then give the A320 the same M_DD.
- New functions instead of a `settings` argument in questions 1 and 2 — because that code is frozen since G4.
- One constant per airfoil class — because M* and κ describe the airfoil technology.
- Free: private helpers, layout of `run.py`, wording.
- Third fitted form `torenbeek_1988`, in the fit and the trend only — because in the form that Ciornei evaluates sweep raises M_DD, so the falling trend belongs to the form of the course notes, not to every version of Torenbeek's law. The PR lists the sentences of `docs/report/sections/model.tex` that #49 must qualify. (AH, preflight)
- Tolerances against committed values: errors and slopes absolute 1e-6, `kkt_residual` absolute 1e-6, position of the optimum (`bpr`, `thrust_toc_n`, `outputs`, `sensitivities`) relative 1e-5, every other number relative 1e-6 — because the KKT residual is round-off (8.7e-19) and Windows and Linux differ in the position (D-AH-20261220-2135-1). (AH, preflight)

## Out of scope
- Figures: the report draws them from the JSON (next step).
- Any change of law, knob or result of questions 1, 2 or 3.
- A new fit of the calibration with Korn.

## Validation
- **Independent oracle, published:** Ciornei (2005), section 4 and appendix D: Torenbeek's law in his form (eq. 3.4,
  written in the test), M* fitted per class on t/c over the 29 aircraft, gives an RMS error of t/c of 2.49 % (± 0.02) and
  M* 0.991 / 1.158 / 1.098 / 1.143 (± 0.002). It checks the data file (preflight: 2.50 %, 0.992 / 1.159 / 1.099 / 1.142).
- **Independent oracle, analytic:** Korn's M_DD is linear in κ, so the least-squares κ of a class is Σ(y/c)/Σ(1/c²), with
  y = M_DD + (t/c)/c² + C_L/(10 c³) and c = cos Λ (relative 1e-7).
- Regression, not independent: the committed results of questions 1 and 2 (Torenbeek, 1e-6); the synthetic data of
  `test_fit_recovers_constant`.
- Fit (design session, 22 Dec 2026):

| | Torenbeek | Korn |
|---|---|---|
| Constant: conventional / peaky | 1.032751 / 1.238067 | 0.848324 / 0.912514 |
| Constant: older / modern supercritical | 1.166740 / 1.231900 | 0.893657 / 0.912988 |
| RMS error of M_DD | 0.054176 | 0.037937 |
| Slope of the error per 10° ± standard error | −0.053640 ± 0.014291 | −0.006153 ± 0.012567 |

- Questions, percent (± 1e-3) unless stated:

| | Torenbeek | Korn |
|---|---|---|
| Stage 1, neo 79 t A / B / C | −5.7441 / −4.8628 / 0.1271 | −5.2017 / −4.3276 / 0.1780 |
| Stage 1, neo 73.5 t A / B | −1.6983 / −3.9654 | −1.3600 / −3.6530 |
| Stage 2, neo 79 t A / B / C | −1.1173 / −0.3942 / 4.6967 | −0.5503 / 0.1648 / 4.7498 |
| Stage 2, neo 73.5 t A / B | 3.3950 / 0.5000 | 3.7491 / 0.8262 |
| ceo 78 t A / B / C | −0.3865 / −0.7232 / 1.6043 | 0.1458 / −0.2032 / 1.6478 |
| ceo 73.5 t A / B | 1.8528 / 0.2740 | 2.2060 / 0.6068 |
| Stage 1 gate failures | `chart_neo_79_A`, `k_ratio` | the same |
| Stage 2 gate failures | none | none |
| K ratio error, stage 1 / 2, points | −5.1291 / −0.3228 | −5.1336 / −0.3275 |
| Gain JFK–DEN, stage 1 / 2 | −12.0744 / −15.6462 | −12.0605 / −15.6234 |
| Question 2, BPR (± 1e-4) | 10.93208 | 10.98540 |
| Question 2, TOC thrust, N (± 0.5) | 21 974.52 | 21 941.07 |
| Question 2, weighted fuel, kg (± 1e-2) | 3 306.379 | 3 300.893 |
| Question 2, active | take-off length, ceiling | the same |
- `torenbeek_1988` (preflight, 22 Dec 2026; ± 1e-5): constants conventional / peaky / older / modern supercritical 0.997621 / 1.168151 / 1.112302 / 1.156163; RMS error of M_DD 0.043754; slope of the error per 10° −0.029636 ± 0.013251; `trend` at 22 / 25 / 28°: 0.815776 / 0.820050 / 0.824861.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
