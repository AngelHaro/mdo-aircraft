---
name: jaro-run-step
description: Run a single Jaro step (preflight with the spec reviewer, then the builder, resuming where it stopped) for one GitHub issue. Use when Ángel says "ejecuta el step 12", "haz solo el 12", "sigue con el 12", "run step 12" or invokes /jaro-run-step 12.
argument-hint: "<issue-number> [cloud]"
---

# Jaro — run one step

Follow the **queue** skill (`${CLAUDE_PLUGIN_ROOT}/skills/queue/SKILL.md`, or `.claude/skills/jaro-queue/SKILL.md` in a synced repo) with the issue number as its argument: sections 0–3 restricted to that issue, then report the result in one or two Spanish lines. If the issue is `waiting`, say which blocker it waits for and stop. If it is `blocked` and Ángel asked to continue it: with his answer here, `PY .jaro/bin/queue_state.py answer --issue N --text "<his words>"`; otherwise remove the label (`PY .jaro/bin/gh_rest.py labels N --remove blocked-jaro`). Do not continue with other steps.
