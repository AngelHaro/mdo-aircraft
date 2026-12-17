# The Jaro method

How work flows from a design conversation to a ready pull request, in **any** repository that uses
Jaro. Read this before your first design session; every Claude that helps you design must follow it
too (it is vendored into each repository at `.jaro/method/METHOD.md`).

> **The one rule.** The builder only builds what the step spec says. The design session decides;
> the builder executes. Every gap in the spec costs a fix, a guess or a block while you are away.
> A precise spec is what decides the result.

---

## 1. Roles

| Who | Where | Does | Never does |
|---|---|---|---|
| **You (Ángel / the member)** | design session (Claude Opus, chat or Claude Code) | decides *what* and *how*: interfaces, files, plan steps, tests, references, scope | writes code for queued steps |
| **Design Claude** | same session | proposes options, pushes back, writes the step spec with you, files the issue | starts implementing; leaves a decision implicit |
| **Spec reviewer** (Opus; Sonnet to record your answers) | queue preflight, you present | rejects specs that miss the checklist (§4); asks you the open questions in Spanish | invents answers |
| **Builder** (one headless Opus session per step) | the whole step | plans, implements, writes behaviour tests, runs the checks until green, commits each plan step, launches the reviewer, fixes, opens the PR | explores beyond the spec; reopens decisions; edits the harness |
| **Reviewer** (Opus, clean context) | once per step, after green checks | reviews spec + diff + checks; returns findings with severity, evidence and root cause | sees the builder's reasoning; edits files |
| **Queue** (Sonnet, small context) | your `jaro` session | starts each step, waits, measures, notifies, answers your live control | reads code or specs |
| **Scripts** | everywhere | queue, branches, gates, checks, commits, PR, notifications, metrics (0 tokens) | — |

The builder is the only writer. Subagents only read (exploring a large area), wait or review.

## 2. The flow

```
 you + design Claude ──► step spec ──► GitHub issue (queued) ──┐
                                                               │
                              spec reviewer (you present) ◄────┘
                                      │
                           `jaro` queue session (Sonnet)
                                      │  jaro_queue.py drive → jaro_step.py start
                                      ▼
            builder (claude -p, Opus): plan ─► for each plan step:
                implement + tests ─► checks.py until green ─► step_commit.py --require-green
            ─► review_bundle.py (full checks) ─► reviewer (clean context) ─► fixes + tests
            ─► findings.md ─► close_step.py (session log, PR) ─► result.json
                                      │
          drive (Python): metrics comment, phone notification, next step
                                      │
                      you review and merge (never Jaro)
```

Nothing ever reaches `main` without you: the builder works on a step branch, the local pre-push hook
rejects pushes to `main`/`master`, `gates.py` denies merges, force pushes and protected zones, and
the PR is always left for you to merge.

## 3. The design session

A design session ends when every step it created has a **complete step spec**. Concretely:

1. **Frame the step.** What exists after it that does not exist now, who consumes it (a later step,
   a deliverable), and the one-sentence *Done when*.
2. **Read before deciding.** Open the spec subchapter, the contract and the existing code the step
   extends. Write their exact paths into *Context to read*. If the design Claude has not read a
   file, it must not describe its contents in the spec.
3. **Fix the interfaces.** Every public name, spelled exactly as the code will spell it, with types,
   units, errors and formats. The builder writes its tests against it; a vague interface produces
   tests and code that agree with each other and not with you.
4. **List the files.** Create / modify / tests / must-not-change. This becomes the step's
   *Touches*; writes outside it need a justification in the PR.
5. **Cut plan steps.** Each is one commit, one implement/review cycle, with a criterion a test or a
   command can check. Name the tests that belong to each plan step, and the tests of later plan
   steps that are *expected to still fail* after it (so nobody treats them as regressions).
6. **Decide.** Every choice with two or more reasonable options is made here and written in
   *Decisions* with its reason. Choices you genuinely do not care about are written as
   `Free: <topic>`: the builder decides them instead of blocking.
   **Where the HOW goes.** Judgement about the approach is written, not assumed:

   | Kind of HOW | Where | Why |
   |---|---|---|
   | Approach with consequences: method or algorithm, process structure, code to reuse, pattern to copy | *Decisions*, with "because …" (binding) | Criterion the implementer may lack; with the reason it knows what not to "improve" |
   | Traps the code does not show: framework semantics, edge cases, documented states | *Interfaces* (and *What*) | Knowledge, not structure: any model fails without it |
   | Observable behaviour and edge-case semantics of each plan step | *What* | What the tests check and the reviewer judges |
   | Internal structure without consequences: private helper names, how functions are split | `Free:` | Fixing it without a reason only creates "plan step not met" iterations |

   A HOW without a reason is either a decision (add the reason) or `Free:`. The spec reviewer asks which;
   it never questions an approach decision that has its reason.
7. **Bound the scope.** *Out of scope* lists what a reasonable implementer might add and must not.
8. **Give references.** Numerical/behavioural steps name analytical or reference cases with source
   and tolerance in *Validation*, at least one of them an independent oracle with where it comes
   from (search for a published value now; "none" is a decision). Derivative criteria follow
   `numerical-tests` §10: they must be able to hold at the points the tests use.
8b. **Check the data contracts.** If the step joins or reads data files, compare the key
   sets *now* (a throw-away snippet) and write the result in *Interfaces → Data contracts*; every
   "every row …" statement gets its evidence or "not verified" + the decision for the other case. Read
   the warnings and documented states of the code that produces the data: they are usually already
   written somewhere in the repository.
8c. **Measurement steps.** A step whose main output is a run's results is `Type: measurement`:
   *Interfaces → Run* gives the exact command, durations, a mini-run list (10–20 cases incl. the odd
   ones, run before the full run), the gate, the fallback and which data facts are accepted.
8d. **Facts of the data are not decisions (by default).** What a measurement may show is resolved
   with the project's policy `decisions.data_facts`: `accept` (default) = "accept, list in the PR and
   the docs, propose a follow-up", blocking only if it changes a public interface, the step's gate or
   a later step's contract; `block` = every unforeseen fact is an open decision (projects where data
   correctness is critical).
8e. **Design steps.** A step that fixes a contract for later steps (architecture, interfaces, ADRs,
   a data format) and writes no production code is `Type: design`. Its tests cover only what can be
   checked with value (code blocks that parse, links, toctree, well-formed ADRs), never the wording of
   the prose. Its review compares the contract with the specs of the steps that consume it. The queue
   stacks the steps after it on its PR like on any other (1.1: it never waits for a merge), so the
   contract must be complete when it is queued.
8f. **Validating a validator.** When the step checks, compares or validates something (a checker, an
   agreement with a reference, "0 disagreements"), agreement on valid inputs proves nothing alone:
   *Validation* names negative controls (a known input altered so that each claimed rejection reason
   must fire) and their expected verdicts.
8g. **Measurement.** A step that measures, or commits reference results, has `### Measurement` in
   *Interfaces*: reference and commit, a per-case comparison key (never counts alone), conditions that
   must match, a near-limit rule, the premises it relies on, recalibration, comparable subsets, the
   gate with its margin (if not met: the PR with the breakdown, no tuning) and generalisation.
   A gate on a sum, median or count names `affected:` and is checked reachable now (best value if
   the change were perfect there). With a wall-clock criterion: `Calibration:` (how each run
   measures the machine's speed) and `Re-run rule:` (when a run may be repeated), both decided
   before measuring. A step that only makes sense if another met its gate gets `Runs if:`.
   Each premise has a `check:` (a cheap measurement in an early plan step, before any full run) and
   `if violated: continue | report-only | block`; a premise or gate measured under other conditions
   (a profiler, other workers) gives the conversion. A new operation in an inner loop gets a
   micro-benchmark in the design session. A probe used to set a premise runs the spec's algorithm or
   says how it differs. A gate on a count against a wall-clock limit declares its noise band, and a
   margin inside it is `met (within noise)`; a dev-set result that the rest does not confirm is at
   most `met (not generalised)`; what the gate leaves out is reported anyway. A premise that
   depends on an earlier step of the chain says `from #N` and its `if violated:`. `spec_check` flags a missing field or check. Every causal
   claim in docs or PR carries its query or number, or is labelled `Hypothesis:`; a hypothesis one
   query on committed files settles is settled; a contradicted premise is a finding ("Premise
   violated").
9. **Pre-approve gates.** Packages outside the approved stack, downloads, long runs: listed in the
   `Pre-approved:` line or the step blocks when it reaches them.
10. **File it.** `/jaro:new-step` (or say "crea el step") writes the step spec into the issue
    body under `## Step spec` with the header fields (`Implementation`, `Blocked by`, `Touches`,
    `Done when`, `Spec: plans/<issue>-<slug>.md`). Nothing is committed to `main`: the spec file is written on
    the step branch and arrives with its PR; the step's line in STRATEGY.md is set to done after the
    merge, in the next step's first commit (team mode: in the PR).

Language: the conversation is in Spanish; everything written into the repository (spec, code,
tests, decisions, logs, PRs) is in English.

## 4. The step spec

Template: `templates/step-spec.md` (vendored at `.jaro/method/step-spec.md`). Sections, all
mandatory (write `None.` when one does not apply):

| Section | Answers | Used by |
|---|---|---|
| Goal | why the step exists now | everyone |
| Done when | one verifiable sentence | builder (`Closes` vs `Refs`) |
| Context to read | exact paths/sections | builder (only these are read) |
| Interfaces | exact signatures, types, units, errors | builder, reviewer |
| Files | create / modify / tests / must not change | Touches, gates, reviewer |
| Plan steps | what · criterion · tests · still-failing tests | the whole loop |
| Decisions | choices made + `Free:` topics | builder, reviewer (never reopened) |
| Out of scope | what not to add | builder, reviewer |
| Validation | reference cases, source, tolerance | builder's tests |
| Pre-approved | packages, downloads, long runs | gates.py |
| Progress | maintained by step_commit.py | resume |

### Quality checklist (the spec reviewer rejects the spec if any item fails)

- [ ] *Done when* is checkable by a command or a test.
- [ ] Every path in *Context to read* and *Files → Modify* exists on the base branch.
- [ ] Every public name a test will import appears in *Interfaces* with its full signature.
- [ ] Every plan step has a criterion, at least one named test, and its still-failing list.
- [ ] No plan step needs a choice that is neither in *Decisions* nor marked `Free:`.
- [ ] Units are stated for every physical quantity.
- [ ] Numerical steps have at least one *Validation* case with a source.
- [ ] Everything the step needs that is outside the approved stack is in `Pre-approved:`.
- [ ] *Blocked by* in the issue lists every step whose output this one uses.
- [ ] A step that joins or reads data files has *Data contracts* with compared keys and evidence (or "not verified" + decision).
- [ ] A `Type: measurement` step has *Run* with a mini-run list.
- [ ] Every path of *Files* is inside *Touches* (`spec_check.py`).
- [ ] A step that only writes documents and fixes a contract is `Type: design` (`spec_check.py` warns).
- [ ] A step that validates or compares something has negative controls in *Validation*.

### Where things live

- **SPECIFICATIONS.md / docs/knowledge/spec/** — the design of the system (stable, compact).
- **STRATEGY.md** — the order of implementations, *one line per step issue* pointing to its spec.
- **plans/`<issue>`-`<slug>`.md** — the step spec (folder `paths.steps`; older repositories: `steps/`). It travels in the issue body until the step
  starts; then it is written on the step branch and becomes part of the PR. The `## Progress`
  section is updated by every commit, so the file is also the step's state.
- **decisions/** — one file per decision taken during a run (obvious ones taken by the builder, open ones
  answered by you).
- **log/** — one session log per step, with the process statistics.

Legacy issues with a `## Plan` section and `plans/` files still work.

## 5. What a good spec buys (and what a bad one costs)

| Gap in the spec | What happens in the run |
|---|---|
| Interface not spelled out | the builder's tests and code agree with each other, not with you → defects in the PR |
| Missing path in *Context to read* | the builder explores (tokens) or guesses |
| Choice not decided and not `Free:` | open decision → block → phone notification |
| Scope not bounded | the builder or the reviewer adds work that belongs to later steps |
| No still-failing list | later plan steps' tests look like regressions |

## 6. Inside a step

- **One writer, a fresh context per plan step.** One builder writes the whole step. Since 1.1 each plan
  step runs in a new session that starts from the committed work and a short hand-off
  (`.jaro/runs/<issue>/handoff.md`), so no session drags the reads and test output of the previous
  plan steps (`builder.session_per_plan_step`, off by default since 1.2). The review's fixes are made by the
  session of the last plan step.
- **Tests of behaviour.** Each plan step's tests check its acceptance criterion and *Interfaces*,
  not the implementation. A fix that adds behaviour comes with its own test.
- **Frozen tests.** Once a test is committed (an earlier plan step or the base), `step_commit.py` refuses a commit that changes or deletes it (`scripts/frozen_tests.py`: test functions, classes, methods and top-level assignments of test files, compared without formatting or docstrings). The builder fixes the code instead; a test that is itself wrong goes through `--allow-test-change "<reason>"`, which leaves a `Test-change:` trailer in the commit, and the reviewer judges every such trailer. The oracle of a criterion stays out of the hands that make it pass.
- **Deterministic verification.** `checks.py` (targeted while working, `--full` before the review)
  records every run with the exact tree fingerprint; `step_commit.py --require-green` refuses a
  commit without a green run of that tree; `pr_check.py` writes the evidence line in the PR.
- **CI is the last check.** The laptop's environment is not CI's: a step ends when the PR's CI is
  known (`ci_check.py`). A red CI gets one fix round of the same builder with the failing log lines;
  still red, the PR carries a warning at the top, your phone gets an alert, and the steps after it
  stack on it anyway, with its failures accepted as inherited (they are named at the top of their PRs).
- **Stacking.** A step whose blocker has an open PR starts on that PR's branch, of any type and
  whatever its CI. When a PR is merged, the next run moves the PRs stacked on it back to `main`
  (`queue_state.py retarget`). Merge them in order, with merge commits.
- **The usage limit.** If the plan's limit cuts a builder ("You've hit your 5-hour limit · resets
  5am"), the step pauses (`paused-limit`), the queue sleeps until the reset (or probes every 30
  min) and goes on by itself: the same session if work was uncommitted, a new one otherwise.
- **One clean review.** After the full checks pass, `review_bundle.py --out` writes spec path, checks
  and diff to a file; one reviewer subagent reads it with a clean context and returns findings.
  Every finding is closed in `.jaro/runs/<issue>/findings.md`: fixed (commit) or not fixed with its reason. There is no
  second round: the PR review is yours.
- **Long runs.** Anything over ~2 min goes through `long_run.py`, detached, and only from a tree
  without uncommitted tracked changes, so the results come from a committed SHA. The builder keeps
  its prompt cache for 5 minutes (`builder.cache_ttl: 5m`) and waits in blocks of 4 minutes, so the
  cache never expires during a wait and is never paid at the 1-hour rate.
- **Subagents by fixed rules.** Read-only `Explore` subagents for large areas, the reviewer once per
  step. No subagent ever writes a file.
- **Smoke.** `commands.smoke` (or the spec's `Smoke:` line) is one end-to-end command on a small
  input, run by `checks.py --full`.
- **Faults that come back.** Red checks after a fix → `.jaro/plugin-conventions/procedures/diagnose.md` before editing again;
  three attempts per plan step, then a block.

## 7. Blocks, answers and resuming

The queue runs as its own process (`jaro_queue.py daemon`): it does not depend on the session that
launched it, and a block does not end it. It goes on with the steps that do not depend on the
blocked one and then waits for your answer, at no token cost.

A step blocks only for: checks that stay red, an open design decision, a gate, a protected zone, a
red base, or a spec that does not hold (never for a fact of the data that does not change an
interface, the gate or a later step). The block commits pending work as `wip`, labels the issue
`blocked-jaro`, comments the reason with numbered questions and lettered options (`1a`, `1b`…)
plus a recommendation, and sends a high-priority notification.

To answer: reply in the issue (phone is fine) — the option codes are enough ("1a 2a") — then remove
the label (or tell the queue "1a 2a" / "sigue con el 12": it posts your words verbatim with
`queue_state.py answer`, never a rewrite). Within two minutes the running queue **resumes the step
where it stopped**, on its stacked base: plan steps already committed are skipped and your answer,
with the literal text of the options you chose, is given to the builder. The steps that depend on it
follow in the same run, and see your answer too: if they meet the same contradiction they apply the
analogous option instead of blocking again.

## 8. Notifications

| Priority | When | Sent by |
|---|---|---|
| low (no sound) | step started/resumed, each plan step committed | scripts, 0 tokens |
| default | PR ready, queue finished, waiting for your answer, usage-limit pause and resume | scripts |
| high | block (blocker, open decision, gate, zone) | scripts |

Topic from the `NTFY_TOPIC` environment variable; never written in a repository. Progress pings can
be turned off with `notifications.progress: false`.

## 9. Using it every day

- **Design:** open a design session and say "vamos a diseñar el step de …" (skill `jaro:design`),
  then "crea el step".
- **Run:** in a terminal inside the repo (PowerShell on Windows, bash on WSL; VS Code's integrated
  terminal works), `jaro` (updates the plugin, then runs the queue on Sonnet without permission
  prompts and with Remote Control). `jaro solo el 12`, `jaro cloud` also work. Inside Claude Code you
  can just say "lanza la cola", "cómo va la cola", "sincroniza jaro".
- **Control from the phone:** Remote Control on the queue session ("para después de este", "para
  ya", "hasta las 18:00", "¿cómo va?") and ntfy for questions, blocks and PRs.
- **Review:** the PR carries the review findings and what was done with each, decisions taken,
  pending notes and next steps; a comment carries the step's metrics (tokens, cost units, time).
- **Learn:** `/jaro:learn-from-pr N` turns your corrections into lines of AGENTS.md or
  `.jaro/conventions.md`, with your approval.

## 10. Any repository, solo or team

- **Solo repositories** keep a versioned copy (`.claude/`, `.jaro/`) and can run in the cloud (there
  the session itself is the builder: skill `jaro:build`).
- **Team repositories** keep nothing versioned; the repository's own rules (AGENTS.md, TEAM.md,
  claim scripts, commit and log formats) always win and the plugin can only be stricter.
- **Repositories set up by AI Olympus** work as they are: Jaro reads `.olympus/config.yml`;
  `/jaro:sync` adds `.jaro/`.
- **New repository:** `/jaro:init` (solo or team), then design the first step with this method.

The builder does not explore beyond the spec: anything it needs must be reachable from it.
