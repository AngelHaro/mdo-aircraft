---
name: write-pr
description: Write or rewrite a pull request description in two layers - plain English on top, so Ángel understands what changed and what it means in the real world, and exact detail below, so a later Claude session can fix or finish it without asking. Use when Ángel asks to write, open or rewrite a PR description, «escribe el PR», «reescribe la descripción del PR», «hazme el PR más claro».
argument-hint: "[#PR | branch] [rewrite]"
---

# Write a PR

One description, two readers. Ángel reads the top and knows what happened, why it matters and
what to check, without asking Claude. A later session reads the bottom and can fix, finish or
review the work with nothing else open.

Done when: the description follows `references/format.md`; every check in step 4 passes; every
number in it was read from the diff, a committed file or a command run in this session; and the
PR on GitHub carries it (or, when the caller opens the PR itself, the file is written).

## 1. Gather from the source
- The diff against the base (`git diff <base>...HEAD`, or `gh pr diff N`), the commit list and
  the files changed.
- The issue or step spec the PR answers (`Closes #N`), its *Done when* and any gate or target.
- Results the branch commits (CSV, JSON, logs) and the commands that produced them.
- Review findings and decisions taken without asking, when the work had a review.
- **Rewrite:** the current body (`gh pr view N --json body`). Keep every fact, number, link and
  `Closes #N`; change only the wording and the order.

Run what is cheap and settles a number (a test, a count over a committed CSV). A number that
nothing committed or run here supports is written `Unverified:` with what would check it.

## 2. Write the top layer: for Ángel, in plain English
Rules in `references/plain-english.md`; read them before writing.
1. **Outcome line:** one sentence with the result and its number against the target or the
   previous value. It is the line Ángel sees in the PR list and on his phone.
2. **`## In plain words`:** at most two short paragraphs, together ≤ 150 words.
   - What real problem there was and what changes physically or in engineering terms (the
     vehicle, the flow, the trajectory, the structure, the money, the user), not in code terms.
   - What the result means in practice and where it stops holding (conditions, limits, what was
     not tested). The level of an aerospace MSc who did not write this code. No derivations.
3. **`## What changed`:** one bullet per change a reviewer must know: what, where (file), why.
   ≤ 7 bullets; group small ones.
4. **`## Measurement`** (only when the PR measures something): first a sentence that reads the
   result in words («target reached», «target missed by 3 cases, all in dense traffic»), then the
   table, the conditions and the premises.
5. **`## Check before merging`:** only what needs Ángel's judgement (a preference, something only
   he can see), 1–3 items, each with how he checks it in about a minute. A claim that the
   repository, a calculation or a command settles is checked now; its command and output go to
   `## Evidence`. Nothing left for him: `None.`
6. **`## Follow-ups`:** one bullet per piece of work left. Each starts with a plain sentence (what
   is left and why it matters), then indented exact detail (file:line, command, expected result,
   done when), so the bullet stands alone as an issue.

## 3. Write the bottom layer: for the next session, exact
After a `---` line and the bold line **Details for the next session**, the sections of
`references/format.md` that apply. Here precision wins over plainness: identifiers, paths, line ranges, commands with their output,
SHAs. Last line `Closes #N` (`Refs #N` when *Done when* is not fully met).

## 4. Check before publishing
- The top layer has no internal term from the list in `references/plain-english.md` (gate,
  premise, Touches, plan step, P2/3, step ids) unless it is defined in the same sentence.
- Every number has its unit and what it is compared with; every acronym is spelled out once.
- Sentences ≤ 20 words in the top layer; active voice; one idea per bullet.
- A reader who only reads the top can answer: what changed, does it work, what must I check, what
  is left. A session that only reads the PR can reproduce each number and start each follow-up.
- Section names are the exact ones in `references/format.md`: scripts read them.
- When the repository has its own PR rules (AGENTS.md, a PR template), they win over this file on
  what they cover; keep the two layers.

## 5. Publish
- Interactive: show Ángel the outcome line and the top layer, and wait for his yes before
  `gh pr create --body-file` or `gh pr edit N --body-file`.
- Called by an unattended builder whose own rules open the PR: write the file it asks for and
  stop; the caller opens the PR.
