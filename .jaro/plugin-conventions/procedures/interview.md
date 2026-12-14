# Procedure: interview Ángel

Read before asking Ángel questions in a design session, when presenting the spec reviewer's questions, or when reviewing decisions with him. Adapted from `grilling` (Matt Pocock).

Done when: every open branch of the decision tree has Ángel's answer or is recorded as `Free:`, and nothing was asked that the repository already answers.

1. **Facts first, questions second.** What the repository, the spec, the data or a quick command can tell, find out yourself and state it ("COMMANDS.md runs pytest with -n auto"). Ask only for decisions: what Ángel wants, prefers or accepts.
2. **Decision tree, one frontier per round.** List the open decisions and ask only those that do not depend on another open one; their answers open the next round. At most 4 questions per round.
3. **Every question has options and a recommendation.** Options by letter (`1a`, `1b`), each with its trade-off in one line, the recommended one first and written so that a plain "sí" accepts it. No open questions: if one is unavoidable, propose an answer.
4. **Short and concrete, in Spanish.** Name the file, the function or the number the decision is about; Ángel often answers from his phone.
5. **Record the answer verbatim** where it belongs (the spec's *Decisions* with "because …", `Free:`, the lesson, the follow-up issue). Never reword it into something he did not say.
6. **Stop when the tree is closed.** Do not ask about structure without consequences: propose it as `Free:`.
