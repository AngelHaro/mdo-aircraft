# General conventions (all projects)

- Units in variable names (`velocity_m_s`) or declared in the docstring; SI unless the spec says otherwise.
- Every implemented equation cites its source (book/paper and equation number) in a comment or docstring.
- Numerical work is validated against analytical or reference cases with explicit, justified tolerances.
- No magic numbers: named constants with units and source.
- Small functions with explicit names; public functions have docstrings with inputs, outputs and units.
- Reference or third-party code the project must reproduce or depend on (an official evaluator, a vendor SDK, a framework) is never patched to fix its results: a follow-up on it is an analysis issue (find out why, and what the official side does), not a fix.
- Facts of the data (rows with a documented state or error prefix, ids that do not match, a case that does not load) follow the project's data-facts policy, given in the step's data (`decisions.data_facts` in the Jaro config). `accept` (default): accept it, list it in the PR and the docs, propose a follow-up; it blocks only if it changes a public interface, the step's numeric gate or the contract a later step relies on. `block`: every such fact the spec did not foresee is an open decision. Either way, a fact produced by code this step wrote or changed is not a fact of the data: it is a bug and is fixed.
- A validator (a checker, a comparator, an agreement with a reference) is validated with negative controls: for each rejection it claims, a known input altered so that it must fire, with the expected verdict. Agreement measured only on inputs that pass proves nothing about the rejections.
- A test that skips when local data, a gitignored folder or an optional environment is missing does not run in CI: the PR says which claim rests on it.
- Every rejection a stage makes (`return None`, a skipped candidate, a budget stop) increments a counter named after its reason, reported with the stage's stats; new stats keys may be added even when the spec does not list them. A pipeline whose failures are not counted by reason cannot be tuned.
- A new stage or loop on a path with a time limit has a cap (seconds or operations) and a counter of how often it hit it; a stage that replaces another is compared with it on cost before the old one goes.
- A reader of keyed data (CSV, YAML, JSON by id) rejects a repeated key with an error naming it; it never keeps one silently. Repeats in the real data are then a fact of the data.
- A module run as a command (`python -m pkg.mod`) is loaded twice, as `__main__` and as `pkg.mod`, so a class defined there is two different classes (`isinstance` and `==` fail across them). Classes and functions that other modules import live in an importable module; the `__main__` block only imports `main` from it and calls it. The fix is that move, not a type check that hides it.

## Working vocabulary
- **root cause**: what must change for the fault to go away, as opposed to the symptom that shows.
- **evidence**: a command and its output, or a `file:line`; a claim without it is a guess.
- **minimal diff**: only what the plan step asks; no refactor or feature beside it.
- **red → green**: the test exists and fails before the code that makes it pass.
- **single source of truth**: each fact in one place; others refer to it.
- **workaround**: a conscious fix of the symptom, declared as `workaround:` with why the root cause is out of reach.
