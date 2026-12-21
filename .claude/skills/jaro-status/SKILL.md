---
name: jaro-status
description: Show the Jaro status of this repository - queued, in-progress and blocked steps with reasons, the running builder, open PRs and plugin version. With "--test-notify" (or "prueba la notificación") also sends a test notification to the phone. Use when Ángel asks "cómo va la cola", "estado de jaro", "qué está bloqueado" or invokes /jaro-status.
argument-hint: "[--test-notify]"
---

# Jaro — status

1. Without `.jaro/config.yml` or `.olympus/config.yml`, say Jaro is not set up here and suggest `/jaro-init`.
2. `PY` = `python_cmd` from the config. Run `PY .jaro/bin/queue_state.py retarget` (open PRs stacked on a merged branch go back to main), `PY .jaro/bin/queue_state.py status`, `PY .jaro/bin/queue_state.py warnings`, `PY .jaro/bin/jaro_queue.py daemon status`, `PY .jaro/bin/self_update.py check` and `PY .jaro/bin/install_alias.py --check`; if `.jaro/runs/current.json` exists, also `PY .jaro/bin/jaro_step.py wait --issue <its issue> --max 1`.
3. Show Ángel, in Spanish and compact:
   - Mode, local plugin version and whether a newer one exists.
   - The `jaro` command in this environment: installed in which profile file and whether it is current; if not, its `fix`.
   - Queue table: issue, title, priority, status (and what a `waiting` step waits for).
   - The queue process: running or not; its phase (building, CI, long run, paused by the usage limit until HH:MM, or waiting for Ángel's answer in #N); PRs it moved back to main; its `last_death` (when it died without a clean stop and for how long), if any.
   - Steps taken by hand (`manual`, label `jaro-manual`) and steps not launched because their `Runs if:` did not hold (label `skipped-condition`).
   - The running step: issue, elapsed time, the daemon status's `now` line (what it is doing and its last action) and its `alert` first if there is one; a live process with no activity for a long time is not "building".
   - Blocked steps with the reason (last comment starting with "**Jaro — step blocked" or "**AI Olympus — step blocked": `PY .jaro/bin/gh_rest.py issue-comments N`) and whether Ángel has already answered it.
   - Open PRs with links. Say the `text` of `warnings`: a PR it lists under `stale` was measured on an older `main` (re-run its mini-run, or the full run if its gate depends on the changed files, before merging it); an issue under `closed_queued` was closed without its own PR (reopen it, or remove its `queued` label if it really is done).
4. If asked to test notifications: `PY .jaro/bin/notify.py --event test --message "Prueba de notificación de Jaro"` and report whether it was sent. Its JSON also says `remote_control_at_startup` for the Claude Code of **this** environment (Windows and WSL have separate `~/.claude`): if it is not `on`, tell Ángel to run `PY .jaro/bin/install_alias.py` here.
5. Every project of this environment at once: `jaro status` in a terminal (or `PY .jaro/bin/projects.py status`).
