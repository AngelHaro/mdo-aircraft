# 118 — Margin check of question 3: is the gain larger than the model's uncertainty?

Implementation: S8 · Issue: #118 · Branch: created by the queue
Type: measurement
Smoke: None.
Status: queued

## Goal
Before the DoE and the final optimum (#40), solve question 3 with the uncertain parameters of the model
perturbed, to know whether the gain of a new wing survives. The verdict fixes how question 3 is stated
(`docs/knowledge/spec/2.11-question3.md`, *Margin check*).

## Done when
`python studies/q3_margin/run.py` writes `margin.json` and `margin.png` and prints the verdict; the
committed files are reproduced for three cases (`nominal`, `kappa_plus`, `kappa_minus`).

## Context to read
- `docs/knowledge/spec/2.11-question3.md` §What the gain is measured against, §Margin check
- `src/mdo/aircraft/question3.py`
- `studies/q2_mission_mix/run.py`, `study.yaml`; `tests/studies/test_q2_mix_run.py` (`_differences`)

## Interfaces
```python
# src/mdo/aircraft/question3_margin.py
GAIN_THRESHOLD: float = 0.01
KAPPA_DELTA: float = 0.01
WING_WEIGHT_RANGE: tuple[float, float] = (0.8, 1.2)
CLIMB_THRUST_RANGE: tuple[float, float] = (0.95, 1.05)


@dataclass(frozen=True)
class MarginCase:
    name: str
    settings: RemodelSettings


@dataclass(frozen=True)
class MarginResult:
    case: MarginCase
    neo: NeoLimits
    engine_only: Q3Point
    full: Q3Point
    fixed_thickness: Q3Point  # t/c 0.119
    gain: float  # full / engine_only - 1, negative when it saves fuel
    gain_fixed_thickness: float


def margin_cases(nominal: RemodelSettings, n_combined: int = 32, seed: int = 0) -> tuple[MarginCase, ...]:
    """nominal, the 6 one-at-a-time ends, the 8 corners of the box (`corner_<kappa>_<wing>_<thrust>`, each `lo`/`hi`), torenbeek (kappa None), then the hypercube."""


def solve_case(
    knobs: ModelKnobs,
    mix: MissionMix,
    case: MarginCase,
    n_starts: int = 1,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> MarginResult:
    """neo_limits, then the engine-only, full and t/c-fixed optima (optimise_q3 with the balance rows
    of #117, best_q3 of n_starts) under case.settings."""


def verdict(results: Sequence[MarginResult]) -> str:
    """"simultaneous_design" if every case but torenbeek has gain <= -GAIN_THRESHOLD, else
    "distance_to_optimum". ValueError if a case has an optimum that did not converge after the three-start retry."""
```
CLI: `run.py [--out DIR] [--cases NAME ...]`. `margin.json`: `commit`, `config_hash`, `nominal`,
`cases` (name → settings, neo, three points, two gains), `verdict`, `smallest_gain`, `smallest_gain_case`.
`margin.png` (150 dpi): the gain of each case, full and with t/c fixed, with the 1 % line.

### Data contracts
None.

### Run
- Command: `PY studies/q3_margin/run.py`
- Duration: expected 25 min or less (48 cases, three optimisations each, 35 s per case before #114), maximum 60 min
- Mini-run first: `--cases nominal kappa_plus kappa_minus`
- Gate: every optimum converged, feasible (1e-6) and with KKT residual ≤ 1e-6 · Fallback: PR with the
  failing cases; no change of ranges or threshold
- Committed: `results/q3_margin/margin.json`, `margin.png` · Data facts accepted without blocking: either
  verdict, any gain, a different active set

### Measurement
- Reference: the prototype values of *Validation*
- Comparison key: case name
- Conditions that must match: clean tree; CI on Linux reproduces `nominal`, `kappa_plus`, `kappa_minus` at 1e-5 relative in fuel and 2e-5 absolute in each gain, with the same verdict; the design position is judged by its fuel, not compared (numerical-tests §13)
- Calibration: None.
- Re-run rule: None.
- Near-limit rule: a gain within 0.05 points of the threshold is solved again from three starts and the
  best is kept by `best_q3`, for both the engine-only and the full problem of that case
- Premises: one start is enough — `check:` P1, the nominal case from three starts agrees within 1e-5;
  `if violated:` continue, with three starts in every case
- Recalibration: none — because the calibration is frozen since G4
- Comparable subsets: None.
- Gate: as in *Run*; the verdict is a result, not a gate · Noise band: None.
- Generalisation: None.
- Excluded from the gate: `torenbeek` counts for neither the gate nor the verdict; it is reported
- Baseline: None — first result of this artifact
- Premise: the full run takes at most 60 min — `check:` P1, the mini-run's wall time per case (with the balance rows and the number of starts the run will use) times the number of cases; `if violated:` stop before P2 and report the extrapolated duration in the PR (`needs decision`).
- Case names: `nominal`, `kappa_plus`, `kappa_minus`, `wing_weight_low`, `wing_weight_high`, `climb_thrust_low`, `climb_thrust_high`, `torenbeek`, `lhs_00` ... `lhs_31`. Hypercube: `scipy.stats.qmc.LatinHypercube(d=3, rng=numpy.random.default_rng(seed))` scaled uniformly to kappa nominal +/- `KAPPA_DELTA`, `WING_WEIGHT_RANGE`, `CLIMB_THRUST_RANGE` (the generator of `mdo.core.drivers.multistart`).
- `smallest_gain`: the gain closest to zero (largest `gain`) among the cases but `torenbeek`; `smallest_gain_case` its name.
- `config_hash` covers `config/reference/*.yaml`, the calibration files named in `study.yaml` and `config/question3/*.yaml` (the pattern of `studies/q2_mission_mix/run.py` plus the balance data of #117).

## Files
- Create: `src/mdo/aircraft/question3_margin.py`, `studies/q3_margin/run.py`, `studies/q3_margin/study.yaml`,
  `results/q3_margin/margin.json`, `results/q3_margin/margin.png`
- Modify: `docs/knowledge/spec/2.11-question3.md` — *Margin check*: results and verdict
- Tests: `tests/aircraft/test_question3_margin.py`, `tests/studies/test_q3_margin_run.py`

## Plan steps
### P1 — Cases, one solved case and the verdict (mini-run)
- **What:** the module and the CLI with `--cases`.
- **Acceptance criterion:** the nominal and the two κ cases match *Validation*.
- **Tests:** `test_question3_margin.py::test_cases`, `::test_verdict` (the negative controls of *Validation*), `::test_neo_limits_ignore_wing_weight`, `::test_verdict_unconverged_raises`,
  `::test_nominal_case` (slow), `::test_three_starts_agree` (slow)
- **Still failing after this step (owned by later steps):** `test_q3_margin_run.py` (P2)

### P2 — Full run, figure and results
- **What:** the run through `long_run.py` from a clean tree; the results and the contract text.
- **Acceptance criterion:** the gate of *Run*; the committed file holds the 48 cases.
- **Tests:** `test_q3_margin_run.py::test_committed_reproducible` (three cases, slow), `::test_keys`,
  `::test_verdict_matches_cases`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- One at a time and 32 combinations — because one at a time misses bad combinations. (AH, 8a)
- Below 1 % in any case, question 3 is stated as the distance of the neo to its optimum. (AH, 8a)
- The landing C_L,max is not perturbed — because it cancels in the relative landing limit.
- Every case is also solved with t/c fixed — because the thin-wing loss of lift is not modelled. (AH, 6a)
- The engine-only reference is solved again in each case — because the perturbation changes it too.
- Free: figure layout.
- The 8 corners of the uncertainty box are cases of the run and count for the verdict — because the worst prototype gain is at a corner and 32 hypercube points can miss it. (AH, preflight)
- An optimisation that does not converge from the neo start is solved again from three starts (`optimise_q3(n_starts=3)`, `best_q3`); it fails the gate only if none converges — because one bad start must not block the verdict, as in the near-limit rule. (AH, preflight)

## Out of scope
- DoE and variable ranking, multistart of the final optimum — #40. Changing ranges after seeing the result.

## Validation
Prototype, ± 0.05 points of gain:

| κ | Wing weight | Climb thrust | Gain | Gain, t/c fixed |
|---|---|---|---|---|
| nominal | 1.0 | 1.0 | −1.22 % | −0.56 % |
| +0.01 / −0.01 | 1.0 | 1.0 | −1.06 / −1.87 % | — |
| nominal | 0.8 / 1.2 | 1.0 | −1.34 / −1.11 % | — |
| nominal | 1.0 | 0.95 / 1.05 | −1.29 / −1.76 % | −0.64 / −1.00 % |
| +0.01 | 1.2 | 0.95 | −0.97 % | −0.39 % |
| −0.01 | 0.8 | 1.05 | −2.25 % | −1.13 % |
| Torenbeek | 1.0 | 1.0 | −2.30 % | — |

The bottom rows but the last are corners of the box, solved as named cases of the run.

Limit case (independent of the prototype): `NeoLimits` of `nominal`, `wing_weight_low` and `wing_weight_high` agree within 1e-9 relative, because the wing-weight factor acts on a zero change at the A320 wing (#116 `test_wing_weight_factor`).

Negative controls of `verdict` (synthetic results): every gain -1.5 % gives `simultaneous_design`; one case at -0.99 % gives `distance_to_optimum`; exactly -1.00 % gives `simultaneous_design`; only `torenbeek` at -0.5 % gives `simultaneous_design`; a non-converged optimum raises ValueError.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: up to 60 min for `studies/q3_margin/run.py`

## Progress
- P1: done
- P2: done
