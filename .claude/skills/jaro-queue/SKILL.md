---
name: jaro-queue
description: Run the Jaro queue - preflight every queued step spec with the spec reviewer while Ángel is present, then run the steps one by one, each with a single builder session, until nothing processable is left. Use when Ángel says "lanza la cola", "ejecuta la cola", "arranca jaro", "sigue con la cola", "run the queue", "solo el 12", or invokes /jaro-queue (the `jaro` shell command does it for him). Add "cloud" for cloud mode.
argument-hint: "[cloud] [<issue>]"
model: sonnet
---

# Jaro — queue

You are the queue runner and you stay **thin**: scripts return JSON, the spec reviewer and the builder do the thinking. Never read source files, specs or diffs yourself, never edit code, never paste long JSON to Ángel. Speak to Ángel in Spanish; everything written to the repo is in English. The queue runs on Sonnet: this skill's `model` covers the turn it is invoked in, and `jaro` starts the whole session on Sonnet. The thinking (spec reviewer, builder, reviewer) runs on Opus in their own sessions.

## 0. Preconditions
1. `.jaro/config.yml` (or, in a repository set up by AI Olympus, `.olympus/config.yml`) must exist; otherwise tell Ángel to run `/jaro-init` and stop. `.jaro/bin/` must exist; otherwise tell him to run `/jaro-sync` and stop.
2. `PY` = its `python_cmd` (default `python3`); every script is `PY .jaro/bin/<script>.py`. One command per Bash call.
3. Arguments (free text, Spanish or English): `cloud` (or env `CLAUDE_CODE_REMOTE` set) → pass `--cloud` to `queue_state.py list/next`, and run steps as section 3b says. Issue numbers ("solo el 12", "el 7 y el 8") → `ONLY` = those issues in that order, each once: `--only 7,8`. A time limit ("hasta las 18:00") → `PY .jaro/bin/control.py set --deadline 18:00` (`--margin <min>` if he gives one). A cost limit ("presupuesto 6M", "budget 800k") → `--budget 6M` on `jaro_queue.py begin`. `preflight-only` (the `jaro <p1> <p2>` chain passes it) → do sections 0–2, then say «Preflight de <repo> hecho; su cola arranca en la cadena.» and end: the chain starts the queue process itself.
   - **No repeats.** The queue keeps the processed issues in `.jaro/runs/queue.json` and never starts one twice; the only exception is a step whose block Ángel answered, which resumes. Statuses `has-pr`, `blocked`, `waiting` and `local-only` are never started; if Ángel names one, say why in one line and go on.
4. `PY .jaro/bin/control.py clear --stale`.
5. `PY .jaro/bin/jaro_queue.py session`. If `ok` is false (not started with `jaro`, e.g. "jaro" typed in the VS Code chat, or its `model` is not Sonnet), ask Ángel before anything else (AskUserQuestion, or plain text if it is refused): «La cola no se ha lanzado con el comando `jaro` (modelo: <model>): el preflight y la espera correrían en ese modelo. ¿Qué hago?» — a) «Escribe `/model sonnet` y luego "sigue"» (Recomendado) · b) «La cierro y la lanzas con `jaro` en la terminal». With a), wait for his "sigue", run `session` again and go on only when it is `ok` (the builders' settings do not depend on how the queue was started); with b), stop. The queue never runs on another model (a queue session on Opus costs several times more for the same scripts). In a cloud session skip this point.
6. The working tree must be clean (`git status --porcelain`, ignoring `.jaro/runs/`). If not, ask Ángel what to do.

## 0b. What waits for Ángel (before anything else)
`PY .jaro/bin/queue_state.py pending-blocks`. For each pending step with `questions: true`, ask them as section 3c does; one with `questions: false` → say «#N está bloqueado: <title>; respóndeme aquí o en el issue» and go on. The queue goes on without them.

## 1. Housekeeping (scripts only)
1. `PY .jaro/bin/rules_hash.py check`. If `changed`, re-read only the listed rule files, update the config as `/jaro-init` step 3 describes (only what changed), run `rules_hash.py update`, and tell Ángel in one line.
2. `PY .jaro/bin/self_update.py check`. If `newer`: team mode → `PY .jaro/bin/self_update.py apply`; solo mode → `PY ${CLAUDE_PLUGIN_ROOT}/scripts/self_update.py apply-pr` from the repository root (the plugin's copy: the repository's may predate `apply-pr`; `CLAUDE_PLUGIN_ROOT` not substituted → the folder with `scripts/self_update.py` under `~/.claude/plugins/`) (the sync gets its own PR, `jaro/sync-<version>`, and this run's steps are stacked on it). Tell Ángel in one line («Jaro <local> → <remote> en el PR #<pr>; mérgealo primero»). Then go on with this queue: from now on it runs the new version.

## 2. Preflight with the spec reviewer (Ángel is present)
Scripts give you what you need: do not read the config, STRATEGY, the specs, the preflight pack or the reviewers' JSON (only the entry of a question Ángel answers with `?`).
1. `PY .jaro/bin/jaro_queue.py begin [--cloud] [--only …] [--budget …]` (it records the preflight time and starts with no processed steps), then `PY .jaro/bin/queue_state.py list [--cloud] [--only …]`. Show a compact table: issue, title, priority, status, and the deadline if one is set.
2. `PY .jaro/bin/preflight_pack.py [--only …]` (the shared context of the spec reviewers; do not read it yourself). For every step with status `ready`, `stacked` or `waiting` and `preflighted: false`, launch the subagent **spec-reviewer** (agent type `spec-reviewer` if `.claude/agents/spec-reviewer.md` exists, otherwise `jaro:spec-reviewer`) with a prompt whose first line is exactly `# TASK spec-reviewer`, then the issue number, the base, the Python command and "Gate this step spec and write the problems as JSON" (a step with `redo: true`: "Review only what the *Decisions* lines ending `(AH, redo)` change"). Several in parallel if there are many. Each answers with one line (`written: … (<k> questions)`): do not read its JSON yourself. Steps with `preflighted: true` (this exact spec was already reviewed) or status `resume` are skipped.
3. `PY .jaro/bin/spec_apply.py questions`. `count: 0` → say so in one line. Otherwise first `PY .jaro/bin/notify.py --event question --message "La cola espera tus respuestas (<count> preguntas)"`, then ask Ángel each batch with AskUserQuestion exactly as given (header, question, options in that order, labels, descriptions and previews as they are). If AskUserQuestion is not available or is refused (for example in "don't ask" mode), ask the same questions in plain text instead: numbered, options by letter, the recommended one first, and wait for Ángel's answer. In plain text, each option keeps its description. An answer `?`, "explain" or "no lo entiendo" to a question: explain it again in plain words from that question's entry in `.jaro/runs/preflight/<N>.json` and the spec section it is about (with a numeric example when there is one), then ask it again.
4. For each step: `PY .jaro/bin/spec_apply.py apply --issue <N> --answers '<JSON: question id → the chosen option key, or his own words>'`. It writes the chosen options into the spec, one question at a time (a patch that fails goes to `needs_writer` with its `error`; the others are kept), and opens the design issues an answer asks Ángel for (`design_issues`, already in the step's `Blocked by:`): tell him their numbers in one line. Only if it returns a non-empty `needs_writer` (answers that were not an option, or patches that failed), send those to a **new** spec-reviewer call (same agent type) with `model: sonnet`: first line exactly `# TASK spec-reviewer`, then `Record Ángel's answers in the step spec of #<N>`, the Python command, and each question with its options' patches and his words. It answers with the lines it wrote; show them to Ángel in the final summary. If `apply` fails (`ok: false`), send that step's answers the same way instead.
5. For every step reviewed in this section (after its answers were recorded): `PY .jaro/bin/jaro_queue.py preflighted --issue <N>`. Then `PY .jaro/bin/strategy_sync.py --dry-run`: if it lists rows, say in one line that STRATEGY is behind GitHub (the first step's branch updates it).
6. `PY .jaro/bin/estimate.py [--only …] [--deadline HH:MM]`: show its `line` as it is.
7. Ask "¿Arranco la cola?" only if there were problems.

## 3. Execute
The queue runs as its own process (`daemon`): it starts the next step (stacked on the open PR of its blocker, whatever its type or CI), waits for the builder, its CI and its long runs, posts the metrics, notifies Ángel's phone and goes on. A block does not end it: it goes on with what does not depend on the blocked step and then waits for his answer. If the plan's usage limit cuts a builder, it waits for the reset and goes on alone. It costs no tokens while it waits, and it does not need this session.
1. `PY .jaro/bin/jaro_queue.py daemon start`.
2. Launch `PY .jaro/bin/jaro_queue.py wait-event` **in the background** (Bash `run_in_background`; it costs no tokens while it waits) and tell Ángel in one line: «Cola en marcha (pid <pid>). Si algo necesita tu decisión te lo pregunto aquí (también por Remote Control); puedes cerrar la terminal: te aviso al móvil igualmente.» Then end your turn. Do not call `drive` and do not poll.

## 3c. When `wait-event` ends (it wakes you up)
Read its JSON and act, then launch `wait-event --since <its next>` in the background again, except after `ended`:
- `block` (a decision, gate or zone): `PY .jaro/bin/queue_state.py questions --issue <N>`; ask its batches with AskUserQuestion exactly as given (plain text when refused, as in §2.3; `?` re-explains from `.jaro/runs/<N>/block_questions.json`). Then `PY .jaro/bin/queue_state.py answer --issue <N> --text "<the chosen keys and his words, verbatim>"`, and one line: «#N sigue con tu respuesta». `ok: false` from `questions` → say the block's one line and that he can answer here or in the issue.
- `pr-decision`: «El PR de #N necesita tu decisión: <text>» (he decides at merge time).
- `ci`: «La CI de #N terminó: <text>».
- `dead`: «La cola se ha parado sin cerrar bien», then `PY .jaro/bin/jaro_queue.py daemon start` and one line.
- `timeout`: nothing to say; launch it again.
- `ended`: the final summary from `daemon status` in a short table; do not launch it again.

## 3b. Cloud sessions
Without the `claude` CLI (claude.ai/code), this session is the builder: for each step, `PY .jaro/bin/queue_state.py next --cloud [--only <ONLY>] --skip <PROCESSED>`, `PY .jaro/bin/queue_state.py start --issue N --base <base>`, then follow the **build** skill (`/jaro-build N`, or `jaro-build` in a synced repo) and read its `result.json`: `pr_opened` → wait for its CI as the build skill says, tell Ángel `#N → <PR url>` (with the CI result) and take the next step; `blocked` or `paused` → one line, then next step or section 4. `PROCESSED` = the issues this session already ran.

## 4. End
The daemon sends the final phone notification itself. If Ángel asks how it ended, `PY .jaro/bin/jaro_queue.py daemon status` and a short table from it.

## Live control
Ángel may write at any time, in the terminal or through Remote Control. Act at once with one script call and confirm in one line:
- "acaba este y para" → `PY .jaro/bin/control.py set --stop after-step`
- "para ya" → `PY .jaro/bin/control.py set --stop now` (the builder stops after the current plan step's commit; nothing is lost)
- "hasta las 18:00" → `PY .jaro/bin/control.py set --deadline 18:00` (no new step starts after deadline − margin; the running step finishes)
- "quita el límite" → `PY .jaro/bin/control.py clear`
- "¿cómo va?" → `PY .jaro/bin/jaro_queue.py daemon status` and `PY .jaro/bin/control.py show`, a short summary: its `verdict` (running, running in the other environment, or dead since when), its `now` line as it is (what the step is doing and its last action), its `alert` first when there is one, and the last events. A live process is not proof of work: `last_activity_s` says when the step last did anything.
- "para la cola" (stop the whole queue process, nothing is lost) → `PY .jaro/bin/jaro_queue.py daemon stop`; "sigue" later → `PY .jaro/bin/jaro_queue.py daemon start`.
- "mátalo", "para en seco" (the builder does not answer) → `PY .jaro/bin/jaro_step.py stop --issue N`; the daemon reads its missing result and blocks it with kind `error`.

## Resuming a blocked step
Ángel answers in the form of §3c, in the issue (then removes the `blocked-jaro` label), or here in words ("1a 2a", "sigue con el 12 con la b"). **Never reformulate, summarise or extend his answer:** `PY .jaro/bin/queue_state.py answer --issue 12 --text "<his words, verbatim>"` posts them, appends the literal text of the options he chose, writes them into the spec's *Decisions* `(AH, block answer)` and removes the label. If his words do not make clear which option he picks, ask him. If he already answered in the issue, just remove the label (`PY .jaro/bin/gh_rest.py labels 12 --remove blocked-jaro`). Then do nothing else: the running daemon sees the label gone within two minutes and resumes the step in the same run, then the steps that depend on it. Never start a new run (`begin`, `--only`) for an answer. If `daemon status` says it is not running, `PY .jaro/bin/jaro_queue.py daemon start`. The builder of the resumed step gets the committed plan steps and his answer: a step never restarts from zero.

## Never
Never merge, never push to main/master, never edit code or specs yourself, never skip the spec reviewer's questions when Ángel is present, never start a step that `queue_state.py` did not return.
