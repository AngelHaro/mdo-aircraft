# mdo-aircraft

**How much fuel does the A320neo lose because its engine and its wing were not designed together?**

A multidisciplinary design optimisation (MDO) framework written from scratch in Python, and a study of the A320 with it: a conceptual
aircraft model of seven coupled disciplines, calibrated on the A320ceo and then used to predict the A320neo, to choose its engine and to
redesign its wing.

![The A320ceo, the A320neo and the remodelled A320, drawn in OpenVSP](results/x_openvsp/aircraft.png)

**Read the report: [Redesigning the A320 around its engine](docs/report/report.pdf)** (PDF).

## Results

| Question | Answer |
|---|---|
| **1. Can the model be trusted?** | With one correction of the cruise consumption of the new engine, fitted on published flight plans, every A320neo range is within 5 % of Airbus. The new engine saves 15.65 % of trip fuel from New York to Denver. |
| **2. Is the engine right for the old wing?** | Yes. The best bypass ratio is 10.93 and the real engine has about 11. Take-off length and climb ceiling set it, not the room under the wing. |
| **3. What is left if the wing can change too?** | A further 1.22 % of fuel, between 0.97 and 2.20 % within the uncertainty of the model. Inside the limits that make it an A320, the neo is close to its optimum. |

**What did not work.** The pure prediction of the A320neo, with nothing fitted on it, missed the 5 % target at one of its five ranges
(−5.74 %). The report shows where the error is and why the correction was needed.

![Change of the wing, to scale and magnified five times](results/x_openvsp/wing_change.png)

## Checks

- **Numerics:** OpenMDAO, with the same disciplines, reaches the same optima (relative differences below 1e-8).
- **Physics:** the A321, never used in the calibration, is predicted with a root mean square error of 1.9 % in range.
- **Code:** more than 1 000 tests, with hand calculations, analytical cases and published values.

## How it works

- `src/mdo/core/`: the MDO core. It knows nothing about aircraft: disciplines, coupled analysis (Gauss–Seidel, Jacobi, Newton, Broyden),
  MDF and IDF architectures on SLSQP, and a report of the optimality conditions of every optimum.
- `src/mdo/aircraft/`: propulsion, geometry, aerodynamics, weights, mission, low-speed performance and constraints of the A320.
- `config/`: the input data, each with its source. `studies/`: one script per question. `results/`: their numbers and figures.

## Run it

It needs Python 3.13.

```
python3.13 -m venv .venv                      # Windows: py -3.13 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"   # Windows: .venv/Scripts/python
.venv/bin/python studies/q1_validation/run.py # question 1, a few seconds
.venv/bin/python -m pytest -m "not slow"      # tests, about a minute
```

The other studies and commands are in [COMMANDS.md](COMMANDS.md).

## Documents

- [Technical report](docs/report/report.pdf) (English)
- [Theory guide](docs/theory/theory.pdf): the physics, the calibration and the optimisation (Spanish)
- [Code walkthrough](docs/walkthrough/walkthrough.pdf) (Spanish)
- [Specification of each part](docs/knowledge/spec/)

## Limits

This is a conceptual model with algebraic methods, not a design tool. Half of the gain of question 3 needs a thinner wing, as thin as the
model can judge, and trim drag, aeroelasticity and development cost are not modelled. The report discusses each limit.

## About

A personal learning project of Ángel Haro Solís, MSc student in Aerospace at the Technical University of Munich. It is not part of a course
and it is not affiliated with or endorsed by Airbus, the engine manufacturers or the university. Product names belong to their owners.

**Use of AI.** Most of the code, the tests and the drafts of the documents were written by AI agents (Claude, from Anthropic). Ángel set the
questions and the rules, decided between the alternatives at each design step, approved the specification of every part and reviewed the
results.

**Data.** The values in `config/` come from public documents of Airbus, EASA, the FAA and ICAO, from the literature and from course notes,
each cited next to its value. Their rights belong to their owners.
