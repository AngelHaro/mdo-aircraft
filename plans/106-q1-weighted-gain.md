# 106 — Question 1 on the stage-length mix: weighted neo gain and its split

Implementation: S6 · Issue: #106 · Branch: created by the queue
Type: measurement
Smoke: python studies/q1_mission_mix/run.py --out {run}
Status: queued

## Goal
Question 1 gives the neo's gain and its split (TSFC, nacelle drag, propulsion weight) on Lido
JFK–DEN (#33, stage 2 #97). Question 2 now optimises on the stage-length mix (#105), so the gain
the A320neo brings to the fleet must be given on the same mix: per representative mission and
averaged over the departures. Question 1 is not redone: its validation stays on the four Lido
routes, the only place with data. After this step `decompose_gain` takes a mission, and
`studies/q1_mission_mix/` commits the weighted gain and its Shapley split.

## Done when
`python studies/q1_mission_mix/run.py` writes `decomposition_mix.json` and `decomposition_mix.png`;
the committed JSON equals a fresh run (commit apart) at 1e-6 relative for fuels and 1e-5 points for gains; the full suite is green.

## Context to read
- `docs/knowledge/spec/2.11-question1.md` §Decomposition of the gain, §Results of #33, §Stage 2 (#97)
- `src/mdo/aircraft/question1.py` lines 355–700 (`Mission`, `decomposition_mission`,
  `_mission_problem`, `_solved`, `_solved_hybrid`, `hybrid_state`, `shapley_points`,
  `breguet_split`, `GainDecomposition`, `decompose_gain`)
- `src/mdo/aircraft/mission_set.py` (`MixMission`, `MissionMix`, `load_mission_mix`; from #105)
- `config/reference/stage_length_distribution.yaml` (from #105)
- `studies/q1_validation/run.py`, `studies/q1_validation/study.yaml`,
  `tests/studies/test_q1_run.py` (pattern: JSON, provenance, stage-2 knobs, reproducibility test)
- `results/q1_validation/decomposition_stage2.json` (the oracle of P1)

## Interfaces
```python
# src/mdo/aircraft/question1.py — one keyword argument appended; default unchanged behaviour
def decompose_gain(
    knobs: ModelKnobs | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
    mission: Mission | None = None,
) -> GainDecomposition:
    """... mission: None = decomposition_mission(reference_dir) (as before). Every hybrid, the
    ceo, the neo and the Breguet split are computed on ``mission``; totals_by_route_points stays
    the four Lido routes."""


@dataclass(frozen=True)
class WeightedGain:
    """The neo's gain averaged over a mission mix (points of the weighted ceo trip fuel)."""

    mix: MissionMix
    by_mission: tuple[GainDecomposition, ...]  # in mix order
    trip_fuel_kg: Mapping[str, float]  # sum_i w_i * by_mission[i].trip_fuel_kg[key], same keys
    total_points: float  # 100 (neo / ceo - 1) of trip_fuel_kg
    shapley_points: Mapping[str, float]  # shapley_points(trip_fuel_kg, tuple(FACTORS))
    nacelle_proportions_points: float  # 100 (trip_fuel_kg["neo"] - trip_fuel_kg["hybrid_all"]) / trip_fuel_kg["ceo"]
    closure_error_points: float  # sum(shapley_points) + nacelle_proportions_points - total_points


def weighted_gain(
    mix: MissionMix,
    knobs: ModelKnobs | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> WeightedGain:
    """decompose_gain on every mission of ``mix`` (Mission(payload_kg, range_m)), combined by the
    mission weights. Raises MDANotConverged (no partial result), as decompose_gain."""
```
The Shapley value is linear in the characteristic function, so `shapley_points` applied to the
weighted trip-fuel table is exactly the departure-weighted split in points of the weighted ceo fuel;
with the weighted nacelle-proportions term it closes on `total_points` to round-off, as in
#33's gate (the Shapley terms alone sum to `hybrid_all` - `ceo`: 0.407 points short on JFK-DEN).

### Data contracts
- `mission_set.py` must not import `question1` (no cycle): `weighted_gain` converts each
  `MixMission` to `Mission(payload_kg=..., range_m=...)`.
- Every `by_mission[i].trip_fuel_kg` has the same keys (`ceo`, `neo`, `hybrid_all` and the 8
  subsets): by construction of `decompose_gain`; checked by a test.

### Run
- Command (as in COMMANDS.md): `PY studies/q1_mission_mix/run.py`
- Duration: expected 1–2 min (design session: five decompositions ~1 min), maximum 10 min
- Mini-run first: None (the full run is the mini-run).
- Gate: closure `|closure_error_points| <= 1e-9` and the P1 oracle, and the prototype values (*Validation*) · Fallback: PR with the breakdown.
- Committed: `results/q1_mission_mix/decomposition_mix.json`, `decomposition_mix.png` · Data facts
  accepted without blocking: any.

### Measurement
- Reference: design-session prototype (decompose_gain on the five missions by patching the mission,
  `main` at c0fe7d3, stage-2 knobs) — numbers in *Validation*.
- Baseline: None (no earlier committed result of the mix decomposition; JFK-DEN is the oracle, not a baseline).
- Comparison key: mission name, then factor.
- Conditions that must match: clean tree; committed from the Windows `.venv`; CI on Linux at 1e-6 relative (fuels) and 1e-5 points (gains), as `tests/studies/test_q1_run.py` (`REL_PLATFORM`, `ABS_POINTS`).
- Calibration: None.
- Re-run rule: None.
- Near-limit rule: None.
- Premises: the five missions converge for the ceo, the neo and every hybrid. `check:` P2 run.
  `if violated:` block (a mission of the mix the model cannot fly is a contract problem of #105).
- Recalibration: none — because the model is frozen since G4.
- Comparable subsets: None.
- Gate: |closure_error_points| below 1e-9 points, P1's oracle, and the prototype values within the
  *Validation* tolerances · if not met: PR with the breakdown, no tuning.
- Noise band: None.
- Generalisation: None.
- Excluded from the gate: the Breguet split per mission (reported, not weighted).

## Files
- Modify: `src/mdo/aircraft/question1.py` — `mission` argument, `WeightedGain`, `weighted_gain`
- Create: `studies/q1_mission_mix/run.py`, `studies/q1_mission_mix/study.yaml`
- Create: `results/q1_mission_mix/decomposition_mix.json`, `results/q1_mission_mix/decomposition_mix.png`
- Modify: `docs/knowledge/spec/2.11-question1.md` — new section `## Stage-length mix (#106)`
- Modify: `SPECIFICATIONS.md` — studies contract (after the `q1_validation` sentence, line ~422)
- Modify: `STRATEGY.md` — row #106 to done
- Tests: `tests/aircraft/test_question1.py` (new tests only), `tests/studies/test_q1_mix_run.py`
- Must not change: `studies/q1_validation/`, `results/q1_validation/`,
  `tests/studies/test_q1_run.py`, `config/` — #33/#97 stay as committed; their frozen tests stay

## Plan steps

### P1 — `decompose_gain` on any mission, `weighted_gain`
- **What:** the `mission` argument (None keeps the JFK–DEN behaviour bit for bit), `WeightedGain` and
  `weighted_gain` as in *Interfaces*.
- **Acceptance criterion:** `decompose_gain(knobs_stage2)` and
  `decompose_gain(knobs_stage2, mission=decomposition_mission())` equal
  `results/q1_validation/decomposition_stage2.json` (`total_points` −15.646240032988901 and the
  three Shapley points) within 1e-5 points; a one-mission mix of weight 1 on JFK–DEN gives a
  `WeightedGain` whose total and Shapley points equal that decomposition's within 1e-12;
  `closure_error_points` ≤ 1e-9 in absolute value.
- **Tests:** `tests/aircraft/test_question1.py::test_decompose_gain_mission_default`,
  `::test_weighted_gain_single_mission`, `::test_weighted_gain_closure`,
  `::test_weighted_gain_keys`
- **Still failing after this step (owned by later steps):** `tests/studies/test_q1_mix_run.py` (P2)

### P2 — Study, committed results and contract text
- **What:**
  - `studies/q1_mission_mix/run.py [--out DIR]` with `study.yaml` (reference_dir, calibration,
    neo_calibration — stage-2 knobs as #97 —, outputs). `decomposition_mix.json` keys: `commit`,
    `config_hash`, `knobs`, `mix`, `by_mission` (per mission: `name`, `range_nm`, `weight`,
    `total_points`, `shapley_points`, `nacelle_proportions_points`, `trip_fuel_kg` of ceo and neo), `trip_fuel_kg` (weighted
    table), `total_points`, `shapley_points`, `nacelle_proportions_points`, `closure_error_points`, `jfk_den_total_points` (from
    `results/q1_validation/decomposition_stage2.json`, for comparison).
  - `decomposition_mix.png` (150 dpi): stacked Shapley bars per mission plus a "weighted" bar, total
    marked, x labels with the range in NM and the weight.
  - `2.11-question1.md` `## Stage-length mix (#106)`: why (question 2 optimises on the mix, #105;
    question 1 is validated only on the Lido routes), the formula (weighted table, linearity of
    Shapley), the results table (per mission and weighted, next to JFK–DEN), and the reading.
  - `SPECIFICATIONS.md` studies contract: "`q1_mission_mix/run.py [--out DIR]` calls
    `mdo.aircraft.question1.weighted_gain` on `load_mission_mix()` and writes
    `decomposition_mix.json` and `decomposition_mix.png` (#106)."
- **Acceptance criterion:** the run writes the two files; the committed JSON equals a fresh run at
  1e-6 relative / 1e-5 points (commit apart); the prototype values hold.
- **Tests:** `tests/studies/test_q1_mix_run.py::test_outputs`, `::test_committed_reproducible`
  (negative controls: total moved by 1e-4 points, a Shapley point moved, an extra key → each reported),
  `::test_prototype_values`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Question 1 is not redone on the mix; only the gain and its split are added, because its
  validation can only be done where there are data (the four Lido routes). (AH)
- Weighted total = Σ wᵢ neoᵢ / Σ wᵢ ceoᵢ − 1, and the split = Shapley on the weighted trip-fuel
  table, because that is the fleet's fuel saving per departure, and Shapley is linear: it equals the
  sum of the per-mission splits weighted by each mission's share of the ceo fuel, and closes
  exactly. (AH)
- Stage-2 knobs only (`neo.yaml`), because they are the knobs of question 2. (AH)
- Same mix and payload as #105 (`load_mission_mix()` defaults), so both questions read the same
  missions. (AH)
- New study folder `studies/q1_mission_mix/`, because adding a part to `q1_validation/run.py`
  would change the file set its frozen tests check (`test_all_outputs`). (AH)
- Free: figure styling; private helper names.
- The closure of the weighted split includes the weighted nacelle-proportions term — because the Shapley terms only reach the ceo carrying every neo factor (`hybrid_all`), as in #33's gate. (AH, preflight)
- Cross-run comparisons use 1e-6 relative for fuels and 1e-5 points for gains; same-run identities (closure, one-mission mix) keep 1e-9 / 1e-12 — because Windows and Linux differ in the last digits of solves converged to 1e-8 (`tests/studies/test_q1_run.py`). (AH, preflight)

## Out of scope
- Re-validating question 1 on the mix (no data) — not planned.
- Weighting the Breguet split or `one_at_a_time_points` — reported per mission only.
- Stage-1 knobs on the mix.
- Changing `stage_length_distribution.yaml` or `mission_set.py` — #105.

## Validation
- **Independent oracle (P1):** `decompose_gain` on JFK–DEN with stage-2 knobs = committed
  `results/q1_validation/decomposition_stage2.json`: total −15.646240032988901 points, Shapley tsfc
  −18.14288887215682, nacelle_drag 0.8013167522496095, propulsion_weight 1.2883479203707993;
  1e-5 points — source: #97's committed results.
- Shapley closure on the weighted table: ≤ 1e-9 points — source: Shapley 1953 (efficiency); the
  docstring example of `shapley_points` is the hand check.
- Prototype values (P2), open bin 2 397 NM, tolerances 1e-4 points:
  - total by mission: 0-600 −12.9004, 600-900 −14.4115, 900-1400 −15.0906, 1400-1500 −15.5083,
    1500+ −16.4163
  - weighted: total −14.5619; Shapley tsfc −16.9803, nacelle_drag 0.7700, propulsion_weight 1.2573;
    weighted trip fuel ceo 3 868.680 kg, neo 3 305.326 kg (± 1e-6 relative)
- Negative controls: in `test_committed_reproducible` (P2 *Tests*).
- Weighted nacelle-proportions term (prototype, derived as total - sum of the Shapley points):
  0.3911 points ± 3e-4 — source: the prototype values above.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
