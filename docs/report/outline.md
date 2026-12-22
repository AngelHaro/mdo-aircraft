# Technical report — outline

Design step #48 (22 Dec 2026, AH). One document: a paper-style body of 15 to 20 pages and appendices,
in English, for Ángel's own record; it is not published. The three questions go in order, and the
abstract already gives the result of question 3. Skill: `report-latex`.

**Rule.** Every number, table and plotted point is written by `docs/report/scripts/make_artifacts.py`
from committed files. The text quotes results only through its `\Val...` macros. Paths below are from
`results/` unless they start with `config/`; `file#key` is the key read.

## Body

| § | Section | What it claims |
|---|---|---|
| 1 | Introduction | The neo put a new engine on the wing of 1984. How much is lost by not designing them together? The three questions and the answer to each in one line |
| 2 | Model | Seven coupled disciplines, each formula with its source; what one mission solves |
| 2.x | Two drag-divergence laws | Why questions 1 and 2 use Torenbeek and question 3 uses Korn (argument below) |
| 3 | Method | How the coupling is closed (MDA), MDF against IDF, and how an optimum is recognised (KKT) |
| 4 | Calibration | One datum per knob, on the ceo only; the neo is never used except for one LEAP knob |
| 5 | Question 1 | The pure prediction misses its gate; with one LEAP knob fitted on flight plans, the Airbus charts, left out of the fit, are met. The gain is TSFC, partly paid back in drag and weight |
| 6 | Question 2 | The optimum bypass ratio is almost that of the LEAP. Take-off length and climb ceiling set it, not the ground clearance |
| 7 | Question 3 | The distance of the neo to its constrained optimum, its worst case, where it comes from and what speed costs |
| 8 | Checks | OpenMDAO reaches the same optima; the A321 is predicted with nothing retuned |
| 9 | Limits and conclusions | What the results do not show |

## The two drag-divergence laws (AH: say why, not only that they differ)

The argument of the section, in this order:

1. **What a law has to do in each question.** In questions 1 and 2 the wing does not change: sweep and
   t/c are constants, so the law only has to give the right M_DD of *one* wing. Both laws pass through
   the same datum, M_DD 0.82 at C_L 0.46 (`config/reference/a320_design_data.yaml#drag_divergence`). In
   question 3 sweep and t/c are design variables, so what counts is the *slope* of the law.
2. **Where they differ.** A swept section sees less Mach (M cos Λ), which delays the wave, but needs
   more lift (C_L/cos² Λ), which brings it forward. Both laws have the two effects and weigh the second
   one differently. At the A320 lift, sweep lowers M_DD with Torenbeek and raises it with Korn.
3. **What decides.** The 29 aircraft of Ciornei (2005): the error of Torenbeek grows with sweep, that of
   Korn does not. Limit: M_DD is taken there as M_MO where it is known, so the data support the trend,
   not the accuracy.
4. **What would happen with the wrong one.** With Torenbeek the optimiser unsweeps the wing to its
   lower bound and claims about twice the gain (`q3_margin/margin.json#cases.torenbeek`).
5. **Why not Korn everywhere.** Torenbeek is the law of the course notes and the calibration was frozen
   with it before question 3 was formulated. Swapping it leaves every conclusion of questions 1 and 2
   where it was, the failure of the first stage included. This is shown, not only said (table 2).

*Design-session values, frozen knobs; the report quotes those of the study `x_drag_law`:*

| | Torenbeek | Korn |
|---|---|---|
| M_DD at 22 / 25 / 28° of sweep | 0.822 / 0.820 / 0.817 | 0.808 / 0.820 / 0.835 |
| 29 aircraft: RMS error of M_DD | 0.054 | 0.038 |
| 29 aircraft: slope of the error with sweep, per 10° | −0.054 | −0.006 |
| Question 1, stage 1, worst neo point | −5.74 % (gate ±5 %, not met) | −5.20 % (not met) |
| Question 1, stage 2, worst neo point | +4.70 % (met) | +4.75 % (met) |
| Question 1, gain on JFK–DEN | −15.65 % | −15.62 % |
| Question 2, optimum bypass ratio | 10.93 | 10.99 |
| Question 2, weighted trip fuel | 3 306.4 kg | 3 300.9 kg |
| Question 2, active limits | take-off length, ceiling | the same |

## Figures

Redrawn as vector PDF from the JSON, one style and one colour per aircraft (AH, 1a). The 3D views stay as PNG.

| No. | § | Shows | Source |
|---|---|---|---|
| 1 | 2 | Disciplines and couplings of one mission | drawn in TikZ; no data |
| 2 | 2 | M_DD against sweep with both laws, and their errors on the 29 aircraft | `x_drag_law/drag_law.json` (new step) |
| 3 | 3 | Cost of MDF and IDF against the coupling strength | `q3_mdf_idf/comparison.json#pair` |
| 4 | 5 | Payload–range of ceo and neo, both stages against Airbus | `q1_validation/prediction.json`, `prediction_stage2.json#chart_ranges_nm` |
| 5 | 5 | Gain of the neo by source and by stage length | `q1_mission_mix/decomposition_mix.json#by_mission` |
| 6 | 6 | Fuel and thrust against bypass ratio, by sizing limit | `q2_mission_mix/bpr_sweep.json#rubber`, `optimum.json#best` |
| 7 | 7 | Planform, neo against remodelled | `x_geometry/geometry.json#aircraft` (#142) |
| 8 | 7 | The three aircraft and the change of the wing in 3D | `x_openvsp/aircraft.png`, `wing_change.png` (#143) |
| 9 | 7 | Gain in the 47 cases of the margin rule, sorted, against the 1 % line | `q3_margin/margin.json#cases` |
| 10 | 7 | What each group of variables brings | `q3_remodelled/gain_split.json#first`, `#shapley`, `#last` |
| 11 | 7 | Fuel–time front, reference aircraft and airline point | `q3_pareto/front.json#front`, `#reference`, `#airline` |
| 12 | 8 | A321 against the Airbus charts | `x_a321/cross_check.json#points`, `#baseline.charts` |

## Tables

| No. | § | Content | Source |
|---|---|---|---|
| 1 | 2 | Discipline, method, source | text; the methods of `docs/knowledge/spec/2.5` to `2.9` |
| 2 | 2 | Questions 1 and 2 with each law | `x_drag_law/drag_law.json` (new step) |
| 3 | 4 | Knob, value, datum it reproduces, residual | `config/calibration/ceo.yaml#knobs`, `#fit_residuals`; `neo.yaml` |
| 4 | 7 | Problem of question 3: variables, bounds, limits | `docs/knowledge/spec/2.11-question3.md`; values in `q3_remodelled/optimum.json` |
| 5 | 7 | Design, fuel and active limits: engine only, remodelled, remodelled with t/c fixed; for the neo as built, only its fuel | `q3_remodelled/optimum.json#engine_only`, `#best`, `#fixed_thickness`, `#neo` |
| 6 | 8 | Our optimum against OpenMDAO | `x_openmdao/comparison.json#problems` |

## Equations

Only those that carry a result (AH, 3a); the rest is cited, and lives in the primer and in the theory pages.

| § | Equation | Why it is needed |
|---|---|---|
| 2 | Breguet, R = K ln(W₁/W₂), K = V (L/D)/(g₀ TSFC) | The trade-off of the whole report |
| 2 | Drag polar with wave drag | Where M_DD enters |
| 2 | M_DD of Torenbeek (7-38) and of Korn with sweep | The two-law argument |
| 2 | Wing weight, Torenbeek 8-12 | Why a thinner wing is not free |
| 2 | Neutral point and static margin | The balance limit |
| 3 | Statement of the optimisation problem | What is solved |
| 3 | KKT conditions and residual | How an optimum is recognised |
| 3 | Contraction k² of Gauss-Seidel on the pair | Figure 3 |
| 7 | Shapley value of a group | Figure 10 |

## What the text must not hide

- The first stage of question 1 fails; the LEAP knob is fitted on the flight plans of the neo.
- Half of the gain of question 3 rests on t/c, which stops at a validity limit of the model, not at an
  optimum. The gain with t/c fixed is always given next to the total.
- One case of the margin check is below 1 %: hence "distance to the optimum", not "value of simultaneous design".
- The OpenMDAO check tests the numerics, not the physics.
- The A321 charts are met with an altitude rule chosen after the first comparison; the error at a fixed
  FL350 is given too.
- Each point of the fuel–time front is a different aircraft.
- The neo OEW is 1.1 to 1.3 t low, and the climb thrust of the LEAP is predicted, not published.

## Appendices

| | Content | Source |
|---|---|---|
| A | Reference data with document and page | `config/reference/`, `config/question3/` |
| B | Question 2 on JFK–DEN and the value of the ground clearance | `q2_bpr/`, `q2_mission_mix/clearance_sweep.json` |
| C | Exploration: ranking of the variables and its validity | `q3_remodelled/exploration.json` |
| D | Cost index against Airbus and BEACON | `q3_pareto/front.json#airline` |
| E | The 48 cases of the margin check | `q3_margin/margin.json#cases` |

## Who writes what (AH, 2a)

1. Step, Jaro: study `x_drag_law` (figure 2 and table 2). It can run now.
2. Step, Jaro: `make_artifacts.py`, with tests of every value, table and figure. After #143.
3. #49, in session with Ángel: the text, section by section.
