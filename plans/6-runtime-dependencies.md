# 6 — Runtime dependencies, optional extras and results layout

Implementation: S0 · Issue: #6 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "import numpy, scipy, yaml, matplotlib, pymoo, openmdao"`
Status: queued

## Goal
Every later step needs numpy, scipy, PyYAML and matplotlib at run time; question 3 needs pymoo and
the OpenMDAO check needs openmdao, both optional. This step declares them with bounds in
`pyproject.toml`, so that CI and the laptop install the same stack, and fixes the `results/` layout
that the studies will write to (raw sweeps ignored, small summaries committed).

## Done when
`.venv\Scripts\python -m pytest tests/test_environment.py` passes after
`.venv\Scripts\python -m pip install -e ".[dev,docs,moo,omdao]"`, and CI is green.

## Context to read
- `pyproject.toml` (whole file)
- `.gitignore` (whole file; section "Results and data")
- `SPECIFICATIONS.md` §5 *Technology stack* and §6 *Large data*
- `COMMANDS.md` *Setup* (already documents the `[moo]` and `[omdao]` extras; do not edit it)

## Interfaces
`pyproject.toml`, exactly these entries (keep the existing comments style: one comment per line):

```toml
dependencies = [
    "numpy>=2.5,<3",        # arrays, linear algebra
    "scipy>=1.18,<2",       # SLSQP, Broyden, Latin hypercube (qmc)
    "pyyaml>=6.0.4,<7",     # configuration and reference data
    "matplotlib>=3.11,<4",  # figures of the studies
]

[project.optional-dependencies]
# (dev and docs unchanged)
moo = ["pymoo>=0.6.2,<0.7"]           # NSGA-II, question 3 only
omdao = ["openmdao>=3.45.2,<3.46"]    # final check of our results only (S9)
```

`.gitignore`: the line `results/` is replaced by

```gitignore
# Study outputs: raw sweeps are ignored; summaries (CSV/JSON < 1 MB) and figures are committed
results/*/raw/
```

`results/README.md`: layout `results/<study>/` with `summary.csv` or `summary.json` (each records
the git commit and the configuration hash), `figures/`, and `raw/` (ignored); `<study>` is one of
`q1_validation`, `q2_bpr`, `q3_remodelled`, `x_a321` (SPECIFICATIONS §2.11).

### Data contracts
None.

### Run
None.

### Measurement
None.

## Files
- Modify: `pyproject.toml` — `dependencies` and the `moo`, `omdao` extras above
- Modify: `.gitignore` — results rule above
- Create: `results/README.md` — layout (only committed file under `results/` in this step)
- Tests: `tests/test_environment.py` — imports and ignore rules
- Must not change: `COMMANDS.md`, `.github/workflows/ci.yml` (CI installs `.[dev]` and `.[docs]`, which now include the runtime dependencies)

## Plan steps

### P1 — Runtime dependencies and extras
- **What:** the four runtime dependencies and the two extras with the bounds of *Interfaces*.
  The core packages import; the extras import only if installed.
- **Acceptance criterion:** `pip install -e ".[dev,docs,moo,omdao]"` succeeds on Python 3.13 and
  the tests below pass.
- **Tests:** `tests/test_environment.py::test_runtime_dependencies_import` (numpy, scipy,
  scipy.optimize, scipy.stats.qmc, yaml, matplotlib import; `numpy.__version__` major is 2),
  `tests/test_environment.py::test_optional_extras_import` (pymoo and openmdao; each skipped with
  `pytest.importorskip` when absent, so CI without extras stays green)
- **Still failing after this step (owned by later steps):** `tests/test_environment.py::test_raw_results_are_ignored`, `tests/test_environment.py::test_result_summaries_are_tracked` (P2)

### P2 — Results layout and ignore rules
- **What:** `.gitignore` ignores `results/<study>/raw/**` and nothing else under `results/`;
  `results/README.md` documents the layout.
- **Acceptance criterion:** `git check-ignore -q results/q2_bpr/raw/sweep.csv` exits 0 and
  `git check-ignore -q results/q2_bpr/summary.csv` exits 1.
- **Tests:** `tests/test_environment.py::test_raw_results_are_ignored`,
  `tests/test_environment.py::test_result_summaries_are_tracked` (both run `git check-ignore` with
  `subprocess.run` at the repository root, found from the test file's path; skipped if `git` is
  not on PATH; they assert the exact return code, 0 or 1, because `git check-ignore` exits 128 on a fatal error, which a `!= 0` check would take for "not ignored")
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Lower bounds are the versions checked on 15 Dec 2026, upper bounds the next major (minor for
  openmdao and pymoo, which are 0.x or break between minors), because ruff is the only tool whose
  output changes between patch versions and it stays pinned; the rest must not move silently
  across a major (AH).
- `[moo]` and `[omdao]` stay optional and out of CI, because only question 3 and S9 use them
  (SPECIFICATIONS §5) (AH).
- Python 3.13 wheels were checked in the design session (cp313 win_amd64 for numpy 2.5.5, scipy
  1.18.1, pyyaml 6.0.5, matplotlib 3.11.2, pymoo 0.6.2; openmdao 3.45.2 pure Python): no build from
  source is expected (AH).
- Free: wording of `results/README.md` and of the comments in `pyproject.toml`.

## Out of scope
- Any code under `src/` — #14 onwards.
- CI changes (extras in CI, caching) — not needed.
- Creating `results/<study>/` folders — each study creates its own.
- Moving the primer script to the new dependencies — it already imports them.

## Validation
None (structural step; the negative control is `test_result_summaries_are_tracked`, which fails if
the ignore rule is too broad, as the current `results/` line is).

## Pre-approved
Pre-approved: packages: numpy, scipy, pyyaml, matplotlib, pymoo, openmdao (approved stack); downloads: PyPI wheels of these packages; long runs: none

## Progress
- P1: done
- P2: done
