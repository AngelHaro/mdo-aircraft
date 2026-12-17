# PR description format

Section names are exact: Jaro's scripts find `## Measurement`, `## Check before merging`,
`## Follow-ups`, `## Review findings`, `## Decisions taken without asking`,
`## Pending improvements and notes`, `## Changes outside Touches`, `## Next steps` and
`## Evidence` by name, and add `## Frozen tests changed` and `## Large files` themselves. Omit a
section that would be empty, except *Check before merging*.

```markdown
> Stacked on #123 (not merged yet)            ← only lines a tool or the data asks to put first

**Cuts planning time by 18 % (median 2.1 s → 1.7 s) on the 457 test scenarios; none lost.**

## In plain words
<paragraph 1: the real problem and what changes physically or in engineering terms>

<paragraph 2: what the result means in practice, and where it stops holding>

## What changed
- **<what>** in `path/file.py`: <why, one line>.

## Measurement
<one sentence reading the result in words>

| Case set | Before | After | Change |
|---|---|---|---|

Conditions: <machine, workers, limits, version> — matched / not matched (<what differed>).
Premises: <premise> ✔ | **Premise violated:** <numbers>.

## Check before merging
- <claim> — check: `<command>` should print `<value>` (or `file:line`, a number to compare).

## Follow-ups
- <Plain sentence: what is left and why it matters.>
  - Where: `path/file.py:120-160`. How: <approach>. Check: `<command>` → <expected>.
    Done when: <criterion>.

---
**Details for the next session**

## Plan steps
- `abc1234` <commit subject>

## Review findings
- <finding> — <fixed in `sha` with test `name` | justified: reason>

## Decisions taken without asking
- <decision> — <why>; <where>

## Changes outside Touches
- `path` — <reason>

## Pending improvements and notes
- <data fact or note for the reader>

## Evidence
- `<exact command>` →
  ```text
  <the lines of output the claim rests on>
  ```

## Next steps
- <≤ 5 bullets>

Closes #456
```

## A PR without a plan (opened by hand)
Use `## Commits` in place of `## Plan steps` when there was no plan, and drop the sections that
belong to a planned step (*Changes outside Touches*). The top layer is the same.

## Length
Top layer: readable on a phone in about two minutes (≈ 300 words without the table). Bottom
layer: as long as the detail needs; anything over ~20 lines of output goes to a committed note
linked from `## Evidence`.
