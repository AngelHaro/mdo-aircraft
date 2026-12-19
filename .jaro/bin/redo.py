"""Redo a step with a note (1.5, B7). Only Ángel runs it: `jaro redo <N> "<note>" [project]`.
Deterministic: 0 tokens. `gates.py` denies it to every agent.

  redo.py <N> "<note>" [--yes]

1. The step's open PR is closed with a comment that carries the note.
2. Its branch is renamed `<branch>-attempt<k>` (GitHub's rename API): kept, out of the way of the
   new attempt, which starts a fresh branch with the original name.
3. The note goes into the spec's *Decisions* as `- <note> (AH, redo)`; the change of body makes the
   preflight review the step again, and the spec reviewer is told to look only at the note.
4. The issue goes back to the queue (`queued`, without `in-progress` and `blocked-jaro`).
5. The local run folder `.jaro/runs/<N>/` moves to `.jaro/runs/<N>/attempt<k>/`.
PRs stacked on the step's branch are shown before asking: they were built on the old attempt.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from collections.abc import Callable
from urllib.parse import quote

import gh_rest as gh
from jaro_lib import repo_root, runs_dir

REDO_MARK = "(AH, redo)"
LABEL_REDO = "redo"  # until its preflight: the spec reviewer looks only at the note


def next_attempt(branch: str, existing: set[str]) -> str:
    k = 1
    while f"{branch}-attempt{k}" in existing:
        k += 1
    return f"{branch}-attempt{k}"


def with_note(body: str, note: str) -> str:
    """The note at the end of the spec's `## Decisions` (the spec is the issue body)."""
    from spec_apply import apply_patch

    line = f"- {' '.join(note.split())} {REDO_MARK}"
    return apply_patch(body, {"section": "Decisions", "append": line})


def move_runs(issue: int, attempt: str) -> str:
    d = runs_dir(repo_root()) / str(issue)
    if not d.is_dir():
        return ""
    dest = d / attempt.rsplit("-", 1)[-1]
    dest.mkdir(parents=True, exist_ok=True)
    for f in list(d.iterdir()):
        if f != dest and not f.name.startswith("attempt"):
            shutil.move(str(f), str(dest / f.name))
    return str(dest)


def run(issue: int, note: str, ask: Callable[[str], str] = input,
        say: Callable[[str], None] = print) -> dict:  # fmt: skip
    if not note.strip():
        return {"ok": False, "error": 'falta la nota: jaro redo <N> "<qué cambiar>"'}
    pr = gh.find_pr_for_issue(issue)
    info = gh.issue_view(issue)
    branches = {
        b["name"]
        for b in (gh.api("GET", f"repos/{gh.repo()}/branches?per_page=100") or [])
    }
    stacked = [
        p
        for p in gh.pr_list(state="open")
        if pr and p["baseRefName"] == pr["headRefName"]
    ]
    attempt = next_attempt(pr["headRefName"], branches) if pr else ""
    say(f"Rehago #{issue} {info['title']}:")
    if pr:
        say(f"  - cierro el PR #{pr['number']} y guardo su rama como `{attempt}`")
    say(f"  - añado a Decisions: «{note.strip()}» {REDO_MARK}")
    say("  - lo devuelvo a la cola (preflight solo de la nota)")
    if stacked:
        say("  ¡Ojo! PRs apiladas sobre el intento anterior: "
            + ", ".join(f"#{p['number']}" for p in stacked))  # fmt: skip
    if ask("¿Sigo? [s/N] ").strip().lower() not in ("s", "si", "sí", "y", "yes"):
        return {"ok": False, "error": "cancelado"}
    if pr:
        gh.issue_comment(pr["number"], f"Redo requested by Ángel: {note.strip()}")
        gh.api("PATCH", f"repos/{gh.repo()}/pulls/{pr['number']}", {"state": "closed"})
        gh.api("POST", f"repos/{gh.repo()}/branches/{quote(pr['headRefName'], safe='')}/rename",
               {"new_name": attempt})  # fmt: skip
    gh.issue_set_body(issue, with_note(info.get("body", ""), note))
    gh.label_ensure(LABEL_REDO, "fbca04")
    gh.labels(issue, add=["queued", LABEL_REDO],
              remove=["in-progress", "blocked-jaro", "needs-decision"])  # fmt: skip
    moved = move_runs(issue, attempt or f"{issue}-attempt1")
    return {"ok": True, "closed_pr": pr["number"] if pr else None, "kept_branch": attempt,
            "runs": moved, "stacked": [p["number"] for p in stacked]}  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("issue", type=int)
    ap.add_argument("note")
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)
    res = run(a.issue, a.note, ask=(lambda _q: "s") if a.yes else input)
    if res["ok"]:
        print(f"#{a.issue} vuelve a la cola. Lánzala con `jaro`.")
        return 0
    print(res["error"], file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
