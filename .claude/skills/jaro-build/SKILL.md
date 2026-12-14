---
name: jaro-build
description: Be the Jaro builder for one started step in this session - implement it from its spec to an open PR with the builder's rules. Used by the queue in cloud sessions, where the `claude` CLI cannot start a separate builder. Use when the queue says so or Ángel invokes /jaro-build N.
argument-hint: "<issue-number>"
disable-model-invocation: true
---

# Jaro — build in this session

1. `PY` = `python_cmd` from the config. The step must be started (`.jaro/runs/current.json` names issue N); if not, run `PY .jaro/bin/queue_state.py start --issue N --base <base>` first.
2. `PY .jaro/bin/queue_state.py args --issue N` prints the step's data.
3. Read `.jaro/prompts/builder.md` (outside a synced repo: `${CLAUDE_PLUGIN_ROOT}/prompts/builder.md`) and follow it to the end with that data, exactly as the headless builder would: same plan, checks, commits, review subagent, findings, close and `result.json`. Here every plan step runs in this session (there is no queue process to start a new one): ignore the hand-off of §3.5.
4. After `result.json` says `pr_opened`, wait for the PR's CI: `PY .jaro/bin/ci_check.py wait --pr <PR>` (Bash timeout 600000 ms; call it again while `pending`). `red` → `PY .jaro/bin/ci_check.py log --pr <PR> --out .jaro/runs/N/ci-failure.md`, fix it once as the builder rules fix a review finding (root cause, never weakening a test; what needs approval is a block), commit with `<format, step fix>: CI`, add a `- CI: … — fixed (<sha>)` line to the PR body's *Review findings* and update the PR with `PY .jaro/bin/pr_check.py open --issue N --title "<same title>" --body-file .jaro/runs/N/pr-body.md --base <base>`, then wait again. Still `red` or `timeout` → `PY .jaro/bin/ci_check.py warn --pr <PR> --text "is red** at <sha>: <checks>. Do not merge before it is green."` and say so to Ángel.
5. Back in the queue (if it called you), go on with its section 3b.
