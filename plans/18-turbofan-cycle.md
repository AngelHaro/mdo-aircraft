# 18 — Turbofan design-point cycle module from the primer prototype

Implementation: S3 · Issue: #18 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.aircraft.propulsion.cycle import design_point; print(design_point(0.78, 10668.0, 11.0, 40.0, 1550.0))"`
Status: done

## Goal
The separate-flow turbofan cycle of primer §3.4 as a tested package module: for a flight condition,
BPR, OPR, T_t4 and component technology it returns specific thrust, TSFC and efficiencies, with the
FPR at its TSFC optimum. It replaces the prototype in `make_artifacts.py` for the project (the
primer keeps its own copy). Consumers: #20 (fan sizing at top of climb, propulsion discipline),
question 1 (TSFC split cycle vs technology), question 2 (BPR sweep).

## Done when
`.venv\Scripts\python -m pytest tests/aircraft/propulsion/test_cycle.py` passes: the three engines
of primer Table 3 are reproduced within 0.1 g/(kN s) in TSFC and 0.02 in optimum FPR.

## Context to read
- `docs/primer/scripts/make_artifacts.py` lines 192–271 (on main; may shift if #15 edits `k_from_ab` — find them by name) (`CP`, `GX`, `turbofan`, `best_fpr`, the `engines` dict): the prototype to port
- `docs/primer/primer.tex` lines 184–220 (§3.4 equations `eq:far`, `eq:turb`, `eq:tsfc_cycle`, Table 3)
- `src/mdo/common/atmosphere.py` (`isa`) and `src/mdo/common/constants.py` (`CP_AIR_J_KGK`, `GAMMA_AIR`, `R_AIR_J_KGK`, `LHV_KEROSENE_J_KG`), from #14
- `SPECIFICATIONS.md` §2.5 *Propulsion* and §4 *Module rules* (boundary: only `studies/` and `mdo.core` drivers import `scipy.optimize`)

## Interfaces

```python
# src/mdo/aircraft/__init__.py and src/mdo/aircraft/propulsion/__init__.py: docstrings only

# src/mdo/aircraft/propulsion/cycle.py
class InfeasibleCycleError(ValueError):
    """The cycle has no physical solution at this point; the message says which check failed."""

@dataclass(frozen=True)
class CycleTechnology:
    eta_is_fan: float = 0.90       # isentropic efficiencies, as in primer §3.4
    eta_is_comp: float = 0.88
    eta_is_turb: float = 0.90
    pi_inlet: float = 0.99         # inlet total-pressure recovery
    pi_burner: float = 0.96        # combustor total-pressure ratio
    eta_mech: float = 0.99
    eta_burner: float = 0.995

@dataclass(frozen=True)
class CyclePoint:
    mach: float
    altitude_m: float
    bpr: float
    fpr: float
    opr: float
    tt4_K: float
    specific_thrust_m_s: float     # F_N / m_dot_0, m_dot_0 = total (core + bypass) air flow
    tsfc_kg_Ns: float              # kg/(N s)
    fuel_air_ratio: float          # fuel / core air
    eta_overall: float             # F_N c0 / (m_dot_f LHV)
    eta_propulsive: float          # as in the prototype (two jets)
    eta_thermal: float             # eta_overall / eta_propulsive
    c0_m_s: float
    c9_m_s: float                  # core nozzle exit velocity (adapted)
    c19_m_s: float                 # bypass nozzle exit velocity (adapted)
    tt3_K: float
    tt13_K: float
    tt5_K: float
    fpr_at_bound: bool = False     # design_point only: optimum on a bound of fpr_bounds

def cycle_point(mach: float, altitude_m: float, bpr: float, fpr: float, opr: float, tt4_K: float,
                tech: CycleTechnology = CycleTechnology()) -> CyclePoint:
    """Separate-flow, constant-cp turbofan with adapted nozzles (primer §3.4). Raises InfeasibleCycleError."""

def design_point(mach: float, altitude_m: float, bpr: float, opr: float, tt4_K: float,
                 tech: CycleTechnology = CycleTechnology(),
                 fpr_bounds: tuple[float, float] = (1.15, 2.4), fpr_tol: float = 1e-6) -> CyclePoint:
    """cycle_point at the FPR that minimises TSFC within fpr_bounds."""
```

Equations (port of the prototype, each cited in the code with primer equation label and TUM
Flight Propulsion): `GX = (gamma - 1)/gamma`; `T0, p0` from `isa(altitude_m)`;
`c0 = M sqrt(gamma R T0)`; `Tt0 = T0 (1 + (gamma-1)/2 M**2)`; `pt2 = pi_inlet p0 (Tt0/T0)**(1/GX)`;
`Tt13 = Tt0 (1 + (FPR**GX - 1)/eta_is_fan)`; `Tt3 = Tt0 (1 + (OPR**GX - 1)/eta_is_comp)`;
`far = cp (Tt4 - Tt3) / (eta_burner LHV - cp Tt4)` (eq:far);
`Tt5 = Tt4 - cp((Tt3 - Tt0) + BPR (Tt13 - Tt0)) / (eta_mech (1 + far) cp)` (eq:turb);
`Tt5_is = Tt4 - (Tt4 - Tt5)/eta_is_turb`; `pt5 = pt2 OPR pi_burner (Tt5_is/Tt4)**(1/GX)`;
`pt13 = pt2 FPR`; `c9 = sqrt(2 cp Tt5 (1 - (p0/pt5)**GX))`, `c19` likewise with `Tt13, pt13`;
`Fs = ((1 + far) c9 + BPR c19 - (1 + BPR) c0)/(1 + BPR)`; `TSFC = far/((1 + BPR) Fs)` (eq:tsfc_cycle);
`eta_overall = Fs (1 + BPR) c0 / (far LHV)`;
`eta_propulsive = 2 Fs (1 + BPR) c0 / ((1 + far) c9**2 + BPR c19**2 - (1 + BPR) c0**2)`.

`InfeasibleCycleError` when, in this order: `Tt4 <= Tt3` (`far <= 0`), `Tt5_is <= 0`,
`pt5 <= p0`, `pt13 <= p0`, `Fs <= 0`. Inputs that are not finite or not positive (`bpr < 0`
excepted: `bpr == 0` is allowed) raise `ValueError`.

`design_point`: evaluate 26 evenly spaced FPR values over `fpr_bounds`, skipping infeasible ones;
take the best feasible one and its two neighbours as the bracket (clipped to the bounds); refine by
golden-section search until the bracket is below `fpr_tol`; return `cycle_point` at the midpoint.
`fpr_at_bound = True` if the optimum lies within `fpr_tol` of a bound. No feasible FPR at all:
`InfeasibleCycleError`.

### Data contracts
None.

### Run
None.

### Measurement
- Reference: the *Validation* values (design session, 15 Dec 2026), deterministic.
- Comparison key: each quantity of *Validation*, compared one by one.
- Conditions that must match: None. (deterministic algebra, no run)
- Near-limit rule: None.
- Premises: None.
- Recalibration: none — because the step changes no cost per unit.
- Comparable subsets: None.
- Gate: the tolerances of *Validation* · if not met: PR with the per-quantity breakdown, no tuning of data or constants to reach them.
- Generalisation: None.
Input domain (supersedes the "not finite or not positive" sentence above): `mach`, `fpr`, `opr`, `tt4_K` finite and > 0; `bpr` finite and >= 0; `altitude_m` finite and within [0, 20000] m, the range of `mdo.common.atmosphere.isa`, whose `ValueError` is propagated — so sea level is valid. `design_point` additionally requires `bpr > 0` (`ValueError`), because with `bpr == 0` TSFC does not depend on FPR and the optimum is undefined.

Inside the golden-section search an FPR for which `cycle_point` raises `InfeasibleCycleError` counts as TSFC = +inf (the error is caught there only), so a bracket that touches the feasibility edge (e.g. BPR 12, OPR 40, T_t4 1550 K: infeasible from FPR 1.60, `pt5 <= p0`) still converges to the feasible minimum.

## Files
- Create: `src/mdo/aircraft/__init__.py`, `src/mdo/aircraft/propulsion/__init__.py`, `src/mdo/aircraft/propulsion/cycle.py`
- Tests: `tests/aircraft/propulsion/test_cycle.py`
- Must not change: `docs/primer/scripts/make_artifacts.py` (the primer keeps its own prototype), `src/mdo/common/`

## Plan steps

### P1 — cycle_point reproduces the prototype (tracer bullet)
- **What:** `CycleTechnology`, `CyclePoint`, `InfeasibleCycleError`, `cycle_point` with the
  equations above, using `mdo.common` for ISA and constants.
- **Acceptance criterion:** at the fixed FPR values of *Validation* the three engines match the
  prototype; invariants hold; negative controls raise.
- **Tests:** `tests/aircraft/propulsion/test_cycle.py::test_cycle_point_matches_prototype`,
  `::test_efficiency_identities` (`eta_overall == c0 / (tsfc * LHV)` within 1e-12 relative;
  `eta_thermal * eta_propulsive == eta_overall`), `::test_infeasible_points_raise`,
  `::test_invalid_inputs_raise`
- **Still failing after this step (owned by later steps):** `::test_design_point_table3`, `::test_fpr_is_a_minimum`, `::test_tsfc_smooth_in_bpr`, `::test_bound_flag` (P2)

### P2 — design_point: FPR at the TSFC optimum
- **What:** `design_point` as specified (sweep, bracket, golden section).
- **Acceptance criterion:** primer Table 3 reproduced; TSFC(BPR) of `design_point` is smooth.
- **Tests:** `::test_design_point_table3`, `::test_fpr_is_a_minimum` (TSFC at `fpr ± 0.01` is
  larger than at the optimum, for the three engines), `::test_tsfc_smooth_in_bpr` (BPR 5.7 to 12
  in steps of 0.1, OPR 40, T_t4 1550 K, LEAP technology: TSFC decreases monotonically and every
  second difference is below 1e-3 of the TSFC; and at BPR 11 the central differences of `design_point` TSFC in BPR with steps 1e-2, 1e-3 and 1e-4 agree with each other within 1e-5 relative and with the partial derivative of `cycle_point` at fixed FPR* within 1e-4 relative (envelope theorem; preflight value -0.13476 g/(kN s) per unit BPR); negative control in the same test: a test-local 251-point FPR grid (the prototype's) misses that derivative by more than 1 % (preflight: -0.13088, 2.9 %), so finite differences in BPR are not noisy),
  `::test_bound_flag` (with `fpr_bounds=(1.15, 1.30)` and the CFM56-like engine the optimum is at
  the upper bound and `fpr_at_bound` is True)
- **Still failing after this step (owned by later steps):** None.

## Decisions
- The FPR optimum is refined by golden-section search after a coarse sweep, not by the
  prototype's 251-point sweep, because a quantised FPR makes TSFC(BPR) step-wise and finite
  differences in BPR (questions 2 and 3) noisy; and not with `scipy.optimize`, because only
  `studies/` and `mdo.core` drivers may import it (SPECIFICATIONS §4) (AH).
- The prototype's equations are kept exactly (isentropic component efficiencies, constant cp
  1004.5 J/(kg K), adapted nozzles, OPR counted from the inlet), because primer Table 3 is the
  validation and the course assumptions are the reference (decision 7) (AH).
- `CycleTechnology` defaults are the primer's base values; the reference-data link
  (`engines.yaml` → `CycleTechnology`) belongs to #20, so this step stays blocked only by #14 (AH).
- Free: private helper names; whether `cycle_point` is vectorised (scalar is enough).

## Out of scope
- Fan sizing, engine weight, thrust lapse, the propulsion discipline — #20.
- Reading `config/reference/engines.yaml` — #20.
- Off-design or component maps — out of the project (SPECIFICATIONS §1).
- Editing the primer or its script.

## Validation
Reference: the prototype `make_artifacts.py` (primer Table 3), FL350 (10668 m), M 0.78; values
recomputed in the design session with a golden-section FPR. Tolerances: TSFC ± 0.01 g/(kN s)
(the ISA constants differ by < 1e-5), FPR ± 0.002, specific thrust ± 0.3 m/s, efficiencies ± 0.002;
the Done-when tolerances of Table 3 (0.1 g/(kN s), FPR 0.02) are looser and are asserted too.

| Engine | BPR / OPR / T_t4 | Technology | FPR* | TSFC g/(kN s) | F_s m/s | eta_0 | eta_p | Table 3 (TSFC / FPR) |
|---|---|---|---|---|---|---|---|---|
| CFM56-like | 5.7 / 32 / 1450 | base | 1.8516 | 15.179 | 175.12 | 0.3544 | 0.7161 | 15.2 / 1.85 |
| LEAP-like | 11 / 40 / 1550 | base | 1.4890 | 13.752 | 115.65 | 0.3912 | 0.7887 | 13.8 / 1.49 |
| LEAP-like +2 pts | 11 / 40 / 1550 | fan 0.92, comp 0.90, turb 0.92 | 1.5565 | 13.034 | 123.82 | 0.4127 | 0.7830 | 13.0 / 1.55 |

`test_cycle_point_matches_prototype` uses the same rows at the fixed FPR of the table.
Negative controls: `cycle_point(0.78, 10668, 5.7, 1.85, 32, 700)` (T_t4 below T_t3) and
`cycle_point(0.78, 10668, 11, 3.5, 40, 1550)` (the turbine cannot drive the fan) raise
`InfeasibleCycleError`; `cycle_point(..., mach=-0.1, ...)` and a NaN altitude raise `ValueError`.
Smoothness in BPR (preflight, recomputed with the equations above): d TSFC / d BPR at BPR 11, OPR 40, T_t4 1550 K, base technology = -0.13476 g/(kN s) with golden-section FPR (steps 1e-2..1e-4 agree to 1e-6 relative) and -0.13088 with the 251-point grid; the second-difference check alone cannot tell them apart (6.1e-5 vs 6.5e-5 relative).
Negative controls for the other three checks (preflight, recomputed): `cycle_point(0.78, 10668, 12, 1.8, 40, 1550)` fails `pt5 <= p0`, `cycle_point(0.78, 10668, 5.7, 0.5, 32, 1450)` fails `pt13 <= p0`, `cycle_point(0.78, 10668, 5.7, 1.05, 10, 600)` fails `Fs <= 0`; the two above fail `Tt4 <= Tt3` and `Tt5_is <= 0` respectively. `test_infeasible_points_raise` covers all five and asserts that the message names the failed check; `test_invalid_inputs_raise` also asserts that `design_point(..., bpr=0.0, ...)` raises `ValueError`. (Corrected after the build, PR #62: `cycle_point(0.78, 0.0, 5.7, 1.85, 32, 1450)` does raise, with `pt5 <= p0` (pt5 = 24.5 kPa), because the FL350 design cycle has no feasible sea-level point at Tt4 = 1450 K; the test asserts that sea level passes the input checks and fails only that physical check, and that Tt4 = 1700 K evaluates. Later specs (#20 thrust lapse, take-off) must not assume sea-level points of the design cycle are feasible.)

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
