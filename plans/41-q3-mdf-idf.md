# 41 — Question 3: MDF against IDF, on one open mission and against the strength of the coupling

Implementation: S8 · Issue: #41 · Branch: created by the queue
Type: measurement
Smoke: None.
Status: queued

## Goal
Show that both architectures reach the same A320 optimum, what each costs, and when one is better than
the other. The problem of question 3 cannot answer it: `MissionSet` closes the loop of every mission
inside a discipline, so outside there is nothing to decouple. One mission is opened instead, and an
analytical pair shows the effect of the coupling strength. The report uses both.

## Done when
`python studies/q3_mdf_idf/run.py` writes `comparison.json` and `coupling.png` and prints `Gate: met`; the
committed optima are reproduced by the slow test.

## Context to read
- `docs/knowledge/spec/2.2-mdo-core.md` §Drivers and result (`MDF`, `IDF`, *IDF behaviour (#12)*)
- `src/mdo/aircraft/model.py` (`build_aircraft`); `src/mdo/aircraft/constraints.py` (`CONSTRAINT_SPECS`)
- `src/mdo/aircraft/question3.py` (`neo_limits`, `default_settings`, `_neo_design`, `_thrust_bounds_n`)
- `src/mdo/core/examples/toys.py` (`Affine`); `src/mdo/core/mda.py` (`GaussSeidel`, `Newton`)
- `studies/q3_margin/run.py`, `study.yaml`

## Interfaces
```python
# src/mdo/aircraft/question3_architectures.py
COUPLING_STRENGTHS: tuple[float, ...] = (0.0, 0.1, 0.3, 0.5, 0.7, 0.9, 0.975)
ARCHITECTURES: tuple[str, ...] = ("mdf_gauss_seidel", "mdf_newton", "idf")


@dataclass(frozen=True)
class ArchitectureRun:
    architecture: str
    objective: tuple[float, ...]  # per start
    converged: tuple[bool, ...]
    kkt_residual: tuple[float, ...]
    evaluations: tuple[Mapping[str, int], ...]  # discipline calls per start
    mda_iterations: tuple[int, ...]
    wall_time_s: tuple[float, ...]
    design: Mapping[str, float]  # of the best converged start


def open_mission_problem(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Problem:
    """The 1 500 NM requirement mission with its seven disciplines exposed; minimum trip fuel."""


class QuadraticObjective(Discipline):
    """f = (x - 1)**2 + y1**2 + y2**2; inputs x, y1, y2; output f."""


def coupled_pair_problem(k: float) -> Problem:
    """y1 = 0.5 + x + k y2, y2 = 0.3 + k y1 (two Affine), QuadraticObjective, x in [-5, 5] from 3.
    ValueError: k outside [0, 1)."""


def coupled_pair_optimum(k: float) -> tuple[float, float]:
    """Exact (x, f) of the pair, by hand."""


def compare(problem: Problem, options: DriverOptions, n_starts: int, seed: int = 0,
            mda_max_iter: int = 100) -> dict[str, ArchitectureRun]:
    """Each architecture: the initial design, then n_starts - 1 of multistart(seed)."""
```
- `open_mission_problem`: `build_aircraft("neo", "anchored", "design", design_variables=DESIGN_VARIABLES, ...)`
  with the payload and range of the requirement mission, the thrust bounds of question 3 and every key of
  `CONSTRAINT_SPECS` but `mtow_band` (the MTOW is constant). Limits: take-off and landing lengths of
  `neo_limits`, clearance 0.457 m, block time of the neo on this mission.
- Without the balance rows, the mix and the design range: its optimum is not the one of #40 and is not
  compared with it.
- IDF copies all 29 couplings of the mission, feed-forward ones included (contract 2.2), and starts them at
  `ref`; no MDA runs.
- Options: aircraft `DriverOptions(fd_step=1e-6)`; pair `DriverOptions(fd_step=1e-5, fd_scheme="central")`.
  MDA tolerance 1e-8, 100 iterations (pair: 2 000).
- Trap: two disciplines of one problem need different names: pass `name=` to each `Affine`.
- CLI: `run.py [--out DIR] [--only {aircraft,pair,all}] [--n-starts N]`. `comparison.json`: `commit`, `config_hash`,
  `aircraft` and `pair` (by k) → architecture → the run and the medians of its counts, `mda_iterations_at_neo`,
  `gate`. `coupling.png`: discipline calls against k, one line per architecture, logarithmic calls.

### Data contracts
None.

### Run
- Command: `PY studies/q3_mdf_idf/run.py`
- Duration: expected 3 min, maximum 15 min
- Mini-run first: `--only aircraft --n-starts 1`
- Gate: on the aircraft, 10 of 10 starts of each architecture converged, feasible, KKT residual ≤ 1e-6, and
  every optimum within 1e-6 relative of the best (gate G5 asks 0.5 %) · Fallback: PR with the failing
  starts; no tuning
- Committed: `results/q3_mdf_idf/comparison.json`, `coupling.png` · Data facts accepted without blocking: any
  count or time; a pair run not converged at k ≥ 0.9 (reported)

### Measurement
- Reference: the prototype of *Validation*
- Comparison key: architecture and start; architecture and k
- Conditions that must match: clean tree; CI on Linux reproduces objectives at 1e-6 relative; counts and
  times are reported, not compared across platforms
- Calibration: None — no criterion on the time.
- Re-run rule: None.
- Near-limit rule: None.
- Premises: None.
- Recalibration: none — because the calibration is frozen since G4
- Comparable subsets: None.
- Gate: as in *Run* · Noise band: None.
- Generalisation: None.
- Excluded from the gate: the pair; wall times.
- Baseline: None — first result of this artifact
- A start that stops unconverged within `NEAR_TROPOPAUSE_M` (from #126: `question3.py`) of 11 000 m is judged by the rule of decision D-AH-20261221-1500-1 with its own architecture: the problem on each side (`question3._side_of_tropopause`) solved by the same driver and MDA from where the run stopped (IDF: its copies start at the outputs there). The side runs' calls, MDA iterations and time are added to that start.
- `compare`: ValueError when `n_starts < 1`. MDAs are built inside with tol 1e-8 and `mda_max_iter` (aircraft 100, pair 2 000). The starts are those of `multistart(seed)` (same `LatinHypercube`), drawn and run by `compare` itself: a start whose run raises `MDANotConverged`, `DisciplineEvaluationError` or `ValueError` is kept at its index with `converged` False, objective NaN, KKT residual inf and the calls made so far, and counts against the gate.
- `ArchitectureRun.design`: among converged starts within `BEST_TIE_REL` of the lowest objective, the smallest KKT residual, the first on a tie (rule of `best_q3`).
- The pair uses the same `--n-starts` as the aircraft: x = 3, then the hypercube on [-5, 5].
- `config_hash` covers every file the run reads (`config/reference/*.yaml`, the calibration file, `study.yaml`), as in `studies/q3_margin/run.py`.
- `mda_iterations_at_neo`: of Gauss–Seidel and of Newton, one MDA each at the neo.

## Files
- Create: `src/mdo/aircraft/question3_architectures.py`, `studies/q3_mdf_idf/run.py`,
  `studies/q3_mdf_idf/study.yaml`, `results/q3_mdf_idf/`
- Modify: `docs/knowledge/spec/2.11-question3.md` — new section *MDF against IDF (#41)*, right after
  *Exploration and optimum*, with the CLI
- Tests: `tests/aircraft/test_question3_architectures.py`, `tests/studies/test_q3_mdf_idf_run.py`
- Must not change: `src/mdo/core/`, `config/`, other `results/`, `question3.py`

## Plan steps
### P1 — Aircraft mission in the three architectures
- **What:** `open_mission_problem`, `compare`, `--only aircraft`.
- **Acceptance criterion:** one start of each architecture gives the fuel of *Validation*.
- **Tests:** `test_question3_architectures.py::test_open_mission_problem`, `::test_neo_mission_fuel`,
  `::test_aircraft_optimum` (slow)
- **Still failing after this step (owned by later steps):** `::test_pair_exact` (P2), `test_q3_mdf_idf_run.py` (P2)

### P2 — Coupling strength, full run and reading
- **What:** the pair, the figure, the full run and the contract text.
- **Acceptance criterion:** *Done when*; the contract says why the aircraft is a near tie.
- **Tests:** `test_question3_architectures.py::test_pair_exact`, `::test_gauss_seidel_cost_grows`;
  `test_q3_mdf_idf_run.py::test_committed_reproducible` (slow, one start), `::test_gate`, `::test_keys`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- One mission opened plus an analytical pair — because the aircraft alone is a near tie and does not say
  why. (AH)
- The 1 500 NM mission — because it sizes the ceiling.
- Discipline calls are the measure of cost, with the wall time beside them — because the time depends on
  the machine.
- MDF with Newton is reported beside Gauss–Seidel — because on the pair Newton does not depend on k
  either: the growth belongs to Gauss–Seidel, not to MDF, and the text must say so.
- Free: figure layout, private helpers.
- An optimum at the tropopause is judged from both sides in every architecture, with that architecture's driver — because #126 makes it the one rule of #40, #41 and #42 and the gate asks 10 of 10 starts. (AH, preflight)

## Out of scope
- Opening the seven missions; IDF with only the feedback couplings; analytic derivatives; Broyden.

## Validation
Independent of the model:
- `coupled_pair_optimum`: with d = 1 − k², y1 = (0.5 + 0.3 k + x)/d and y2 = 0.3 + k y1; f is a parabola in x.
  k = 0 gives x = 0.25, f = 1.215. The three architectures reach f within 1e-6 at k ≤ 0.7.
- Gauss–Seidel contracts the pair by k² per iteration (`tests/core/test_mda.py`), so its calls grow from
  k 0.3 to 0.9 by more than 5 times; those of IDF are the same at every k.

Prototype of the design session:
- Trip fuel of the neo on the mission 6 870.778 kg, optimum 6 778.156 kg (1e-6 relative) from ten of ten starts
  in the three architectures; 29 couplings; 6 MDA iterations at the neo.
- Median discipline calls per start (reported): Gauss–Seidel 3 843, Newton 10 449, IDF 4 256; calls of the
  mission 720, 2 916, 608.
- Pair, calls at k 0.3 / 0.7 / 0.9: Gauss–Seidel 133 / 373 / 1 135, Newton 35 at every k > 0, IDF 108 at every k.
  At k 0.975 Gauss–Seidel reaches the optimum with a KKT residual above 1e-6.
Negative controls (`test_gate`): a copy of the committed `comparison.json` with one objective moved by 2e-6 relative, one start `converged` false, one KKT residual 2e-6, or nine starts in one architecture each gives `Gate: missed`.
`test_committed_reproducible`: objectives within 1e-6 relative of the committed ones; designs, counts and times are not compared (numerical-tests §13).

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
