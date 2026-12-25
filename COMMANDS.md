# Commands

`PY` is the Python of the environment: `.venv/Scripts/python` on Windows (PowerShell, in the VS Code
terminal) and `.venv/bin/python` on Linux and macOS. Every command runs from the repository root.

## Setup

| Purpose | Command |
|---|---|
| Create the environment | `py -3.13 -m venv .venv` (Linux, macOS: `python3.13 -m venv .venv`) |
| Install the package, dev and docs tools | `PY -m pip install -e ".[dev,docs]"` |
| With the optional extras (NSGA-II and OpenMDAO) | `PY -m pip install -e ".[dev,docs,moo,omdao]"` |

Re-run the install after a dependency bump (dependabot), so that the `.venv` matches the pins in
`pyproject.toml` (ruff above all: CI uses the pinned version).

## Checks (all before "done")

| Purpose | Command |
|---|---|
| Format (writes) | `PY -m ruff format .` |
| Format check (as CI) | `PY -m ruff format --check .` |
| Lint | `PY -m ruff check .` |
| Tests and doctests | `PY -m pytest` |
| Tests without the studies (as the CI job "checks") | `PY -m pytest -m "not slow"` |
| Only the studies (as the CI job "studies", 10-12 min on a runner) | `PY -m pytest -m slow` |
| Docs, strict (as CI) | `PY tools/build_docs.py --no-open` |
| Docs, open in the browser | `PY tools/build_docs.py` (`--live` rebuilds on every save) |

## Studies

| Purpose | Command |
|---|---|
| Question 1 (same pattern for `q2_bpr`, `q2_mission_mix`, `q3_remodelled`) | `PY studies/q1_validation/run.py` |
| A321ceo/neo cross-check with the A320 calibration (a few seconds) | `PY studies/x_a321/run.py` |
| The two drag-divergence laws: fit to 29 aircraft, and questions 1 and 2 with each (under 1 min) | `PY studies/x_drag_law/run.py` |
| Drawings of the A320ceo, A320neo and remodelled A320 (a few seconds) | `PY studies/x_geometry/run.py` |
| 3D model of the three aircraft: STEP files for CATIA and two figures (needs OpenVSP 3.57.1, under 1 min) | `PY studies/x_openvsp/run.py` |
| Check of our optima against OpenMDAO (needs the extra `[omdao]`, about 1 min) | `PY studies/x_openmdao/run.py` |
| Re-run the ceo calibration and compare it with the committed file (exit 1 if a knob differs; writes nothing) | `PY -m mdo.aircraft.calibration` |
| Write the ceo calibration (frozen since G4: only on purpose) | `PY -m mdo.aircraft.calibration --write [--out PATH]` |

The 3D model needs the folder of `vsp.exe` in the variable `OPENVSP_DIR` (or `--openvsp DIR`). To set it for good in
PowerShell: `[Environment]::SetEnvironmentVariable("OPENVSP_DIR", "<folder>", "User")`, then open a new terminal. The
STEP files are in `results/x_openvsp/raw/`. Without the variable, the tests that build in OpenVSP are skipped.

## Documents

| Purpose | Command | Needs |
|---|---|---|
| Regenerate the numbers and figures of the theory guide (a few seconds) | `PY docs/theory/scripts/make_artifacts.py` | the package installed |
| Build the theory guide | `latexmk -interaction=nonstopmode theory.tex` (in `docs/theory/`) | a TeX distribution with latexmk |
| Regenerate the numbers and code references of the code walkthrough (about 15 s) | `PY docs/walkthrough/scripts/make_artifacts.py` | the package installed |
| Build the code walkthrough | `latexmk -interaction=nonstopmode walkthrough.tex` (in `docs/walkthrough/`) | a TeX distribution with latexmk |
| Regenerate the numbers, tables and figures of the report from the committed results (a few seconds) | `PY docs/report/scripts/make_artifacts.py` | matplotlib, PyYAML |
| Build the report | `latexmk -r latexmkrc main.tex` (in `docs/report/`) | a TeX distribution with latexmk and biber |

## Definition of done

CI green (format check, lint, tests and the strict docs build);
a standalone test for any new physics; numbers in tests cite their source; the study touched still
runs.
