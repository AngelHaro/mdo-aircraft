---
name: jaro-learn-from-pr
description: Turn Ángel's corrections on a merged PR into rules for this repository (AGENTS.md or .jaro/conventions.md) and propose them for approval. Use when Ángel says "aprende de este PR", "saca reglas del PR N" or invokes /jaro-learn-from-pr N.
argument-hint: "<pr-number>"
---

# Jaro — learn from a PR

If the builder did something wrong, the fix is a line in the repository's rules, so it does not happen again.

1. `PY .jaro/bin/gh_rest.py pr-view N` (body and comments) and `gh api repos/{owner}/{repo}/pulls/N/comments` (inline review comments). Also the commits Ángel pushed on the branch after the PR opened (`git log` of the PR's commits, author ≠ the builder's). Consider only his corrections (and, in team mode, the team's reviewers).
2. Turn each correction into a candidate rule: one imperative line, general enough to apply again, specific enough to check. Ignore one-off fixes that will not repeat. Check each against the current AGENTS.md and `.jaro/conventions.md`: a rule already there that was not followed is reported as such, not added again.
3. For each candidate, its destination: AGENTS.md (a rule for anyone working in the repo) or `.jaro/conventions.md` (a rule for the builder only).
4. Ask Ángel to approve them (AskUserQuestion, multi-select, in Spanish). Only approved rules continue. If AskUserQuestion is not available or is refused (for example in "don't ask" mode), ask the same questions in plain text instead: numbered, options by letter, the recommended one first, and wait for Ángel's answer.
5. Solo mode: add them on a branch `rules-pr-N`, commit, push and open a PR (`PY .jaro/bin/gh_rest.py pr-create --title "Rules from PR #N" --body-file .jaro/runs/tmp-body.md --head rules-pr-N`). Team mode: propose the AGENTS.md lines to the team in a PR the same way, and keep builder-only lines in `.jaro/conventions.md` only if the repo versions it. Never commit on main.
