# Procedure: diagnose before fixing

Read when your checks stay red after a fix, when a test that passed before fails now, or in a session with Ángel (the **diagnose** skill). Ideas from `diagnosing-bugs` (Matt Pocock) and `systematic-debugging` (obra/superpowers), rewritten for Jaro.

Done when: you can state one `diagnosis:` line per fault, and the fix changes the root cause, not the symptom.

1. **Reproduce.** Run the smallest command or input that shows the fault: the one a review finding cites, else the single failing test (`<py> -m pytest -q <node id>`). Keep its output: it is the evidence.
2. **Narrow it down.** Find which change, input or line makes it fail: compare with the last green state (`git diff`), cut the input in half, or print the one value the failing line uses. Stop at the first place where the behaviour departs from *Interfaces*.
3. **State the root cause and test it before editing.** One sentence: "X is wrong because Y". Check it with a quick experiment (a value printed, an input changed, an assertion run in isolation) whose result you can predict from the sentence. If the result differs, the cause is another one: go back to 2.
4. **Fix the cause.** Change what the sentence names. Do not silence the symptom (no catch-all `except`, no special case for the failing input, no loosened tolerance without a reason from *Validation*). If the right fix is outside the step's *Files*, declare `workaround: <what you did> — <why the proper fix is out of reach>` in the PR's pending notes instead of pretending it is fixed.
5. **Guard it.** Add the test that would have caught it, unless it would change an acceptance test of an earlier plan step.
6. **State it**, one line per fault: `diagnosis: <root cause> — <evidence: command and the line of output, or file:line>`.

Three failed fixes for the same cause mean the design, not the code, is wrong: stop and block with kind `decision`, the options (each with its trade-off) and your recommendation.
