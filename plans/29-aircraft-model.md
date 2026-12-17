# 29 — Aircraft model assembly (MDA of all disciplines), ceo and neo, convergence over the design box

Implementation: S5 · Issue: #29 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.aircraft.model import build_aircraft, solve_aircraft; r = solve_aircraft(build_aircraft('ceo', 'fixed', 'A')); print(r.iterations, r.values['range_m'] / 1852.0)"`
Status: queued

## Goal
The coupled A320 model of SPECIFICATIONS §2.10 (the assembly half; the calibration routine is
#30): a geometry discipline for the MDA, the TOC thrust of each engine, a `build_aircraft`
that wires the seven disciplines of #16/#20/#22/#23/#25/#26 into one core `Problem` for the ceo and
the neo in fixed mode (questions 1–2) and for the remodelled A320 (question 3), and the check of
gate G2's second half: the MDA converges over the whole design box. Calibration knobs are
provisional values until #30. Consumers: #30 (calibration on the payload–range points), #32–#36
(questions 1–2), #40–#44.

## Done when
`.venv\Scripts\python -m pytest tests/aircraft/test_model.py` passes: ceo and neo converge at
points A, B, C and a design mission in fixed mode, the converged state is a fixed point of every
discipline, and the remodelled neo converges with Gauss–Seidel at all 282 points of the 5-level
grid of the design box.

## Context to read
- `SPECIFICATIONS.md` §1.5 (lines 72–140), §2.10 (lines 342–356), §3 *Data flow* (lines 422–437), §4 (lines 439–471), §6 *Project parameters* (lines 546–553), §7 gate G2 (line 570)
- `docs/knowledge/spec/2.2-mdo-core.md` (sections *Problem*, *MDA*), `src/mdo/core/problem.py` lines 1–160 (`DesignVariable`, `Objective`, `Constraint`, `Problem`), `src/mdo/core/mda.py` lines 39–186 and 520–585 (`MDAResult`, `MDA.solve`, `GaussSeidel`, `Newton`, `n2_report`), `src/mdo/core/errors.py` (`MDANotConverged`)
- `src/mdo/aircraft/geometry.py` (whole file; with the additions of #26: `FuelTanks`, `fuel_capacity_kg`)
- `src/mdo/aircraft/propulsion/discipline.py` (whole file), `src/mdo/aircraft/propulsion/engine.py` lines 47–140 and 324–494 (`EngineData`, `SizingCondition`, `calibrate_propulsion`, `size_engine`, `EngineSizing.thrust_toc_n`), `tests/aircraft/propulsion/test_engine.py` lines 140–160 (the LEAP TOC prediction reproduced here)
- `src/mdo/aircraft/aero/discipline.py` (whole file, as extended by #26), `src/mdo/aircraft/weights.py` lines 249–427
- The #25 and #26 step specs (issues #25, #26: *Interfaces*: `MissionDiscipline`, `SpeedsDiscipline`, `PerformanceDiscipline`, `constraints`)
- `docs/knowledge/spec/2.6-aerodynamics.md` *Findings* (M* needed for M_DD 0.80: 1.219), `docs/knowledge/spec/2.7-weights.md` (modes, `prop_weight_ref_kg`)
- `config/reference/a320_identity.yaml` (`class_b`, `class_a.airport`, `wing`), `config/reference/engines.yaml` (`cfm56_5b4.max_climb`, `leap_1a26`), `config/reference/mission.yaml` (`reference_cruise`), `config/reference/a320_airbus_ac.yaml` (`payload_range.neo.mtow_79000`)

## Interfaces

```python
# src/mdo/aircraft/model.py
Variant = Literal["ceo", "neo"]
ModelMode = Literal["fixed", "remodelled"]
ENGINE_OF_VARIANT: Mapping[Variant, EngineName] = {"ceo": "cfm56_5b4", "neo": "leap_1a26"}
DESIGN_VARIABLES: tuple[str, ...] = ("bpr", "wing_area_m2", "aspect_ratio", "sweep_c4_rad",
                                     "thickness_mean", "mach_cruise", "altitude_cruise_m")
AR_LOWER: float = 8.4   # A320 9.4 - 1 (AH, design session 17 Dec 2026); upper = b_max**2 / S

@dataclass(frozen=True)
class ModelKnobs:
    """Calibration knobs. Defaults are PROVISIONAL until #30 writes config/calibration/ceo.yaml."""
    k_cd0: float = 1.0
    m_star: float = 1.219        # M_DD 0.80 at C_L 0.5 with the mean t/c (2.6-aerodynamics.md Findings)
    w_rest_kg: float = 29_699.46 # 42 950 (chart-implied ceo OEW, #25) - 7 432.43 (wing) - 5 818.11 (ceo propulsion)
    k_reserve: float = 1.0
    k_short_segments: float = 1.0  # Roskam fractions unscaled until #30 (#25)
    v2_factor: float = 1.13        # CS 25.107 minimum until #30 (#26)
    k_takeoff: float = 0.260     # m**3/N, AAF tema 7, N_e = 2
    k_landing: float = 0.953006  # m**3/N, 1/(g0 0.107), Scholz eq. 5.5

class GeometryDiscipline(Discipline):
    def __init__(self, variant: Variant, reference_dir: str | os.PathLike[str],
                 name: str | None = None) -> None:
        """Engine installation of ENGINE_OF_VARIANT[variant]; fuel tanks with that variant's
        usable volume (ceo 24.209 m**3, neo 23.725 m**3). ValueError: unknown variant."""
    # inputs:  wing_area_m2 m**2 (120), aspect_ratio 1 (10), sweep_c4_rad rad (0.4),
    #          thickness_mean 1 (0.12), fan_diameter_m m (2.0)
    # outputs: span_m m (34), span_total_m m (36), nacelle_clearance_m m (0.5),
    #          fuel_capacity_kg kg (2e4)

def toc_thrust_n(engine: EngineName, reference_dir: str | os.PathLike[str]) -> float:
    """Installed TOC thrust per engine at the sizing condition (FL350, M 0.80, ISA).
    cfm56_5b4: engines.yaml max_climb.thrust_n (5 630 lbf). leap_1a26: take-off thrust x
    thrust_toc_n / thrust_takeoff_static_n of size_engine at its BPR (the #20 prediction)."""

def propulsion_group_weight_kg(engine: EngineName, reference_dir: str | os.PathLike[str]) -> float:
    """2 (engine + nacelle + pylon) of the engine at its own BPR and toc_thrust_n."""

def build_aircraft(variant: Variant, mode: ModelMode = "fixed",
                   point: MissionPoint = "A",
                   reference_dir: str | os.PathLike[str] = "config/reference",
                   knobs: ModelKnobs | None = None,
                   design_variables: Sequence[str] | None = None,
                   design_payload_kg: float | None = None, design_range_m: float | None = None,
                   constraint_names: Sequence[str] = (),
                   constraint_limits: Mapping[str, float | tuple[float, float]] | None = None,
                   ) -> Problem:
    """The coupled problem. ValueError: remodelled mode with point != "design"; point "design"
    without design_payload_kg and design_range_m; a design variable not in DESIGN_VARIABLES."""

def solve_aircraft(problem: Problem, x: Mapping[str, Value] | None = None,
                   solver: Literal["gauss_seidel", "newton"] = "gauss_seidel",
                   tol: float = 1e-8, max_iter: int = 100) -> MDAResult:
    """MDA of `problem` at x (default: the initial values of its design variables).
    MDANotConverged and discipline errors propagate."""

@dataclass(frozen=True)
class DesignBox:
    """Class-B bounds of a320_identity.yaml, SI; AR from AR_LOWER to wing_span_max**2 / S."""
    bpr: tuple[float, float]
    wing_area_m2: tuple[float, float]
    sweep_c4_rad: tuple[float, float]
    thickness_mean: tuple[float, float]
    mach_cruise: tuple[float, float]
    altitude_cruise_m: tuple[float, float]
    wing_span_max_m: float

    @classmethod
    def from_reference(cls, identity: Any) -> DesignBox: ...

    def point(self, u: Sequence[float]) -> dict[str, float]:
        """x for u in [0, 1]**7 in DESIGN_VARIABLES order; AR = AR_LOWER + u_AR
        (wing_span_max**2 / S - AR_LOWER) with S of the same point. ValueError: u outside [0, 1]."""

def grid_levels(seed: int = 0) -> list[tuple[float, ...]]:
    """The 5-level grid of gate G2 (levels 0, 0.25, 0.5, 0.75, 1): one-at-a-time around the
    centre (29 distinct points), the 2**7 corners (128) and a 125-point Latin hypercube on the
    levels (each variable takes each level 25 times, permuted independently by
    numpy.random.default_rng(seed)). 282 tuples, centre first, then OAT, corners, LHS."""
```

Assembly (`build_aircraft`):
- Disciplines in this order: `PropulsionDiscipline(engine)`, `GeometryDiscipline(variant)`,
  `AeroDiscipline(engine, m_star=knobs.m_star, k_cd0=knobs.k_cd0)`, `WeightsDiscipline`,
  `MissionDiscipline(point, k_reserve=knobs.k_reserve, k_short_segments=knobs.k_short_segments, sizes_mtow=(mode == "remodelled"))`,
  `SpeedsDiscipline(knobs.v2_factor)`, `PerformanceDiscipline(knobs.k_takeoff, knobs.k_landing)`.
- Weights: fixed mode `WeightsDiscipline("fixed", w_rest_kg=knobs.w_rest_kg, variant=variant)`;
  remodelled `WeightsDiscipline("remodelled", w_rest_kg=…, prop_weight_ref_kg=propulsion_group_weight_kg("cfm56_5b4"))`.
- Parameters: every name of `DESIGN_VARIABLES` not chosen as design variable, at the A320 values
  (BPR of the variant from `class_b.bpr`, identity wing, `reference_cruise` Mach and altitude);
  `thrust_toc_n` = `toc_thrust_n(engine)`; `design_payload_kg`, `design_range_m` for point "design".
- Design variables: `None` → fixed mode none, remodelled mode all seven, bounds = `DesignBox`
  (AR upper at the lower bound of S: 34.11²/110), initial = the A320 values.
- Objective: points A, B, C `Objective("range_m", ref=5e6, sense="max")`; "design"
  `Objective("trip_fuel_kg", ref=1.5e4)`. Constraints: `constraints(constraint_names, constraint_limits)`.

Traps:
- A problem with no design variables is valid for the MDA (`solve(x={})`); the drivers are not
  used on it here.
- In remodelled mode `mtow_kg` is produced by the mission and consumed by speeds and performance;
  with propulsion's `mach_v2` input that closes one strongly connected block of several
  disciplines. In fixed mode the loop speeds → `mach_v2` → propulsion → `fan_diameter_m` → aerodynamics → `cl_max_*` → speeds also exists, so the iterated block holds propulsion, aerodynamics, weights, mission and speeds (and geometry at B and C through `fuel_capacity_kg`); `n2_report` gives 2 feedbacks after reordering (`mach_v2`, `cl_cruise`): the two cycles share no coupling name, so 1 is impossible.
- Discipline `ValueError`s (e.g. Torenbeek's M_DD domain) at a point without a fixed point
  propagate; the grid test reports them as failures with the point, it does not catch them silently.

### Data contracts
- `load(a320_identity.yaml).class_b` (checked): `bpr.{ceo_nd 5.7, neo_nd 11.0, bounds_nd (5.7, 12.0)}`, `wing_area.bounds_m2 (110, 135)`, `sweep_c4.bounds_rad (0.383972, 0.488692)`, `thickness_mean.bounds_nd (0.109, 0.129)`, `cruise_mach.bounds_nd (0.76, 0.80)`, `cruise_altitude.bounds_m (10 058.4, 11 887.2)`; `class_a.airport.wing_span_max_m` 34.11.
- `load(engines.yaml).cfm56_5b4.max_climb.thrust_n` = 25 043.49 N (5 630 lbf), `leap_1a26` take-off 27 120 lbf (checked).
- Design-mission payload and range of the grid: the midpoint of A (19.28 t, 2 450 NM) and B (15.13 t, 3 416 NM) of `payload_range.neo.mtow_79000`: 17 205 kg, 2 933 NM = 5 431 916 m (computed from the file in the test, not a literal).

### Measurement
- Reference: none — first assembly; numbers of *Validation* are hand or prototype values of the design session.
- Comparison key: grid point index (`grid_levels` order) and point name (A, B, C, design).
- Conditions that must match: `ModelKnobs()` defaults, seed 0, `GaussSeidel` tol 1e-8, max_iter 100.
- Near-limit rule: a point that needs > 80 iterations is listed in the PR (`::test_grid_converges` prints the iteration histogram).
- Premises: (1) with `m_star` 1.219 all 128 corners converge with Gauss–Seidel in ≤ 19 iterations, 5.7 s — `check:` P3's corner subset runs first; `if violated:` block (open decision: knobs or solver). (2) With `m_star` 1.15 eight corners (S 110 m², sweep 28°, t/c 12.9 %, FL390) have no fixed point — not tested, recorded in `2.10-model.md` as the reason for the provisional M*. Both from the design-session prototype (same disciplines, simplified mission and speeds, contingency 5 %; this step's mission is the #25 one with 3 %, which lowers the design TOW by ~0.5 t and only helps convergence).
- Recalibration: none — because this step only assembles; #30 replaces the knobs and re-runs the grid (gate G2).
- Comparable subsets: None.
- Gate: 282 / 282 converged · Noise band: None. (deterministic) · if not met: PR with the failing points and their errors, no tuning of knobs to reach it.
- Generalisation: None.
- Excluded from the gate: constraint satisfaction (the uncalibrated design-mission MTOW is ~81 t, above the 79 t band: reported, not gated).
- Constructor signatures (from the code): `PropulsionDiscipline(engine, engines_path)` takes the path of `engines.yaml` (`Path(reference_dir) / "engines.yaml"`), not the directory; `AeroDiscipline(engine, reference_dir, m_star, k_cd0)` and `WeightsDiscipline(mode, reference_dir, w_rest_kg, variant, prop_weight_ref_kg)` take the directory. `toc_thrust_n` and `propulsion_group_weight_kg` call `size_engine` with any valid cruise point and `mach_v2` (0.78, 10 668 m, 0.22 as in `tests/aircraft/propulsion/test_engine.py`): the static take-off thrust, the TOC/take-off ratio and the weights do not depend on them.

## Files
- Create: `src/mdo/aircraft/model.py` — `ModelKnobs`, `GeometryDiscipline`, `toc_thrust_n`, `propulsion_group_weight_kg`, `build_aircraft`, `solve_aircraft`, `DesignBox`, `grid_levels`
- Create: `docs/knowledge/spec/2.10-model.md` — assembly contract: discipline list and couplings (N² table), parameters per variant and mode, provisional knobs with their origin, grid definition and results, *Decisions of #29*, findings (the M* 1.15 corners)
- Modify: `SPECIFICATIONS.md` — §2.10 *Contract*: `build_aircraft` signature and modes as here, coupling list; §6 *Project parameters*: MDA tolerance 1e-8 confirmed (the "(?)" removed)
- Modify: `STRATEGY.md` — row #29: step spec link
- Tests: `tests/aircraft/test_model.py`
- Must not change: every module of `src/mdo/aircraft/` except the new `model.py`, `src/mdo/core/`, `config/`, `docs/primer/`

## Plan steps

### P1 — Geometry discipline, TOC thrust, fixed ceo point A (tracer)
- **What:** `ModelKnobs`, `GeometryDiscipline`, `toc_thrust_n`, `propulsion_group_weight_kg`, `build_aircraft` and `solve_aircraft` for fixed mode, point A; the ceo converged end to end.
- **Acceptance criterion:** *Validation* values of geometry and thrusts; `solve_aircraft(build_aircraft("ceo", "fixed", "A"))` converges; at the converged state every discipline re-evaluated returns its outputs within 1e-7 relative (fixed point); `n2_report(problem).feedbacks_reordered == 2` (`mach_v2`, `cl_cruise`).
- **Tests:** `tests/aircraft/test_model.py::test_geometry_discipline_a320`, `::test_toc_thrust`, `::test_propulsion_group_weight`, `::test_provisional_w_rest`, `::test_ceo_point_a_converges`, `::test_fixed_point_property`, `::test_fixed_mode_n2`
- **Still failing after this step (owned by later steps):** `::test_points_and_design_*`, `::test_remodelled_*`, `::test_design_box_*`, `::test_grid_*`, `::test_build_errors` (P2–P3)

### P2 — All points, neo, design mission, remodelled mode
- **What:** points B, C, "design"; variant neo; remodelled mode with its design variables; `design_variables`, constraints wiring; the errors of `build_aircraft`.
- **Acceptance criterion:** ceo and neo converge at A, B, C and the grid design mission in fixed mode; the mission outputs at the converged state equal `mission_range` / `mission_for_range` of #25 applied to the converged K, r and weights (1e-9 relative); `fuel_volume_ratio` at B and C = 1 (1e-9); remodelled neo at the A320 point (point "design" with the grid design mission, design variables at their A320 initial values) converges and its `mtow_kg` equals the mission's TOW; a problem built with all `CONSTRAINT_SPECS` keys (caller limits given) evaluates its constraint rows.
- **Tests:** `tests/aircraft/test_model.py::test_points_and_design_ceo`, `::test_points_and_design_neo`, `::test_mission_consistency`, `::test_remodelled_a320_point`, `::test_constraints_wired`, `::test_build_errors`
- **Still failing after this step (owned by later steps):** `::test_design_box_*`, `::test_grid_*` (P3)

### P3 — Design box, grid of gate G2, documents
- **What:** `DesignBox`, `grid_levels`, the grid test (corners subset first, then all 282); documents of *Files*.
- **Acceptance criterion:** `grid_levels()` has 282 tuples (29 OAT incl. centre, 128 corners, 125 LHS with each level 25 times per variable); every `DesignBox.point` is inside the class-B bounds and AR ≤ 34.11²/S; all 282 remodelled-neo MDAs converge with Gauss–Seidel (tol 1e-8, max_iter 100); the iteration histogram is printed; strict Sphinx build passes.
- **Tests:** `tests/aircraft/test_model.py::test_design_box_from_reference`, `::test_design_box_point_bounds`, `::test_grid_levels_structure`, `::test_grid_corners_converge`, `::test_grid_converges`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Gate G2 grid = one-at-a-time at 5 levels + the 2⁷ corners + a 125-point Latin hypercube on the 5 levels (282 MDAs, < 1 min) — because a full 5⁷ factorial is 78 125 MDAs (2–4 h, beyond the 45 min long-run limit) and this set still visits every level of every variable and the corners, where convergence is worst. (AH, option 8a)
- AR range of the box [8.4, b_max²/S] — symmetric with the other narrow class-B bounds (A320 − 1). (AH, option 11a)
- Grid design mission = midpoint of A–B of the neo 79 t Airbus chart (17.2 t, 2 933 NM), only for the convergence test — because it is a real mission of the aircraft inside its envelope; the study design missions are #35/#39. (AH, option 12a)
- Provisional knobs with `m_star` 1.219 and the grid gated on full convergence — because with 1.15 eight corners have no fixed point (the snowball diverges through wave drag) while 1.219 (M_DD 0.80, #22 finding) converges everywhere; #30 re-runs the grid with the calibrated knobs for the real gate G2. (AH, option a, round 5)
- Gauss–Seidel, tol 1e-8 relative, 100 iterations — because SPECIFICATIONS §6 sets 1e-8 and the prototype converges in ≤ 19 iterations; Newton stays available in `solve_aircraft` for later studies. (AH)
- TOC thrust fixed per engine (CFM56 5 630 lbf published; LEAP predicted from its 27 120 lbf take-off by #20's lapse law) also in remodelled mode — because how a rubber engine is sized when BPR moves is the question-2 formulation (#35). (AH)
- Remodelled mode requires point "design" — because weights then output no MTOW: it comes from the design mission (`sizes_mtow=True`). (AH)
- The neo inherits every airframe knob of the ceo (k_cd0, M*, w_rest, k_reserve, k_short_segments, v2_factor, K_TO, K_L); only its engine, certificate weights and usable fuel differ — because calibration uses ceo data only (SPECIFICATIONS §2.10, blueprint decision 13). (AH)
- `prop_weight_ref_kg` of the remodelled mode and the provisional `w_rest_kg` are computed at run time from the CFM56 at its own BPR and TOC thrust, never written from a run — so they follow any change of #20 (#20's rule for k_D and k_W). The `w_rest_kg` default 29 699.46 kg is the only literal and is marked provisional. (AH)
- Free: private helper names; how `build_aircraft` caches loaded files; the order of entries inside `Problem.parameters`.
- `ModelKnobs.w_rest_kg` keeps the literal default 29 699.46 kg; `test_model.py::test_provisional_w_rest` recomputes it as the chart-implied ceo OEW (MZFW − payload of point A of the ceo 78 t chart, 42 950 kg) − the reference wing weight − `propulsion_group_weight_kg("cfm56_5b4")` and asserts agreement within 0.01 kg — because a frozen-dataclass default cannot read files, and the test catches any change of #20 before #30 replaces the knob. (AH, preflight)
- `Blocked by` keeps #25 and #26 although they are still open — because the queue builds them before this step and this step stacks on their unreviewed branches. (AH, preflight)

## Out of scope
- Calibration (`calibrate`, `config/calibration/ceo.yaml`, the Airbus comparison) — #30, after the #28 design.
- Rubber-engine sizing, h_min, study design missions, drivers and optimisation runs — #35/#36, #39–#42.
- A321 variants — #46. OpenMDAO — #44.
- Newton as the default solver; derivatives by anything but the core's finite differences.

## Validation
Tolerance 1e-6 relative unless stated; hand or prototype values of the design session (17 Dec 2026).
- Geometry at the A320 wing: span 33.919906 m, span_total 35.809906 m; clearance CFM56 at 68.3 in 0.580 m, LEAP at 78 in 0.465 m (geometry #16); fuel capacity ceo 19 004.065 kg, neo 18 624.125 kg.
- `toc_thrust_n("cfm56_5b4")` = 25 043.49 N (5 630 lbf, 1e-9); `toc_thrust_n("leap_1a26")` = 4 930 ± 25 lbf (#20 test).
- `propulsion_group_weight_kg("cfm56_5b4")` = 2 × (2 454.80 + 189.80 + 264.46) = 5 818.11 ± 0.01 kg.
- Fixed-point property at every converged state of P1–P2: re-evaluated outputs within 1e-7 relative.
- Remodelled neo, grid design mission, provisional knobs, centre of the box (u = 0.5): converges in ~7 Gauss–Seidel iterations with MTOW ≈ 80.8 t, C_L ≈ 0.65, L/D ≈ 17.2 (prototype with a simplified mission; reported, not asserted).
- Negative controls: `build_aircraft("neo", "remodelled", "A")`, `build_aircraft("ceo", point="design")` without payload/range and `design_variables=["span_m"]` raise `ValueError`; `DesignBox.point` with a u of 1.1 raises `ValueError`; `solve_aircraft` with `max_iter=1` on the ceo raises `MDANotConverged`.
- Negative control of the fixed-point check: the state carried by `MDANotConverged` from `solve_aircraft(build_aircraft("ceo"), max_iter=1)` fails the 1e-7 re-evaluation check (`::test_fixed_point_property` asserts both verdicts).

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
