# 33 — Question 1: decomposition of the gain (TSFC, nacelle drag, weight) with figures

Implementation: S6 · Issue: #33 · Branch: created by the queue
Type: measurement
Smoke: `.venv\Scripts\python studies/q1_validation/run.py --out {run} --only decomposition`
Status: queued

## Goal
The second half of question 1: how much of the neo's fuel gain comes from the engine's TSFC, how
much is lost to the larger nacelle's drag and to the heavier propulsion group, on one real mission,
by two methods that must agree — exact factor substitution in the coupled model (Shapley average
over the orders) and the Breguet log split — with figures for the report. Consumers: the report
(G6), #35/#37 (what drives the gain before the BPR study).

## Done when
`.venv\Scripts\python -m pytest tests/aircraft/test_question1.py tests/studies/test_q1_run.py`
passes and `studies/q1_validation/run.py --only decomposition` writes
`results/q1_validation/decomposition.json` and `results/q1_validation/decomposition.png`,
committed, with the Breguet-split agreement (gate below) stated in the PR.

## Context to read
- `plans/32-neo-prediction.md` (*Interfaces*: `question1.py`, `run.py`, `provenance.py`), `docs/knowledge/spec/2.11-question1.md` (from #32)
- `docs/knowledge/spec/2.10-model.md` (*Disciplines and couplings*), `docs/knowledge/spec/2.8-mission.md` (*Closed form*)
- `src/mdo/aircraft/question1.py`, `src/mdo/aircraft/model.py` (`build_aircraft`, `solve_aircraft`), `src/mdo/aircraft/propulsion/discipline.py` (outputs), `src/mdo/core/discipline.py` (whole file), `src/mdo/core/problem.py` lines 90–200 (`Problem` constructor and attributes)
- `src/mdo/aircraft/mission.py` lines 150–350 (`range_parameter_m`, `mission_for_range`)
- `config/reference/a320_design_data.yaml` (`lido_flight_plans`, `operating_empty_weight`)
- `studies/q1_validation/run.py`, `studies/q1_validation/study.yaml` (from #32)

## Interfaces

```python
# src/mdo/aircraft/question1.py  (extended)
FACTORS: Mapping[str, tuple[str, ...]] = {          # PropulsionDiscipline outputs swapped ceo -> neo
    "tsfc": ("tsfc_cruise_kg_ns",),
    "nacelle_drag": ("fan_diameter_m",),
    "propulsion_weight": ("engine_weight_kg", "nacelle_weight_kg", "pylon_weight_kg"),
}
DECOMPOSITION_ROUTE: str = "JFK-DEN"                 # Lido route: ESAD 1 608 NM
BREGUET_GATE_POINTS: float = 0.5

class OverriddenOutputs(Discipline):
    """Wraps a discipline; same name, inputs and outputs; compute() returns the wrapped outputs
    with `overrides` replacing the named ones. ValueError: an override name that is not an
    output of the wrapped discipline."""
    def __init__(self, wrapped: Discipline, overrides: Mapping[str, float]) -> None: ...

@dataclass(frozen=True)
class Mission:
    payload_kg: float
    range_m: float

def decomposition_mission(reference_dir: str | os.PathLike[str] = "config/reference") -> Mission:
    """Lido JFK-DEN: ESAD of a320_214, payload of a320_214 (35 343 lb = 16 031.2 kg) for BOTH
    variants (same payload, so the gain is per mission)."""

@dataclass(frozen=True)
class GainDecomposition:
    mission: Mission
    trip_fuel_kg: Mapping[str, float]       # "ceo", "neo", "hybrid_all", and one per factor subset
                                            # key "+".join(sorted subset) (8 subsets incl. "" = ceo; 11 keys in total: "" equals "ceo" and "nacelle_drag+propulsion_weight+tsfc" equals "hybrid_all")
    total_points: float                     # 100 (neo / ceo - 1)
    shapley_points: Mapping[str, float]     # per factor of FACTORS, average over the 6 orders
    one_at_a_time_points: Mapping[str, float]   # each factor alone on the ceo
    nacelle_proportions_points: float       # 100 (neo - hybrid_all) / ceo: engine-specific nacelle shape
    breguet_points: Mapping[str, float]     # "tsfc", "lift_to_drag", "weight" (linearised)
    breguet_sum_error_points: float         # sum(breguet_points) - total_log_points
    total_log_points: float                 # 100 ln(trip_neo / trip_ceo)
    states: Mapping[str, Mapping[str, float]]   # "ceo", "neo": keys tsfc_cruise_kg_ns, lift_to_drag, range_parameter_m, oew_kg, takeoff_weight_kg, landing_weight_kg, cl_cruise (model output names)

def decompose_gain(knobs: ModelKnobs | None = None,
                   reference_dir: str | os.PathLike[str] = "config/reference") -> GainDecomposition:
    """Fixed mode, point "design" with decomposition_mission() for ceo, neo and the 8 hybrids:
    the ceo problem with its PropulsionDiscipline wrapped in OverriddenOutputs carrying the
    neo's converged values of the chosen factors' outputs. knobs None -> load_knobs()."""
```

Definitions:
- Total = 100 (trip_neo / trip_ceo − 1); hybrid_all = all three factors swapped;
  `shapley_points[f]` = 100/trip_ceo × mean over the 3! orders of the trip change when f is added
  (Shapley value; the three sum exactly to hybrid_all − ceo); `nacelle_proportions_points` closes
  the sum to the real neo (the hybrid uses the CFM56 nacelle proportions with the LEAP fan
  diameter). Σ shapley + nacelle_proportions = total (1e-9).
- Breguet log split (primer eq. 2, #25 closed form): with s = (R/K) e^{R/K}/F / (e^{R/K}/F − 1)
  at the ceo state (F = trip fraction product, R the mission range, K the ceo range parameter):
  `tsfc` = 100 s Δln TSFC, `lift_to_drag` = −100 s Δln(L/D), `weight` = 100 Δln LW, Δ = neo − ceo
  converged states; `total_log_points` = 100 ln(trip_neo / trip_ceo); `breguet_sum_error_points` = Σ − `total_log_points` (the Breguet terms are log points, so they are compared with the log total, not with the % total).

Figures (`decomposition.png`, 150 dpi): bar chart of `shapley_points` + `nacelle_proportions_points`
with the total as a separate bar, the one-at-a-time values as markers on the same bars, and a
second panel with the Breguet terms and `total_log_points`, labelled "log points (100 Δln)"; first-panel labels in % of ceo trip fuel. `decomposition.json`: every
field of `GainDecomposition` plus `commit`, `config_hash` (as #32).

Traps:
- Swapping `fan_diameter_m` also moves geometry's nacelle clearance (not a mission input): fine,
  only trip fuel is measured.
- A hybrid problem is a new `Problem(disciplines, design_variables, objective, constraints,
  parameters, name)` with the same parameters as the ceo one; the neo values are its converged
  outputs at the same mission.
- The neo carries a different payload than the ceo in the Lido plans; here both fly the ceo
  payload (the gain per mission, not per seat).

### Data contracts
- `lido_flight_plans.routes` contains `JFK-DEN` at index 2; `a320_214.esad_nm[2]` 1 608,
  `a320_214.payload_lb[2]` 35 343 (checked).

### Run
- Command: `.venv\Scripts\python studies/q1_validation/run.py --only decomposition`
- Duration: expected < 1 min (10 MDAs), maximum 3 min.
- Mini-run first: `decompose_gain` with only the `tsfc` subset (test `::test_tsfc_only`).
- Gate: `|breguet_sum_error_points| ≤ 0.5` and Σ shapley + nacelle_proportions = total (1e-9) · Fallback: none.
- Committed: `results/q1_validation/decomposition.json`, `results/q1_validation/decomposition.png` · Data facts accepted without blocking: any.

### Measurement
- Reference: prototype of the design session (provisional w_rest, calibrated knobs of the design session): total −12.08 %, hybrid_all −12.50 %, Shapley TSFC −14.63, nacelle drag +0.82, propulsion weight +1.32 points; one-at-a-time −14.45, +0.88, +1.44; nacelle proportions +0.42 points.
- Comparison key: factor name.
- Conditions that must match: knobs = `config/calibration/ceo.yaml`; mission = Lido JFK-DEN with the ceo payload.
- Near-limit rule: `|breguet_sum_error_points|` > 0.4 flagged in the PR.
- Premises: (1) `nacelle_proportions_points` is small, |·| ≤ 1 point (prototype 0.42) — `check:` P1; `if violated:` report-only — the run and the gate still go on; the PR says the factor split misses the nacelle shape. (2) The Breguet split is linear in Δln: valid while |ΔlnK| ≲ 0.2 (prototype 0.138) — `check:` P2; `if violated:` report-only — the run and the gate still go on; the PR states |ΔlnK|.
- Recalibration: none.
- Comparable subsets: None.
- Gate: as in *Run* · Noise band: None (deterministic) · if not met: PR with the term table, no change of definitions to reach it.
- Generalisation: `GainDecomposition.totals_by_route_points: Mapping[str, float]` (keys `LIDO_ROUTES`), computed in `decompose_gain` (studies contain no physics): total at each Lido route's a320_214 ESAD with that route's a320_214 payload for both variants (34 881 lb on JFK-LAX), not gated.
- Excluded from the gate: the comparison with the Lido observed neo/ceo ratios (different payloads), stated in the PR only.
```python
def shapley_points(trip_by_subset: Mapping[str, float], factors: Sequence[str]) -> dict[str, float]:
    """Shapley value of each factor in points of trip_by_subset[""]: 100/f("") x mean over the
    len(factors)! orders of the change when the factor is added. Keys of trip_by_subset:
    "+".join(sorted subset) for every subset. KeyError: a subset missing."""
```
```python
def hybrid_state(factors: Collection[str], knobs: ModelKnobs | None = None,
                 reference_dir: str | os.PathLike[str] = "config/reference") -> dict[str, float]:
    """Converged state (keys of GainDecomposition.states plus "trip_fuel_kg" and
    "reserve_fuel_kg") of the ceo on decomposition_mission() with the neo outputs of `factors`
    swapped; () is the ceo. ValueError: a name not in FACTORS. MDANotConverged propagates."""

def breguet_split(base: Mapping[str, float], other: Mapping[str, float], mission: Mission,
                  trip_fraction: float) -> dict[str, float]:
    """Keys "tsfc", "lift_to_drag", "weight", "sum_error" as in Definitions, s at `base`;
    states as in GainDecomposition.states plus "trip_fuel_kg". KeyError: a state key missing."""
```
Quirks: `trip_fraction` is `MissionDiscipline.fractions.trip` of the built problem (already scaled by `k_short_segments`), not the unscaled `mission.yaml` product; neo overrides are `float(solve_aircraft(neo_problem).values[name])` (`MDAResult.values` holds `Value`); `OverriddenOutputs` calls `super().__init__(wrapped.name)` and returns `wrapped.inputs`/`wrapped.outputs` unchanged; `MDANotConverged` from any MDA propagates unchanged.

## Files
- Modify: `src/mdo/aircraft/question1.py` — everything under *Interfaces*
- Modify: `studies/q1_validation/run.py` — `--only decomposition` and `all`
- Create: `results/q1_validation/decomposition.json`, `results/q1_validation/decomposition.png`
- Modify: `docs/knowledge/spec/2.11-question1.md` — *Results of #33* (term table, figure reference, findings)
- Modify: `STRATEGY.md` — row #33: step spec link
- Tests: `tests/aircraft/test_question1.py` (new functions), `tests/studies/test_q1_run.py` (new functions)
- Must not change: every other module of `src/mdo/`; `config/`; existing test functions; `results/q1_validation/prediction.json`

## Plan steps

### P1 — Override wrapper, hybrids, Shapley (tracer)
- **What:** `OverriddenOutputs`, `Mission`, `decomposition_mission`, `decompose_gain` with the 8 subsets, Shapley, one-at-a-time and nacelle proportions.
- **Acceptance criterion:** an empty override returns the wrapped outputs unchanged (1e-15); an unknown name raises `ValueError`; the subset `""` equals the ceo trip fuel and, with all neo outputs of `PropulsionDiscipline` swapped (all 9), the hybrid reproduces the neo's tsfc, fan diameter and weights exactly; Σ shapley + nacelle_proportions = total (1e-9); premise 1 checked.
- **Tests:** `tests/aircraft/test_question1.py::test_overridden_outputs`, `::test_tsfc_only`, `::test_subset_keys`, `::test_shapley_sums_to_total`, `::test_shapley_analytic_oracle`
- **Still failing after this step (owned by later steps):** `::test_breguet_*`, `tests/studies/test_q1_run.py::test_decomposition_outputs`, `::test_committed_decomposition_reproducible`, `::test_all_outputs` (P2–P3)

### P2 — Breguet log split
- **What:** `breguet_points`, `breguet_sum_error_points`, `states`, premise 2.
- **Acceptance criterion:** evaluated between the ceo and the TSFC-only hybrid, the `lift_to_drag` term is below 0.1 points in absolute value, `oew_kg` is identical (exact), and the `weight` term equals 100 ln(LW_hybrid / LW_ceo) with LW_hybrid − LW_ceo = reserve_fuel_hybrid − reserve_fuel_ceo (1e-9 kg: lower TSFC only lowers the reserves; ≈ −0.45 points on main) while the `tsfc` term carries the gain; `breguet_sum_error_points` is reported; gate of *Run* evaluated.
- **Tests:** `test_question1.py::test_breguet_limit_tsfc_only`, `::test_breguet_sum_reported`, `::test_breguet_negative_control`
- **Still failing after this step (owned by later steps):** `tests/studies/test_q1_run.py::test_decomposition_outputs`, `::test_committed_decomposition_reproducible`, `::test_all_outputs` (P3)

### P3 — Study output, figure, documents
- **What:** `run.py --only decomposition` and `all`, JSON, figure, `totals_by_route_points`, documents.
- **Acceptance criterion:** both files written with every field; committed JSON equals a fresh run except `commit`; `--only all` writes the four files; strict Sphinx build passes.
- **Tests:** `tests/studies/test_q1_run.py::test_decomposition_outputs`, `::test_committed_decomposition_reproducible`, `::test_all_outputs`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Gain measured as trip fuel on the Lido JFK–DEN mission (1 608 NM) with the ceo payload for both — because it is a real A320 mission with published ceo and neo plans, mid-range of the chart. (AH, option 8a)
- Factors swapped at the `PropulsionDiscipline` outputs inside the coupled MDA (TSFC; fan diameter → nacelle drag through the aero build-up; engine, nacelle and pylon weights) — because the couplings (C_L, weights, reserves) then respond as in the real aircraft; the engine-specific nacelle proportions are the closing term. (AH)
- Shapley average over the 6 orders as the headline split, one-at-a-time from the ceo reported beside it — because the factors interact (weight changes C_L and L/D) and the Shapley terms sum exactly. (AH)
- Breguet log split linearised at the ceo state, gated at 0.5 points (SPECIFICATIONS §7 G3). (AH)
- Free: figure layout beyond the content listed; private helpers.
- Breguet gate measured against `total_log_points` = 100 ln(trip_neo/trip_ceo), not against the % total — because the terms are 100 Δln and the % total differs from it by ≈ 50 (Δln)² (0.79 points at the prototype's −12.08 %), which alone exceeds the 0.5-point gate. (AH, preflight)

## Out of scope
- Per-seat comparisons, cabin changes, sharklets (both have them) — not modelled.
- Any knob, discipline or reference change — forbidden. Optimum BPR — #36.

## Validation
- Limit case: no factor swapped → total 0 and every term 0 (1e-12).
- Limit case: only TSFC swapped → between the ceo and that hybrid the `lift_to_drag` term is second order (|·| < 0.1 points, 0.013 on main) and the `weight` term is the reserve change only (OEW identical; ΔLW = Δreserve_fuel_kg, 1e-9 kg).
- Identity check (same equation as mission.py, not independent): Breguet K ratio = (L/D ratio) / (TSFC ratio) at equal V (primer eq. 2): `states` K_neo/K_ceo equals (L/D_neo/L/D_ceo)·(TSFC_ceo/TSFC_neo) within 1e-9.
- Prototype values of *Measurement* (not asserted): total −12.1 %, TSFC −14.6, nacelle drag +0.8, weight +1.3 points.
- External reference (reported, not gated): Lido JFK–DEN neo/ceo block fuel −14.2 % at +838 kg neo payload (Aircraft Commerce no. 123, 2019).
- Independent oracle (analytic, Shapley 1953 axioms): `shapley_points` on synthetic maps — additive f(S) = 100 + Σ_{i∈S} a_i gives Shapley = one-at-a-time = a_i exactly; f(S) = 100 (1 + x[tsfc∈S]) (1 + y[weight∈S]) on two factors gives φ_tsfc = 100 (x + x y / 2), φ_weight = 100 (y + x y / 2) (1e-12).
- Negative control: `breguet_split` with the neo state's `landing_weight_kg` multiplied by 1.01 and trip fuel unchanged → `breguet_sum_error_points` moves by 100 ln 1.01 = 0.995 points (1e-9), so an error of 0.4 becomes 1.395 and the gate of *Run* reports it failed.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
