---
name: jaro-diagnose
description: Diagnose a bug before fixing it - reproduce, narrow down, state and test the root cause, fix the cause and not the symptom. Use when Ángel says "diagnostica esto antes de arreglarlo", "busca la causa raíz", "por qué falla esto" or invokes /jaro-diagnose.
---

# Jaro — diagnose

Follow `.jaro/plugin-conventions/procedures/diagnose.md` (outside a synced repository: `${CLAUDE_PLUGIN_ROOT}/conventions/procedures/diagnose.md`). It is the same procedure the builder follows when its checks stay red.

In a session with Ángel there is no notes file: give him the `diagnosis:` line (root cause and evidence) before changing any code, and change code only after he agrees with the cause.
