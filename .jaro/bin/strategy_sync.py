"""STRATEGY.md status and dependencies derived from GitHub (1.4, Y5). Deterministic: 0 tokens.

  strategy_sync.py [--commit] [--dry-run]

Every chain review of the pilots found STRATEGY.md out of date (M9: rows #141–#146 "not designed";
the 17:51 queue: #177 done before #176, #178 without a row; mdo-aircraft queue B: #11 blocked by
#9 while its issue said #10; v18: #182 and #183 left "in progress"). The state was written by hand
by several actors. Now only this script writes two cells of each row that names an issue:

- `Status`: `done` (issue closed as completed), `in review (PR #N)` (an open PR closes it),
  `in progress` / `blocked` (its labels). Any other state (`open`, `designed`, `not designed`,
  the repository's own words) is left as it is.
- `Blocked by` (only in tables that have that column): copied from the issue's `Blocked by:` line.

Rows are found by the cell `#N`; columns by their header name. Builders add rows and spec links;
they no longer touch these two columns. `--commit` makes one `chore:` commit on the current branch.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from jaro_lib import emit, parse_issue_fields, repo_root, run, utf8_stdio

STATUS_HEADER = re.compile(r"(?i)^status$")
BLOCKED_HEADER = re.compile(r"(?i)^blocked by$")
OWNED = ("done", "in review", "in progress", "blocked")


def derive(issue: dict, open_prs: dict[int, int]) -> dict:
    """What GitHub says of one issue: {'status': ... | None, 'blocked_by': '#a, #b' | 'none'}."""
    n = int(issue["number"])
    labels = set(issue.get("labels") or [])
    status = None
    if issue.get("state") == "CLOSED":
        if (issue.get("stateReason") or "COMPLETED") == "COMPLETED" and not {
            "queued", "in-progress"
        } & labels:  # fmt: skip
            status = "done"
    elif n in open_prs:
        status = f"in review (PR #{open_prs[n]})"
    elif "blocked-jaro" in labels or "blocked" in labels:
        status = "blocked"
    elif "in-progress" in labels:
        status = "in progress"
    blocked = parse_issue_fields(issue.get("body", "")).get("blocked_by") or []
    return {
        "status": status,
        "blocked_by": ", ".join(f"#{b}" for b in blocked) if blocked else "none",
        "has_header": bool(re.search(r"(?mi)^Blocked by:", issue.get("body", ""))),
    }


def sync_text(text: str, facts: dict[int, dict]) -> tuple[str, list[int]]:
    """Rewrite the Status and Blocked by cells of the rows of the issues in `facts`."""
    lines = text.splitlines()
    header: list[str] | None = None
    changed: list[int] = []
    for i, ln in enumerate(lines):
        if not ln.lstrip().startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue
        n = next(
            (int(m.group(1)) for c in cells for m in [re.fullmatch(r"#(\d+)", c)] if m),
            None,
        )
        if n is None or n not in facts:
            continue
        f = facts[n]
        new = list(cells)
        st = next((k for k, h in enumerate(header) if STATUS_HEADER.match(h)), None)
        if st is not None and st < len(new) and f.get("status"):
            new[st] = f["status"]
        bb = next((k for k, h in enumerate(header) if BLOCKED_HEADER.match(h)), None)
        if bb is not None and bb < len(new) and f.get("has_header"):
            new[bb] = f["blocked_by"]
        if new != cells:
            lines[i] = "| " + " | ".join(new) + " |"
            changed.append(n)
    return "\n".join(lines) + ("\n" if text.endswith("\n") else ""), changed


def collect(text: str) -> dict[int, dict]:
    import gh_rest as gh

    refs = {int(n) for n in re.findall(r"(?m)^\|.*?#(\d+)\b", text)}
    if not refs:
        return {}
    issues = {
        int(i["number"]): i
        for i in gh.issue_list(state="all")
        if int(i["number"]) in refs
    }
    open_prs = {}
    for p in gh.pr_list(state="open"):
        for m in re.finditer(
            r"(?im)^\s*(?:closes|fixes|resolves)\s+#(\d+)\b", p.get("body") or ""
        ):
            open_prs[int(m.group(1))] = int(p["number"])
    return {n: derive(i, open_prs) for n, i in issues.items()}


def sync(root: Path, commit: bool = False, dry_run: bool = False) -> dict:
    sp = root / "STRATEGY.md"
    if not sp.exists():
        return {"ok": True, "changed": [], "reason": "no STRATEGY.md"}
    text = sp.read_text(encoding="utf-8")
    new, changed = sync_text(text, collect(text))
    if changed and not dry_run:
        sp.write_text(new, encoding="utf-8")
        if commit:
            run(["git", "add", "STRATEGY.md"], cwd=root)
            refs = ", ".join(f"#{n}" for n in changed)
            run(["git", "commit", "-q", "-m", f"chore: STRATEGY status from GitHub ({refs})"],
                cwd=root)  # fmt: skip
    return {
        "ok": True,
        "changed": changed,
        "committed": bool(changed and commit and not dry_run),
    }


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--commit", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    emit(sync(repo_root(), a.commit, a.dry_run))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
