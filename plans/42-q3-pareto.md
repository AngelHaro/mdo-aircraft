# 42 — Question 3: fuel–time front, against NSGA-II and against the reference aircraft

Implementation: S8 · Issue: #42 · Branch: created by the queue
Type: measurement
Smoke: None.
Status: queued

## Goal
How much fuel a faster aircraft costs: the Pareto front of weighted trip fuel and block time of the
remodelled A320, the cost index each point implies, an independent check by a genetic algorithm, and how
much of the front comes from the design rather than from flying the same aircraft at another speed. The
implied cost index is compared with published values: Airbus for its meaning in Mach, SESAR/EUROCONTROL
for what an airline pays.

## Done when
`python studies/q3_pareto/run.py` writes `front.json`, `nsga2.json`, `front.png` and `cost_index.png` and prints `Gate: met`; three
points of the front and three polished individuals are reproduced by the slow test.

## Context to read
- `docs/knowledge/spec/2.11-question3.md` §Constraints (`block_time`), §What the gain is measured against,
  §Margin check (*Optimum at the tropopause*)
- `src/mdo/aircraft/question3.py` (`question3_problem`, `solve_starts`, `tropopause_optimum`, `neo_limits`,
  `optimise_q3`)
- `src/mdo/core/problem.py` (`Problem`, `evaluate_functions`, `row_labels`); `src/mdo/core/drivers.py`
  (`OptResult.multipliers` through `MDF`)
- `studies/q3_margin/run.py`, `study.yaml`

## Interfaces
```python
# src/mdo/aircraft/question3_pareto.py
TIME_FACTORS: tuple[float, ...]  # 0.970, 0.975, ..., 1.030 (13)
POPULATION: int = 80
GENERATIONS: int = 100
N_POLISHED: int = 10
RETRY_STARTS: int = 3


@dataclass(frozen=True)
class FrontPoint:
    time_factor: float  # limit of block_time_s over the neo's
    mean_time_min: float  # weighted mean over the departures
    point: Q3Point
    cost_index_kg_per_min: float


@dataclass(frozen=True)
class Individual:
    design: Mapping[str, float]
    weighted_trip_fuel_kg: float
    time_factor: float


def with_time_factor(problem: Problem, factor: float) -> Problem:
    """problem with the upper limit of block_time_s multiplied by factor. ValueError: factor <= 0, or no block_time_s upper row."""


def mean_time_min(mix: MissionMix, block_time_s: float) -> float:
    """block_time_s x (weighted mean range / design range) / 60."""


def pareto_front(problem: Problem, mix: MissionMix, factors: Sequence[float] = TIME_FACTORS,
                 retry_starts: int = RETRY_STARTS) -> tuple[FrontPoint, ...]:
    """Epsilon-constraint: one optimisation per factor, from the problem's initial design."""


def reference_front(knobs: ModelKnobs, mix: MissionMix, settings: RemodelSettings,
                    factors: Sequence[float] = TIME_FACTORS,
                    reference_dir: str | os.PathLike[str] = "config/reference") -> tuple[FrontPoint, ...]:
    """The engine-only optimum aircraft (A320 wing) with only cruise Mach and altitude free."""


def mach_cost_index(knobs: ModelKnobs, mix: MissionMix, settings: RemodelSettings, machs: Sequence[float],
                    altitude_cruise_m: float = 10668.0,
                    reference_dir: str | os.PathLike[str] = "config/reference") -> tuple[float, ...]:
    """Cost index [kg/min] at which the engine-only optimum aircraft flies each Mach at a fixed altitude."""


def operating_point(front: Sequence[FrontPoint], cost_index_kg_per_min: float) -> dict[str, float] | None:
    """time_factor, mean_time_min, weighted_trip_fuel_kg and mach_cruise of the front at that cost index,
    linear in the cost index between neighbours; None outside the front."""


def nsga2_front(problem: Problem, population: int = POPULATION, generations: int = GENERATIONS,
                seed: int = 0) -> tuple[Individual, ...]:
    """Feasible non-dominated individuals of the last generation, by increasing time. ImportError
    naming the extra [moo] without pymoo."""


def polish(problem: Problem, individual: Individual) -> Q3Point:
    """MDF from the individual's design with its time as the limit, with the rules of pareto_front."""


def cost_index_kg_per_min(problem: Problem, result: OptResult, mix: MissionMix) -> float:
    """lambda x 60 x design range / weighted mean range, lambda = multiplier of block_time_s:upper x
    objective ref / constraint ref [kg/s]; 0 when the row is inactive. KeyError: no block_time_s:upper row."""


def gate_failures(
    front: Sequence[FrontPoint],
    reference: Sequence[FrontPoint],
    individuals: Sequence[Individual],
    polished: Sequence[tuple[Q3Point, Q3Point]],
    slopes_kg_per_min: Mapping[float, float],
) -> list[str]:
    """Failing items of the gate of *Run*; empty when met. polished: (polished point, optimum from the
    neo at the same time); slopes_kg_per_min: central-difference cost index at 0.985, 1.000, 1.015."""
```
- Cost index = λ × 60 × (design range / weighted mean range), λ = d(fuel)/d(block-time limit) in kg/s: the
  scaled multiplier of `block_time_s:upper` × objective `ref` / constraint `ref`; positive when a minute saved
  costs fuel, 0 when the row is inactive. `block_time_s` belongs to the design-range mission and every
  mission flies at the same TAS, so times scale with the range.
- `Q3Point` has no multipliers and `question3.py` does not change: `pareto_front` runs `MDF` itself (GaussSeidel
  1e-8, 100 iterations; `DriverOptions(fd_step=1e-6)`) with the rules of `solve_starts`: retry from
  hypercube starts (seed 0) if the first run does not converge, then `tropopause_optimum`. At a point held at
  the tropopause the multipliers are those of the side below.
- `mach_cost_index`: −Δ`weighted_trip_fuel_kg` / Δ`mean_time_min` by central difference (Mach ± 1e-4) with the
  MDA alone (GaussSeidel 1e-10, 200 iterations) and no constraint: Airbus states ECON Mach the same way, at a
  fixed flight level.
- `studies/q3_pareto/airline_cost_index.yaml`, verbatim (read in the original pages, 21 Dec 2026):
```yaml
airbus_1998:
  source: "Airbus, Getting to Grips with the Cost Index, Issue II, May 1998 (STL 945.2369/98)"
  url: https://ansperformance.eu/library/airbus-cost-index.pdf
  # Fig. 27, p. 41: A320/CFM56, FL350. Read by eye, +/- 0.001 in Mach.
  econ_mach:
    altitude_m: 10668.0
    gross_weight_kg: [60000, 65000, 70000]
    cost_index_kg_per_min: [0, 20, 40, 60, 100]
    mach:  # one row per cost index, one column per weight
      - [0.750, 0.761, 0.770]
      - [0.774, 0.778, 0.781]
      - [0.783, 0.784, 0.785]
      - [0.795, 0.794, 0.793]
      - [0.800, 0.800, 0.800]
  # Table 2, p. 11: A320 family; rows fuel <0.7, 0.7-0.9, >0.9 US$/USG; columns time cost <10, 10-15, >15 US$/min.
  cost_index_table_kg_per_min: [[40, 60, 80], [30, 45, 60], [25, 40, 50]]
beacon_2021:
  source: "BEACON D3.2, Industry briefing on updates to the European cost of delay, SESAR JU, grant 893100, 2021"
  url: https://www.beacon-sesar.eu/wp-content/uploads/2022/10/893100-BEACON-D3.2-Industry-briefing-on-updates-to-the-European-cost-of-delay-V.01.01.00-1.pdf
  # A320, 2019 provisional; low, base, high scenario. Passenger costs of delay are not included.
  crew_eur_per_min: [0.0, 8.6, 18.2]         # Table 8, p. 16
  maintenance_eur_per_min: [2.2, 4.8, 7.4]   # Table 22, p. 39, en route
  fuel_eur_per_kg: [0.5, 0.6, 0.7]           # Table 4, p. 13
```
- Airline cost index = (crew + maintenance) / fuel: base 22.3 kg/min; lowest 3.1 (low time cost, high fuel price);
  highest 51.2 (the opposite).
- NSGA-II: `pymoo.algorithms.moo.nsga2.NSGA2(pop_size=population)` with its default operators,
  `("n_gen", generations)`, objectives fuel and `block_time_s` over the neo's, the bounds of the design
  variables, every inequality row but `block_time_s:upper` as a constraint (scaled g ≤ 0). An individual whose
  MDA fails gets every constraint at 1e3. pymoo is imported inside the function. `pymoo.optimize.minimize(..., seed=seed)`; `res.X` and `res.F` are `None` when no individual is feasible, then the result is an empty tuple. A failed MDA also gets finite objectives (1e6 kg, time factor 10) so non-dominated sorting sees no NaN. `pymoo.config.Config.warnings["not_compiled"] = False` before the run, so the 'Compiled modules' notice is not printed. `test_missing_pymoo` blocks the import with `monkeypatch.setitem(sys.modules, "pymoo", None)`.
- Polished individuals: `N_POLISHED` evenly spaced in rank among those with a time factor in [0.970, 1.030].
- CLI: `run.py [--out DIR] [--only {front,reference,nsga2,all}]`. `front.json`: both fronts, the redesign gain at
  each factor, envelope checks, gate, and `airline`: the data above with their sources, `mach_cost_index` at the
  seven Mach numbers of *Validation*, the cost index of the reference aircraft at the neo's Mach and the
  operating point of both fronts at the three airline cost indices (`null` outside the front); `nsga2.json`: individuals, polished points and the optimum from
  the neo at the same times; `front.png`: fuel against mean time, both fronts, the individuals, the neo, the
  cost index at each point of the front and the base operating points; `cost_index.png`: cost index against
  Mach at FL350, model and Airbus (60 to 70 t band), with the 22.3 kg/min line.

### Data contracts
None.

### Run
- Command: `PY studies/q3_pareto/run.py`
- Duration: expected 20 min, maximum 60 min
- Mini-run first: `--only front` (about 2 min), then `--only reference` (its point at 0.975 needs the retry)
- Gate, all of: the 26 points of the two fronts converged, KKT residual ≤ 1e-6, feasible (1e-6); fuel strictly
  decreasing with time in each front; each polished individual within 1e-5 relative in fuel of the
  optimum from the neo at the same time; no feasible individual with a time factor in [0.970, 1.030] below the front (interpolated linearly in
  time) by more than 1e-3 relative; cost index against the central difference of the front (± 5e-4 in the
  factor, at 0.985, 1.000 and 1.015) within 1 % · Fallback: PR with the failing items; no tuning
- Committed: `results/q3_pareto/front.json`, `nsga2.json`, `front.png`, `cost_index.png` · Data facts accepted without blocking: any
  cost index, any active set, a point at the tropopause, fewer individuals than the population, any distance to the airline and Airbus values

### Measurement
- Reference: from #40: `results/q3_remodelled/optimum.json`, best and engine-only fuels — the points at factor 1
  of the two fronts within 1e-5 relative
- Comparison key: front and time factor; rank of the individual
- Conditions that must match: clean tree; CI on Linux reproduces fuels at 1e-5 relative and cost indices at
  1e-3 relative; the NSGA-II population is not reproduced across platforms, its polished points are
- Calibration: None.
- Re-run rule: None.
- Near-limit rule: None.
- Premises: at least 40 feasible individuals at the end (80 in the prototype) — `check:` P4, after 20
  generations at least one is feasible; `if violated:` the run goes on; fewer than `N_POLISHED` left at the end fails the gate
- Recalibration: none — because the calibration is frozen since G4
- Comparable subsets: None.
- Gate: as in *Run*, with ten polished individuals; fewer than `N_POLISHED` feasible individuals with a time factor in [0.970, 1.030] is a failing item · Noise band: None.
- Generalisation: None.
- Excluded from the gate: the distance of the unpolished individuals to the front, and the comparison with Airbus and with the airline costs, reported.
- Baseline: None — first result of this artifact

## Files
- Create: `src/mdo/aircraft/question3_pareto.py`, `studies/q3_pareto/run.py`, `studies/q3_pareto/study.yaml`,
  `studies/q3_pareto/airline_cost_index.yaml`,
  `results/q3_pareto/`
- Modify: `docs/knowledge/spec/2.11-question3.md` — new section *Fuel–time front (#42)*, right before *Open*, with
  the CLI
- Tests: `tests/aircraft/test_question3_pareto.py`, `tests/studies/test_q3_pareto_run.py`
- Modify: `.github/workflows/ci.yml` — install `.[dev,moo]` in the test and studies jobs
- Must not change: `src/mdo/core/`, `config/`, other `results/`, `question3.py`

## Plan steps
### P1 — Front and cost index
- **What:** `with_time_factor`, `mean_time_min`, `pareto_front`, `--only front` with the figure.
- **Acceptance criterion:** the front of *Validation* and the envelope checks.
- **Tests:** `test_question3_pareto.py::test_with_time_factor`, `::test_mean_time`, `::test_cost_index_sign_and_units`,
  `::test_front_prototype` (slow, factors 0.985, 1.0, 1.015)
- **Still failing after this step (owned by later steps):** `::test_reference_front` (P2),
  `::test_operating_point`, `::test_airline_cost_index`, `::test_mach_cost_index` (P3), `::test_nsga2_toy` (P4),
  `test_q3_pareto_run.py` (P4)

### P2 — Reference aircraft at other speeds
- **What:** `reference_front` and the redesign gain at each time.
- **Acceptance criterion:** the reference front of *Validation*.
- **Tests:** `test_question3_pareto.py::test_reference_front` (slow, factors 0.975, 1.0, 1.030)
- **Still failing after this step (owned by later steps):** `::test_operating_point`,
  `::test_airline_cost_index`, `::test_mach_cost_index` (P3), `::test_nsga2_toy` (P4), `test_q3_pareto_run.py` (P4)

### P3 — Comparison with the airlines
- **What:** the data file, `mach_cost_index`, `operating_point`, the block `airline` and `cost_index.png`; the
  contract text says what agrees and what does not (*Validation*, last table).
- **Acceptance criterion:** the last table of *Validation*.
- **Tests:** `test_question3_pareto.py::test_operating_point`, `::test_airline_cost_index` (3.1, 22.3, 51.2 from the
  data file), `::test_mach_cost_index` (slow, Mach 0.775 and 0.790)
- **Still failing after this step (owned by later steps):** `::test_nsga2_toy` (P4), `test_q3_pareto_run.py` (P4)

### P4 — NSGA-II, full run and reading
- **What:** `nsga2_front`, `polish`, the full run through `long_run.py`, results and contract text.
- **Acceptance criterion:** *Done when*.
- **Tests:** `test_question3_pareto.py::test_nsga2_toy` (skipped without pymoo), `::test_missing_pymoo`;
  `test_q3_pareto_run.py::test_committed_reproducible` (slow), `::test_gate`, `::test_keys`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Time from −3 % to +3 % in 13 points — because it reaches both Mach bounds, 0.76 and 0.80. (AH)
- The reference aircraft flown at other speeds beside the front — because it separates redesign from
  operation. (AH)
- NSGA-II 80 × 100, then polished — because it uses neither gradients nor the neo as start, and it stays
  about 0.5 % above the front before polishing. (AH)
- The reference is the engine-only optimum, not the neo as built — because the neo misses the ceiling row
  by 4.8e-4 (#116).
- The front check allows 1e-3 — because the front is convex and its linear interpolation lies up to 4e-4
  above it (between 0.970 and 0.975).
- The multiplier of the time row is reported as the cost index — because it is the slope of the front, not
  a relaxed requirement; the other multipliers are not reported.
- The cost index is compared with official sources and never gated — because prices change and Airbus's
  curves are a 1998 A320 with CFM56, not the neo. (AH asked for official backing)
- The data file lives in `studies/q3_pareto/` — because a new file in `config/question3/` changes the hash of
  `results/q3_margin/margin.json`.
- Free: figure layout, private helpers.
- The CI installs the `[moo]` extra in the test and studies jobs — because otherwise the only independent check of NSGA-II (`test_nsga2_toy`) never runs on the CI. (AH, preflight)
- The gate needs at least `N_POLISHED` feasible individuals in [0.970, 1.030] — because with none the independent check of the front would pass empty, and the prototype's 80 come from 110 generations, not 100. (AH, preflight)
- The cross-platform tolerances (fuels 1e-5, cost indices 1e-3 relative) are judged by the CI slow job; a miss on either platform marks the PR `needs decision` and nothing is loosened — because only the Windows prototype has measured them (numerical-tests §13). (AH, preflight)
- `test_committed_reproducible` re-polishes three individuals read from the committed `nsga2.json` (design and time factor) and compares with the committed polished points; it never re-runs NSGA-II — because the population is not reproduced across platforms. (AH, preflight)
- `polish` and the optimum from the neo at the same time follow the rules of `pareto_front` (retry from hypercube starts, seed 0, then `tropopause_optimum`) — because a point may sit at the tropopause, where a plain MDF run does not converge. (AH, preflight)

## Out of scope
- Direct operating cost model, prices other than those of the data file, passenger costs of delay; wind; a cruise point per mission; other algorithms.

## Validation
Independent of the model:
- `test_nsga2_toy`: a two-variable `Problem` with fuel = x² + y² + 1 and time = (x − 1)² + y² + 1 (stand-in outputs with
  the names of question 3): every individual within 0.02 of the known front √(f₁ − 1) + √(f₂ − 1) = 1.
- `mean_time_min` by hand from the five weights and ranges of the mix: 90.813 min at the neo's block time
  (19 617.15 s; ± 0.001).
- Envelope theorem: the cost index equals minus the slope of the front.
- Negative controls of the gate: a front with one fuel raised by 1 % is refused (not decreasing); an
  individual moved 0.3 % below the front is refused.

Prototype of the design session (fuel 1e-5 relative; cost index ± 0.5 %; Mach reported):

| Factor | Front, kg | Cost index, kg/min | Mach | Reference aircraft, kg |
|---|---|---|---|---|
| 0.970 | 3 337.387 | 65.14 | 0.800 | 3 409.309 |
| 0.975 | 3 313.731 | 38.69 | 0.800 | 3 385.525 (retry) |
| 0.980 | 3 299.468 | 28.60 | 0.797 | 3 364.237 |
| 0.985 | 3 287.374 | 24.72 | 0.794 | 3 345.279 |
| 0.990 | 3 276.972 | 21.15 | 0.790 | 3 328.496 |
| 0.995 | 3 268.122 | 17.88 | 0.786 | 3 313.740 |
| 1.000 | 3 260.570 | 16.00 | 0.782 | 3 300.875 |
| 1.005 | 3 253.449 | 15.37 | 0.778 | 3 289.770 |
| 1.010 | 3 246.610 | 14.76 | 0.773 | 3 280.300 |
| 1.015 | 3 240.180 | 13.22 | 0.770 | 3 272.350 |
| 1.020 | 3 234.633 | 11.23 | 0.767 | 3 265.807 |
| 1.025 | 3 229.963 | 9.36 | 0.763 | 3 260.567 |
| 1.030 | 3 226.116 | 7.68 | 0.760 | 3 256.580 |

Factor 0.965 has no feasible design. NSGA-II after 110 generations: 80 feasible individuals, 0.07 to 1.2 % above
the front (median 0.5 %).

Cost index against Mach at FL350 (model ± 0.5 %; reference aircraft, take-off weights of the mix 63.8 to 68.9 t):

| Mach | Model, kg/min |
|---|---|
| 0.770 | 14.545 |
| 0.775 | 18.604 |
| 0.780 | 23.222 |
| 0.785 | 28.471 |
| 0.790 | 34.425 |
| 0.795 | 41.168 |
| 0.800 | 48.789 |

Reading for the contract text:
- At 20 kg/min the model flies 0.7765 and Airbus 0.774 to 0.781: they agree. At 40 the model flies 0.794 and
  Airbus 0.783 to 0.785: the model is 0.010 faster, so its fuel penalty grows more slowly than Airbus's above Mach 0.785 and
  the cost indices of the fast end of the front are probably low. Part of it is the engine: the neo burns less
  than the CFM56 aircraft of the figure, and the cost index scales with the fuel flow.
- The neo's Mach 0.78 at FL350 implies 23.2 kg/min; the airline base value is 22.3, inside a range of 3.1 to 51.2,
  so the agreement supports the order of magnitude and not the exact figure.
- At 22.3 kg/min the redesigned aircraft flies at factor 0.988, about 1.2 % faster than the neo.

## Pre-approved
Pre-approved: packages: pymoo (extra `[moo]` of `pyproject.toml`); downloads: none; long runs: up to 60 min for `studies/q3_pareto/run.py`

## Progress
- P1: done
- P2: done
- P3: done
- P4: done
