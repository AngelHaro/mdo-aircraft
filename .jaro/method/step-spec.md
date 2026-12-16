# <issue> — <step title>

<!--
Jaro step spec. Written in the design session, before the step is queued.
It is the ONLY description of the step the builder gets: what is not written here does not exist
for them, and every gap becomes an iteration, a guess or a block. Rules: docs/METHOD.md
(vendored at .jaro/method/METHOD.md). Delete these comments; keep every heading.
Write "None." under a heading that does not apply, never delete it.
-->

Implementation: S<n> · Issue: #<issue> · Branch: created by the queue
Type: code <!-- or "measurement": a step whose main output is a run's results (adds "### Run" and "### Measurement" below); or "design": a step that fixes a contract for later steps and writes no production code (the queue stacks its dependents on its PR, like any other) -->
Smoke: None. <!-- or one end-to-end command on a small input (< 1 min) that shows this step works; checks.py --full runs it in the final review instead of the project's commands.smoke. Real commands or aliases from `aliases:` in .jaro/config.yml; an output folder is `{run}` (fresh each time), so it can run twice -->
Status: queued

## Goal
<!-- 2–5 lines: what exists after this step that did not exist before, and why it is needed now
(which later step or which deliverable consumes it). -->

## Done when
<!-- One verifiable sentence for the whole step: a command, a test file passing, an output. -->

## Context to read
<!-- Exact paths (and section / line range when the file is long) the builder must read. Nothing
else will be explored. Include the spec subchapter, the contract, the existing code that is
extended, and any decision file that applies. -->
- `SPECIFICATIONS.md` §<n>
- `docs/knowledge/spec/<file>.md` §<n>
- `<path/to/module.py>` (`<function or class>`)

## Interfaces
<!-- Every public name this step creates or changes, exactly as the code must spell it:
signatures with types and units, return types, raised exceptions, file formats, CLI flags,
constants with values. Tests are written against this section before the code exists. -->
```python
def <name>(<arg>: <type>, ...) -> <type>:
    """<one line>. Units: <...>. Raises <Error> when <...>."""
```

### Data contracts
<!-- Mandatory when the step reads or joins data files, or states "every row ..." (spec_check flags it).
For each join: both files, the key, and the RESULT of comparing the key sets in the design session
(or "not verified" + what happens if they differ). For each universal statement: the evidence
(command + result) or "not verified" + the decision for the other case. List the states, error
prefixes or warnings the code that produces the data documents. Otherwise: "None." -->
- Join `<a.csv>` × `<b.csv>` on `<key>`: key sets compared — <result, e.g. 500 = 500, 1 id differs: x ↔ y>
- "Every valid row has <X>": <evidence> | not verified → <decision>
- Documented states: <e.g. an error prefix a valid row can carry, a field documented as possibly empty (source)>

### Run
<!-- Only for Type: measurement. -->
- Command (as in COMMANDS.md): `<command>`
- Duration: expected <min>, maximum <min> (long runs go through `long_run.py`)
- Mini-run first: `<list or flag>` — <10–20 cases incl. the known odd ones>; the plan step's data tests run on it before the full run
- Gate: <numeric gate> · Fallback: <what if it misses>
- Committed: <files> · Data facts accepted without blocking: <list, or "any not changing the gate">

### Measurement
<!-- Mandatory for Type: measurement and for any step that commits reference results or compares
runs (spec_check flags a missing field). Otherwise: "None." -->
- Reference: <run folder or file> at <commit> — what the new results are compared with
- Comparison key: <e.g. scenario_id> — acceptance is per case (gained / lost / status changes), never by counts alone
- Conditions that must match: <machine, workers, limits, harness version, clean tree> — how the PR shows it
- Near-limit rule: <threshold, e.g. 80 % of the time limit> — <cases above it are re-run once with the same conditions; a case lost only in one run is noise / a loss>
- Premises: <the measured numbers this step relies on, e.g. minimum rate 2,348 nodes/s, budget 46,000; each with `check:` how and in which plan step it is measured cheaply before any full run (a mini-run, 2–3 rows, a micro-benchmark) and `if violated:` continue | report-only | block (default continue); a premise measured under other conditions than the gate (a profiler, other workers) or with a probe that is not the spec's algorithm (e.g. depth-first instead of best-first) gives the difference or the conversion, or says "unverified"; a premise that depends on what an earlier step of the chain delivers says `from #N`, and its `if violated:` is required> — a contradicted premise is a finding ("Premise violated" in the PR)
- Recalibration: <what is recalibrated if this step changes the cost per unit, and the rule> | none — because <reason>
- Comparable subsets: <known expected failures and the subset where they do not apply> | None.
- Gate: <threshold, with its margin and uncertainty> · Noise band: <for a count measured against a wall-clock limit: which cases are inside the noise (e.g. valid rows in [12, 18) s) and whether they are re-run or counted apart> | None. · if not met: PR with the failure breakdown, no tuning to reach it
- Generalisation: <dev-set vs the rest, when work was tuned on a subset; `if violated:` (opposite signs) continue | report-only | block> | None.
- Excluded from the gate: <terms, conditions or subsets a test or the gate leaves out (e.g. the O term of SM1); their distribution is reported anyway> | None.

## Files
<!-- Touches = create + modify. Anything outside needs a justification in the PR. -->
- Create: `<path>` — <purpose>
- Modify: `<path>` — <what changes>
- Tests: `<tests/test_x.py>` — <what they cover>
- Must not change: `<path>` — <why> (optional)

## Plan steps
<!-- One commit each, in order. Every plan step is small enough for one implement/review cycle
and has a criterion a test or a command can check. "Tests" names the acceptance tests that
belong to this plan step; tests owned by LATER plan steps are listed so nobody treats their
expected failure as a regression. -->

### P1 — <title>
- **What:** <observable behaviour and the semantics of its edge cases: values per case, errors, failure reasons>
- **Acceptance criterion:** <verifiable statement>
- **Tests:** `<tests/test_x.py::test_a>`, `<tests/test_x.py::test_b>`
- **Still failing after this step (owned by later steps):** `<tests/test_x.py::test_c>` (P2) | None.

### P2 — <title>
- **What:**
- **Acceptance criterion:**
- **Tests:**
- **Still failing after this step (owned by later steps):** None.

## Decisions
<!-- Every design choice already made for this step, with the reason. The builder implements these
and never reopens them. Choices you leave to the builder: write "Free: <topic>" so they decide
it as DECISION-OBVIOUS instead of escalating.
Where the HOW goes: METHOD §3.6. An approach with consequences goes here, with "because ..."
(binding); structure without consequences is Free:. -->
- <choice> — because <reason>. (Decided by: <INI>, design session)
- Free: <topic the builder may decide>

## Out of scope
<!-- What a reasonable implementer might add and must NOT (later steps, nice-to-haves). The reviewer flags
anything here as NOTE, never IMPROVEMENT. -->
- <item> — belongs to #<issue> / later

## Validation
<!-- Numerical or behavioural references the tests use: analytical case, published value,
hand-computed example, with the source (book/paper + equation or table) and the tolerance.
"None." for purely structural steps. -->
- <case>: expected <value> ± <tol> — source: <reference>

## Pre-approved
<!-- Gates the run may cross without asking. Anything not listed blocks the step. -->
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
<!-- Maintained by step_commit.py. Leave empty. -->
