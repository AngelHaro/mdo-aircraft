# Procedure: writing for agents

Read when writing or reviewing text that an agent reads on every call: an agent prompt, a skill, a procedure, AGENTS.md, a step spec, or a convention. Adapted from `writing-for-agents` (Matt Pocock).

Done when: every line passes the checks below, and the text says when the reader is done.

1. **No-op test.** For each line: what would the agent do differently if it were deleted? Nothing → delete it. Every line is paid on every call.
2. **Say it positively.** "Write files with the Write tool" beats "never use echo or heredocs". Keep a "never" only for a real prohibition (a security rule, a gate).
3. **Single source of truth.** Each rule lives in one file; others point to it. A definition repeated in three prompts drifts apart (`dev/jaro_review.py` finds repeated sentences).
4. **No sediment.** No rule tags, version stamps, "since version X", "no longer", history or the reason a rule was added: that goes to the CHANGELOG. The agent needs the rule, not its story.
5. **Explicit "done when".** Every task ends with a checkable finish line (a command passes, a file exists, a field is filled), not a quality ("well", "clean").
6. **Working vocabulary.** Use the terms of `conventions/general.md` (root cause, evidence, minimal diff, red → green, single source of truth, workaround) instead of paraphrasing them.
7. **HOW with its reason, or `Free:`.** In a step spec, an approach with consequences is written in *Decisions* with "because …"; structure without consequences is `Free:` (METHOD §3.6).
8. **Conditional text is not always-on text.** What applies only in some situations goes to a procedure read on that condition, not into the prompt (METHOD §7).
9. **Concrete beats general.** One example line, an exact command or a `file:line` is worth a paragraph of advice.
10. **Order by use.** What the agent does first comes first; rarely used rules go last.
