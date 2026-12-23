# Strategy

Order of the work: one table per implementation, **one line per issue**, in the order of blueprint
v1.3 (*Implementations* and *Issue order*). The exact design of each step lives in its step spec
(`plans/<issue>-<slug>.md`, written in a design session; method: `.jaro/method/METHOD.md`). Keep this
file compact: no plans here. Gates, freeze rules and hour estimates stay in the blueprint.

Kinds: *step* is built by Jaro; *design* is a design session that writes the contract or step specs;
*task* is done by Ángel. Status: `done`, `open` (GitHub issue open), `closed`, `in progress`.

## S0 · Environment and skeleton (#4)

Done when: repository on GitHub, CI green, Sphinx skeleton builds, Jaro installed, issues created. Depends on: –. Touches: `.github/`, `docs/sphinx/`, root files.

| Issue | Kind | Title | Blocked by | Gate | Step spec | Status |
|---|---|---|---|---|---|---|
| — | task | Create the repository: delete the `.tgz` leftovers, `.venv`, `git init`, `gh repo create --private`, push | none | G0 | — | done |
| — | task | Approve this blueprint (v1.1, 15 Dec 2026) | none | G0 | — | done |
| #5 | task | `/jaro:init`; copy blueprint chapters into SPECIFICATIONS, AGENTS, STRATEGY, COMMANDS (`/daily:sphinx-docs` done in f5c17ac) | none | G0 | — | done |
| — | task | `/daily:blueprint-to-issues` for all gates (PR #51) | none | G0 | — | done |
| #6 | step | Runtime dependencies (numpy, scipy, pyyaml, matplotlib), optional extras `[moo]`, `[omdao]`, `results/` layout and ignore rules | none | G0 | [plans/6-runtime-dependencies.md](plans/6-runtime-dependencies.md) | done |

## S1 · MDO core (#7)

Done when: Sellar solved with MDF and IDF, every MDA solver tested. Depends on: S0. Touches: `src/mdo/core/`.

| Issue | Kind | Title | Blocked by | Gate | Step spec | Status |
|---|---|---|---|---|---|---|
| #8 | design (major) | Core contracts: `Variable`, `Discipline`, `Problem` YAML schema, `OptResult` | #5 | G1 | — | done |
| #9 | step | Variables, disciplines, Gauss–Seidel and Jacobi MDA with N² feedback report; Sellar MDA test | #6, #8 | G1 | [plans/9-core-variables-mda.md](plans/9-core-variables-mda.md) | done |
| #10 | step | Broyden and Newton MDA; `MDANotConverged`; convergence diagnostics | #9 | G1 | [plans/10-newton-broyden-mda.md](plans/10-newton-broyden-mda.md) | done |
| #11 | step | MDF driver on SLSQP: scaling, FD step study, multistart, KKT residual and multipliers; Sellar MDF optimum | #10 | G1 | [plans/11-mdf-driver.md](plans/11-mdf-driver.md) | done |
| #12 | step | IDF formulation; Sellar IDF optimum equals MDF | #11 | G1 | [plans/12-idf-driver.md](plans/12-idf-driver.md) | done |

## S2 · Common, data and geometry (#13)

Done when: ISA, loader and geometry tested; ceo clearance reproduced. Depends on: S0. Touches: `src/mdo/common/`, `config/reference/`, `geometry.py`.

| Issue | Kind | Title | Blocked by | Gate | Step spec | Status |
|---|---|---|---|---|---|---|
| #14 | step | `mdo.common`: units, ISA to 20 km, constants, sourced YAML loader | #6 | G1 | [plans/14-common-utilities.md](plans/14-common-utilities.md) | done |
| #15 | step | Reference YAMLs for ceo, neo, engines, mission and `a320_identity.yaml` (§1.5); loader rejects unsourced values | #14 | G1 | — | done |
| #16 | step | Geometry: reference-trapezoid wing (no kink; MAC reported against the real 4.19 m), Sforza wetted areas, cylinder nacelle, clearance (eq. 44) from each engine's measured installation (SPECIFICATIONS §2.4) | #15, #18 | G1 | [plans/16-geometry.md](plans/16-geometry.md) | done |

## S3 · Propulsion (#17)

Done when: cycle, sizing, weight and lapse tested; CFM56-like and LEAP-like engines reproduced. Depends on: S2. Touches: `propulsion/`.

| Issue | Kind | Title | Blocked by | Gate | Step spec | Status |
|---|---|---|---|---|---|---|
| #18 | step | Cycle module from the primer prototype; reproduces primer Table 3 | #14 | G1 | [plans/18-turbofan-cycle.md](plans/18-turbofan-cycle.md) | done |
| #19 | design (minor) | Fan sizing condition and engine weight law: which condition, which exponent, dry-weight homogenisation | #18 | G1 | — | done |
| #20 | step | Fan sizing, engine and nacelle weight, thrust lapse; propulsion discipline wrapper; CFM56-like 68.3 in reproduced, LEAP-like 78 in checked | #19, #9, #16 | G1 | [plans/20-propulsion-discipline.md](plans/20-propulsion-discipline.md) | done |

## S4 · Aerodynamics, weights, mission, constraints (#21)

Done when: each discipline passes its standalone test. Depends on: S2, S3. Touches: `aero.py`, `weights.py`, `mission.py`, `performance.py`, `constraints.py`.

| Issue | Kind | Title | Blocked by | Gate | Step spec | Status |
|---|---|---|---|---|---|---|
| #22 | step | Aerodynamics: build-up, Oswald, Torenbeek $M_{DD}$, wave drag, polar, $C_{L,max}$ per configuration; primer Table 4 ranges | #16, #20 | G2 | [plans/22-aerodynamics.md](plans/22-aerodynamics.md) | done |
| #23 | step | Weights: OEW split, Torenbeek wing weight at MZFW, propulsion group, fixed and remodelled modes | #16, #20 | G2 | [plans/23-weights.md](plans/23-weights.md) | done |
| #24 | task | Read from the Airbus AC (built-in browser): payload–range assumptions (reserves) and take-off and landing field curves | #15 | G2 | — | done |
| #25 | step | Mission: Roskam fractions, Breguet cruise, reserves, payload–range A/B/C, $K$, block time | #22, #23, #24 | G2 | [plans/25-mission.md](plans/25-mission.md) | done |
| #26 | step | Performance and constraint set: climb gradients, field lengths, approach speed, ceilings, span, clearance, fuel volume, buffet | #25, #73 | G2 | [plans/26-performance-constraints.md](plans/26-performance-constraints.md) | done |
| #73 | step | Buffet onset: Bérard–Isikveren transfer of the A320 FCOM curve, `cl_buffet` output of the aerodynamic discipline | #22 | G2 | [plans/73-buffet-onset.md](plans/73-buffet-onset.md) | done |

## S5 · Aircraft model and ceo calibration (#27)

Done when: gate G2. Depends on: S1, S4. Touches: `model.py`, `calibration.py`, `config/calibration/`.

| Issue | Kind | Title | Blocked by | Gate | Step spec | Status |
|---|---|---|---|---|---|---|
| #28 | design (major) | Calibration design: knobs, targets, identifiability, which data are kept for validation | #25 | G2 | [2.10-calibration.md](docs/knowledge/spec/2.10-calibration.md) | done |
| #29 | step | Aircraft model assembly (MDA of all disciplines), ceo and neo variants; convergence on a 5-level grid | #26, #25, #10 | G2 | [plans/29-aircraft-model.md](plans/29-aircraft-model.md) | done |
| #30 | step | Calibration routine and report; `config/calibration/ceo.yaml`; ceo within $\pm 3$ % | #28, #29 | G2 | [plans/30-calibration.md](plans/30-calibration.md) | done |

## S6 · Question 1 (#31)

Done when: gate G3. Depends on: S5. Touches: `studies/q1_validation/`, `studies/q1_mission_mix/`.

| Issue | Kind | Title | Blocked by | Gate | Step spec | Status |
|---|---|---|---|---|---|---|
| #32 | step | Neo prediction without retuning: payload–range vs Airbus, $K$ ratio, OEW vs implied 45.08 t | #30 | G3 | [plans/32-neo-prediction.md](plans/32-neo-prediction.md) | done |
| #33 | step | Decomposition of the gain (TSFC, nacelle drag, weight; one at a time and Breguet log split) with figures | #32 | G3 | [plans/33-gain-decomposition.md](plans/33-gain-decomposition.md) | done |
| #97 | step | Question 1 stage 2: LEAP installed cruise TSFC fitted on the Lido flight plans, Airbus charts as validation | #33 | G3 | [plans/97-q1-stage2-leap-tsfc.md](plans/97-q1-stage2-leap-tsfc.md) | done |
| #106 | step | Question 1 gain on the stage-length mix | #105 | G3 | [plans/106-q1-weighted-gain.md](plans/106-q1-weighted-gain.md) | done |

## S7 · Question 2 (MVP) (#34)

Done when: gate G4. Depends on: S6. Touches: `studies/q2_bpr/`, `studies/q2_mission_mix/`.

| Issue | Kind | Title | Blocked by | Gate | Step spec | Status |
|---|---|---|---|---|---|---|
| #35 | design (major) | Question 2 formulation: objective, design mission, fixed engine technology, $h_{min}$ sweep | #32 | G4 | [2.11-question2.md](docs/knowledge/spec/2.11-question2.md) | done |
| #36 | step | Rubber-engine BPR optimum (BPR and TOC thrust, SLSQP multistart); active constraints, clearance multiplier (fuel per cm), $h_{min}$ sweep; figures | #35, #11 | G4 | [plans/36-q2-bpr-optimum.md](plans/36-q2-bpr-optimum.md) | done |
| #37 | task | MVP review: read Q1 and Q2 results; go or change before question 3 | #33, #36 | G4 | [D-AH-20261219-0100-1](decisions/D-AH-20261219-0100-1-mvp-review-go.md) | done |
| #104 | step | Tests of question 2: one study run per session, `REL_POSITION` kept at 1e-5 with its Windows measurement | none | G4 | [plans/104-q2-tests-chore.md](plans/104-q2-tests-chore.md) | done |
| #105 | step | Question 2 on the stage-length mix: weighted trip fuel, ceiling on every flight up to 1 500 NM, design range kept; optimum, clearance and BPR sweeps, sensitivities, figure | #104 | G4 | [plans/105-q2-mission-mix.md](plans/105-q2-mission-mix.md) | done |

## S8 · Question 3: remodelled A320 (#38)

Done when: MDF vs IDF table and Pareto front produced; active identity bounds reported. Depends on: S7. Touches: `studies/q3_remodelled/`.

| Issue | Kind | Title | Blocked by | Gate | Step spec | Status |
|---|---|---|---|---|---|---|
| #39 | design (major) | Question 3 formulation: Korn's law, anchored weights, balance, reference and margin check | #37 | G5 | [2.11-question3.md](docs/knowledge/spec/2.11-question3.md) | done |
| #116 | step | Question 3 problem: Korn's law, anchored weights, mission set with the wing free | #39 | G5 | [plans/116-q3-problem.md](plans/116-q3-problem.md) | done |
| #117 | step | Balance no worse than the neo: static margin and trim, tail fixed | #116 | G5 | [plans/117-q3-balance.md](plans/117-q3-balance.md) | done |
| #118 | step | Margin check: the gain with the model perturbed; how question 3 is stated | #116, #117 | G5 | [plans/118-q3-margin.md](plans/118-q3-margin.md) | done |
| #126 | step | Flap moment of each wing (Scholz), tropopause in `optimise_q3`, margin check run again | none | G5 | [plans/126-q3-flap-moment-tropopause.md](plans/126-q3-flap-moment-tropopause.md) | done |
| #40 | step | DoE (Latin hypercube) and variable ranking; MDF multistart optimum; split of the gain | #126 | G5 | [plans/40-q3-optimum.md](plans/40-q3-optimum.md) | done |
| #41 | step | IDF and MDF vs IDF comparison (evaluations, robustness, time) | #126 | G5 | [plans/41-q3-mdf-idf.md](plans/41-q3-mdf-idf.md) | done |
| #42 | step | Fuel–time Pareto front: $\varepsilon$-constraint, NSGA-II with pymoo, gradient polish; implied cost index against published ones | #40 | G5 | [plans/42-q3-pareto.md](plans/42-q3-pareto.md) | done |
| #129 | step | Clean-up: recalibration command, published wing weights, centre of gravity of the wing, primer, tolerance of the pair of #41 (after #42) | none | G5 | [plans/129-clean-up.md](plans/129-clean-up.md) | done |
| #141 | step | Question 3: tail arm from the Airbus drawing, and its four studies run again (after #46) | #44 | G5 | [plans/141-tail-arm.md](plans/141-tail-arm.md) | done |

## S9 · OpenMDAO check (#43)

Done when: comparison table produced. Depends on: S8. Touches: `src/mdo/omdao/`, `studies/x_openmdao/`.

| Issue | Kind | Title | Blocked by | Gate | Step spec | Status |
|---|---|---|---|---|---|---|
| #44 | step | OpenMDAO check of Sellar, the open mission of #41 and question 3, with SLSQP and COBYLA (after #129) | #40, #41 | G5 | [plans/44-openmdao-check.md](plans/44-openmdao-check.md) | done |

## S10 · Report and documentation (#45)

Done when: gate G6. Depends on: S8, S9. Touches: `docs/`, `studies/x_a321/`, `studies/x_drag_law/`, `studies/x_geometry/`, `studies/x_openvsp/`, `config/drag_law/`, `config/geometry/`, `config/model3d/`, `drag_law.py`, `planform.py`, `model3d.py`, `openvsp_export.py`, `render3d.py`.

| Issue | Kind | Title | Blocked by | Gate | Step spec | Status |
|---|---|---|---|---|---|---|
| #46 | step | A321ceo/neo cross-check with the A320 calibration, nothing retuned (after #44) | #30 | G6 | [plans/46-a321-cross-check.md](plans/46-a321-cross-check.md) | done |
| #47 | step | Sphinx theory and API pages (no GitHub Pages: the project is not published) | #42, #44 | G6 | — | open |
| #48 | design (minor) | Report outline (`/daily:report-latex`) | #42 | G6 | [outline.md](docs/report/outline.md) | done |
| #137 | design | OpenVSP geometry of the A320 and the remodelled A320, before the report | none | G6 | — | done |
| #142 | step | Geometry of the A320ceo, A320neo and remodelled A320: cranked wing, figures and page 2.4 | #141 | G6 | [plans/142-geometry-figures.md](plans/142-geometry-figures.md) | done |
| #143 | step | OpenVSP model of the A320ceo, A320neo and remodelled A320: STEP files and 3D views | #142, #141 | G6 | [plans/143-openvsp-model.md](plans/143-openvsp-model.md) | done |
| #145 | step | Why two drag-divergence laws: Torenbeek and Korn on 29 aircraft and on questions 1 and 2 | #48 | G6 | [plans/145-drag-law-study.md](plans/145-drag-law-study.md) | in review (PR #154) |
| #146 | step | Numbers, tables and figures of the report, generated from the committed results | #145, #143, #141 | G6 | [plans/146-report-artifacts.md](plans/146-report-artifacts.md) | in progress |
| #49 | step | Technical report with figures from the studies | #48, #46, #143, #146 | G6 | — | open |
| #50 | task | Publication: licence, copyright review of data and primer, consent of the Starship authors, make public | #49 | G6 | — | closed (not planned, AH, 22 Dec 2026) |
