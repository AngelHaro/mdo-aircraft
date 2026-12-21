# 40 — Question 3: exploration of the variables, final optimum and what the gain is made of

Implementation: S8 · Issue: #40 · Branch: created by the queue
Type: measurement
Smoke: None.
Status: queued

## Goal
The answer of question 3: how the fuel of the remodelled A320 depends on its eight variables, the final
optimum from ten starts, and the share of the gain that each group of changes brings. #41 (IDF), #42
(Pareto front) and the report use these results.

## Done when
`python studies/q3_remodelled/run.py` writes its files and prints `Ranking: valid` or `Ranking: not valid (<reasons>)`, and `Gate: met`; the
committed files are reproduced by the slow tests.

## Context to read
- `docs/knowledge/spec/2.11-question3.md` §What the gain is measured against, §Margin check, §Exploration and
  optimum
- `src/mdo/aircraft/question3.py` (`question3_problem`, `solve_starts`, `optimise_q3`, `best_q3`, `Q3Point`)
- `src/mdo/aircraft/model.py` (`DesignBox.point`, `DESIGN_VARIABLES`); `src/mdo/core/mda.py` (`GaussSeidel`);
  `src/mdo/core/problem.py` (`evaluate_functions`, `row_labels`)
- `studies/q3_margin/run.py`, `study.yaml`; `tests/studies/test_q3_margin_run.py` (`_differences`)

## Interfaces
```python
# src/mdo/aircraft/question3_study.py
N_SAMPLES: int = 500
SEEDS: tuple[int, int] = (0, 1)
N_STARTS: int = 10
Q2_MIN: float = 0.95
RANK_TIE: float = 0.05
GROUPS: Mapping[str, tuple[str, ...]] = {
    "engine": ("bpr", "thrust_toc_n"),
    "planform": ("wing_area_m2", "aspect_ratio", "sweep_c4_rad"),
    "thickness": ("thickness_mean",),
    "cruise": ("mach_cruise", "altitude_cruise_m"),
}


@dataclass(frozen=True)
class Exploration:
    seed: int
    designs: numpy.ndarray  # (n_ok, 8), Q3_VARIABLES order, SI
    fuel_kg: numpy.ndarray  # (n_ok,)
    violated_share: Mapping[str, float]  # row label -> share of points with scaled g > 1e-6
    n_feasible: int
    n_failed: int  # MDANotConverged or ValueError


@dataclass(frozen=True)
class Regression:
    coefficients: Mapping[str, float]  # standardised linear regression, Q3_VARIABLES
    r2_linear: float
    q2_linear: float
    q2_quadratic: float


@dataclass(frozen=True)
class GainSplit:
    gains: Mapping[str, float]  # "engine+planform" -> fuel / engine-only optimum - 1; "" -> 0
    points: Mapping[str, Q3Point]  # same keys but ""
    shapley: Mapping[str, float]
    first: Mapping[str, float]  # the group alone
    last: Mapping[str, float]  # the group added to the other three


def explore(problem: Problem, box: DesignBox, thrust_bounds_n: tuple[float, float],
            n: int = N_SAMPLES, seed: int = 0) -> Exploration:
    """Latin hypercube of n points; one MDA per point, no optimisation."""


def regress(designs: numpy.ndarray, fuel_kg: numpy.ndarray) -> Regression:
    """Least squares on standardised inputs and output (population standard deviation).
    ValueError: fewer points than terms of the quadratic model (45), a constant column."""


def ranking_failures(a: Regression, b: Regression) -> list[str]:
    """Reasons why the ranking is not valid; empty when it is."""


def split_gain(knobs: ModelKnobs, mix: MissionMix, settings: RemodelSettings,
               reference_dir: str | os.PathLike[str] = "config/reference") -> GainSplit:
    """The 15 optima of the subsets of GROUPS, one start each with the retry of the margin check;
    an unconverged subset is kept with converged False (the gate lists it), no ValueError."""


def shapley(gains: Mapping[frozenset[str], float]) -> dict[str, float]:
    """Shapley values of a set function given on every subset. ValueError: a subset missing."""
```
- Hypercube: `scipy.stats.qmc.LatinHypercube(d=8, rng=numpy.random.default_rng(seed)).random(n)`; the
  first seven columns through `DesignBox.point`, the eighth scaled to the thrust bounds; `bpr` uses
  `MIX_BPR_BOUNDS` (5.7–15), not the `DesignBox` value.
- Quadratic model: constant, 8 linear, 36 products z_i z_j (i ≤ j) of the standardised inputs. Q² =
  1 − mean(e²)/var(y), e the leave-one-out residuals r/(1 − h) with the leverages h.
- `ranking_failures`: `q2_quadratic` < `Q2_MIN` in a seed; a pair of variables ordered differently by
  |coefficient| in the two seeds, unless they differ by less than `RANK_TIE` in both.
- Subsets: `free` = the variables of the groups; without `engine`, BPR and thrust are fixed at the
  engine-only optimum (`fixed_values`). `gains["engine"]` = 0, the reference.
- CLI: `run.py [--out DIR] [--only {exploration,optimum,split,all}] [--n-starts N]`. Files:
  - `exploration.csv`: seed, the eight variables, `weighted_trip_fuel_kg`
  - `exploration.json`: per seed the regression, violated shares, `n_feasible`, `n_failed`; `ranking_valid`,
    `ranking_failures`
  - `optimum.json`: neo limits, engine-only optimum, the starts, the best, the best with t/c fixed at
    0.119, gains against the engine-only optimum and the neo as built, active rows and bounds, gate
  - `gain_split.json`
  - `ranking.png`: |coefficient| per variable, both seeds; `gain_split.png`: first, last and Shapley per group
  - every JSON: `commit`, `config_hash` (the inputs of `studies/q3_margin/run.py`)

### Data contracts
- `DesignBox.point` gives AR = 8.4 + u (34.11²/S − 8.4): checked in `model.py`; S and AR of the sample are
  correlated (−0.61 in seed 0), so the coefficients are read as a ranking, not as shares of variance.

### Run
- Command: `PY studies/q3_remodelled/run.py`
- Duration: expected 8 min, maximum 30 min
- Mini-run first: `--only optimum --n-starts 1`
- Gate: each of the `N_STARTS` starts returned a point (a start skipped because its MDA fails counts as failed); each converged, or stopped within `NEAR_TROPOPAUSE_M` of the tropopause where the point judged by `tropopause_optimum` is the best; KKT residual ≤ 1e-6, feasible (1e-6), all within 1e-6 relative in fuel of
  the best; the 15 subset optima converged · Fallback: PR with the failing starts; no tuning
- Committed: `results/q3_remodelled/` (the files above) · Data facts accepted without blocking: an
  invalid ranking (reported as such), no feasible sample, any active set, an optimum at the tropopause

### Measurement
- Reference: from #126: `results/q3_margin/margin.json#cases.nominal` — engine-only, full and t/c-fixed fuels
  within 1e-5 relative
- Comparison key: problem name, subset name, variable name
- Conditions that must match: clean tree; CI on Linux reproduces fuels at 1e-5 relative, gains at 2e-5
  absolute, coefficients at 1e-4 absolute; designs are judged by their fuel, not compared
- Calibration: None.
- Re-run rule: None.
- Near-limit rule: None.
- Premises: no sampled point fails its MDA (0 of 1 000 in the prototype) — `check:` P1, `n_failed`;
  `if violated:` continue, reported
- Recalibration: none — because the calibration is frozen since G4
- Comparable subsets: None.
- Gate: as in *Run*; the validity of the ranking is a result · Noise band: None.
- Generalisation: None.
- Excluded from the gate: the exploration.
- Baseline: None — first result of this artifact
- Starts: the final optimum is `solve_starts(problem, N_STARTS, seed=0, retry_starts=RETRY_STARTS)` then `best_q3`; the engine-only, the t/c-fixed and each subset optimum are `solve_starts(problem, 1, retry_starts=RETRY_STARTS)` then `best_q3`, or the first point when none converged, as `question3_margin._optimum` (#126).
- `explore`: one `GaussSeidel(problem, tol=1e-8, max_iter=100)` per point (SPECIFICATIONS §6, the values of `question3`), written as constants of `question3_study`; the caller passes the bounds of `problem`'s `thrust_toc_n` design variable as `thrust_bounds_n`. No private name of `question3` is imported.

## Files
- Create: `src/mdo/aircraft/question3_study.py`, `studies/q3_remodelled/run.py`,
  `studies/q3_remodelled/study.yaml`, `results/q3_remodelled/`
- Modify: `docs/knowledge/spec/2.11-question3.md` — *Exploration and optimum* only: results and reading (#41 edits its own section, so either merges first)
- Modify: `SPECIFICATIONS.md` §2.11 — the CLI of `q3_remodelled`
- Tests: `tests/aircraft/test_question3_study.py`, `tests/studies/test_q3_remodelled_run.py`
- Must not change: `config/`, other `results/`, `question3.py`, `mdo.core`

## Plan steps
### P1 — Exploration and ranking
- **What:** `explore`, `regress`, `ranking_failures` and `--only exploration` with its figure.
- **Acceptance criterion:** the regression oracles and the coefficients of *Validation*.
- **Tests:** `test_question3_study.py::test_regress_oracles`, `::test_ranking_failures`,
  `::test_sample_in_the_box`, `::test_exploration_prototype` (slow)
- **Still failing after this step (owned by later steps):** `::test_shapley` (P2), `test_q3_remodelled_run.py` (P3)

### P2 — Optimum and split of the gain
- **What:** `split_gain`, `shapley`, `--only optimum` and `--only split`.
- **Acceptance criterion:** the optimum and the split of *Validation*.
- **Tests:** `test_question3_study.py::test_shapley`, `::test_split_prototype` (slow)
- **Still failing after this step (owned by later steps):** `test_q3_remodelled_run.py` (P3)

### P3 — Full run, results and contract
- **What:** the run from a clean tree; the results and their reading in the contract.
- **Acceptance criterion:** *Done when*.
- **Tests:** `test_q3_remodelled_run.py::test_committed_reproducible` (slow), `::test_gate`,
  `::test_gains_match_points`, `::test_keys`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Ranking valid with Q² ≥ 0.95 of the quadratic model and the same order in both seeds — because the
  linear model leaves 14 % of the variance unexplained. (AH)
- Four groups, thickness apart — because t/c stops at a validity limit of the model, and its share must
  be visible. (AH)
- Ten starts — because it is the rule of question 2. (AH)
- Shapley, first and last together — because a group's effect depends on the order: thickness is worth
  almost nothing alone and most when added last.
- The contract text says what the ranking is not: no sampled point meets every constraint, so it shows
  what moves the fuel, not what to change.
- Multipliers are not reported — because they are used only to check the optimum (AH, scope of question 3).
- Free: figure layout, private helpers.
- The gate counts a skipped start as failed and accepts starts stopped at the tropopause when the point judged there is the best — because an optimum at the tropopause is an accepted data fact and `solve_starts` judges only the first such start. (AH, preflight)

## Out of scope
- IDF (#41); time sweep (#42); new perturbations of the model (#118); parallel runs.

## Validation
Independent of the model:
- `regress`: y = 3 x₁ − 2 x₂ on a hypercube gives coefficients in the ratio of 3 σ₁ to −2 σ₂, the rest 0
  (1e-9) and R² = Q² = 1; y = x₁² gives `q2_quadratic` = 1 (1e-9) and `q2_linear` < 0.1 on a sample
  symmetric about 0; the leave-one-out residuals equal
  those of 60 explicit refits on a 60-point sample (1e-9).
- `shapley`: an additive function returns its terms; the values sum to the gain of the full set (1e-12);
  two players with v(1) = 1, v(2) = 2, v(12) = 5 give 2 and 3. Negative control: a missing subset raises.
- `ranking_failures`: Q² 0.94 fails; a swap of 0.30 and 0.20 fails; a swap of 0.23 and 0.21 does not.

Prototype of the design session (the flap moment of #126 included):
- Coefficients (± 0.01), seed 0 / seed 1: thrust 0.641 / 0.652, aspect ratio −0.581 / −0.547, area −0.456 /
  −0.461, Mach 0.315 / 0.356, thickness 0.228 / 0.264, sweep −0.216 / −0.207, BPR −0.142 / −0.141, altitude
  −0.104 / −0.120. Q² linear 0.859 / 0.854 (± 0.01), quadratic 0.996 (± 0.002). 0 feasible of 1 000.
- Optimum: from #126: `results/q3_margin/margin.json#cases.nominal.full.weighted_trip_fuel_kg` within 1e-5 relative (prototype 3 260.570 kg), ten of ten starts; BPR 10.74, S 123.73 m², AR 9.404, sweep 25.93°,
  t/c 0.109, M 0.7821, 10 852.7 m, 22 024 N (reported, not compared).
- Gains in % (± 0.01): planform −0.484, thickness −0.021, cruise 0.000, engine+planform −0.567,
  engine+thickness −0.424, engine+cruise −0.003, planform+thickness −1.021, planform+cruise −0.566,
  thickness+cruise −0.023, engine+planform+thickness −1.180, engine+planform+cruise −0.580,
  engine+thickness+cruise −0.761, planform+thickness+cruise −1.194, all −1.221.
- Shapley (± 0.01): engine −0.123, planform −0.623, thickness −0.414, cruise −0.061.

Negative controls:
- `regress`: 44 points and a constant column raise ValueError.
- `test_committed_reproducible`: its comparison reports a fuel moved by 2e-5 relative, a gain moved by 3e-5, a coefficient moved by 2e-4 and a missing key (as `test_q3_margin_run.py`).

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: up to 30 min for `studies/q3_remodelled/run.py`

## Progress
- P1: done
- P2: done
- P3: done
