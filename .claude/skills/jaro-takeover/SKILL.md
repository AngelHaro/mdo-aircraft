---
name: jaro-takeover
description: Take a Jaro step out of the queue to finish it by hand in this session, then hand it back with its PR rewritten, result.json and metrics. Use when Ángel says "termino yo el step 12", "tomo el 12 a mano", "lo acabo yo", "ya está, devuélvelo a la cola" or invokes /jaro-takeover 12.
argument-hint: "<issue> [done]"
---

# Jaro — take a step by hand

Talk to Ángel in Spanish; everything written to the repository is in English. `PY` = `python_cmd` from the Jaro config (`.jaro/config.yml`).

Done when: the step carried the `jaro-manual` label while it was worked by hand, its PR body follows the two layers of `.jaro/plugin-conventions/procedures/write-pr/SKILL.md` and describes the final state of the branch, `.jaro/runs/<N>/result.json` exists, the metrics of the manual sessions are on the PR, and the label is gone.

## 1. Take it
1. `PY .jaro/bin/takeover.py start --issue <N>`: the queue now skips the step (as if it were blocked), so no builder writes on its branch while you do.
2. Check out the step's branch (`git fetch origin` and `git checkout <branch>`; the branch is in `.jaro/runs/<N>/step.json`, or the open PR that closes #N). Read `.jaro/runs/<N>/handoff.md` and the spec before changing anything.
3. Work as the builder would (`.jaro/prompts/builder.md`: plan steps, `step_commit.py` with the checks, measurements through `long_run.py`), with Ángel deciding instead of blocking.

## 2. Hand it back (when Ángel says it is done)
1. Rewrite the PR body from the branch as it is now, following `.jaro/plugin-conventions/procedures/write-pr/SKILL.md` (rewrite branch: keep every fact, number, link and `Closes #N`; the measurement and gates as measured last, not as in the first pass). Show Ángel the outcome line and the top layer and wait for his yes, then `PY .jaro/bin/gh_rest.py pr-edit <PR> --body-file .jaro/runs/<N>/pr-body.md`. If there is no PR yet, open it with `PY .jaro/bin/close_step.py` as the builder does.
2. `PY .jaro/bin/takeover.py finish --issue <N> --pr <PR> [--gate "<met | not met | met (within noise)>"] --summary-es "<one Spanish line>"`: result.json, metrics of the interactive sessions since step 1 on the PR, label removed.
3. Tell Ángel the PR link and whether the metrics were published (`metrics: false` → give the error line).
