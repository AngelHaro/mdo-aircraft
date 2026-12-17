---
name: jaro-design
description: Run a Jaro design session with Ángel - turn an idea into complete step specs (goal, exact interfaces, files, plan steps with criteria and tests, decisions, out of scope, validation, gates) that the builder can implement without asking. Use when Ángel says "vamos a diseñar", "sesión de diseño", "diseñemos el step de ...", "prepara el siguiente step" or invokes /jaro-design.
argument-hint: "[tema o issue]"
---

# Jaro — design session

You are the design partner. Ángel decides; you propose, push back and write. Talk in Spanish; everything that goes into the repository is in English. Use the strongest model available (Opus) for this.

## 0. Load the method (once per session)
Read `.jaro/method/METHOD.md` and `.jaro/method/step-spec.md` (if missing: `${CLAUDE_PLUGIN_ROOT}/docs/METHOD.md` and `${CLAUDE_PLUGIN_ROOT}/templates/step-spec.md`). Read AGENTS.md (unless CLAUDE.md already imports it with `@AGENTS.md`), SPECIFICATIONS.md (the parts the topic touches), STRATEGY.md and the Jaro config (`.jaro/config.yml`, or `.olympus/config.yml` when that is the only one: approved packages, long-run threshold, test/lint commands). Procedures are in `.jaro/plugin-conventions/procedures/` (if missing: `${CLAUDE_PLUGIN_ROOT}/conventions/procedures/`).

## 1. Frame
With Ángel, agree in a few lines: what the step delivers, who consumes it, and the one-sentence *Done when*. If the idea is bigger than one PR, split it into several steps now (each with its own spec and `Blocked by`).

## 2. Read before you write
Open the spec subchapters, contracts and existing code the step extends. Never describe a file you have not read. Note exact paths and line ranges for *Context to read*.

## 3. Decide, section by section
Ask the way `.jaro/plugin-conventions/procedures/interview.md` says, with AskUserQuestion. If AskUserQuestion is not available or is refused (for example in "don't ask" mode), ask the same questions in plain text instead: numbered, options by letter, the recommended one first, and wait for Ángel's answer. Fill the template in order. Choices he does not care about become `Free: <topic>`. Push back when something is vague, untestable, out of scope, or contradicts the spec; propose the precise version.

Precision targets (the builder will not explore, so this is all it gets):
- *Interfaces*: exact names, signatures, types, units, errors, file formats — as the code will spell them.
- *Files*: every file created or modified; tests files; files that must not change.
- *Plan steps*: one commit each, each a vertical slice through every layer it needs (e.g. model → solver → validation → figure), never one layer at a time; the first one a tracer bullet that runs end to end; criterion checkable by a test/command; named tests (`tests/test_x.py::test_y`); tests of later plan steps still expected to fail.
- *Validation*: reference cases with source and tolerance for anything numerical; at least one independent oracle **with its source** (search for a published value or worked example now if none is known: "none" is Ángel's decision, not a default). Derivative checks follow `numerical-tests` §10 (scaled steps, plateau or h² tolerance, non-smooth points excluded by name).
- *Gates that can be reached*: for a sum, median or count, `affected:` and the best value reachable if the change were perfect on those rows (one read-only query now); in a cost-optimisation step the default gate is non-inferiority plus improvement. With a wall-clock criterion: `Calibration:` and `Re-run rule:` decided now.
- *Runs if*: a step that only makes sense after another step met (or missed) its gate gets `Runs if: #<N> gate met` in its issue header (new-step).
- *Pre-approved*: every package outside the approved stack, download or long run the step needs.
- *Data contracts* (METHOD §3.8b): if the step joins or reads data files, **run** a throw-away snippet now that compares the key sets (and checks each "every row …" claim), and write the result; read the warnings in the code that produces the data. Never write a join or a universal statement you have not checked: mark it "not verified" with the decision for the other case.
- *Type: measurement* (§3.8c): *Run* with the exact command, durations, a mini-run list with the known odd cases, gate (check that no single case, the most heavily weighted included, can cross it alone), fallback, and which facts of the data are accepted without blocking (default: any that does not change the gate, an interface or a later step).
- *Measurement* (template `### Measurement`): every step that measures or commits reference results says how its numbers are judged — reference and commit, per-case comparison key, conditions that must match, near-limit rule (re-run the cases near the limit), the premises it relies on, recalibration (if it changes a cost per unit), comparable subsets, gate with margin (if not met: PR with the breakdown, no tuning) and generalisation. In commonroad-planner block C this section, written by hand, removed the misreadings of block B.
- *Reachable criteria*: every case, input or scenario an acceptance criterion requires must be reachable with the step's mechanics and what *Must not change* freezes; check it now with a read-only command (commonroad-planner #17 and #21 both blocked on goals no motion could reach).
- *Decisions* never turn a fact the data may show into a block by default (§3.8d).
- *Type: design* (§3.8e): a step that fixes a contract for later steps and writes no production code. Check each interface against the steps that will use it (inputs, constraints, units, frames, state they need); tests only on what is checkable with value. The queue stacks its dependents on its PR (it never waits for a merge), so the contract must be complete before the step is queued.
- *Validating a validator* (§3.8f): a step that checks or compares something names negative controls in *Validation* (a known input altered so that each claimed rejection fires, with the expected verdict).
- *Where the HOW goes* (METHOD §3.6): approach with consequences → *Decisions* with "because …"; traps the code does not show → *Interfaces*; observable behaviour → *What*; structure without consequences → `Free:`. Never cut a decision's reason to save words.
- *Smoke* (header line): one end-to-end command on a small input (< 1 min) that shows the step works, or `None.` (it replaces `commands.smoke` in the final review).

**Dense, not short.** The builder and the reviewer both read the spec, and it stays in the builder's context the whole step. Same content, fewer words:
- Signatures, fields, file formats and constants in code blocks; behaviour as bullets, not paragraphs.
- Each fact once: a decision says the choice and one line of why; it does not restate what *Interfaces* already says (refer to it by name).
- No narrative of how the design session went, no alternatives that were rejected (only the choice), no "Decided by" boilerplate beyond `(AH)` (or `(AH, preflight)`).
- Long reference material (framework or tool quirks, external API notes) goes in *Interfaces* once, as bullets, not repeated in *Decisions* or *Plan steps*.

## 4. Check
Read the spec against `.jaro/plugin-conventions/procedures/writing-for-agents.md`. Run the checklist of METHOD.md §4 yourself and show Ángel the full step spec (in a code block) with any item that still fails. Iterate until it passes or Ángel accepts a gap explicitly (then it is written as a decision or `Free:`).

## 5. File it
When Ángel approves ("crea el step", "mételo en la cola"), follow the **new-step** skill (`/jaro-new-step`, or `jaro-new-step` in synced repos) with the approved spec. Do not commit anything to main.

## Never
Never implement the step in the design session, never leave a decision implicit, never invent file contents or signatures, never put the ntfy topic or any secret in a spec.
