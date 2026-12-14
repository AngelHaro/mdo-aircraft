# Strategy

Implementations in order, **one line per step issue**. The exact design of each step lives in its
step spec (`plans/<issue>-<slug>.md`, written in a design session; method:
`.jaro/method/METHOD.md`). Keep this file compact: no plans here. Source: blueprint v1.2,
*Implementations* (issue order, gates and hours stay in the blueprint).

| ID | Implementation | Done when | Depends | Step spec | Status |
|---|---|---|---|---|---|
| S0 | Environment and skeleton | repository on GitHub, CI green, Sphinx skeleton builds, Jaro installed, issues created | – | — | in progress |
| S1 | MDO core | Sellar solved with MDF and IDF, every MDA solver tested | S0 | — | planned |
| S2 | Common, data and geometry | ISA, loader and geometry tested; ceo clearance reproduced | S0 | — | planned |
| S3 | Propulsion | cycle, sizing, weight and lapse tested; CFM56-like and LEAP-like engines reproduced | S2 | — | planned |
| S4 | Aerodynamics, weights, mission, constraints | each discipline passes its standalone test | S2, S3 | — | planned |
| S5 | Aircraft model and ceo calibration | gate G2 | S1, S4 | — | planned |
| S6 | Question 1 | gate G3 | S5 | — | planned |
| S7 | Question 2 (MVP) | gate G4 | S6 | — | planned |
| S8 | Question 3: remodelled A320 | MDF vs IDF table and Pareto front produced; active identity bounds reported | S7 | — | planned |
| S9 | OpenMDAO check | comparison table produced | S5 | — | planned |
| S10 | Report, documentation, publication | gate G6 | S8, S9 | — | planned |
