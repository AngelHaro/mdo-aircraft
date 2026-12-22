---
title: "mdo-aircraft"
subtitle: "Project blueprint v1.3.1 · 15 December 2026"
---

> **Objective.** A small multidisciplinary design optimisation (MDO) code, written from scratch
> (OpenMDAO is used only as a final check), that explains the A320ceo → A320neo re-engining with the Breguet
> trade-off between TSFC, L/D and weight. The result that proves it: a model calibrated on the
> A320ceo that predicts the A320neo payload–range diagram from Airbus without retuning the airframe,
> splits the gain into its causes, and finds the optimum bypass ratio under the nacelle
> ground-clearance constraint, with the value of each active constraint.
>
> **Core design rule.** Every number has a source or a documented calibration, and every result is
> reproduced from the repository with one command. Every optimised design is still an A320: the
> optimiser only moves the variables of §1.5, inside their bounds.
>
> **How to read it.** Values still marked **(?)** are technical proposals that the design task
> named next to them confirms. The physics and the data behind every part are in the knowledge
> primer, `docs/primer/primer.tex` (v0.7, in Spanish), cited here as *primer §n*.

> **What changed in v1.1.** Approved by Ángel on 15 Dec 2026 with three clarifications. (1) The
> project builds its own code: external data are inputs, Sellar and OpenMDAO are only checks after
> our own result, and the neo is a prediction, never a fit (decisions 13–14). (2) The tolerances
> are explained by data accuracy and by the size of the effect (decision 16). (3) Question 3 is no
> longer a clean-sheet rubber aircraft but a **remodelled A320**: the new section *What stays A320*
> (§1.5) fixes what is never touched, which variables move and within which bounds (decision 15).
> Gate dates, tolerances, report language and configuration are confirmed (decision 17).

> **What changed in v1.2.** The A320 wing values of §1.5 are closed with sources instead of being
> left approximate for #39 (decision 18): reference area 122.4 m², aspect ratio 9.4 on the 33.91 m
> wing, quarter-chord sweep 24° 58 min, taper 0.25, relative thickness 15.15 / 11.75 / 10.84 % at
> root / kink / tip (mean 11.9 %). The span limit makes the aspect-ratio bound depend on the area.

> **What changed in v1.3.** All issues of chapter 8 created on GitHub with `/daily:blueprint-to-issues`
> (milestones G0–G6, implementation issues S0–S10 as #4, #7, #13…, steps #5–#50); the `N` ids are
> replaced by their real numbers. N01 (repository), N02 (approval) and N04 (this step) were done
> before and have no issue; the Sphinx part of #5 was done in commit f5c17ac.

> **What changed in v1.3.1.** Issue references in the prose of chapters 2, 6 and 7 pointed one
> issue too early since v1.2 (N04 was inserted without renumbering them); 13 references corrected.
> The documentation command and the *Every change* validation row follow the Sphinx setup (f5c17ac).

# Objective

## Objective
A personal learning project of Ángel Haro Solís (MSc Aerospace, TUM), secondary to the
coursework but held to the standard of a technical study. The repository `AngelHaro/mdo-aircraft`
contains a Python package `mdo` with a generic MDO core and an aircraft model of the A320ceo/neo,
the studies that answer three questions, and the documents that explain them (primer, Sphinx
documentation, technical report).

## How it works in general
- **Before:** reference data (Airbus Aircraft Characteristics, EASA type certificates) live in
  YAML files with their source. The A320ceo is the baseline; its unknown parameters (zero-lift drag
  factor, non-engine empty weight, reserves) are calibrated against its published payload–range
  diagram.
- **The model:** five disciplines (geometry, propulsion with a turbofan cycle, aerodynamics,
  weights, mission) are coupled through a multidisciplinary analysis (MDA) of the generic core; a
  constraint set adds certification (CS-25) and geometric limits (span, nacelle clearance).
- **Question 1, validation:** the ceo wing is kept, only the engine is changed; the model must
  reproduce the A320neo payload–range diagram and split the fuel gain into TSFC, nacelle drag and
  weight.
- **Question 2, optimum BPR:** at fixed airframe and LEAP-1A26 technology, the bypass ratio and
  the engine size (TOC thrust, a rubber engine) that minimise the trip fuel of the Lido JFK–DEN
  mission are found under the CS-25 climb, take-off, thrust-ceiling and nacelle ground-clearance
  constraints; the clearance multiplier says how much fuel each centimetre of landing gear is
  worth (`docs/knowledge/spec/2.11-question2.md`, #35).
- **Question 3, remodelled A320:** engine, wing and cruise point are optimised together inside
  the A320 identity of §1.5 (same fuselage, tail, gear and airports), under the requirements the neo
  meets and with its balance kept, with MDF and IDF architectures and a fuel–time Pareto front. The
  gain is measured against the neo with only its engine optimised, and is stated as **the distance
  of the neo to its constrained optimum**: −1.22 % of weighted trip fuel at the nominal model,
  −0.97 to −2.20 % within its uncertainty (margin check #118, tail arm of #141;
  `docs/knowledge/spec/2.11-question3.md`, #39).
- **After:** once our own results exist, the same problem is rebuilt in OpenMDAO only to check
  them, and the results go into a LaTeX
  report, the Sphinx documentation and a public repository.

## Final goal and milestones
Final goal: **by 17 January 2027, a public repository whose one-command studies answer the
three questions, with a technical report and published documentation; the A320neo payload–range
points predicted within $\pm 5$ % without retuning the airframe.** Milestones are the gates of
chapter 8:

| Gate | Date | Condition |
|----|------------------|------------------------------------------------------------|
| G0 | Wed 16 Dec 2026 | Repository on GitHub, CI green, Sphinx and Jaro installed, blueprint approved, issues created |
| G1 | Sun 20 Dec 2026 | MDO core solves the Sellar problem with MDF and IDF; ISA, geometry, reference data and propulsion pass their standalone tests |
| G2 | Wed 23 Dec 2026 | Aircraft MDA converges over the whole design box; A320ceo calibrated: payload–range points within $\pm 3$ % of Airbus |
| G3 | Sun 27 Dec 2026 | Question 1: A320neo predicted without airframe retuning (stage 1 reported; stage 2 with the LEAP cruise TSFC fitted on Lido, #97); gain decomposed |
| G4 | Thu 31 Dec 2026 | Question 2: optimum BPR with active constraints and multipliers. **MVP** |
| G5 | Sun 10 Jan 2027 | Question 3 (remodelled A320): MDF vs IDF, fuel–time Pareto front; OpenMDAO check |
| G6 | Sun 17 Jan 2027 | Report, Sphinx on GitHub Pages, A321 cross-check, repository public |

**MVP (G4):** questions 1 and 2. A calibrated model that explains the real re-engining and an
optimisation with a real geometric constraint is already a complete small study. Question 3, the
OpenMDAO comparison and the publication are not conditions for it.

## Out of scope (for now)
- Generic MDO application with a public API: the core is internal until the MVP; its contracts are
  kept clean so that it can be generalised afterwards (decision 9).
- Component-level engine design (compressor and turbine maps, off-design matching): the engine is
  a design-point cycle plus a thrust-lapse law (primer §3.4).
- Higher-fidelity aerodynamics (VLM, panel, CFD) and structures (FEM). The interfaces leave room for
  a VLM aerodynamic discipline later (Ángel's TFG code).
- Tail sizing, trim drag, dynamic stability; one-engine-inoperative control (VMC); noise and
  emissions; costs other than the time–fuel trade-off. Listed as checks in the primer §7.7, not
  modelled. The static balance is a constraint of question 3 with the tail fixed (#39).
- Other aircraft than the A320 family. The A321 is used only as a cross-check (G6).
- Any change to the A320 identity of §1.5 (fuselage, tail, gear, airfoil family, configuration,
  airport class).
- Reverse engineering: no model parameter is fitted to the neo, and no external code is reused to
  build ours (decisions 13–14).

## What stays A320
The project improves the A320 through the three factors of Breguet (TSFC, L/D, weight) and nothing
else. Every quantity of the problem is in exactly one of three classes; class A is stored in
`config/reference/a320_identity.yaml` and no study can override it.

**A. Identity: fixed parameters, never design variables.**

| Item | Fixed at | Why |
|------------|----------------------------------------------|--------------------------------------|
| Fuselage | length 37.57 m, width 3.95 m, cabin and 150–180 seats, design payload | it is the product the airlines buy |
| Configuration | low wing, two engines under the wing, conventional tail | the type-certificate family |
| Tail surfaces | A320 sizes and positions | stability and control stay as certified |
| Landing gear | A320 length and position | it is what makes the nacelle clearance a real limit |
| Airfoil family | A320 supercritical family; only the mean thickness ratio moves (class B) | no airfoil redesign |
| Airport class | span $\le$ 36 m (ICAO code C), same gates and stands | the A320 is sold for these airports |
| Weight class | MTOW within the type-certificate range (73.5–79 t) | same certification basis |

**B. Design variables: what moves, in narrow bounds around the real aircraft.** A320 values closed
on 15 Dec 2026 (decision 18; wing data in the table below).

| Breguet factor | Variable | A320ceo / neo | Bounds | Q. |
|------------|------------------------|---------------|------------------|---|
| TSFC | engine BPR (FPR follows, primer §3.4) | 5.7 / 11 | 5.7–12 (#36); 5.7–15 on the mix and in Q3 | 2, 3 |
| L/D | wing aspect ratio (on the wing without tip devices) | 9.40 | $AR\le b_{max}^2/S$, $b_{max}$ = 34.11 m | 3 |
| L/D and weight | wing reference area | 122.4 m² | 110–135 m² ($\pm$ 10 %) | 3 |
| L/D and weight | quarter-chord sweep | 24.97° (24° 58 min) | 22–28° | 3 |
| Weight and wave drag | mean thickness ratio (root, kink, tip scaled together) | 11.9 % | 10.9–12.9 % | 3 |
| Operation | cruise Mach, altitude | 0.78, FL350 | 0.76–0.80, FL330–FL390 | 3 |

Taper ratio, twist, dihedral, kink position, sharklets and engine spanwise position stay at the
A320 values.

*A320 wing, closed values* (same wing on the ceo with sharklets and on the neo):

| Quantity | Value | Source |
|----------------|--------------------------------|------------------------------------|
| Reference area | 122.40 m² (1318 ft²) | Airbus ATA 57 training data [w1, w2]; Jenkinson [w3]. Airbus specification sheet: 122.6 m² [w4] |
| Span | 33.91 m wing; 34.10 m with fences; 35.80 m with sharklets | [w3]; Airbus AC (primer Table 10) |
| Aspect ratio | 9.40 (on 33.91 m; 9.39 in [w3]) | [w1], [w3] |
| Chords | root 6.07 m, kink 3.76 m, tip 1.50 m; MAC 4.19 m | [w1] ([w3] gives MAC 4.29 m) |
| Taper ratio | 0.25 (tip/root; 0.24 in [w3]) | [w1], [w3] |
| Quarter-chord sweep | 24° 58 min | [w2]; 25° in [w3], [w4] |
| Relative thickness | root 15.15 %, kink 11.75 %, tip 10.84 % | [w1], [w2] |
| Mean thickness ratio | 11.9 % = $(3\,t_{tip}+t_{root})/4$ | Jenkinson's average [w5] on [w1] values |
| High-lift devices | flap span 0.78 b, flap area 21.1 m², slat area 12.64 m² | [w3] |

Span bound: the sharklets add 35.80 − 33.91 = 1.89 m, so the airport limit of 36 m leaves
$b_{max}$ = 34.11 m for the wing itself. At the A320 area this allows $AR\le9.51$, almost exactly
the real 9.40: the span constraint is active from the start, and a higher aspect ratio is only
possible with a smaller area (at 110 m², $AR\le10.6$). That is a result in itself.

Sources: [w1] Airbus, *A318/A319/A320/A321 (CFM56) ATA 57 Wings*, training manual, issue 1,
17 Jul 2013 (copy on Scribd); [w2] Lufthansa Technical Training, *A319/A320/A321 ATA 51–57
Structures*, 57-00 Wings general (copy on pdfcoffee); [w3] Jenkinson, Simpkin and Rhodes, *Civil
Jet Aircraft Design*, Data A, Table 1 (Elsevier companion site); [w4] Airbus, *A320 aircraft family
specifications* (copy hosted by Aviation Broker); [w5] Scholz, *Aircraft Design*, ch. 7 Wing Design,
HAW Hamburg (Jenkinson 1999 average). Question 1 moves
nothing (analysis); question 2 moves the BPR and the engine size (TOC thrust at fixed technology, #35). The cruise bounds are narrower than the outer
limits of primer §7.3 (0.70–0.80, FL290–FL390): those say where a jet airliner can fly, these say
where an A320 flies (decision 15).

**C. Behavioural constraints: what the result must satisfy.** Certification and operation, primer
Tables 6 and 9: second segment, approach and landing climb, take-off and landing field lengths,
approach speed, buffet margin 1.3 g, thrust ceiling, fuel volume, nacelle ground clearance,
$M\le M_{MO}-0.02$, block time $\le t_{ref}$ (part 2.9).

A design is a *remodelled A320* only if it keeps A, satisfies C and moves only the variables of B.
For each result the report states which bounds of B are active: an active bound means that the A320
identity, not the physics, is what limits the improvement.

# Scope

Every part the software builds, one line each, detailed below. All parts are new; their physics is
in the primer and their design task (chapter 8) details the contract before the first step.

| § | Part | Summary | Status |
|---|---|---|---|
| 2.1 | Common utilities | Units, ISA atmosphere, constants, sourced YAML loading | new (ISA prototype in `make_artifacts.py`) |
| 2.2 | MDO core | Variables, disciplines, MDA solvers, MDF/IDF drivers, derivatives, optimality report | new |
| 2.3 | Reference data | A320ceo/neo, engines and mission assumptions with sources | partly built (`a320_airbus_ac.yaml`) |
| 2.4 | Geometry | Wing planform, fuselage, nacelle, ground-clearance geometry | new |
| 2.5 | Propulsion | Turbofan cycle, fan sizing, engine and nacelle weight, thrust lapse | prototype in primer §3.4 |
| 2.6 | Aerodynamics | Drag build-up, Oswald factor, wave drag, polar | new |
| 2.7 | Weights | Empty-weight split, wing weight, fixed and remodelled modes | new |
| 2.8 | Mission and performance | Breguet mission, reserves, payload–range, block time, field and climb performance | new |
| 2.9 | Constraint set | CS-25 and geometric constraints as scaled $g_j(x)\le0$ | new |
| 2.10 | Aircraft model and calibration | Assembly into the MDA, ceo/neo variants, calibration routine | new |
| 2.11 | Studies | Questions 1–3 and the A321 cross-check: scripts, results, figures | new |
| 2.12 | OpenMDAO check | Sellar and the aircraft MDF rebuilt in OpenMDAO, only to check our results | new |
| 2.13 | Documents | Primer, Sphinx documentation, technical report | primer v0.7 built |

## Common utilities
**Purpose.** One place for what every discipline needs and must not reinvent: units, atmosphere,
constants and data loading.

**Contract.** `mdo.common.atmosphere.isa(h) -> (T, p, rho, a)` in SI from 0 to 20 km (troposphere
and lower stratosphere, US76 constants); `mdo.common.units` conversion constants (ft, NM, lb, lbf,
kt) used only at the edges; `mdo.common.constants` with a source comment for each value
(g0, R, kerosene LHV 43 MJ/kg); `mdo.common.data.load(path)` returns a frozen dataclass tree
and refuses any numeric leaf without a `source` at its file or block level. Every numeric key ends
in a unit suffix (`_nd` for dimensionless); non-SI values are converted at load and the key is
renamed to its SI suffix (`vapp_kt` becomes `vapp_mps`), so that no name lies (#14, design session
15 Dec 2026). Altitude in `isa` is geopotential.

**Rules.** Imports nothing from `mdo`. Pure functions, no state, no network.

**Source and status.** ISA as in the TUM formulary and primer; prototype in
`docs/primer/scripts/make_artifacts.py`, moved here by #14.

## MDO core
**Purpose.** The generic engine of the project: it knows nothing about aircraft. It is the
learning objective of the project and the part that may later become a reusable application.

**Contract.**
- `Variable(name, unit, shape=(), lower, upper, ref)`: `ref` is the scaling reference; the
  optimiser only sees $x/\mathrm{ref}$.
- `Discipline`: declares `inputs` and `outputs` (lists of `Variable`) and implements
  `compute(inputs: dict) -> dict`; optional `compute_partials`. Disciplines never call each other.
- `Problem`: design variables, objective, constraints ($g\le0$, $h=0$), parameters, and the list
  of disciplines; built in code or from a YAML file (schema fixed by #8 in
  `docs/knowledge/spec/2.2-mdo-core.md`, the reference for every core name).
- MDA: `GaussSeidel`, `Jacobi`, `Broyden`, `Newton` on the coupling variables, with tolerance,
  iteration limit and an N² report (feedback count before and after reordering). A non-converged
  MDA raises `MDANotConverged`; it never returns a partial state silently.
- Drivers: `MDF` and `IDF` formulations on `scipy.optimize.minimize(method="SLSQP")`; finite
  differences with a step study (the derivative must sit on a plateau, primer §8.10); multistart.
- `OptResult`: design, objective, constraint values, active set, Lagrange multipliers, KKT
  residual, number of discipline evaluations, MDA iterations and wall time.

**Rules.** Never imports `mdo.aircraft`. Units are checked when an output is connected to an
input. Every optimisation reports convergence and the KKT residual; a result without them is not
a result.

**Source and status.** New. Theory: primer §8 (Martins & Ning; UPM optimisation course;
Starship lessons). Validated with the Sellar problem.

## Reference data
**Purpose.** The public facts about the two aircraft and engines, in one place, each with its
source and the date it was read.

**Contract.** `config/reference/` holds `a320_airbus_ac.yaml` (Airbus AC rev. May 2023: clearances,
approach speeds, payload–range points), `a320ceo.yaml`, `a320neo.yaml` (EASA TCDS A.064 weights,
MMO, ceiling, fuel), `engines.yaml` (TCDS E.067/E.110 weights, fan diameters, BPR),
`mission.yaml` (reserves policy and block-time assumptions, from the Airbus AC),
`a320_identity.yaml` (class A of §1.5 and the bounds of class B, each with its reason) and later
`a321*.yaml`. Units in the key name (`_m`, `_kg`, `_nm`); converted to SI at load.

**Rules.** No value without `source` and `read_on`. Values marked "(a verificar)" in the primer
carry `status: to_check`. No Airbus or course PDF is committed, only the numbers and the citation.

**Source and status.** `a320_airbus_ac.yaml` built (primer Table 5, Table 10). The rest is copied
from primer Table 10 by #15.

## Geometry
**Purpose.** Turns design variables into the lengths, areas and positions that aerodynamics,
weights and constraints need, so that none of them computes geometry on its own.

**Contract.** Inputs: $S$, $AR$, $\Lambda_{1/4}$, mean $t/c$, $D_{fan}$; taper fixed at the A320
value of §1.5. The planform is the **reference trapezoid** defined by $S$, $AR$, $\lambda$ and
$\Lambda_{1/4}$ (design session 15 Dec 2026): the Airbus reference area belongs to a reference
wing, the real cranked chords (6.07 / 3.76 / 1.50 m, MAC 4.19 m) are kept as data and the
trapezoid's MAC (4.04 m at the A320 point) is reported against them; no kink is modelled.
Outputs: wing span and total span with sharklets (+1.89 m), root and tip chords, MAC, wetted areas
of wing, fuselage and tails (Sforza 2025 correlations; fuselage and tails fixed at the A320
values), nacelle diameter, length and wetted area, and the nacelle low-point height
$h_{clear}=h_{axis}-D_{nac}/2$ (primer eq. 44). The nacelle width ratio $D_{nac}/D_{fan}$ and the
engine-axis height at MRW are measured data of each engine, from the Airbus AC (sections 2-12 and
2-3), not the 1.22 rule: CFM56-5B 2.1 m (1.21 $D_{fan}$), LEAP-1A 2.60 m (1.31 $D_{fan}$). With the
airframe heights unchanged from ceo to neo, the neo raised the engine axis by 0.135 m (design
session 15 Dec 2026). How the axis may move with BPR is decided in #35.

**Rules.** Pure geometry: no aerodynamic or weight correlations.

**Source and status.** New. Primer §4, §7.6, Table 10; Sforza, *Wetted and projected area
relationships in commercial airplane design*, Aerospace 12(6) 462, 2025.

## Propulsion
**Purpose.** The engine as a model with one design variable (BPR), technology parameters (OPR,
$T_{t4}$, component efficiencies) and the outputs that couple with the airframe.

**Contract.** Design point: `cycle(M0, h, BPR, OPR, Tt4, tech) -> TSFC, F_N/m, eta_0, eta_p, FPR*`
with FPR chosen for minimum TSFC (primer §3.4). Sizing: fan diameter at top of climb (FL350,
M 0.80, ISA, maximum climb thrust) through the mass flow and the fan-face continuity relation, one
diameter factor calibrated on the CFM56-5B4 (68.3 in); the LEAP-1A26 diameter is a prediction.
Weight: Drela's historical law on corrected core flow, OPR and BPR (TASOPT 2016, eq. 1, Table 2)
plus 10 % accessories, times one technology factor per engine from its certificate weight (no
homogenisation of the LEAP fluids, about 1 %). Decided by #19: `docs/knowledge/spec/2.5-propulsion.md`.
Off-design: the thrust-lapse law of the TUM equation list with
exponents per BPR (primer §3.2). Discipline wrapper: inputs BPR, top-of-climb thrust per
engine (`thrust_toc_n`, a parameter or a design variable, never computed from the drag), cruise $M$
and $h$, $M(V_2)$; outputs TSFC, FPR, $D_{fan}$, engine, nacelle and pylon weights, and the
available thrust at take-off, at $V_2$ and in climb at the cruise point.

**Rules.** No component maps. Technology parameters are inputs from `engines.yaml`, never fitted to
the neo payload–range data (that would make question 1 circular).

**Source and status.** Prototype in `make_artifacts.py` reproducing primer Table 3
(TSFC 15.2 → 13.0 g/(kN s)). TUM Flight Propulsion ch. 3, 4, 6.

## Aerodynamics
**Purpose.** The cruise polar and the low-speed figures that the mission and the constraints need.

**Contract.** Inputs: geometry outputs, $M$, $h$, $C_L$. Outputs: $C_{D0}$ by component build-up
(flat-plate $c_f$, form and interference factors, primer §4.1) times a calibration factor
$k_{C_{D0}}$, Oswald factor (Nita–Scholz), wave drag (Korn with sweep + Lock, primer eq. 22–23),
$C_D$, $L/D$; $C_{L,max}$ for take-off and landing from primer Table 7; buffet-onset $C_L(M)$.

**Rules.** Nacelle drag enters only through the nacelle wetted area and its form factor (the lip
thickness rule of primer §4.1); no hidden nacelle penalty elsewhere.

**Source and status.** New. Primer §4; order-of-magnitude checks in primer Table 4.

## Weights
**Purpose.** Empty weight and its split, so that wing and engine changes are paid for correctly.

**Contract.** $w_{OE}=w_{rest}+w_{wing}+w_{prop}$ with $w_{rest}$ fixed from the ceo calibration,
$w_{wing}$ from Raymer's transport formula (primer eq. 34) scaled to the ceo, $w_{prop}=2\,(W_{eng}
+W_{nac+pylon})$. Two modes: **fixed** (MTOW, MLW, MZFW from the type certificate) and
**remodelled** (MTOW follows the design through the snowball of primer eq. 35, bounded by the
type-certificate range of §1.5).

**Rules.** Only wing and propulsion group vary with the design; everything else is the calibrated
constant.

**Source and status.** New. Primer §5.

## Mission and performance
**Purpose.** Turns the coupled aircraft into the quantities the questions ask for: fuel, range,
time, field and climb performance.

**Contract.** Mission: Roskam fractions for taxi, take-off, climb, descent and landing (primer
§5.1), Breguet cruise at constant $C_L$ or by altitude steps, reserves per `mission.yaml`; outputs
mission fuel, block time, range for a given payload and take-off weight. Payload–range points A,
B, C (primer eq. 36–37) and the parameter $K$ (eq. 38). Performance: second-segment and approach
climb gradients, take-off and landing field lengths with $K_{to}$, $K_l$ (primer eq. 41),
approach speed, thrust and buffet ceilings.

**Rules.** No weight or drag correlation here: it consumes the outputs of 2.5–2.7.

**Source and status.** New. Primer §5, §6, §7.1, §7.3.

## Constraint set
**Purpose.** All constraints of primer Table 6 and Table 9 in one place, each as a scaled
$g_j(x)\le0$ with its source, so that every study switches them on by name.

**Contract.** `constraints(names) -> list[Constraint]`, each with `name`, `function`, `ref`
(scaling), `source`. Includes: second segment $\ge$ 2.4 %, approach climb $\ge$ 2.1 %, landing climb
$\ge$ 3.2 %, take-off and landing field lengths, approach speed $\le$ 141 kt (ICAO category C),
thrust ceiling, buffet margin 1.3 g, fuel volume, landing weight $\le$ MLW, span $\le$ 36 m,
nacelle clearance $\ge$ $h_{min}$, MTOW within 73.5–79 t, block time $\le$ $t_{ref}$. No KS aggregation (#26): with the constant-$C_L$ cruise of #25 the top of climb is the
critical point and no maximum along the mission remains to aggregate; KS (primer §8.10) comes
back with a step-altitude cruise.

**Rules.** A constraint never clips or saturates silently; infeasibility is reported.

**Source and status.** New. Primer §7.

## Aircraft model and calibration
**Purpose.** The coupled A320 model and the procedure that fixes its unknown parameters on the ceo
only.

**Contract.** `build_aircraft(variant, mode, point, …) -> Problem` for `ceo` and `neo` (the A321
runs through `mdo.aircraft.a321`), with `mode` `fixed`, `anchored` or `remodelled`. Coupling
variables: $D_{fan}$, TSFC, engine weights, $C_L$, $C_{D0}$, $L/D$, $C_{L,max}$, $w_{OE}$, MTOW and
$M(V_2)$; the top-of-climb thrust is a parameter or a design variable. `calibrate() ->
CalibrationResult` fixes one knob per datum on the ceo ($M^*$, $k_{C_{D0}}$, $k_{TSFC}$,
`k_short_segments`, $K_{TO}$, `v2_factor`, $K_L$) and reports residuals and sensitivities. Stored in
`config/calibration/ceo.yaml`. Full contract: SPECIFICATIONS §2.10.

**Rules.** Calibration uses ceo data only. The neo inherits the airframe parameters unchanged;
only data that Airbus or EASA publish for the neo (weights, engine) change.

**Source and status.** New. Primer §6 (first calibration: $K_{ceo}$ = 12 391 NM, $K_{neo}$ =
15 017 NM, +21 %).

## Studies
**Purpose.** One folder per question; each produces its numbers and figures with one command.

**Contract.** `studies/q1_validation/`, `studies/q2_bpr/`, `studies/q2_mission_mix/`,
`studies/q3_remodelled/`, `studies/x_a321/`, `studies/x_geometry/` (drawings, #142),
`studies/x_openvsp/` (3D model, #143): a `run.py` and a `study.yaml`; outputs in `results/<study>/` (CSV/JSON with the
git commit and configuration hash, and figures). Small results are committed; large sweeps are not.

**Rules.** Studies use only the public API of `mdo`; no physics in a study script.

**Source and status.** New. Formulation in primer Table 11.

## OpenMDAO check
**Purpose.** A final check, not a source: once our core has produced its results, the same
problem with the same discipline functions is rebuilt in the reference framework to see whether it
reaches the same optimum, and to learn what a professional tool does better (coupled derivatives,
solvers). Nothing from it is used to build or tune our code; it can be dropped without affecting
any other part.

**Contract.** `mdo.omdao`: OpenMDAO components wrapping the same discipline functions; Sellar and
the aircraft MDF; a comparison table (optimum, evaluations, time).

**Rules.** Only this package imports `openmdao`; it is an optional dependency. It starts only
after S5 and never changes code outside `mdo.omdao`.

**Source and status.** New. OpenMDAO 3.45.2 (PyPI, checked 14 Dec 2026).

## Documents
**Purpose.** The written evidence: what was learned, what was found, and how to run it.

**Contract.** `docs/primer/` (knowledge, Spanish, LaTeX; already v0.7), `docs/sphinx/` (API and
theory pages, English, built in CI and published on GitHub Pages at G6), `docs/report/` (technical
report, LaTeX, English), `docs/blueprint/` (this document).

**Rules.** Every figure in the report is produced by a study script; no hand-edited numbers.

**Source and status.** Primer built; the rest new.

# Architecture

## Process model
Everything runs on Ángel's Windows laptop (Python 3.13, `.venv`, VS Code) and on GitHub Actions
(Ubuntu) for CI. Single process, no concurrency. Studies are batch scripts; the heaviest (DoE and
NSGA-II of question 3) are a few thousand MDA evaluations of an algebraic model, minutes on a
laptop. Development steps are built by Jaro (Claude Code) from GitHub issues and reviewed by
Ángel in pull requests.

## Components

| Component (folder) | Where it runs | Role |
|---|---|---|
| `src/mdo/common/` | laptop, CI | Units, ISA, constants, data loading (2.1) |
| `src/mdo/core/` | laptop, CI | Variables, disciplines, MDA, drivers (2.2) |
| `config/reference/` | – | Sourced data (2.3) |
| `src/mdo/aircraft/geometry.py`, `planform.py` | laptop, CI | Geometry and drawn wing (2.4) |
| `src/mdo/aircraft/model3d.py`, `render3d.py` | laptop, CI | Parts and views of the 3D model (2.4) |
| `src/mdo/aircraft/openvsp_export.py` | laptop (needs OpenVSP) | 3D model in OpenVSP, STEP files (2.4) |
| `src/mdo/aircraft/propulsion/` | laptop, CI | Cycle, sizing, weight, lapse (2.5) |
| `src/mdo/aircraft/aero/` | laptop, CI | Aerodynamics (2.6) |
| `src/mdo/aircraft/weights.py` | laptop, CI | Weights (2.7) |
| `src/mdo/aircraft/mission.py`, `performance.py` | laptop, CI | Mission and performance (2.8) |
| `src/mdo/aircraft/constraints.py` | laptop, CI | Constraint set (2.9) |
| `src/mdo/aircraft/model.py`, `calibration.py` | laptop, CI | Assembly and calibration (2.10) |
| `studies/` | laptop | Studies (2.11) |
| `src/mdo/omdao/` | laptop | OpenMDAO check (2.12) |
| `docs/` | laptop, CI (Sphinx) | Documents (2.13) |

## Data flow

```
config/reference/*.yaml --load()--> parameters (SI)
config/calibration/ceo.yaml (every variant), neo.yaml (LEAP TSFC) --> knobs

One aircraft, one mission: build_aircraft(). Each discipline also reads its part of x.

+-- block repeated by the MDA -------------------------------------------+
|                                                                        |
|                               +--------------- C_L ---------------+    |
|                               v                                   |    |
|  Propulsion --- D_fan ---> Aerodynamics --- L/D, C_D0, e ---> Mission  |
|   ^  |  |                     |                                ^  ^    |
|   |  |  +------ TSFC ---------(--------------------------------+  |    |
|   |  |                        |                                   |    |
|   |  +-- W_prop --> Weights --(--------- W_OE (1) ----------------+    |
|   |                    |      |                                        |
|   |          MTOW, MLW |      | C_L,max                                |
|   |                    v      v                                        |
|   +---- M(V2) -------- Speeds                                          |
+------------------------------------------------------------------------+
       | D_fan                   | every output
       v                         v
    Geometry -- fuel capacity --> Performance --> climb, field lengths, ceiling,
       |                                          buffet, fuel volume
       +--> span, nacelle clearance

(1) At the fixed range points Mission also reads the MTOW and MZFW, or the fuel capacity.
The loop that changes numbers: C_L -> L/D -> fuel -> C_L. The loop through Speeds is
only structural: M(V2) changes thrust_v2_n, which only Performance uses.

Question 1: one build_aircraft() per range point or route.
Questions 2 and 3, on the mission mix (Balance only in question 3):

design x --> MissionSet, one aircraft per mission --> weighted trip fuel --> f(x)
  ^  |          |                    |
  |  |          | W_wing, W_prop,    +--> outputs of every mission --> limits --> g(x)
  |  |          v C_L,max                                                ^
  |  +-----> Balance --> static margin, tail load -----------------------+
  |
  +-- driver (SLSQP) <-- f(x), g(x)
```

# Module rules

**Boundaries**

- `mdo.core` and `mdo.common` never import `mdo.aircraft`, `mdo.omdao` or `studies`.
- Disciplines never import or call each other; they exchange data only through declared core
  variables.
- Only `mdo.omdao` imports `openmdao`; only `studies/` and `mdo.core` drivers import
  `scipy.optimize`.
- Study scripts contain no physics; they configure, run and plot.

**Correctness**

- SI units inside the package; other units only in YAML key names and in figure labels.
- No numeric literal with physical meaning in code without a named constant and a source comment.
- Every discipline has a standalone test against a hand calculation or a published value, with an
  explicit tolerance and its reason.
- A non-converged MDA raises; an optimisation result always carries convergence flag, KKT residual,
  active set and multipliers.
- Design variables, objective and constraints are always scaled to order one.
- Finite-difference steps are chosen on the plateau of a step study, recorded in the result.
- No `max()` inside an optimisation. Maxima along a mission are not aggregated (no KS, #26): the
  constant-$C_L$ cruise of #25 makes the top of climb the critical point; a smooth aggregate (KS)
  comes back with a step-altitude cruise.

**Data, configuration and inputs**

- Every number in `config/` has `source` and `read_on`; "to check" values carry `status: to_check`.
- Calibration fits only ceo data; the neo, the A321 and the remodelled aircraft never feed the fit.
- Optimiser bounds never leave class B of §1.5, and class A parameters are read only from
  `a320_identity.yaml`; widening them needs a decision first.
- Results files record the git commit and the configuration hash.
- No copyrighted PDF (Airbus documents, course slides, reports by others) in the repository.
- No network access at run time; no side effects at import.
- numpy-style docstrings on every public object; type hints everywhere.

# Technology stack

| Area | Choice | Licence / note |
|---|---|---|
| Language | Python 3.13 exactly, `.venv` from `py -3.13` (Windows) | decision 4 |
| Numerics | numpy 2.x, scipy $\ge$ 1.15 (SLSQP, Broyden, `qmc` Latin hypercube) | BSD |
| Configuration | PyYAML; frozen dataclasses (no pydantic) | MIT; decision 17 |
| Figures | matplotlib | PSF-based |
| Multi-objective | pymoo (NSGA-II), question 3 only, optional extra `[moo]` | Apache-2.0 |
| Reference framework | OpenMDAO 3.45.x, optional extra `[omdao]` | Apache-2.0 |
| 3D geometry | OpenVSP 3.57.1, only for `x_openvsp`; a program found by `OPENVSP_DIR` | NASA Open Source Agreement; not a Python dependency, not in CI |
| Tests and lint | pytest, ruff 0.17.6 (pinned) | MIT |
| Documentation | Sphinx (theme and extensions from `/daily:sphinx-docs`), LaTeX with latexmk | – |
| Agents | Jaro (Claude Code) for steps; GitHub Actions CI | – |

A new dependency inside this stack is approved by Ángel in the pull request; one outside it needs a
decision issue first.

# Repository

## Tree
```
mdo-aircraft/
|-- .github/            issue forms, PR template, CI, dependabot
|-- config/
|   |-- reference/      sourced data (2.3)
|   |-- geometry/       data of the drawings (2.4, #142)
|   |-- model3d/        shapes of the 3D model (2.4, #143)
|   `-- calibration/    ceo calibration result (new, #30)
|-- docs/
|   |-- blueprint/      this document
|   |-- primer/         knowledge primer (Spanish, LaTeX)
|   |-- sphinx/         documentation (new, #5)
|   `-- report/         technical report (new, #49)
|-- results/            study outputs (new; large sweeps git-ignored)
|-- src/mdo/
|   |-- common/         2.1
|   |-- core/           2.2
|   |-- aircraft/       2.4–2.10 (propulsion/ is a sub-package)
|   `-- omdao/          2.12
|-- studies/            2.11: q1_validation, q2_bpr, q2_mission_mix, q3_remodelled, x_a321, x_geometry, x_openvsp
|-- tests/              mirrors src/mdo
`-- AGENTS.md, SPECIFICATIONS.md, STRATEGY.md, COMMANDS.md (from Jaro, #5)
```

## Ownership
Solo project: Ángel owns everything. The table maps folders to parts for Jaro and for review.

| Folder | Part | Notes |
|---|---|---|
| `src/mdo/core/` | 2.2 | `risk:core`: any change runs the Sellar tests |
| `src/mdo/aircraft/propulsion/` | 2.5 | |
| `src/mdo/aircraft/model.py`, `calibration.py` | 2.10 | `risk:calibration`: re-run Q1 |
| `config/reference/` | 2.3 | `risk:data`: source required |
| `studies/` | 2.11 | |

## Project labels
| Label | Kind | Meaning | Adds |
|---|---|---|---|
| `area:core` | area | MDO core | Sellar MDF and IDF tests must pass |
| `area:aircraft` | area | Disciplines and model | standalone discipline tests |
| `area:study` | area | Study scripts | the study runs end to end |
| `area:docs` | area | Primer, Sphinx, report | docs build |
| `risk:calibration` | risk | Changes the calibrated model | re-run calibration and Q1; compare with the last result |
| `risk:data` | risk | Changes reference data | source and date in the diff |

## Large data
None. Results of large sweeps (DoE, NSGA-II populations) are git-ignored under `results/*/raw/`;
summaries (CSV/JSON under 1 MB) and figures are committed.

## Platform
Windows 11 laptop, VS Code with its integrated terminal (PowerShell; WSL only if a tool needs it),
Python 3.13 in `.venv`; GitHub private repository on the free plan (Actions and Pages available;
Pages on a private repository needs a paid plan, so the documentation is published when the
repository goes public at G6).

## Project parameters
| Parameter | Value | Note |
|---|---|---|
| MDA tolerance | 1e-8 relative on coupling variables **(?)** | tightened if derivatives are noisy |
| FD step | from the step study, default 1e-6 of the variable range | primer §8.10 |
| Calibration tolerance | $\pm 3$ % on ceo payload–range points: 78 t A, B, C (fit) and 73.5 t A, B (hold-out), at the chart weights | gate G2, decision 16, #28 |
| Validation tolerance | $\pm 5$ % on neo points (chart weights), $K_{neo}/K_{ceo}$ within 3 points of the Airbus ratio (+20.2 % by eq. 38 at the chart weights; 21 % with the primer's OEW) | gate G3, decision 16, #28 |
| Multistart | 10 starts (Latin hypercube) **(?)** | as in the Starship study |

## Conventions
- Code, comments, docstrings, Sphinx and report in English; primer and conversation in Spanish.
- numpy docstrings, type hints, ruff format and lint, pytest with doctests.
- Definition of done: CI green; standalone test for any new physics; numbers in tests cite their
  source; the study touched still runs.
- Branches `step/<issue>-<slug>`, one pull request per step, squash merge.

# Validation

| When | What | How / detail |
|---|---|---|
| Every change | ruff format, ruff check, pytest (with doctests), strict Sphinx build: CI green | `ci.yml` |
| Core change | Sellar MDF and IDF optimum $f^*=3.18339$ at $z=(1.9776, 0)$, $x=0$; finite differences vs analytic partials | `tests/core/test_sellar.py` |
| Each discipline | standalone test against a hand calculation or published value | `tests/aircraft/` |
| Propulsion | cycle reproduces primer Table 3 within 0.1 g/(kN s) | #18 |
| Gate G2 | ceo payload–range at the chart weights within $\pm 3$ %: 78 t A, B, C (fit) and 73.5 t A, B (hold-out); MDA converges on the 282-point grid of the design box with the calibrated knobs | #29, #30 |
| Gate G3 | Stage 1 (pure prediction, no knob fitted on the neo): reported against the limits below, not met (diagnosed, `D-AH-20261218-1400-1`). Stage 2 (one LEAP cruise-TSFC knob fitted on the Lido neo / ceo ratios only, charts out of the fit): neo payload–range (73.5 t and 79 t, chart weights) within $\pm 5$ % without airframe retuning; $K$ ratio within 3 points of Airbus; decomposition sums to the total | #32, #33, #97 |
| Gate G4 | Q2 base optimum ($h_{min}$ 0.457 m, JFK–DEN): 10 starts converged (KKT residual $\le$ 1e-6, feasible), multipliers agree with SLSQP's, objectives within 0.5 % and BPR within 0.01; clearance multiplier equal to the central difference of the $h_{min}$ sweep within 1 %; FPR at the optimum in [1.45, 1.65] (Guynn et al. 2013) | #36 |
| Gate G5 | MDF and IDF reach the same optimum within 0.5 %; OpenMDAO within 0.1 % on Sellar and 0.5 % on the aircraft | #41, #44 |
| Gate G6 | A321ceo/neo payload–range with the A320 calibration, error reported (no target) | #46 |

# Implementations

Each implementation ends with something usable. Issue numbers are the real GitHub numbers (created 15 Dec 2026).

## Implementations
| # | Implementation | Done when | Depends | Touches |
|----|----------------------|----------------------------------------|---------|----------------------------|
| S0 (#4) | Environment and skeleton | repository on GitHub, CI green, Sphinx skeleton builds, Jaro installed, issues created | – | `.github/`, `docs/sphinx/`, root files |
| S1 (#7) | MDO core | Sellar solved with MDF and IDF, every MDA solver tested | S0 | `src/mdo/core/` |
| S2 (#13) | Common, data and geometry | ISA, loader and geometry tested; ceo clearance reproduced | S0 | `src/mdo/common/`, `config/reference/`, `geometry.py` |
| S3 (#17) | Propulsion | cycle, sizing, weight and lapse tested; CFM56-like and LEAP-like engines reproduced | S2 | `propulsion/` |
| S4 (#21) | Aerodynamics, weights, mission, constraints | each discipline passes its standalone test | S2, S3 | `aero.py`, `weights.py`, `mission.py`, `performance.py`, `constraints.py` |
| S5 (#27) | Aircraft model and ceo calibration | gate G2 | S1, S4 | `model.py`, `calibration.py`, `config/calibration/` |
| S6 (#31) | Question 1 | gate G3 | S5 | `studies/q1_validation/` |
| S7 (#34) | Question 2 (MVP) | gate G4 | S6 | `studies/q2_bpr/`, `studies/q2_mission_mix/` |
| S8 (#38) | Question 3: remodelled A320 | MDF vs IDF table and Pareto front produced; active identity bounds reported | S7 | `studies/q3_remodelled/` |
| S9 (#43) | OpenMDAO check | comparison table produced | S5 | `src/mdo/omdao/` |
| S10 (#45) | Report, documentation, publication | gate G6 | S8, S9 | `docs/`, `studies/x_a321/`, `studies/x_geometry/`, `studies/x_openvsp/` |

## Issue order
Kind: `st` step, `dt` design task (`M` major, `m` minor), `tk` human task. Solo project: no *Needs* column. Hours are estimates
of total effort (design, build and review), not a commitment.

| Issue | Kind | Title | Blocked by | Gate | h |
|-----|-----|------------------------------------------------------------|------------|-----|----|
| | | **S0 Environment and skeleton** | | | |
| done | tk | Create the repository: delete the `.tgz` leftovers, `.venv`, `git init`, `gh repo create --private`, push | none | G0 | 0.5 |
| done | tk | Approve this blueprint (v1.1, 15 Dec 2026) | none | G0 | 0.5 |
| #5 | tk | `/jaro:init`; copy blueprint chapters into SPECIFICATIONS, AGENTS, STRATEGY, COMMANDS (`/daily:sphinx-docs` done in f5c17ac) | none | G0 | 2 |
| done | tk | `/daily:blueprint-to-issues` for all gates (this PR) | none | G0 | 0.5 |
| #6 | st | Runtime dependencies (numpy, scipy, pyyaml, matplotlib), optional extras `[moo]`, `[omdao]`, `results/` layout and ignore rules | #5 | G0 | 1 |
| | | **S1 MDO core** | | | |
| #8 | dt M | Core contracts: `Variable`, `Discipline`, `Problem` YAML schema, `OptResult` | #5 | G1 | 2 |
| #9 | st | Variables, disciplines, Gauss–Seidel and Jacobi MDA with N² feedback report; Sellar MDA test | #8, #6 | G1 | 3 |
| #10 | st | Broyden and Newton MDA; `MDANotConverged`; convergence diagnostics | #9 | G1 | 2 |
| #11 | st | MDF driver on SLSQP: scaling, FD step study, multistart, KKT residual and multipliers; Sellar MDF optimum | #9 | G1 | 3 |
| #12 | st | IDF formulation; Sellar IDF optimum equals MDF | #11 | G1 | 2 |
| | | **S2 Common, data and geometry** | | | |
| #14 | st | `mdo.common`: units, ISA to 20 km, constants, sourced YAML loader | #6 | G1 | 2 |
| #15 | st | Reference YAMLs for ceo, neo, engines, mission and `a320_identity.yaml` (§1.5); loader rejects unsourced values | #14 | G1 | 2 |
| #16 | st | Geometry: cranked wing (A320 root, kink, tip proportions scaled with $S$, $AR$), equivalent trapezoid, wetted areas, nacelle, clearance (eq. 44) calibrated to the ceo | #15 | G1 | 2 |
| | | **S3 Propulsion** | | | |
| #18 | st | Cycle module from the primer prototype; reproduces primer Table 3 | #14 | G1 | 2 |
| #19 | dt m | Fan sizing condition and engine weight law: which condition, which exponent, dry-weight homogenisation | #18 | G1 | 1 |
| #20 | st | Fan sizing, engine and nacelle weight, thrust lapse; propulsion discipline wrapper; CFM56-like 68.3 in reproduced, LEAP-like 78 in checked | #19, #9 | G1 | 3 |
| | | **S4 Aerodynamics, weights, mission, constraints** | | | |
| #22 | st | Aerodynamics: build-up, Oswald, wave drag, polar, $C_{L,max}$, buffet onset; primer Table 4 ranges | #16 | G2 | 3 |
| #23 | st | Weights: OEW split, Raymer wing weight, propulsion group, fixed and remodelled modes | #16, #20 | G2 | 3 |
| #24 | tk | Read from the Airbus AC (built-in browser): payload–range assumptions (reserves) and take-off and landing field curves | #15 | G2 | 2 |
| #25 | st | Mission: Roskam fractions, Breguet cruise, reserves, payload–range A/B/C, $K$, block time | #22, #23, #24 | G2 | 3 |
| #26 | st | Performance and constraint set: climb gradients, field lengths, approach speed, ceilings, span, clearance, fuel volume, buffet, KS aggregation | #25 | G2 | 3 |
| | | **S5 Aircraft model and ceo calibration** | | | |
| #28 | dt M | Calibration design: knobs, targets, identifiability, which data are kept for validation | #25 | G2 | 2 |
| #29 | st | Aircraft model assembly (MDA of all disciplines), ceo and neo variants; convergence on a 5-level grid | #26, #10 | G2 | 3 |
| #30 | st | Calibration routine and report; `config/calibration/ceo.yaml`; ceo within $\pm 3$ % | #28, #29 | G2 | 3 |
| | | **S6 Question 1** | | | |
| #32 | st | Neo prediction without retuning: payload–range vs Airbus, $K$ ratio, OEW vs implied 45.08 t | #30 | G3 | 2 |
| #33 | st | Decomposition of the gain (TSFC, nacelle drag, weight; one at a time and Breguet log split) with figures | #32 | G3 | 2 |
| #97 | st | Question 1 stage 2: LEAP installed cruise TSFC fitted on the Lido flight plans, Airbus charts as validation | #33 | G3 | 1 |
| | | **S7 Question 2 (MVP)** | | | |
| #35 | dt M | Question 2 formulation: objective, design mission, fixed engine technology, $h_{min}$ sweep | #32 | G4 | 1.5 |
| #36 | st | Rubber-engine BPR optimum (BPR and TOC thrust, SLSQP multistart); active constraints, clearance multiplier (fuel per cm), $h_{min}$ sweep; figures | #35, #11 | G4 | 3 |
| #37 | tk | MVP review: read Q1 and Q2 results; go or change before question 3 | #33, #36 | G4 | 1 |
| | | **S8 Question 3: remodelled A320** | | | |
| #39 | dt M | Question 3 formulation: final bounds, remodelled mode, $t_{bloque}\le t_{ref}$, DoE plan | #37 | G5 | 1.5 |
| #116 | st | Question 3 problem: Korn's law, anchored weights, mission set with the wing free | #39 | G5 | 3 |
| #117 | st | Balance no worse than the neo: static margin and trim, tail fixed | #116 | G5 | 2 |
| #118 | st | Margin check: the gain with the model perturbed; how question 3 is stated | #116, #117 | G5 | 2 |
| #40 | st | DoE (Latin hypercube) and variable ranking; MDF multistart optimum | #118 | G5 | 3 |
| #41 | st | IDF and MDF vs IDF comparison (evaluations, robustness, time) | #40, #12 | G5 | 2 |
| #42 | st | Fuel–time Pareto front: $\varepsilon$-constraint, NSGA-II with pymoo, gradient polish; implied cost index | #40 | G5 | 3 |
| | | **S9 OpenMDAO check** | | | |
| #44 | st | OpenMDAO components; Sellar and aircraft MDF; comparison table | #29, #12 | G5 | 3 |
| | | **S10 Report, documentation, publication** | | | |
| #46 | st | A321ceo/neo cross-check with the A320 calibration | #30 | G6 | 2 |
| #47 | st | Sphinx theory and API pages; Pages workflow (enabled when public) | #42, #44 | G6 | 2 |
| #48 | dt m | Report outline (`/daily:report-latex`) | #42 | G6 | 1 |
| #49 | st | Technical report with figures from the studies | #48, #46 | G6 | 4 |
| #50 | tk | Publication: licence, copyright review of data and primer, consent of the Starship authors, make public | #49 | G6 | 1 |

## Gates and freeze
| Gate | Date | Condition (checkable) | Needs |
|----|----------------|--------------------------------------------------|------------|
| G0 | Wed 16 Dec 2026 | repository on GitHub, CI green, all issues created | #5, #6 |
| G1 | Sun 20 Dec 2026 | Sellar MDF = IDF = 3.18339; ISA, loader, geometry, propulsion tests green | #8–#20 |
| G2 | Wed 23 Dec 2026 | MDA converges on the grid; ceo within $\pm 3$ % | #22–#30 |
| G3 | Sun 27 Dec 2026 | neo within $\pm 5$ % without airframe retuning (stage 2, #97); decomposition figure | #32–#33, #97 |
| G4 | Thu 31 Dec 2026 | Q2 optimum with KKT check and multipliers; MVP reviewed | #35–#37 |
| G5 | Sun 10 Jan 2027 | MDF vs IDF table, Pareto front, OpenMDAO comparison | #39–#44 |
| G6 | Sun 17 Jan 2027 | report PDF, documentation online, repository public | #46–#50 |

Freeze: from G4, `config/calibration/` and the airframe parameters only change through a
`risk:calibration` pull request that re-runs questions 1 and 2.

## Order of work
- **Now to G0 (16 Dec):** repository, approval and issues done; #5, then #6.
- **G0 to G1 (20 Dec):** two lines in parallel: core (#8 → #9 → #10, #11 → #12) and data and
  physics (#14 → #15 → #16; #14 → #18 → #19 → #20).
- **G1 to G2 (23 Dec):** #22 and #24 in parallel with #23; then #25 → #26; #28 while #26 is built;
  #29 → #30.
- **G2 to G4 (31 Dec):** #32 → #33 and #35 in parallel → #36 → #37.
- **G4 to G6 (17 Jan):** #39 → #116 → #117 → #118 → #40 → (#41, #42) → #44 and #46 as checks of the final results; then #47, #48 → #49 → #50.

Implementations with many design choices (their design task comes first): S1 (#8), S3 (#19),
S5 (#28), S7 (#35), S8 (#39).

# Commands

| Command | What it does |
|---|---|
| **Setup (Windows, VS Code terminal, repository root)** | |
| `py -3.13 -m venv .venv` | create the environment |
| `.venv/Scripts/python -m pip install -e ".[dev]"` | install the package and dev tools |
| `.venv/Scripts/python -m pip install -e ".[dev,moo,omdao]"` | with the optional extras (G5) |
| **Test and lint (all before "done")** | |
| `.venv/Scripts/python -m ruff format .` | format |
| `.venv/Scripts/python -m ruff check .` | lint |
| `.venv/Scripts/python -m pytest` | tests and doctests |
| **Studies** | |
| `.venv/Scripts/python studies/q1_validation/run.py` | question 1 (same pattern for `q2_bpr`, `q2_mission_mix`, `q3_remodelled`, `x_a321`) |
| `.venv/Scripts/python studies/x_geometry/run.py` | drawings of the three aircraft |
| `.venv/Scripts/python studies/x_openvsp/run.py` | 3D model and STEP files (needs `OPENVSP_DIR`) |
| `.venv/Scripts/python -m mdo.aircraft.calibration` | re-run the ceo calibration |
| **Documents** | |
| `.venv/Scripts/python docs/primer/scripts/make_artifacts.py` | regenerate primer values and figures |
| `latexmk -interaction=nonstopmode primer.tex` (in `docs/primer/`) | build the primer |
| `.venv/Scripts/python tools/build_docs.py` | build the documentation (strict; `--no-open` as in CI, `--live` to preview) |
| `python3 <skills>/blueprint/scripts/build_pdf.py docs/blueprint/blueprint.md` | build this PDF |

# Information

## Verified facts used by the plan
| Topic | What was verified |
|---|---|
| A320ceo/neo data | EASA TCDS A.064, Airbus web pages and Airbus AC rev. May 2023, read 14 Dec 2026; primer Table 10 |
| Payload–range | Airbus AC figures, vector paths extracted in the built-in browser (pdf.js), $\pm 0.1$ t, $\pm 10$ NM; primer Table 5 |
| First calibration | $K_{ceo}$ = 12 391 NM, $K_{neo}$ = 15 017 NM (+21 %) with implied OEW 42.46 / 45.08 t; primer §6 |
| Engine weights | CFM56-5B dry 2454.8 kg (TCDS E.067); LEAP-1A 2990 kg with oil and fuel (TCDS E.110) |
| Cycle model | separate-flow turbofan at FL350, M 0.78: TSFC −9.4 % by cycle only, −14.1 % with +2 points of component efficiency; fan +23 % at equal thrust; primer Table 3 |
| Package versions | PyPI on 14 Dec 2026: openmdao 3.45.2, scipy 1.18.1, numpy 2.5.5, pymoo 0.6.2, matplotlib 3.11.2, pyyaml 6.0.4, sphinx 9.2.0, pytest 9.2.0, ruff 0.17.7 (0.17.6 pinned) |
| Method lessons | Starship study of the UPM optimisation course (group 18): scaling, FD plateau, KS, Broyden, multistart; primer §8 |

## Glossary
MDA multidisciplinary analysis · MDF multidisciplinary feasible · IDF individual discipline
feasible · KKT Karush–Kuhn–Tucker conditions · BPR bypass ratio · FPR fan pressure ratio · OPR
overall pressure ratio · $T_{t4}$ turbine entry temperature · TSFC thrust-specific fuel consumption ·
OEW operating empty weight · MZFW maximum zero-fuel weight · $K$ range parameter
$V(L/D)/(g\,\mathrm{TSFC})$ · fixed / remodelled aircraft (MTOW fixed, or following the design within the type-certificate range) · A320 identity (§1.5) · KS
Kreisselmeier–Steinhauser aggregate. Full notation in the primer.

## Manuals
| Manual | For | From |
|---|---|---|
| `docs/primer/primer.tex` | the physics and the data | v0.7 |
| Martins & Ning, *Engineering Design Optimization* | MDO methods | mdobook.github.io |
| OpenMDAO documentation | S9 | openmdao.org |

# Decisions taken {-}
1. Conventional single-aisle airliner, no drone. 14 Dec 2026, chat. Affects: ch. 1.
2. Reference pair A320-214 (CFM56-5B4) and A320-251N (LEAP-1A26). 14 Dec 2026, chat. Affects: ch. 1, 2.
3. Real constraints in the model (nacelle clearance, CS-25), added step by step. 14 Dec 2026, chat.
   Affects: ch. 2.9.
4. Repository `AngelHaro/mdo-aircraft`, private until G6, on Windows, Python 3.13 with `.venv` as
   in the start-up repository; scaffold → Sphinx → Jaro. 14 Dec 2026, chat. Affects: ch. 5, 6.
5. Question 3 objective: minimum mission fuel with $t_{bloque}\le t_{ref}$ (reference at M 0.78);
   fuel–time Pareto front by $\varepsilon$-constraint as complementary study. 14 Dec 2026, chat ("lo que
   consideres oportuno"). Affects: ch. 2.9, 8.
6. Cruise Mach and altitude are design variables in question 3, with buffet and thrust ceilings as
   constraints. 14 Dec 2026, primer §7.3; bounds narrowed by decision 15. Affects: ch. 2.9.
7. Engine model: design-point separate-flow cycle with FPR optimum per BPR, thrust-lapse law off
   design, no component maps. 14 Dec 2026, primer §3.4. Affects: ch. 2.5.
8. Optimisation method: DoE → SLSQP multistart with scaling and FD step study → heuristics only to
   check globality; MDA by Gauss–Seidel, Broyden if slow; Pareto by $\varepsilon$-constraint, NSGA-II as
   contrast; cross-validation with the A321 without retuning. 14 Dec 2026, primer §8. Affects: ch. 2.2, 7, 8.
9. The MDO core is internal until the MVP, with clean contracts; a generic public API only after.
   14 Dec 2026, blueprint questions. Affects: ch. 1, 2.2.
10. MVP = questions 1 and 2. 14 Dec 2026, blueprint questions. Affects: ch. 1, 8.
11. Final evidence: LaTeX technical report, Sphinx documentation, public repository. 14 Dec 2026,
    blueprint questions. Affects: ch. 2.13, 8.
12. Schedule: finish by the end of December with margin into January, working hard in parallel with
    the rest. 14 Dec 2026, blueprint questions. Affects: ch. 8 (gate dates).
13. Calibration uses ceo data only; the neo is a prediction. 14 Dec 2026, this blueprint. Affects:
    ch. 2.10, 4, 7. Amended 18 Dec 2026 (AH, option B of `D-AH-20261218-1400-1`, #97): question 1
    stage 2 fits one LEAP cruise-TSFC knob on the Lido neo / ceo ratios; the neo charts stay out of
    every fit; stage 1 remains the pure prediction.
14. Own code: the core and the disciplines are written in the project from the course physics.
    External sources enter only as input data or as checks after our own result (Sellar, OpenMDAO,
    A321); OpenMDAO is a final check and can be dropped. 15 Dec 2026, Ángel. Affects: ch. 1, 2.2,
    2.12.
15. Question 3 is a remodelled A320, not a clean sheet: fixed identity (class A), design variables
    in narrow bounds (class B), behavioural constraints (class C), as in §1.5; cruise 0.76–0.80 and
    FL330–FL390; MTOW within 73.5–79 t. 15 Dec 2026, Ángel. Affects: ch. 1, 2.3, 2.7, 2.10, 4, 8.
16. Tolerances: ceo $\pm 3$ % (calibrated, so close to the data, whose reading error is below 1 %,
    while conceptual physics is good to a few per cent); neo $\pm 5$ % (prediction without fit);
    $K_{neo}/K_{ceo}$ within 21 $\pm$ 3 points, so that the model error stays well below the effect
    studied (about 15–21 %). Revised only with a written reason. 15 Dec 2026, Ángel. Affects:
    ch. 6, 7.
17. Gate dates, report in English (primer in Spanish) and configuration with frozen dataclasses
    and PyYAML confirmed. 15 Dec 2026, Ángel. Affects: ch. 1, 5, 8.
18. A320 wing values closed now, not in #39: 122.4 m², AR 9.40, sweep 24° 58 min, taper 0.25,
    t/c 15.15 / 11.75 / 10.84 %, mean 11.9 %; aspect-ratio bound from the 36 m span minus the
    sharklets. 15 Dec 2026, Ángel. Affects: ch. 1.5, 2.3, 2.4.
19. Core contracts (#8): exact-string units, `float`/`ndarray` values, disciplines named in YAML by
    import path, relative MDA residual guarded by `ref`; reference
    `docs/knowledge/spec/2.2-mdo-core.md`. 15 Dec 2026, design session. Affects: ch. 2.2.
20. Fan sized at top of climb with one factor calibrated on the CFM56-5B4; engine weight by Drela's
    historical law with one technology factor per engine; LEAP weight used as published (#19,
    `docs/knowledge/spec/2.5-propulsion.md`). 15 Dec 2026, design session. Affects: ch. 2.5.
21. Wing planform modelled as the reference trapezoid, no kink; wetted areas from Sforza (2025);
    nacelle width ratio and engine-axis height per engine from the Airbus AC, not the 1.22 rule
    (the neo raised the axis by 0.135 m) (#16). 15 Dec 2026, design session. Affects: ch. 2.4.
22. Reference YAML keys carry their unit suffix (`_nd` dimensionless); the loader converts to SI and
    renames the suffix; `mission.yaml` holds only sourced values until #24 (#14, #15). 15 Dec 2026,
    design session. Affects: ch. 2.1, 2.3.
23. Question 2 formulation (#35): A320neo in the fixed mode with the stage-2 knobs; minimum trip
    fuel on the Lido JFK–DEN mission (not range at point A, where the engine weight only takes
    payload); BPR and TOC thrust as design variables (rubber engine at LEAP-1A26 technology), the
    thrust set by absolute requirements (CS-25 climbs, ceiling at FL350, TOFL no worse than the
    modelled neo); engine axis of the neo, $h_{min}$ 0.457 m (18 in, Guynn et al. 2013) swept
    0.44–0.56 m; gate G4 adds the SLSQP multiplier cross-check, the envelope check of the clearance
    multiplier and the FPR range of Guynn et al. Contract `docs/knowledge/spec/2.11-question2.md`.
    18 Dec 2026, design session (AH: 1a–6a). Affects: ch. 1, 1.5, 2.11, 6.
24. Question 2 on a mission mix (#105): the objective is the trip fuel averaged over Hornung's
    stage-length distribution (Aircraft Design Advanced, lecture 2, slide 35; five representative
    missions, open bin at Lido JFK–LAX), Lido payload on every mission; the ceiling is required on
    every flight up to 1 500 NM (93 % of departures), checked on a requirement mission at that
    edge, and the neo's design range (AC point A, 79 t) is kept; BPR bounds 5.7–15.0 (15: lowest
    direct-drive FPR of Guynn et al. 2013). JFK–DEN (#36) becomes a sensitivity. 19 Dec 2026,
    design session (AH). Affects: ch. 1, 2.11.
25. Question 3 formulation (#39): minimum weighted trip fuel on the mix with engine, wing and one
    cruise point free; Korn's drag-divergence law with sweep instead of Torenbeek 7-38, only here;
    MTOW 79 t with MLW and MZFW anchored on the neo; field lengths and block time no worse than the
    neo; balance no worse than the neo with the tail fixed; the gain measured against the
    engine-only optimum; a margin check decides how the question is stated. The neo's landing lift is
    set on its published approach speed (it cancels in the gain). Contract
    `docs/knowledge/spec/2.11-question3.md`. 21 Dec 2026, design session (AH: 1a–13a). Affects: ch. 1,
    1.5, 2.6, 2.7, 2.11, 6.

26. Verdict of the margin check (#118): one case of 47 saves less than 1 % (−0.966 %), so by the rule
    of decision 25 question 3 is stated as the distance of the neo to its constrained optimum. An
    optimum at the tropopause, where the ISA has a kink, is judged from both sides, also in #40
    (`D-AH-20261221-1500-1`). 21 Dec 2026, AH (PR #124 accepted). Affects: ch. 1, 2.11.

# Facts to re-check {-}
| Fact | Status (checked 14 Dec 2026) | How to re-check |
|---|---|---|
| Reserves policy behind the Airbus payload–range curves | not read | Airbus AC §3-2 notes (#24) |
| A320 wing data (§1.5) | closed 15 Dec 2026 from two Airbus training documents and Jenkinson; only 122.4 vs 122.6 m² differs (0.2 %) | an official Airbus document with the wing geometry, if one appears |
| LEAP-1A26 take-off thrust | 26 000 lbf, secondary source | EASA TCDS E.110 table |
| CFM56-5B cruise TSFC; OPR and $T_{t4}$ at cruise of both engines | estimates | engine manufacturer data, Jane's, papers |
| Nacelle clearance 0.56 / 0.46 m | read on 15 Dec 2026 in AC §2-3 (FIGURE-2-3-0-991-032-A01) and the nacelles in §2-12 (-028-A01, -055-A01) | done |
| Sellar optimum $f^*=3.18339$ at $z=(1.9776, 0)$, $x=0$ | literature value | OpenMDAO Sellar documentation |
| Python 3.13 wheels for openmdao 3.45 and pymoo 0.6.2 | checked 15 Dec 2026: cp313 win_amd64 wheels for numpy 2.5.5, scipy 1.18.1, pyyaml 6.0.5, matplotlib 3.11.2, pymoo 0.6.2; openmdao 3.45.2 is pure Python | install in the `.venv` (#6) |
| Raymer formulas (wing weight, form factors, $c_f$) | quoted from memory | Raymer 6th ed. |
| Torenbeek fuel-volume correlation; $V_{REF}\ge1.23V_{SR0}$ | from memory | Torenbeek; CS-25.125 |
| Sharklet effect 3.5 % beyond 2 800 km | Airbus via secondary source | Airbus press material |
| GitHub Pages on a private repository | paid plans only | GitHub docs at G6 |

# Risks and mitigations {-}
| Risk | Mitigation (issue or gate) |
|---|---|
| The schedule ($\approx$ 80 h to G6, $\approx$ 60 h to the MVP, over Christmas) slips | MVP line at G4; question 3, OpenMDAO and publication can move into January without touching the MVP |
| The ceo calibration is not identifiable (several knobs fit the same points) | #28 fixes knobs vs targets before coding; keep the number of knobs below the number of independent targets; report sensitivities |
| The neo prediction misses because of the engine technology inputs, not the method | technology parameters from published data only (decision 13); report the error split by cause in #33 |
| Fan sizing gives wrong absolute diameters (primer §3.4) | #19 chooses the sizing condition; calibrate the sizing constant on the CFM56 (68.3 in), check the LEAP (78 in) |
| MDA does not converge in corners of the design box | grid check in #29; Broyden (#10); bounds narrowed if needed |
| Noisy finite differences or unscaled problem give false convergence | FD step study and scaling are part of the core (#11) |
| Copyright of data and of the primer's sources blocks publication | no PDFs committed; numbers with citations; consent from the Starship authors before G6 (#50) |

# Open points {-}
Blueprint approved on 15 Dec 2026 (v1.1); no **before** point is left. Open as design tasks:

- Design mission for questions 2 and 3 (payload and range; e.g. 150 passengers at 2 500 NM) — #35.
- Calibration knobs and which Airbus data are kept out for validation — #28.
- Licence for the public repository (MIT proposed) and consent of the Starship authors — #50.
