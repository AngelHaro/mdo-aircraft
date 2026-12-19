# 104 — Tests of question 2: one study run per session, `REL_POSITION` back to 1e-6

Implementation: S7 · Issue: #104 · Branch: created by the queue
Type: code
Smoke: None.
Status: queued

## Goal
Two follow-ups of #36 triaged in #37 (`decisions/D-AH-20261219-0100-1-mvp-review-go.md`, *Triage of
#102*): `tests/studies/test_q2_run.py` runs the real study twice per session (fixtures
`optimum_dir` and `all_dir`), and its reproducibility tolerance on the position of the optimum
(`REL_POSITION` 1e-5) is looser than the 1e-6 of `plans/36-q2-bpr-optimum.md`. After this step the
study runs once per session and the committed results are checked at 1e-6. The multi-mission
study of #105 copies this test pattern.

## Done when
`.venv\Scripts\python -m pytest tests/studies/test_q2_run.py` is green with `REL_POSITION = 1e-6`,
the file has no fixture that calls the unstubbed `study.main` other than `all_dir`, and CI (Linux)
is green.

## Context to read
- `tests/studies/test_q2_run.py` (whole)
- `studies/q2_bpr/run.py` (`main`, the `--only` parts and the files each writes)
- `studies/q2_bpr/study.yaml`
- `decisions/D-AH-20261219-0100-1-mvp-review-go.md` §Triage of #102
- `.jaro/method/METHOD.md` §6 *Frozen tests* (this step changes committed tests on purpose)

## Interfaces
None. (Tests only; no public name is created or changed.)

### Data contracts
- "The Linux results equal the Windows-committed `results/q2_bpr/*.json` at 1e-6": checked in the
  design session (19 Dec 2026, Linux, Python 3.13 venv): `python studies/q2_bpr/run.py --out
  /tmp/q2linux` (1 min 45 s), then `_differences(committed, fresh)` of this test file with
  `REL_POSITION = 1e-6` on the four JSON files → `[]` for all four.

### Run
None.

### Measurement
None.

## Files
- Modify: `tests/studies/test_q2_run.py` — fixtures and tolerance (plan steps below)
- Tests: `tests/studies/test_q2_run.py`
- Must not change: `studies/q2_bpr/`, `src/`, `results/q2_bpr/` — the study and its committed
  results are the oracle of these tests

## Plan steps

### P1 — One unstubbed study run per session
- **What:**
  - Delete the fixture `optimum_dir`.
  - `all_dir` writes into a folder that does not exist yet (`tmp_path_factory.mktemp("q2_all") /
    "new" / "folder"`), so the "creates the output folder" behaviour that `optimum_dir` covered
    stays covered.
  - `test_optimum_outputs` takes `all_dir` instead of `optimum_dir`. Its first assertion becomes
    `OPTIMUM_FILES <= {path.name for path in all_dir.iterdir()}`; every other assertion is kept
    unchanged.
  - `test_gate_verdict` (already `--only optimum`, stubbed) also asserts
    `{path.name for path in tmp_path.iterdir()} == OPTIMUM_FILES`, so the file set of
    `--only optimum` is still tested.
- **Acceptance criterion:** the test file contains exactly one call of `study.main` that is not
  preceded by a `monkeypatch.setattr(study, "optimise", ...)` in the same test (the one in
  `all_dir`); `pytest tests/studies/test_q2_run.py --durations=5` is green and lists one fixture
  setup of more than 30 s, not two.
- **Tests:** `tests/studies/test_q2_run.py::test_optimum_outputs`,
  `tests/studies/test_q2_run.py::test_gate_verdict`, `tests/studies/test_q2_run.py::test_all_outputs`
- **Still failing after this step (owned by later steps):** None.

### P2 — Reproducibility at 1e-6
- **What:** `REL_POSITION = 1e-6`. The comment above `REL_VALUE` / `REL_POSITION` is rewritten: since
  `best_start` (KKT tie-break, commit `0906a2d`) the committed (Windows) and fresh (Linux) files
  agree within 1e-6 on every key, measured in the design session of 19 Dec 2026. Keep
  `POSITION_KEYS` and `REL_POSITION` as names (the multi-mission study of #105 reuses the
  pattern).
- **Acceptance criterion:** `test_committed_reproducible` passes with `REL_POSITION = 1e-6`
  locally (Windows) and in CI (Linux).
- **Tests:** `tests/studies/test_q2_run.py::test_committed_reproducible`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Both plan steps change committed tests on purpose: commit them with `step_commit.py
  --allow-test-change "<reason>"`, reason "#102 triage in #37: one study run per session" (P1) and
  "#102 triage in #37: REL_POSITION back to the 1e-6 of plans/36" (P2). (AH)
- `all_dir` stays session-scoped and is the only real run, because the slow part is `study.main`
  (1 min 45 s on Linux) and every test that reads results can read the full run. (AH)
- If CI fails `test_committed_reproducible` at 1e-6 only on `POSITION_KEYS`: in the CI fix round,
  set `REL_POSITION` to the smallest power of ten that passes, print the largest measured relative
  difference per key in the PR, and write `decisions/D-AH-<date>-<time>-1-q2-rel-position.md`
  with that measurement. No other tolerance changes. (AH)
- Free: comment wording; order of the fixtures in the file.
- `Type: code`, not `design`, although Touches holds only a test file — because no later step reads a file, value or interface this step writes; #105 only copies the test pattern. (AH, preflight)

## Out of scope
- Any change to `studies/q2_bpr/run.py`, its outputs or `results/q2_bpr/` — #36 is done.
- The multi-mission study of question 2 — #105.
- Marking the slow tests or splitting the suite — not asked.

## Validation
- Linux fresh run vs Windows-committed files at `REL_POSITION = 1e-6`: 0 differing paths — source:
  design-session measurement above.
- Negative controls (already in `test_committed_reproducible`, must still pass): a trip fuel moved
  by 1e-5, a BPR by 1e-4, a residual set to 1e-4, a changed `active` label, a changed
  `config_hash` and an extra key are each reported. With `REL_POSITION` at 1e-6 the moved BPR
  (1e-4) is still caught.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
