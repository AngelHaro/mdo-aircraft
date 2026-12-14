"""Validate and open the step PR (spec §5.7, §5.8).

  pr_check.py validate --issue N --body-file FILE
  pr_check.py open --issue N --title "..." --body-file FILE [--base main]

The body must reference the step issue with "Closes #N" (step completed)
or "Refs #N" (partial progress). Without it the PR is not opened.
The PR is opened ready for review (never draft) and is never merged.
If the branch already has a PR (e.g. a draft opened by claim.sh in team
mode), its body is replaced and it is marked ready.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

import gh_rest as gh
from jaro_lib import (
    changed_paths,
    commit_of_tree,
    current_run,
    emit,
    load_config,
    only_records,
    read_checks_log,
    repo_root,
    run,
    runs_dir,
)

REF_RE = r"(?im)^\s*(?:closes|fixes|resolves|refs)\s+#{issue}\b"


def has_issue_ref(body: str, issue: int) -> bool:
    return re.search(REF_RE.format(issue=issue), body or "") is not None


WIP_NOTE = "> Contains a `wip` commit from a block: merge with **squash**."


def with_wip_note(body: str, root, base: str) -> str:
    """v1.3.1: a block leaves a `wip` commit on the branch (history is never rewritten: force-push is
    denied), so the PR says to squash-merge it."""
    subjects = run(
        ["git", "log", f"origin/{base}..HEAD", "--format=%s"], cwd=root, check=False
    )
    if WIP_NOTE in body or not any(s.startswith("wip:") for s in subjects.splitlines()):
        return body
    return f"{WIP_NOTE}\n\n{body}"


def verification_line(root, issue: int, cfg: dict) -> str:
    """The script's own evidence, independent of any model: the last green full run and the
    commit whose tree it tested. The tested tree is compared with HEAD's: differences that only
    touch records (log, steps, decisions, STRATEGY) are named as such; any other difference is a
    warning. 1.0.5: the run usually happens before the commit that records its changes, so the line
    names that later commit when its tree is the tested one (commonroad-planner #102 and #103 named
    the commit before the review fix, although the fix was what had been tested)."""
    recs = [r for r in read_checks_log(root, issue) if r.get("mode") == "full"]
    green = next((r for r in reversed(recs) if r.get("ok")), None)
    if not green:
        return "> ⚠️ Verification (script): no green full run of the checks was recorded for this branch."
    tested = green.get("tree_id") or ""
    if (
        not tested
        or not run(["git", "cat-file", "-t", tested], cwd=root, check=False).strip()
    ):
        tested = green.get("head_sha") or ""
    exact = commit_of_tree(root, tested) if tested else ""
    sha = (exact or green.get("head_sha", ""))[:7]
    where = (
        f"at `{sha}`"
        if exact or tested == green.get("head_sha")
        else f"on the working tree after `{sha}`"
    )
    counts = green.get("counts") or {}
    parts = [
        f"{counts[k]} {k}" for k in ("passed", "skipped", "failed") if counts.get(k)
    ]
    what = "full tests + lint" + (" + smoke" if green.get("smoke") else "")
    line = f"Verification (script): {what} green {where}" + (
        f" — {', '.join(parts)}" if parts else ""
    )
    changed = changed_paths(root, tested, "HEAD") or []
    if changed:
        if only_records(cfg, changed):
            line += (
                "; later commits change only records (log, STRATEGY, steps, decisions) "
                f"({len(changed)} files)"
            )
        else:
            line = (
                "> ⚠️ "
                + line
                + f"; code changed after it ({len(changed)} files): re-run the checks"
            )
    return line


def pre_existing_section(root) -> str:
    state = current_run(root) or {}
    known = state.get("known_failing") or []
    if not known:
        return ""
    return "## Pre-existing failures on the base\n" + "\n".join(
        f"- `{k}`" for k in known
    )


def with_evidence(body: str, root, issue: int, cfg: dict) -> str:
    """Insert the verification line (and the base's known failures) before the Closes/Refs line."""
    extra = "\n\n".join(
        x
        for x in (pre_existing_section(root), verification_line(root, issue, cfg))
        if x
    )
    if "Verification (script):" in body:
        return body
    lines = body.rstrip("\n").split("\n")
    idx = next(
        (
            i
            for i in range(len(lines) - 1, -1, -1)
            if re.match(REF_RE.format(issue=issue), lines[i])
        ),
        len(lines),
    )
    return (
        "\n".join(lines[:idx]).rstrip("\n")
        + "\n\n"
        + extra
        + "\n\n"
        + "\n".join(lines[idx:])
        + "\n"
    )


def open_pr(
    root, issue: int, title: str, body: str, base: str, finish: bool, message: str = ""
) -> dict:
    """Push the branch and open (or update) the PR; with finish, mark the step finished and notify."""
    if not has_issue_ref(body, issue):
        return {
            "ok": False,
            "error": f"PR body lacks a line 'Closes #{issue}' or 'Refs #{issue}'.",
        }
    branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root).strip()
    if branch in ("main", "master"):
        return {"ok": False, "error": "Refusing to open a PR from main/master."}
    run(["git", "push", "-u", "origin", branch], cwd=root)
    body = with_wip_note(body, root, base)
    body = with_evidence(body, root, issue, load_config(root))
    existing = gh.pr_list(state="open", head=branch)
    if existing:
        pr = existing[0]
        gh.pr_edit(pr["number"], title=title, body=body)
        if pr.get("isDraft"):
            gh.pr_ready(pr["number"])
        updated = True
    else:
        pr = gh.pr_create(title, body, branch, base)
        updated = False
    out = {"ok": True, "url": pr["url"], "number": pr["number"], "updated": updated}
    if finish:
        from notify import notify_event
        from queue_state import finish as finish_step

        finish_step(root, load_config(root), issue, pr["url"])
        out["finished"] = True
        if os.environ.get("JARO_DEFER_PR_NOTIFY") == "1":
            # 1.0.5: the queue waits for CI and sends the notification with its result.
            out["notified"] = "deferred"
            (runs_dir(root) / str(issue)).mkdir(parents=True, exist_ok=True)
            (runs_dir(root) / str(issue) / "pr-notify.txt").write_text(
                message or title, encoding="utf-8"
            )
        else:
            out["notified"] = notify_event(
                root, "pr", issue, message or title, pr["url"]
            ).get("sent", False)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate")
    v.add_argument("--issue", type=int, required=True)
    v.add_argument("--body-file", required=True)
    o = sub.add_parser("open")
    o.add_argument("--issue", type=int, required=True)
    o.add_argument("--title", required=True)
    o.add_argument("--body-file", required=True)
    o.add_argument("--base", default="main")
    o.add_argument(
        "--finish",
        action="store_true",
        help="also mark the step finished in the queue and send the 'pr' notification",
    )
    o.add_argument(
        "--message", default="", help="Spanish one-line summary for the notification"
    )
    a = ap.parse_args()
    with open(a.body_file, encoding="utf-8") as fh:
        body = fh.read()
    if not has_issue_ref(body, a.issue):
        emit(
            {
                "ok": False,
                "error": f"PR body lacks a line 'Closes #{a.issue}' or 'Refs #{a.issue}'.",
            }
        )
        sys.exit(1)
    if a.cmd == "validate":
        emit({"ok": True})
        return
    out = open_pr(repo_root(), a.issue, a.title, body, a.base, a.finish, a.message)
    emit(out)
    if not out.get("ok"):
        sys.exit(1)


if __name__ == "__main__":
    main()
