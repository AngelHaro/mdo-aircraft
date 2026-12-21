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

Precision targets: everything in METHOD §3 (the builder will not explore, so the spec is all it gets). What you do now, in the session, rather than leave to the builder:
- *Plan steps*: one commit each, each a vertical slice through every layer it needs (e.g. model → solver → validation → figure), never one layer at a time; the first a tracer bullet that runs end to end; named tests (`tests/test_x.py::test_y`).
- *Validation*: search for a published value or worked example now when no independent oracle is known.
- *Data contracts* (§3.8b): **run** the snippet that compares the key sets and checks each "every row …"; never write a join or a universal statement you have not checked.
- *Gates* (§3.8g): compute with one read-only query the best value reachable on `affected:`; check that no single case (the most heavily weighted included) can cross the gate alone; decide `Calibration:` and `Re-run rule:` with a wall-clock criterion; name the `Baseline:`.
- *Reachable criteria*: check with a read-only command that every case a criterion requires is reachable with the step's mechanics and what *Must not change* freezes.
- *Type: design* (§3.8e): check each interface against the steps that will use it (inputs, constraints, units, frames, state).
- *Where the HOW goes* (§3.6): never cut a decision's reason to save words.
- *Smoke* (header line): one end-to-end command on a small input (< 1 min) that shows the step works, or `None.`.

**Dense, not short.** The builder and the reviewer both read the spec, and it stays in the builder's context the whole step. Same content, fewer words:
- Signatures, fields, file formats and constants in code blocks; behaviour as bullets, not paragraphs.
- Each fact once: a decision says the choice and one line of why; it does not restate what *Interfaces* already says (refer to it by name).
- No narrative of how the design session went, no alternatives that were rejected (only the choice), no "Decided by" boilerplate beyond `(AH)` (or `(AH, preflight)`).
- Long reference material (framework or tool quirks, external API notes) goes in *Interfaces* once, as bullets, not repeated in *Decisions* or *Plan steps*.

## 4. Check
Read the spec against `.jaro/plugin-conventions/procedures/writing-for-agents.md`. Run the checklist of METHOD.md §4 yourself and show Ángel the full step spec (in a code block) with any item that still fails. Iterate until it passes or Ángel accepts a gap explicitly (then it is written as a decision or `Free:`). What can be checked by running it is run now, read-only, when the repository is at hand: a file the spec dictates verbatim (a config or data block) goes through the project's own loader or schema test from a temporary copy, and a new file in a folder that feeds a hash or provenance field of committed results is named as a decision (their hash changes).

## 5. File it
When Ángel approves ("crea el step", "mételo en la cola"), follow the **new-step** skill (`/jaro-new-step`, or `jaro-new-step` in synced repos) with the approved spec. Do not commit anything to main.

## Never
Never implement the step in the design session, never leave a decision implicit, never invent file contents or signatures, never put the ntfy topic or any secret in a spec.
