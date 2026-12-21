"""What needs Ángel now, across the registered projects (1.5, B2). Deterministic: 0 tokens.

  inbox.py [<project>] [--json]        `jaro inbox`: one list, highest priority first

Each line says what to do: answer a decision, run a preflight, merge a chain in order, resume a
step left half-done, read new follow-ups. The same lines, cut to a few, are the phone message at
the end of a queue run (`phone_lines`).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    with contextlib.suppress(AttributeError, ValueError, OSError):
        _stream.reconfigure(encoding="utf-8", errors="replace")

PRIORITY = {"decision": 1, "preflight": 2, "merge": 3, "resume": 4, "follow-ups": 5}
BLOCK_KIND = re.compile(r"\*\*Jaro — step blocked \((\w+)\)\*\*")


@contextlib.contextmanager
def in_project(path: Path) -> Iterator[None]:
    """gh_rest and the scripts read the repository from CLAUDE_PROJECT_DIR."""
    import gh_rest as gh

    old = os.environ.get("CLAUDE_PROJECT_DIR")
    os.environ["CLAUDE_PROJECT_DIR"] = str(path)
    gh.repo.cache_clear()
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("CLAUDE_PROJECT_DIR", None)
        else:
            os.environ["CLAUDE_PROJECT_DIR"] = old
        gh.repo.cache_clear()


def chains(prs: list[dict]) -> list[list[dict]]:
    """Open PRs grouped into stacks, each bottom-up (the merge order). A PR whose base is not the
    head of another open PR starts a stack; a branch with two PRs on it continues with the first
    and starts a new stack with each other one."""
    by_head = {p["headRefName"]: p for p in prs}
    kids: dict[str, list[dict]] = {}
    for p in prs:
        kids.setdefault(p["baseRefName"], []).append(p)
    out: list[list[dict]] = []
    starts = sorted(
        (p for p in prs if p["baseRefName"] not in by_head), key=lambda p: p["number"]
    )
    todo = list(starts)
    while todo:
        p = todo.pop(0)
        chain = [p]
        while True:
            nxt = sorted(
                kids.get(chain[-1]["headRefName"], []), key=lambda x: x["number"]
            )
            if not nxt:
                break
            chain.append(nxt[0])
            todo.extend(nxt[1:])
        out.append(chain)
    return out


def _ci_state(n: int) -> str:
    try:
        import ci_check

        return ci_check.classify(ci_check.check_runs(ci_check.head_sha(n)))
    except Exception:  # noqa: BLE001 - unknown CI is shown as unknown
        return "?"


def _seen(project: str) -> str:
    from projects import _load

    return (_load("inbox.json").get(project) or {}).get("seen", "")


def mark_seen(project: str) -> None:
    from projects import _load, _save

    data = _load("inbox.json")
    data[project] = {"seen": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _save("inbox.json", data)


def pending_preflight(root: Path, queued: set[int]) -> list[int]:
    d = root / ".jaro" / "runs" / "preflight"
    out = []
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        if f.stem.startswith("applied-") or not f.stem.isdigit():
            continue
        n = int(f.stem)
        if n not in queued or (d / f"applied-{n}.json").exists():
            continue
        try:
            if json.loads(f.read_text(encoding="utf-8")).get("problems"):
                out.append(n)
        except (OSError, ValueError):
            continue
    return out


def collect(name: str, root: Path, ci: bool = True) -> list[dict]:
    """The items of one project. Each: {prio, kind, text, action}."""
    import gh_rest as gh

    items: list[dict] = []
    with in_project(root):
        for it in gh.issue_list(label="blocked-jaro"):
            kind = "?"
            for c in reversed(gh.issue_comments(it["number"])):
                m = BLOCK_KIND.search(c.get("body") or "")
                if m:
                    kind = m.group(1)
                    break
            form = (
                root / ".jaro" / "runs" / str(it["number"]) / "block_questions.json"
            ).exists()
            items.append({
                "kind": "decision",
                "text": f"#{it['number']} {it['title']} — bloqueado ({kind})",
                "action": (f"escribe `jaro {name}`: te lo pregunta allí (o contesta en el issue)"
                           if form else f"contesta en {it.get('url') or '#' + str(it['number'])}"),
            })  # fmt: skip
        prs = gh.pr_list(state="open")
        labels = {p["number"]: gh.issue_view(p["number"])["labels"] for p in prs}
        for p in prs:
            if "needs-decision" in labels[p["number"]]:
                items.append({
                    "kind": "decision",
                    "text": f"PR #{p['number']} {p['title']} — criterio de la spec no cumplido",
                    "action": f"decide en {p['url']}",
                })  # fmt: skip
        queued = {int(i["number"]) for i in gh.issue_list(label="queued")}
        pend = pending_preflight(root, queued)
        if pend:
            items.append({
                "kind": "preflight",
                "text": "preguntas de preflight sin contestar: " + ", ".join(f"#{n}" for n in pend),
                "action": f"jaro {name}",
            })  # fmt: skip
        for chain in chains(prs):
            ready = [p for p in chain if "needs-decision" not in labels[p["number"]]]
            if not ready:
                continue
            cis = {p["number"]: _ci_state(p["number"]) if ci else "?" for p in chain}
            order = " → ".join(f"#{p['number']} ({cis[p['number']]})" for p in chain)
            items.append({
                "kind": "merge",
                "text": f"PRs listos, en orden: {order}",
                "action": f"jaro merge {chain[0]['number']} {name}",
            })  # fmt: skip
        try:
            q = json.loads((root / ".jaro/runs/queue.json").read_text(encoding="utf-8"))
            cur = q.get("current") or {}
            from projects import _queue_running

            if cur and not q.get("ended") and not _queue_running(root):
                items.append({
                    "kind": "resume",
                    "text": f"#{cur.get('issue')} a medias ({cur.get('phase')})",
                    "action": f"jaro {name}",
                })  # fmt: skip
        except (OSError, ValueError):
            pass
        seen = _seen(name)
        try:
            fu = (
                gh.api(
                    "GET",
                    f"repos/{gh.repo()}/issues?state=open&labels=follow-up&per_page=100"
                    + (f"&since={seen}" if seen else ""),
                )
                or []
            )
        except Exception:  # noqa: BLE001 - follow-ups are the lowest priority
            fu = []
        for i in fu:
            if "pull_request" not in i:
                items.append({
                    "kind": "follow-ups",
                    "text": f"follow-ups nuevos en #{i['number']} {i['title']}",
                    "action": i.get("html_url", ""),
                })  # fmt: skip
    for it in items:
        it["prio"] = PRIORITY[it["kind"]]
        it["project"] = name
    return sorted(items, key=lambda x: x["prio"])


def render(items: list[dict]) -> str:
    if not items:
        return "Nada pendiente."
    lines = []
    for it in sorted(items, key=lambda x: (x["prio"], x["project"])):
        lines.append(f"[{it['project']}] {it['text']}\n    → {it['action']}")
    return "\n".join(lines)


def phone_lines(items: list[dict], limit: int = 5) -> list[str]:
    """The end-of-queue phone message: the inbox of the project, a few lines."""
    out = [f"{it['text']} → {it['action']}" for it in items[:limit]]
    if len(items) > limit:
        out.append(f"(+{len(items) - limit} más: jaro inbox)")
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("project", nargs="?", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    from projects import registry

    reg = registry()
    names = [a.project] if a.project else sorted(reg)
    items: list[dict] = []
    for n in names:
        if n not in reg or not Path(reg[n]["path"]).is_dir():
            continue
        try:
            items += collect(n, Path(reg[n]["path"]))
            mark_seen(n)
        except Exception as exc:  # noqa: BLE001 - one project's error never hides the others
            items.append({"prio": 0, "kind": "error", "project": n,
                          "text": f"error: {str(exc)[:150]}", "action": "jaro doctor"})  # fmt: skip
    if a.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
    else:
        print(render(items))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
