---
name: jaro-numerical-tests
description: Write or review tests for numerical or scientific code - independent oracles, justified tolerances, limit cases, invariants, convergence order, manufactured solutions. Use when Ángel says "escribe los tests numéricos", "revisa estos tests", "cómo testeo este solver" or invokes /jaro-numerical-tests.
---

# Jaro — numerical tests

Follow `.jaro/plugin-conventions/procedures/numerical-tests.md` (outside a synced repository: `${CLAUDE_PLUGIN_ROOT}/conventions/procedures/numerical-tests.md`). It is the same procedure the builder follows for numerical steps.

When reviewing existing tests, go through its points one by one and report, per test, the point it fails with the concrete change.
