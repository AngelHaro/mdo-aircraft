# Specifications

Copied from the blueprint (`docs/blueprint/blueprint.md`, v1.3.1, chapters 1–7). The blueprint is
the record of how the plan was decided; this file is the specification code follows. Change
both together. Primer = `docs/primer/primer.tex`.

## 1. Objective

### Objective
A personal learning project of Ángel Haro Solís (MSc Aerospace, TUM), secondary to the
coursework but held to the standard of a technical study. The repository `AngelHaro/mdo-aircraft`
contains a Python package `mdo` with a generic MDO core and an aircraft model of the A320ceo/neo,
the studies that answer three questions, and the documents that explain them (primer, Sphinx
documentation, technical report).

### How it works in general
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
  the engine size (TOC thrust, a rubber engine) that minimise the trip fuel averaged over the
  stage-length distribution of the A320 class (Hornung, slide 35) are found under the CS-25 climb,
  take-off, thrust-ceiling and nacelle ground-clearance constraints, with the ceiling required on
  every flight up to 1 500 NM and the neo's design range kept; the clearance multiplier says how
  much fuel each centimetre of landing gear is worth. JFK–DEN (#36) is a sensitivity
  (`docs/knowledge/spec/2.11-question2.md`, #35, #105).
- **Question 3, remodelled A320:** engine, wing and cruise point are optimised together inside
  the A320 identity of §1.5 (same fuselage, tail, gear and airports), under the requirements the neo
  meets and with its balance kept, with MDF and IDF architectures and a fuel–time Pareto front. The
  gain is measured against the neo with only its engine optimised, and is stated as **the distance
  of the neo to its constrained optimum**: −1.22 % of weighted trip fuel at the nominal model,
  −0.97 to −2.20 % within its uncertainty (margin check #118, tail arm of #141;
  `docs/knowledge/spec/2.11-question3.md`, #39).
- **After:** once our own results exist, the same problem is rebuilt in OpenMDAO only to check
  them, and the results go into a LaTeX
  report and the Sphinx documentation, for Ángel's own record: nothing is published (decision 27).

### Final goal and milestones
Final goal: **by 17 January 2027, a private repository whose one-command studies answer the
three questions, with a technical report and its documentation; the A320neo payload–range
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
| G6 | Sun 17 Jan 2027 | Technical report, Sphinx documentation built in CI, 3D geometry, A321 cross-check |

**MVP (G4):** questions 1 and 2. A calibrated model that explains the real re-engining and an
optimisation with a real geometric constraint is already a complete small study. Question 3, the
OpenMDAO comparison and the report are not conditions for it.

### Out of scope (for now)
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

### What stays A320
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

## 2. Scope

Every part the software builds, one line each, detailed below. All parts are new; their physics is
in the primer and their design task (chapter 8) details the contract before the first step.

| § | Part | Summary | Status |
|---|---|---|---|
| 2.1 | Common utilities | Units, ISA atmosphere, constants, sourced YAML loading | new (ISA prototype in `make_artifacts.py`) |
| 2.2 | MDO core | Variables, disciplines, MDA solvers, MDF/IDF drivers, derivatives, optimality report | new |
| 2.3 | Reference data | A320ceo/neo, engines and mission assumptions with sources | built (#15); reserves and field curves (#24) |
| 2.4 | Geometry | Wing planform, fuselage, nacelle, ground-clearance geometry | new |
| 2.5 | Propulsion | Turbofan cycle, fan sizing, engine and nacelle weight, thrust lapse | prototype in primer §3.4 |
| 2.6 | Aerodynamics | Drag build-up, Oswald factor, wave drag, polar | new |
| 2.7 | Weights | Empty-weight split, wing weight, fixed and remodelled modes | new |
| 2.8 | Mission and performance | Breguet mission, reserves, payload–range, block time, field and climb performance | new |
| 2.9 | Constraint set | CS-25 and geometric constraints as scaled $g_j(x)\le0$ | new |
| 2.10 | Aircraft model and calibration | Assembly into the MDA, ceo/neo variants, calibration routine | new |
| 2.11 | Studies | Questions 1–3 and the A321 cross-check: scripts, results, figures | question 1: neo prediction (#32), decomposition (#33), stage 2 with the LEAP knob fitted on Lido (#97); question 2 formulation (#35) and study (#36); questions 1 and 2 on the stage-length mix (#106, #105); question 3: margin check (#118), optimum (#40), MDF against IDF (#41), fuel–time front (#42); A321 cross-check (#46); the two drag-divergence laws compared (#145) |
| 2.12 | OpenMDAO check | Sellar and the aircraft MDF rebuilt in OpenMDAO, only to check our results | built (#44) |
| 2.13 | Documents | Primer, Sphinx documentation, technical report | primer v0.9 built |

### Common utilities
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

### MDO core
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

### Reference data
**Purpose.** The public facts about the two aircraft and engines, in one place, each with its
source and the date it was read.

**Contract.** `config/reference/` holds `a320_airbus_ac.yaml` (Airbus AC rev. May 2023: clearances,
approach speeds, payload–range points, take-off and landing field curves), `a320ceo.yaml`, `a320neo.yaml` (EASA TCDS A.064 weights,
MMO, ceiling, fuel), `engines.yaml` (EASA TCDS E.003 for the CFM56-5B4 and FAA TCDS E00089EN for the LEAP-1A26:
weights, take-off thrust, fan diameters, BPR; see `docs/knowledge/spec/2.5-propulsion.md`),
`mission.yaml` (Roskam segment fractions, the reference cruise point and the reserves policy:
EASA basic fuel scheme with a 200 nm alternate, because the Airbus AC states none; #24),
`a320_identity.yaml` (class A of §1.5 and the bounds of class B, each with its reason). The A321
data of the cross-check live in `config/a321/a321.yaml` (#46), not here: a new file in this folder
would change the configuration hash of every committed result. Units in the key name (`_m`, `_kg`, `_nm`); converted to SI at load. Fuel mass from
volume with the Airbus AC density 0.785 kg/l (`a320_airbus_ac.yaml` `fuel`, #25).

**Rules.** No value without `source` and `read_on`. Values marked "(a verificar)" in the primer
carry `status: to_check`. No Airbus or course PDF is committed, only the numbers and the citation.

**Source and status.** `a320_airbus_ac.yaml` built (primer Table 5, Table 10). The rest is copied
from primer Table 10 by #15.

### Geometry
**Purpose.** Turns design variables into the lengths, areas and positions that aerodynamics,
weights and constraints need, so that none of them computes geometry on its own.

**Contract.** Inputs: $S$, $AR$, $\Lambda_{1/4}$, mean $t/c$, $D_{fan}$; taper fixed at the A320
value of §1.5. The planform is the **reference trapezoid** defined by $S$, $AR$, $\lambda$ and
$\Lambda_{1/4}$ (design session 15 Dec 2026): the Airbus reference area belongs to a reference
wing, the real cranked chords (6.07 / 3.76 / 1.50 m, MAC 4.19 m) are kept as data and the
trapezoid's MAC (4.04 m at the A320 point) is reported against them; no kink is modelled.
The **drawn wing** (`planform.py`, #142) is only for the figures: the cranked wing with the same area, span and
sweep, the kink and chord ratios of the A320 and its MAC quarter chord fixed. It feeds nothing back into the
model. Equations, hypotheses and the check against Airbus: `docs/knowledge/spec/2.4-geometry.md`; its data:
`config/geometry/a320_drawing.yaml`.
Outputs: wing span and total span with sharklets (+1.89 m), root and tip chords, MAC, wetted areas
of wing, fuselage and tails (Sforza 2025 correlations; fuselage and tails fixed at the A320
values), nacelle diameter, length and wetted area, and the nacelle low-point height
$h_{clear}=h_{axis}-D_{nac}/2$ (primer eq. 44). The nacelle width ratio $D_{nac}/D_{fan}$ and the
engine-axis height at MRW are measured data of each engine, from the Airbus AC (sections 2-12 and
2-3), not the 1.22 rule: CFM56-5B 2.1 m (1.21 $D_{fan}$), LEAP-1A 2.60 m (1.31 $D_{fan}$). With the
airframe heights unchanged from ceo to neo, the neo raised the engine axis by 0.135 m (design
session 15 Dec 2026). How the axis may move with BPR is decided in #35.

**Rules.** Pure geometry: no aerodynamic or weight correlations.

**Source and status.** Built (#16; drawn wing #142). Primer §4, §7.6, Table 10; Sforza, *Wetted and projected area
relationships in commercial airplane design*, Aerospace 12(6) 462, 2025.

### Propulsion
**Purpose.** The engine as a model with one design variable (BPR), technology parameters (OPR,
$T_{t4}$, component efficiencies) and the outputs that couple with the airframe.

**Contract.** Design point: `cycle(M0, h, BPR, OPR, Tt4, tech) -> TSFC, F_N/m, eta_0, eta_p, FPR*`
with FPR chosen for minimum TSFC (primer §3.4). Sizing: fan diameter at top of climb (FL350,
M 0.80, ISA, maximum climb thrust) through the mass flow and the fan-face continuity relation, one
diameter factor calibrated on the CFM56-5B4 (68.3 in); the LEAP-1A26 diameter is a prediction.
Weight: Drela's historical law on corrected core flow, OPR and BPR (TASOPT 2016, eq. 1, Table 2)
plus 10 % accessories, times one technology factor per engine from its certificate weight (no
homogenisation of the LEAP fluids, about 1 %). Decided by #19: `docs/knowledge/spec/2.5-propulsion.md`.
Off-design (#20): every maximum rating keeps the corrected fan flow of
the sizing point (TUM Flight Propulsion lecture 6, Mach-number similitude) with the specific thrust
of the cycle at each condition; take-off `T_t4` = climb `T_t4` + `Delta T_t4`, calibrated on the
CFM56-5B4 TOC/take-off thrust pair. Nacelle and pylon weights from Drela (TASOPT 2016, eqs. 21–32).
Discipline wrapper: inputs BPR, top-of-climb thrust per
engine (`thrust_toc_n`, a parameter or a design variable, never computed from the drag), cruise $M$
and $h$, $M(V_2)$; outputs TSFC, FPR, $D_{fan}$, engine, nacelle and pylon weights, and the
available thrust at take-off, at $V_2$ and in climb at the cruise point.

**Rules.** No component maps. Technology parameters are inputs from `engines.yaml`, never fitted to
the neo payload–range data (that would make question 1 circular).

**Source and status.** Prototype in `make_artifacts.py` reproducing primer Table 3
(TSFC 15.2 → 13.0 g/(kN s)). TUM Flight Propulsion ch. 3, 4, 6.

### Aerodynamics
**Purpose.** The cruise polar and the low-speed figures that the mission and the constraints need.

**Contract.** Inputs: geometry outputs, $M$, $h$, $C_L$. Outputs: $C_{D0}$ by the Roskam
component build-up of the course notes (AAF tema 5: flat-plate $c_f$, form factors, DATCOM $R_{LS}$
and $R_{WB}$, nacelles on the inlet-lip thickness) times a calibration factor $k_{C_{D0}}$, Oswald
factor (Nita–Scholz), drag-divergence Mach by Torenbeek eq. 7-38 with a calibrated $M^*$ and wave
drag by the Lock form of AAF tema 5, $C_D$, $L/D$; $C_{L,max}$ clean and per high-lift configuration
by AAF tema 13 with one lumped factor per configuration calibrated on the A320 VS1g stall speeds.
Buffet-onset $C_L(M)$ at 1.0 g by the Bérard–Isikveren (2009) transfer of the A320 FCOM
buffet-onset curve as seed (sweep and tip-thickness factors; output `cl_buffet` at the cruise
Mach). Methods and decisions:
`docs/knowledge/spec/2.6-aerodynamics.md`.

**Rules.** Nacelle drag enters only through the nacelle wetted area and its form factor (the lip
thickness rule of primer §4.1); no hidden nacelle penalty elsewhere.

**Source and status.** Built in #22 (`src/mdo/aircraft/aero/`): A320 cruise $C_{D0}$ 0.01713
inside AAF's 0.014–0.020, $e$ 0.833, approach speed within 0.2 % of the Airbus AC (ceo).
Primer §4; order-of-magnitude checks in primer Table 4. Buffet onset built in #73: the A320
target returns the FCOM chart (C_LB 0.832 at M 0.78).

### Weights
**Purpose.** Empty weight and its split, so that wing and engine changes are paid for correctly.

**Contract.** $w_{OE}=w_{rest}+w_{wing}+w_{prop}$ with $w_{rest}$ fixed from the ceo calibration,
$w_{wing}$ from Torenbeek (1976) eq. 8-12 with the maximum zero-fuel weight as reference weight
and $n_{ult}=1.5\cdot 2.5$ (CS 25.337(b), CS 25.303), $w_{prop}=2\,(W_{eng}+W_{nac}+W_{pylon})$.
Two modes: **fixed** (the A320 wing for ceo and neo; MTOW, MLW, MZFW from the type certificate of
the variant) and **remodelled** (the wing follows the design; MZFW = ceo MZFW + the change of wing
and propulsion weight, solved by bisection, so the A320 structural payload is kept; MLW = MZFW +
3.5 t; MTOW is a coupling variable from the mission, bounded by the type-certificate range of
§1.5 as a constraint). Details and validation: `docs/knowledge/spec/2.7-weights.md`.

**Rules.** Only wing and propulsion group vary with the design; everything else is the calibrated
constant.

**Source and status.** New. Primer §5.

### Mission and performance
**Purpose.** Turns the coupled aircraft into the quantities the questions ask for: fuel, range,
time, field and climb performance.

**Contract.** Mission: Roskam fractions for taxi, take-off, climb, descent and landing (primer
§5.1), Breguet cruise at constant $C_L$ or by altitude steps, reserves per `mission.yaml`; outputs
mission fuel, block time, range for a given payload and take-off weight. Payload–range points A,
B, C (primer eq. 36–37) and the parameter $K$ (eq. 38). Performance: second-segment and approach
climb gradients, take-off and landing field lengths with $K_{to}$, $K_l$ (primer eq. 41),
approach speed, thrust and buffet ceilings.

Mission as built in #25 (`src/mdo/aircraft/mission.py`, details in
`docs/knowledge/spec/2.8-mission.md`): Breguet cruise at constant $C_L$ and $M$ (cruise climb)
over the whole stage distance, the altitude input being the initial cruise altitude at the top of
climb and $C_L$ computed from the TOC weight; the Roskam fractions charge only the fuel of the
short segments (one factor `k_short_segments` scales it); TOW is the brake-release weight.
Reserves: EASA basic scheme with 3 % contingency (the "JAR3%, 200 nm alternate" profile of the
Airbus charts), 200 nm alternate and 30 min hold, computed with the same model in the phase order
of AAF tema 8 and scaled by one factor `k_reserve` (calibrated in #28); the 5 min contingency
minimum is not modelled. Closed forms for range at given TOW and ZFW and for TOW at given range.
Points (TOW, ZFW): A (MTOW, MZFW), B (MTOW, MTOW − MFW), C (OEW + MFW, OEW), design (TOW for the
design range, ZFW = OEW + design payload; named `mtow_kg` in the remodelled mode). Block time =
stage distance / cruise TAS.

**Rules.** No weight or drag correlation here: it consumes the outputs of 2.5–2.7.

Performance as built in #26 (`src/mdo/aircraft/performance.py`, details in
`docs/knowledge/spec/2.9-performance-constraints.md`): two disciplines. `SpeedsDiscipline` gives
V2 = `v2_factor` VS1g (≥ 1.13, CS 25.107), its Mach number for propulsion, the approach-climb
speed 1.41 VS1g in CONF 3, $V_{REF}$ = 1.23 VS1g in FULL and the $C_L$ of the three climb points;
`PerformanceDiscipline` gives the second-segment (OEI), approach-climb (OEI) and landing-climb
(AEO) gradients with the low-speed polar of Scholz (ch. 5.4), the take-off and landing field
lengths of AAF tema 7 ($K_{TO}$, $K_L$ required), the thrust-ceiling ratio (300 ft/min at maximum
climb thrust, at the TOC), the 1.3 g buffet ratio at the TOC and the fuel-volume and
landing-weight ratios. The aerodynamic discipline adds `cl_max_approach` and `cd0_low_speed`; the
wing fuel capacity (Torenbeek eq. 7.35 on the wing tanks, fixed centre tank) is in
`geometry.py`. Field quantities at ISA sea level; thrusts per engine.

**Source and status.** Mission built in #25; performance built in #26. Primer §5, §6, §7.1, §7.3.

### Constraint set
**Purpose.** All constraints of primer Table 6 and Table 9 in one place, each as a scaled
$g_j(x)\le0$ with its source, so that every study switches them on by name.

**Contract.** `constraints(names, limits=None) -> list[Constraint]` (`src/mdo/aircraft/constraints.py`,
#26): each a core `Constraint` named after the discipline output it bounds, with its limit,
`ref` (scaling) and `source`, from the registry `CONSTRAINT_SPECS`; limits that only a study knows
(field lengths, nacelle clearance, reference block time) are given in `limits`, and the identity
limits (span, MTOW band) are read from `a320_identity.yaml`. The outputs come from
`SpeedsDiscipline` and `PerformanceDiscipline` (§2.8) and, for span and clearance, the geometry
discipline of #29. $M\le M_{MO}-0.02$ is the class-B upper bound of `mach_cruise` (0.80), not a
constraint, since core constraints apply only to outputs. Includes: second segment $\ge$ 2.4 %, approach climb $\ge$ 2.1 %, landing climb
$\ge$ 3.2 %, take-off and landing field lengths, approach speed $\le$ 141 kt (ICAO category C),
thrust ceiling, buffet margin 1.3 g, fuel volume, landing weight $\le$ MLW, span $\le$ 36 m,
nacelle clearance $\ge$ $h_{min}$, MTOW within 73.5–79 t, block time $\le$ $t_{ref}$. No KS aggregation (#26): with the constant-$C_L$ cruise of #25 the top of climb is the
critical point and no maximum along the mission remains to aggregate; KS (primer §8.10) comes
back with a step-altitude cruise.

**Rules.** A constraint never clips or saturates silently; infeasibility is reported.

**Source and status.** Built in #26 (`docs/knowledge/spec/2.9-performance-constraints.md`). Primer §7.

### Aircraft model and calibration
**Purpose.** The coupled A320 model and the procedure that fixes its unknown parameters on the ceo
only.

**Contract.** `build_aircraft(variant, mode="fixed", point="A", reference_dir, knobs,
design_variables, design_payload_kg, design_range_m, constraint_names, constraint_limits,
weights) -> Problem` (`src/mdo/aircraft/model.py`, #29; details in
`docs/knowledge/spec/2.10-model.md`; `weights` replaces the certificate weights, fixed mode):
`variant` `ceo` or `neo` (the A321 runs through `mdo.aircraft.a321`, #46); `mode` `fixed` (certificate weights, questions
1–2), `anchored` (wing weight, MZFW and MLW follow the wing from the neo's certificate, MTOW fixed;
question 3) or `remodelled` (the same from the ceo, MTOW from the design mission; needs
`point="design"`; no published study uses it); `point` A, B, C or `design`. Disciplines in order: propulsion,
geometry, aerodynamics, weights, mission, speeds, performance; `solve_aircraft` runs the MDA
(Gauss–Seidel by default). Coupling variables: `mtow_kg` (from weights, or from the mission in
the remodelled mode), `mach_v2`, `fan_diameter_m`, `cl_cruise`, `lift_to_drag`, the polar and
$C_{L,max}$ terms, the engine weights and thrusts, `oew_kg`, `mzfw_kg`, `mlw_kg`,
`fuel_capacity_kg` and the mission fuels and weights; the TOC thrust per engine is a parameter
(published for the CFM56, the #20 prediction for the LEAP) or, with `thrust_toc_bounds_n`, a design
variable (questions 2 and 3). `calibrate() -> CalibrationResult`
(#30, `src/mdo/aircraft/calibration.py`; contract `docs/knowledge/spec/2.10-calibration.md`, #28)
fixes one knob per datum, in order: $M^*$ (Ciornei's A320 $M_{DD}$), $k_{C_{D0}}$ (thrust-limited
edges of the FCOM cruise table), installed-TSFC factor $k_{TSFC}$ (its fuel flows),
`k_short_segments` (ceo 78 t payload–range chart), $K_{TO}$, `v2_factor`, $K_L$ (AC field curves);
`k_reserve` = 1 and $w_{rest}$ from the chart OEW are fixed. Chart points are evaluated at each
chart's own weights. It reports per-datum estimates, residuals, the sensitivity matrix and its
condition number. Stored in `config/calibration/ceo.yaml`.

**Rules.** Calibration uses ceo data only. The neo inherits the airframe parameters unchanged;
only data that Airbus or EASA publish for the neo (weights, engine) change.

**Source and status.** Built: assembly in #29, calibration in #30 ($M^*$ 1.2450, $k_{C_{D0}}$
1.1032, $k_{TSFC}$ 1.1449, `k_short_segments` 0.1387, $K_{TO}$ 0.2060 m³/N, `v2_factor` 1.2130,
$K_L$ 0.7567 m³/N, $w_{rest}$ 29 685 kg; ceo chart points within 1.9 %), read with
`mdo.aircraft.calibration.load_knobs()`. Primer §6 (first calibration: $K_{ceo}$ = 12 391 NM,
$K_{neo}$ = 15 017 NM, +21 %).

### Studies
**Purpose.** One folder per question; each produces its numbers and figures with one command.

**Contract.** `studies/q1_validation/`, `studies/q1_mission_mix/`, `studies/q2_bpr/`,
`studies/q2_mission_mix/`, `studies/q3_remodelled/`, `studies/x_a321/`, `studies/x_drag_law/`: a `run.py` and a `study.yaml`; outputs in `results/<study>/` (CSV/JSON with the
git commit and configuration hash, and figures). Small results are committed; large sweeps are not.
`q1_validation/run.py [--out DIR] [--only {prediction,decomposition,all}] [--stage {1,2,both}]`
calls `mdo.aircraft.question1.predict_neo` and `decompose_gain` and writes `prediction.json`,
`payload_range.png`, `decomposition.json` and `decomposition.png` (stage 1, #32/#33) and the same
files with `_stage2` (stage 2, knobs of `config/calibration/neo.yaml`, #97); contract and results
in `docs/knowledge/spec/2.11-question1.md`. `q1_mission_mix/run.py [--out DIR]` calls
`mdo.aircraft.question1.weighted_gain` on `load_mission_mix()` and writes
`decomposition_mix.json` and `decomposition_mix.png` (#106). `python -m mdo.aircraft.question1 --fit-leap-tsfc`
writes `neo.yaml`. Question 2 (`q2_bpr/`): formulation, constraints and gate G4 in
`docs/knowledge/spec/2.11-question2.md` (#35);
`q2_bpr/run.py [--out DIR] [--only {optimum,bpr,sensitivities,all}]` calls
`mdo.aircraft.question2` and writes `optimum.json` (with the G4 verdict),
`clearance_sweep.json`, `clearance_value.png`, `bpr_sweep.json`, `bpr_trade.png` and
`sensitivities.json` (#36).
`q2_mission_mix/run.py [--out DIR] [--only {optimum,bpr,sensitivities,all}] [--n-starts N]` calls
`mdo.aircraft.question2_mix` on the mix of `stage_length_distribution.yaml` and writes
`optimum.json` (with the G4 verdict), `clearance_sweep.json`, `bpr_sweep.json`,
`sensitivities.json` and `bpr_trade.png` (#105).

Question 3 (`q3_remodelled/`): formulation, constraints, reference and margin check in
`docs/knowledge/spec/2.11-question3.md` (#39). `q3_margin/run.py [--out DIR] [--cases NAME ...]` calls
`mdo.aircraft.question3_margin` and writes `margin.json` and `margin.png` (#118).
`q3_remodelled/run.py [--out DIR] [--only {exploration,optimum,split,all}] [--n-starts N]` calls
`mdo.aircraft.question3_study` and writes `exploration.csv`, `exploration.json`, `ranking.png`,
`optimum.json`, `gain_split.json` and `gain_split.png` (#40).
`q3_mdf_idf/run.py [--out DIR] [--only {aircraft,pair,all}] [--n-starts N]` calls
`mdo.aircraft.question3_architectures` and writes `comparison.json` and `coupling.png` (#41).
`q3_pareto/run.py [--out DIR] [--only {front,reference,nsga2,all}]` calls
`mdo.aircraft.question3_pareto` and writes `front.json`, `nsga2.json`, `front.png` and
`cost_index.png` (#42).

A321 cross-check (`x_a321/`): `x_a321/run.py [--out DIR]` calls `mdo.aircraft.a321.cross_check` with the
A320 knobs, at the A320 wing area and at 128 m², and writes `cross_check.json` and
`payload_range.png` (#46); method, results and limits in `docs/knowledge/spec/2.11-a321.md`.

Drag-divergence laws (`x_drag_law/`): `x_drag_law/run.py [--out DIR] [--only {fit,questions,all}]` calls
`mdo.aircraft.drag_law`: it fits the laws of Torenbeek and Korn to the 29 aircraft of
`config/drag_law/ciornei_2005.yaml`, solves questions 1 and 2 with each law and the frozen knobs, and writes
`drag_law.json` (#145). It also fits `torenbeek_1988`, the form that Ciornei evaluates (fit and trend only).
`--only fit` and `--only questions` need an `--out` other than the results folder. Results in `docs/knowledge/spec/2.11-question3.md`, *Drag-divergence law*.

Drawings (`x_geometry/`): `x_geometry/run.py [--out DIR]` draws the A320ceo, the A320neo and the `best` of
`results/q3_remodelled/optimum.json` with `mdo.aircraft.planform` and writes `geometry.json`, `planform.png`,
`sections.png` and `nacelles.png` (#142); contract in `docs/knowledge/spec/2.4-geometry.md`.

3D model (`x_openvsp/`): `x_openvsp/run.py [--openvsp DIR] [--out DIR]` builds the three aircraft of
`results/x_geometry/geometry.json` in OpenVSP with `mdo.aircraft.model3d` and `mdo.aircraft.openvsp_export`, draws them
with `mdo.aircraft.render3d`, and writes `models.json`, `aircraft.png`, `wing_change.png` and, out of git, the `.vsp3` and
STEP files in `raw/` (#143). Without OpenVSP it ends with exit code 2. Contract in
`docs/knowledge/spec/2.4-geometry.md`.

**Rules.** Studies use only the public API of `mdo`; no physics in a study script.

**Source and status.** Question 1 (#32, #33, #97, #106) and question 2 (#36, #105): built; question 3: margin check (#118),
exploration and optimum (#40), MDF against IDF (`q3_mdf_idf`, #41) and the fuel–time front
(`q3_pareto`, #42) built; A321 cross-check (`x_a321`, #46), drag-divergence laws (`x_drag_law`, #145), drawings (`x_geometry`, #142)
and 3D model (`x_openvsp`, #143) built. Formulation in
primer Table 11.

### OpenMDAO check
**Purpose.** A final check, not a source: once our core has produced its results, the same
problem with the same discipline functions is rebuilt in the reference framework to see whether it
reaches the same optimum, and to learn what a professional tool does better (coupled derivatives,
solvers). Nothing from it is used to build or tune our code; it can be dropped without affecting
any other part.

**Contract.** `mdo.omdao`: OpenMDAO components wrapping the same discipline functions; Sellar and
the aircraft MDF (the open mission of #41 and question 3); a comparison table (optimum, derivatives,
multipliers, evaluations, time). `x_openmdao/run.py [--out DIR]
[--only {sellar,open_mission,question3,all}]` calls `mdo.omdao.comparison` and writes
`results/x_openmdao/comparison.json`. Detail and results: `docs/knowledge/spec/2.12-openmdao.md`.

**Rules.** Only this package imports `openmdao`; it is an optional dependency. It starts only
after S5 and never changes code outside `mdo.omdao`. Files outside the package: `conftest.py` (skips it
when the extra is missing), the mock in `docs/sphinx/conf.py` and the study `studies/x_openmdao/`.

**Source and status.** Built (#44), gate G5 met. OpenMDAO 3.45.2 (PyPI, checked 14 Dec 2026).

### Documents
**Purpose.** The written evidence: what was learned, what was found, and how to run it.

**Contract.** `docs/primer/` (knowledge, Spanish, LaTeX; already v0.9), `docs/sphinx/` (API and
theory pages, English, built in CI and read locally), `docs/report/` (technical
report, LaTeX, English), `docs/blueprint/` (this document).

**Rules.** Every figure in the report is produced by a study script; no hand-edited numbers.

**Source and status.** Primer built; the rest new.

## 3. Architecture

### Process model
Everything runs on Ángel's Windows laptop (Python 3.13, `.venv`, VS Code) and on GitHub Actions
(Ubuntu) for CI. Single process, no concurrency. Studies are batch scripts; the heaviest (DoE and
NSGA-II of question 3) are a few thousand MDA evaluations of an algebraic model, minutes on a
laptop. Development steps are built by Jaro (Claude Code) from GitHub issues and reviewed by
Ángel in pull requests.

### Components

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
| `src/mdo/omdao/` | laptop, CI (job of the studies) | OpenMDAO check (2.12) |
| `docs/` | laptop, CI (Sphinx) | Documents (2.13) |

### Data flow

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

## 4. Module rules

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

## 5. Technology stack

| Area | Choice | Licence / note |
|---|---|---|
| Language | Python 3.13 exactly, `.venv` from `py -3.13` (Windows) | decision 4 |
| Numerics | numpy 2.x, scipy $\ge$ 1.15 (SLSQP, Broyden, `qmc` Latin hypercube) | BSD |
| Configuration | PyYAML; frozen dataclasses (no pydantic) | MIT; decision 17 |
| Figures | matplotlib | PSF-based |
| Multi-objective | pymoo (NSGA-II), question 3 only, optional extra `[moo]` | Apache-2.0 |
| Reference framework | OpenMDAO 3.45.x, optional extra `[omdao]` | Apache-2.0; in CI, only in the job of the studies |
| 3D geometry | OpenVSP 3.57.1, only for `x_openvsp`; a program found by `OPENVSP_DIR` | NASA Open Source Agreement; not a Python dependency, not in CI |
| Tests and lint | pytest, ruff 0.17.6 (pinned) | MIT |
| Documentation | Sphinx (theme and extensions from `/daily:sphinx-docs`), LaTeX with latexmk | – |
| Agents | Jaro (Claude Code) for steps; GitHub Actions CI | – |

A new dependency inside this stack is approved by Ángel in the pull request; one outside it needs a
decision issue first.

## 6. Repository

### Tree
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
|-- studies/            2.11: q1_validation, q2_bpr, q3_remodelled, x_a321, x_drag_law, x_geometry, x_openvsp; 2.12: x_openmdao
|-- tests/              mirrors src/mdo
`-- AGENTS.md, SPECIFICATIONS.md, STRATEGY.md, COMMANDS.md (from Jaro, #5)
```

### Ownership
Solo project: Ángel owns everything. The table maps folders to parts for Jaro and for review.

| Folder | Part | Notes |
|---|---|---|
| `src/mdo/core/` | 2.2 | `risk:core`: any change runs the Sellar tests |
| `src/mdo/aircraft/propulsion/` | 2.5 | |
| `src/mdo/aircraft/model.py`, `calibration.py` | 2.10 | `risk:calibration`: re-run Q1 |
| `config/reference/` | 2.3 | `risk:data`: source required |
| `studies/` | 2.11 | |

### Project labels
| Label | Kind | Meaning | Adds |
|---|---|---|---|
| `area:core` | area | MDO core | Sellar MDF and IDF tests must pass |
| `area:aircraft` | area | Disciplines and model | standalone discipline tests |
| `area:study` | area | Study scripts | the study runs end to end |
| `area:docs` | area | Primer, Sphinx, report | docs build |
| `risk:calibration` | risk | Changes the calibrated model | re-run calibration and Q1; compare with the last result |
| `risk:data` | risk | Changes reference data | source and date in the diff |

### Large data
None. Results of large sweeps (DoE, NSGA-II populations) are git-ignored under `results/*/raw/`;
summaries (CSV/JSON under 1 MB) and figures are committed.

### Platform
Windows 11 laptop, VS Code with its integrated terminal (PowerShell; WSL only if a tool needs it),
Python 3.13 in `.venv`; GitHub private repository on the free plan (Actions with a
monthly limit of minutes). The repository stays private and GitHub Pages is not used (decision 27).

### Project parameters
| Parameter | Value | Note |
|---|---|---|
| MDA tolerance | 1e-8 relative on coupling variables | confirmed in #29 (282-point grid, ≤ 18 Gauss–Seidel iterations); tightened if derivatives are noisy |
| FD step | from the step study, default 1e-6 of the variable range | primer §8.10 |
| Calibration tolerance | $\pm 3$ % on ceo payload–range points: 78 t A, B, C (fit) and 73.5 t A, B (hold-out), at the chart weights | gate G2, decision 16, #28 |
| Validation tolerance | $\pm 5$ % on neo points (chart weights), $K_{neo}/K_{ceo}$ within 3 points of the Airbus ratio (+20.2 % by eq. 38 at the chart weights; 21 % with the primer's OEW) | gate G3, decision 16, #28 |
| Multistart | 10 starts (Latin hypercube) **(?)** | as in the Starship study |

### Conventions
- Code, comments, docstrings, Sphinx and report in English; primer and conversation in Spanish.
- numpy docstrings, type hints, ruff format and lint, pytest with doctests.
- Definition of done: CI green; standalone test for any new physics; numbers in tests cite their
  source; the study touched still runs.
- Branches `step/<issue>-<slug>`, one pull request per step, squash merge.

## 7. Validation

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
