---
name: jaro-sync
description: Refresh the copy of Jaro inside this repository (scripts, builder prompt, method, conventions, pre-push hook and, in solo mode, agents, skills and permissions) to the installed plugin version, also in repositories set up by AI Olympus. Use when Ángel says "sincroniza jaro", "actualiza jaro", "pasa este repo a jaro", "update Jaro" or invokes /jaro-sync. The queue already updates between steps.
---

# Jaro — sync

1. `PY` = `python_cmd` from `.jaro/config.yml` (or `.olympus/config.yml`, which Jaro reads as it is: never migrate or edit `.olympus/`).
2. If `.jaro/bin/self_update.py` exists: `PY .jaro/bin/self_update.py check` → tell Ángel local and remote version in one line. If newer (or Ángel insists): team mode → `PY .jaro/bin/self_update.py apply`; solo mode → step 3.
3. Solo mode, in this order:
   0. If a queue works in this folder (`PY .jaro/bin/jaro_queue.py daemon status` → `running`, with `worktree.enabled` off), stop: «La cola está trabajando en esta carpeta; sincronizo cuando termine (o escribe «para la cola» antes).» Switching branches here would move the builder's tree.
   1. Create a branch `jaro-sync-<version>` from `origin/<base>`.
   2. With `.jaro/bin/` present: `PY .jaro/bin/self_update.py apply --commit`. Without it (first sync): `PY ${CLAUDE_PLUGIN_ROOT}/scripts/sync_vendor.py --mode <mode>` (`CLAUDE_PLUGIN_ROOT` not substituted → the folder with `scripts/sync_vendor.py` under `~/.claude/plugins/`), then commit `.jaro/`, `.claude/`, `.gitignore` and any ruff or pytest config it changed as "chore: set up Jaro <version>".
   3. If the output has `olympus_leftovers` (AI Olympus agents and skills still in `.claude/`), list them for Ángel and propose removing them in this branch, so their descriptions stop loading in every session; with his yes, remove and commit them. Also remind him once to disable the `ai-olympus` plugin in this repo (`claude plugin disable ai-olympus@ai-olympus --scope project`), so there is one guard and one shortcut.
   4. If the output has `claude_md: "links-agents"`, propose replacing CLAUDE.md with `@AGENTS.md` plus one line saying the rules are there; only with his yes.
   5. If `commands.smoke` is empty, propose one end-to-end command on a small input (< 1 min); with his yes, set it in the config and commit.
   6. Push (`git push -u origin jaro-sync-<version>`) and open a PR (`PY .jaro/bin/gh_rest.py pr-create --title "Sync Jaro <version>" --body-file .jaro/runs/tmp-body.md --head jaro-sync-<version>`).
   Do not run the project's tests, lint or docs build: the PR changes only Jaro's copy (and at most a line of test configuration), and its CI checks the project. Never commit on main.
