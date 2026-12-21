# The Jaro method

How work flows from a design conversation to a ready pull request, in any repository that uses
Jaro. Every Claude that helps you design follows it (vendored at `.jaro/method/METHOD.md`).

> **The one rule.** The builder only builds what the step spec says. The design session decides;
> the builder executes. Every gap in the spec costs a fix, a guess or a block while you are away.

## 1. Roles

| Who | Where | Does | Never does |
|---|---|---|---|
| **You (Ángel / the member)** | design session (Claude Opus) | decide *what* and *how*: interfaces, files, plan steps, tests, references, scope | write code for queued steps |
| **Design Claude** | same session | proposes options, pushes back, writes the step spec with you, files the issue | implements; leaves a decision implicit |
| **Spec reviewer** (Opus; Sonnet records your free answers) | queue preflight, you present | checks each spec against §4 and asks you the open questions in plain words | invents answers |
| **Builder** (one headless Opus session per step) | the whole step | plans, implements, tests, commits each plan step, launches the reviewer, fixes, opens the PR | explores beyond the spec; changes a spec criterion; edits the harness |
| **Reviewer** (Opus, clean context) | once per step, after green checks | judges spec + diff + checks; findings with severity, evidence and root cause | sees the builder's reasoning; edits files |
| **Queue** (Sonnet, small context) | your `jaro` session | runs the preflight, starts the queue process | reads code or specs |
| **Scripts** | everywhere | queue, branches, gates, checks, commits, PR, notifications, metrics (0 tokens) | — |

The builder is the only writer; its one subagent, the reviewer, only reads.

## 2. The flow

```
 you + design Claude ──► step spec ──► GitHub issue (queued) ──┐
                                                               │
                  preflight: spec reviewer, you answer ◄───────┘
                                      │
                         queue process (jaro_queue.py daemon)
                                      ▼
            builder (claude -p, Opus): plan ─► per plan step:
                implement + tests ─► step_commit.py --run-checks (green or nothing)
            ─► review_bundle.py (full checks) ─► reviewer ─► fixes ─► findings.md
            ─► close_step.py (session log, PR) ─► result.json
                                      │
               queue: CI, metrics comment, phone, next step
                                      │
                       you review and merge (`jaro merge`), never Jaro
```

Nothing reaches `main` without you: the builder works on a step branch, a pre-push hook refuses
`main`/`master`, `gates.py` denies merges, force pushes and protected zones.

## 3. The design session

It ends when every step it created has a **complete step spec**:

1. **Frame the step.** What exists after it that does not exist now, who consumes it, and the
   one-sentence *Done when*.
2. **Read before deciding.** Open the spec subchapter, the contract and the code the step extends;
   their exact paths go into *Context to read*. Never describe a file you have not read.
3. **Fix the interfaces.** Every public name as the code will spell it, with types, units, errors
   and formats: the builder writes its tests against them.
4. **List the files.** Create / modify / tests / must not change: the step's *Touches*.
5. **Cut plan steps.** One commit each, with a criterion a test or command checks, its named tests,
   and the tests of later plan steps expected to still fail after it.
6. **Decide.** Every choice with two or more reasonable options goes into *Decisions* with its
   reason; a choice you do not care about is `Free: <topic>`. **Where the HOW goes:**

   | Kind of HOW | Where | Why |
   |---|---|---|
   | Approach with consequences: method, algorithm, process structure, code to reuse | *Decisions*, with "because …" (binding) | with the reason the builder knows what not to "improve" |
   | Traps the code does not show: framework semantics, edge cases, documented states | *Interfaces* (and *What*) | knowledge any model fails without |
   | Observable behaviour and edge cases of each plan step | *What* | what the tests check and the reviewer judges |
   | Structure without consequences: private names, how functions are split | `Free:` | fixing it without a reason only costs iterations |

7. **Bound the scope.** *Out of scope* lists what a reasonable implementer might add and must not.
8. **Give references.** *Validation* names reference cases with source and tolerance, at least one
   an independent oracle with where it comes from (search for a published value now; "none" is your
   decision). Criteria follow `numerical-tests` §10–14 (derivatives that can hold, tie-breaks,
   cross-platform tolerances, premises in the step's configuration). A value another step produces
   is cited by contract (`from #N: <file>#<key>`), never copied as a number.

   **8b. Data contracts.** A step that joins or reads data files compares the key sets *now* (a
   throw-away snippet) and writes the result in *Interfaces → Data contracts*; every "every row …"
   gets its evidence or "not verified" + the decision; the warnings and documented states of the
   code that produces the data are read and listed.

   **8c. Measurement steps.** A step whose main output is a run's results is `Type: measurement`:
   *Interfaces → Run* gives the exact command, durations, a mini-run (10–20 cases incl. the odd ones,
   before the full run), the gate, the fallback and the data facts accepted.

   **8d. Facts of the data are not decisions by default.** `decisions.data_facts`: `accept`
   (default) = accept, list in the PR and the docs, propose a follow-up, blocking only if it changes a
   public interface, the gate or a later step's contract; `block` = every unforeseen fact is an open
   decision.

   **8e. Design steps.** A step that fixes a contract for later steps (architecture, interfaces,
   ADRs, a data format) and writes no production code is `Type: design`; its tests cover only what is
   checkable with value (code blocks that parse, links, toctree, well-formed ADRs). Its review
   compares the contract with the steps that consume it, which the queue stacks on its PR: the
   contract must be complete when queued.

   **8f. Validating a validator.** A step that checks, compares or validates names negative controls
   in *Validation*: known inputs altered so that each claimed rejection fires, with the verdict.

   **8g. Measurement.** A step that measures or commits reference results has `### Measurement`:
   - reference and commit, a per-case comparison key (never counts alone), conditions that must
     match, a near-limit rule, comparable subsets, recalibration;
   - `Baseline:`, the best earlier result of the same artifact, compared per case besides the gate's
     reference (required when the step changes a default or a result that already has committed
     results);
   - premises, each with `check:` (a cheap measurement before any full run) and `if violated:
     continue | report-only | block`; one measured under other conditions or with another
     algorithm gives the conversion; one that depends on an earlier step says `from #N`;
   - the gate with its margin (not met: the PR with the breakdown, no tuning); on a sum, median or
     count, `affected:` and its reachability checked now; on a count against a wall-clock limit, its
     noise band (a margin inside it is `met (within noise)`); a dev-set result the rest does not
     confirm is at most `met (not generalised)`; what it leaves out is reported anyway;
   - with a wall-clock criterion, `Calibration:` and `Re-run rule:` decided before measuring.

   A new operation in an inner loop gets a micro-benchmark in the design session. A step that only
   makes sense if another met its gate gets `Runs if:`; one that reads nothing another writes but
   must come after it gets `After:` (order only), not `Blocked by:`.
9. **Pre-approve gates.** Packages outside the approved stack, downloads and long runs go in
   `Pre-approved:`, or the step blocks when it reaches them.
10. **File it.** `/jaro:new-step` ("crea el step") writes the spec into the issue body under
    `## Step spec` with the header fields (`Implementation`, `Blocked by`, `Touches`, `Done when`,
    `Spec: plans/<issue>-<slug>.md`). Nothing is committed to `main`: the spec file is written on the
    step branch and arrives with its PR.

The conversation is in Spanish; everything written into the repository is in English.

## 4. The step spec

Template: `templates/step-spec.md` (vendored at `.jaro/method/step-spec.md`). Every section is
mandatory (`None.` when it does not apply):

| Section | Answers | Used by |
|---|---|---|
| Goal | why the step exists now | everyone |
| Done when | one verifiable sentence | builder (`Closes` vs `Refs`) |
| Context to read | exact paths/sections | builder (only these are read) |
| Interfaces | signatures, types, units, errors; Data contracts, Run, Measurement | builder, reviewer |
| Files | create / modify / tests / must not change | Touches, gates, reviewer |
| Plan steps | what · criterion · tests · still-failing tests | the whole loop |
| Decisions | choices made + `Free:` topics | builder, reviewer (never reopened) |
| Out of scope | what not to add | builder, reviewer |
| Validation | reference cases, source, tolerance | builder's tests |
| Pre-approved | packages, downloads, long runs | gates.py |
| Progress | maintained by step_commit.py | resume |

### Quality checklist (the spec reviewer asks about every item that fails)

- [ ] *Done when* is checkable by a command or a test.
- [ ] Every path in *Context to read* and *Files → Modify* exists on the base branch, and every path of *Files* is inside *Touches*.
- [ ] Every public name a test will import appears in *Interfaces* with its full signature; units for every physical quantity.
- [ ] Every plan step has a criterion, at least one named test and its still-failing list.
- [ ] No plan step needs a choice that is neither in *Decisions* nor `Free:`.
- [ ] Numerical steps have *Validation* cases with sources, one an independent oracle; a validator has negative controls.
- [ ] *Blocked by* lists every step whose output this one uses; values from other steps are cited by contract.
- [ ] Data files read or joined → *Data contracts*; `Type: measurement` → *Run* with a mini-run; a measurement → `### Measurement` complete (§3.8g).
- [ ] A document-only step that fixes a contract is `Type: design`.
- [ ] Everything outside the approved stack is in `Pre-approved:`.

### Where things live

- **SPECIFICATIONS.md / docs/knowledge/spec/** — the design of the system (stable, compact).
- **STRATEGY.md** — the order of implementations, one line per step issue.
- **plans/`<issue>`-`<slug>`.md** — the step spec: in the issue body until the step starts, then on
  the step branch, part of its PR; its `## Progress` is the step's state.
- **decisions/** — one file per decision taken during a run.
- **log/** — one session log per step, with its process statistics.

## 5. What a gap in the spec costs

| Gap | What happens in the run |
|---|---|
| Interface not spelled out | tests and code agree with each other, not with you |
| Path missing from *Context to read* | the builder explores (tokens) or guesses |
| Choice neither decided nor `Free:` | open decision → block → phone |
| Scope not bounded | work that belongs to later steps |
| No still-failing list | later plan steps' tests look like regressions |
| A criterion that cannot hold | `needs-decision` PR: you decide, after the run |

## 6. Inside a step

- **One writer.** One builder session writes the whole step; a session cut by the usage limit or
  a crash, or one per plan step (`builder.session_per_plan_step`), goes on from the committed work
  and a short hand-off (`.jaro/runs/<issue>/handoff.md`).
- **Spec criteria are yours.** A criterion the builder cannot meet stays in its test (`xfail`), and
  the PR opens as `needs-decision` without stopping the queue; it blocks only when a queued step
  builds on it.
- **Frozen tests.** A committed test cannot be changed or deleted to make the checks pass
  (`step_commit.py`); a test that is itself wrong goes through `--allow-test-change "<reason>"`, a
  `Test-change:` trailer the reviewer judges.
- **Deterministic verification.** `checks.py` (targeted per plan step, tests marked `slow` left
  out; `--full` before the review) records every run with the exact tree fingerprint;
  `step_commit.py` commits only a green tree; slow full suites run in the background so the
  builder's prompt cache never expires while it waits.
- **One clean review.** `review_bundle.py` writes spec path, checks, diff and the author's claims to a
  file; one reviewer reads it with a clean context. Every finding is closed in `.jaro/runs/<issue>/findings.md`, fixed or
  not fixed with its reason. There is no second round: the PR review is yours.
- **CI is the last check.** A step ends when its PR's CI is known; red gets one fix round, then a
  warning at the top of the PR and an alert, and the steps after it stack on it with its failures
  named as inherited.
- **Stacking.** A step whose blockers have open PRs starts on their branch (the last one of the
  queue run when it contains them all); when a PR is merged, those stacked on it move back to `main`.
  Merge in order, with merge commits (`jaro merge`).
- **Long runs** go through `long_run.py`, detached, from a committed tree, waited for in blocks of
  4 minutes.
- **The usage limit** pauses the step; the queue sleeps until the reset and goes on by itself.
- **Faults that come back:** red checks after a fix → `.jaro/plugin-conventions/procedures/diagnose.md` before editing again; three
  attempts per plan step, then a block.

## 7. Blocks, answers and resuming

The queue runs as its own process: a block does not end it. It goes on with the steps that do not
depend on the blocked one, then waits for your answer at no token cost.

A step blocks only for checks that stay red, an open design decision, a gate, a protected zone, a red
base, or a criterion a later queued step depends on. The block commits pending work as `wip`, labels
the issue `blocked-jaro`, comments numbered questions with lettered options (`1a`, `1b`…) and a
recommendation, and sends a high-priority notification.

Answer in the issue ("1a 2a" is enough) and remove the label, or tell the queue. The running queue
resumes the step where it stopped: committed plan steps are skipped and your answer, with the text of
the options you chose, goes to the builder; the steps that depend on it see it too.

## 8. Notifications

| Priority | When |
|---|---|
| low (no sound) | step started or resumed, plan step committed |
| default | PR ready, queue finished (with its inbox), waiting for your answer, usage-limit pause |
| high | block |

Topic from the `NTFY_TOPIC` environment variable, never written in a repository; progress pings off
with `notifications.progress: false`.

## 9. Every day

- **Design:** "vamos a diseñar el step de …" (`jaro:design`), then "crea el step".
- **Run:** `jaro` in a terminal inside the repository (`jaro <project>` from anywhere); the preflight
  asks, estimates cost and end time, and the queue runs on its own. Control it from the phone through
  Remote Control ("para después de este", "hasta las 18:00", "¿cómo va?").
- **What needs you:** `jaro inbox`; merge a chain with `jaro merge <PR>`; redo a step with
  `jaro redo <N> "<note>"`; check the setup with `jaro doctor`.
- **Review:** the PR carries the findings and what was done with each, decisions taken, pending notes
  and next steps; a comment carries the step's metrics.
- **Learn:** `/jaro:learn-from-pr N` turns your corrections into lines of AGENTS.md or
  `.jaro/conventions.md`, with your approval.

## 10. Any repository, solo or team

- **Solo repositories** keep a versioned copy (`.claude/`, `.jaro/`) and can run in the cloud (the
  session itself is the builder: `jaro:build`).
- **Team repositories** keep nothing versioned; their own rules (AGENTS.md, TEAM.md, claim scripts,
  commit and log formats) win, and the plugin can only be stricter.
- **Repositories set up by AI Olympus** work as they are (`.olympus/config.yml`); `/jaro:sync` adds
  `.jaro/`.
- **New repository:** `/jaro:init`, then design the first step with this method.
