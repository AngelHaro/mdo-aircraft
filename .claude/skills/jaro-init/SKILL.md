---
name: jaro-init
description: Set up Jaro in the current repository - detect solo or team mode and the Python command (Windows or WSL), read the repo's rules, confirm test/lint/smoke commands, write .jaro/config.yml, copy the scripts (and in solo mode the agents, skills and permissions for the cloud mode), create the document structure and GitHub labels. Use when Ángel says "inicializa jaro", "instala jaro en este repo", "init Jaro" or invokes /jaro-init.
---

# Jaro — init (once per project)

Talk to Ángel in Spanish; write files in English. Ask before anything that is not described here. A repository with `.olympus/config.yml` (set up by AI Olympus) does not need init: run the **sync** skill instead, and Jaro reads that config.

## 1. Locate the plugin
`PLUGIN` = `${CLAUDE_PLUGIN_ROOT}`. If that text was not substituted, find the folder that contains `scripts/sync_vendor.py` under `~/.claude/plugins/` (it ends in `.../jaro/<version>/`). Use it only in this skill.

## 2. Detect environment and mode
1. Python command: try `python3 --version`, then `python --version`, then `py -3 --version`; the first that prints Python 3.9+ → `PY`. On Windows `python3` is often the Microsoft Store stub (it prints "Python was not found"): skip it. `sync_vendor.py` writes `PY` into `.claude/settings.json` as `JARO_PYTHON`, so the hooks use it too.
2. `gh auth status` must succeed; `git remote get-url origin` must point to GitHub.
3. Mode: **team** if `TEAM.md` exists and lists 2+ members (non-`former`), otherwise **solo**. Show Ángel the detected mode and ask him to confirm.

## 3. Read the repo's rules → config
(Solo mode: do section 5 first if the documents do not exist yet.)
Read whatever exists of: AGENTS.md, CLAUDE.md, TEAM.md, CONTRIBUTING.md, COMMANDS.md, SPECIFICATIONS.md (§5 approved stack), `.github/` (CODEOWNERS, PR template), `pyproject.toml`/`package.json`. Then write `.jaro/config.yml` from `PLUGIN/templates/config.yml` and fill:
- `mode`, `python_cmd: PY`, `language: en`
- `commands.test` / `commands.lint`: from COMMANDS.md or the project files, written for **this** environment (Windows or WSL); **confirm both with Ángel**. If the test runner is not pytest and accepts files, also `commands.test_files` (with `{files}`); if the lint command does not end in ` .`, `commands.lint_files` (with `{files}`)
- `commands.smoke`: one end-to-end command on a small input (< 1 min); **confirm it with Ángel**; empty if there is none yet
- `commit_format`, `branch_format`: from the repo rules (team: `S{impl} #{issue} {step}: {summary}` and branches made by `claim.sh`); solo: the defaults
- `paths`: steps, decisions and log folders and the spec files; `contracts`: files or folders the specs name as contracts between parts
- `approved_packages`: the package names of SPECIFICATIONS §5 (empty list if none)
- team only: `member.initials`, `member.levels`, `member.slots`, `claim_command`, `gates.long_run_minutes`, `pr.ready: true`, `decisions.obvious_without_asking: true`

## 4. Install into the project
1. `PY PLUGIN/scripts/sync_vendor.py --mode <mode> --python PY`. Permissions are allow-all plus hard denies; safety comes from the `gates.py` guard and a local `pre-push` hook that rejects pushes to main/master (if the repo had one, it is written as `pre-push.jaro`: tell Ángel to chain it).
   - solo: scripts, prompts and method to `.jaro/`, agents/skills (prefixed `jaro-`) and permissions + hook to `.claude/` → versioned, needed for the cloud mode. It adds `.jaro` to ruff's `extend-exclude`; if the output says to do it by hand, do it, and the same for any other linter the project runs.
   - team: `.jaro/` and `.claude/settings.local.json`, excluded through `.git/info/exclude` → nothing versioned.
2. `PY .jaro/bin/rules_hash.py update`.

## 5. Solo mode only: document structure
Create from `PLUGIN/templates/solo/` whatever is missing (never overwrite): AGENTS.md (fill the Project pointers), CLAUDE.md, SPECIFICATIONS.md, STRATEGY.md, COMMANDS.md, README.md, `plans/`, `decisions/`, `log/` (each with its README.md), `docs/knowledge/spec/`, `.jaro/conventions.md`. A repository with another layout keeps it and `paths:` points to it.
Create the GitHub labels if missing (`PY .jaro/bin/gh_rest.py label-ensure <name> <hex>`): step 1D76DB, implementation 5319E7, queued 0E8A16, in-progress FBCA04, blocked-jaro D93F0B, local-only BFD4F2, priority:1 B60205, priority:2 D93F0B, priority:3 FBCA04.
Commit everything on a branch `jaro-setup` and open a PR (`PY .jaro/bin/gh_rest.py pr-create --title "Set up Jaro" --body-file .jaro/runs/tmp-body.md --head jaro-setup`). Never commit on main.

## 6. Final check
- `PY .jaro/bin/notify.py --event test --message "Jaro listo en <repo>"` → ask Ángel whether it arrived. If `NTFY_TOPIC` is missing: on Windows `setx NTFY_TOPIC "<topic>"` (new terminal afterwards); on WSL/Linux `echo 'export NTFY_TOPIC="<topic>"' >> ~/.bashrc`.
- Run the test and lint commands once; `PY .jaro/bin/gh_rest.py issue-list --label queued` works; `claude --version` works (the builder needs the CLI).
- The `jaro` shortcut: `PY PLUGIN/scripts/install_alias.py` (PowerShell profile on Windows, `~/.bashrc` on WSL/Linux; each environment needs it once). Tell Ángel to open a new terminal.
- How to work (method: `.jaro/method/METHOD.md`): design session ("vamos a diseñar el step de …") → "crea el step" → `jaro` in a terminal inside the repo (VS Code's integrated terminal works). In solo repos the same skills exist as `jaro-*` for cloud sessions.
