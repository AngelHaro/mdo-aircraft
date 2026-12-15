"""Commit one unit of work of a step in a single command (v1.2, decision 14). 0 tokens.

  step_commit.py --issue N --message "S1 #5 P2: CLI and CSV"
                 [--plan-step 2 --step-status "done (pending: rewrap docs line)"]
                 [--status in-progress|done]
                 [--decisions-file decisions.json]
                 [--progress "P2/4 commiteado · 2 iteraciones"]
                 [--no-push] [--require-green] [--allow-test-change "<reason>"]
                 [--run-checks [--exclude <test>]...]

In order: writes the decision files (one per decision, the repo's decision format), updates the
step spec (its 'Status:' line and the '- P<n>: ...' line of its '## Progress' section), stages
everything, commits with the exact message, pushes the branch and sends a low-priority progress
notification. Nothing to commit is not an error. Prints JSON: ok, sha, files.

--run-checks (1.1, E3): run the targeted checks first (checks.py, recorded as usual) and commit
only if they are green; otherwise nothing is committed and the checks report is returned. One call
instead of two turns of the builder. Implies --require-green.

--require-green (code commits: plan step, review fixes): before anything is written, the
exact working tree must have a green run in .jaro/runs/<issue>/checks.jsonl (checks.py records
every run). Otherwise nothing is committed: {"ok": false, "error": "no green checks for this tree"}.

Frozen tests (v1.0.2, frozen_tests.py): before anything is written, a test that is already in a
commit (HEAD) must not have been changed or deleted in the working tree. Otherwise nothing is
committed: {"ok": false, "error": "committed tests changed", "tests": [...], "hint": ...}. With
--allow-test-change "<reason>" the commit goes ahead and its message gets a `Test-change:` trailer
naming the tests and the reason (the reviewer judges it).

decisions.json: a list of objects with title, choice, why, where (v1.3.1; problem and affects still
accepted), step. Each field is written once: a value equal to an earlier one is not repeated.
(optional), decided_by (optional, default "<INI>-agent (obvious)").
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from pathlib import Path

from frozen_tests import frozen_changes, hint, trailer
from jaro_lib import (
    current_run,
    emit,
    green_for_tree,
    load_config,
    repo_root,
    run,
    slugify,
    tree_id,
)
from notify import notify_progress

NO_GREEN = "no green checks for this tree"
FROZEN = "committed tests changed"


def update_progress(
    text: str, plan_step: int | None, step_status: str | None, status: str | None
) -> str:
    """Set 'Status:' and the '- P<n>: ...' line in '## Progress' (created if missing)."""
    if status:
        if re.search(r"(?m)^Status:.*$", text):
            text = re.sub(r"(?m)^Status:.*$", f"Status: {status}", text, count=1)
        else:
            text = text.rstrip("\n") + f"\n\nStatus: {status}\n"
    if plan_step is not None and step_status:
        line = f"- P{plan_step}: {step_status}"
        if not re.search(r"(?mi)^##\s*Progress\s*$", text):
            text = text.rstrip("\n") + "\n\n## Progress\n"
        if re.search(rf"(?m)^- P{plan_step}:.*$", text):
            text = re.sub(rf"(?m)^- P{plan_step}:.*$", line, text, count=1)
        else:
            text = _append_in_progress(text, line)
    return text


def _append_in_progress(text: str, line: str) -> str:
    lines = text.splitlines()
    idx = next(
        i for i, ln in enumerate(lines) if re.match(r"(?i)^##\s*Progress\s*$", ln)
    )
    end = idx + 1
    while end < len(lines) and not lines[end].startswith("## "):
        end += 1
    while end > idx + 1 and not lines[end - 1].strip():
        end -= 1
    lines.insert(end, line)
    return "\n".join(lines) + "\n"


def write_decisions(root: Path, cfg: dict, items: list[dict], issue: int) -> list[str]:
    folder = root / cfg.get("paths", {}).get("decisions", "decisions")
    folder.mkdir(parents=True, exist_ok=True)
    ini = (cfg.get("member", {}).get("initials") or "AH").upper()
    stamp = dt.datetime.now().astimezone().strftime("%Y%m%d-%H%M")
    existing = len(list(folder.glob(f"D-{ini}-{stamp[:8]}-*.md")))
    written = []
    for k, d in enumerate(items, start=existing + 1):
        title = d.get("title") or d.get("choice") or "decision"
        name = f"D-{ini}-{stamp}-{k}-{slugify(title, 40)}.md"
        body = [
            f"# D-{ini}-{stamp}-{k} — {title}",
            "",
            f"- **Decided by:** {d.get('decided_by') or f'{ini}-agent (obvious)'}",
            f"- **Step:** #{issue}"
            + (f" · **Plan step:** {d['step']}" if d.get("step") else ""),
        ]
        # v1.3.1: each field once (the same text in two fields is paid in every later pack).
        seen = set()
        for label, key in (
            ("Problem", "problem"),
            ("Choice", "choice"),
            ("Why", "why"),
            ("Where", "where"),
        ):
            val = str(d.get(key) or "").strip()
            if (
                val
                and val not in seen
                and not (key == "choice" and val == title and d.get("why"))
            ):
                body.append(f"- **{label}:** {val}")
                seen.add(val)
        if d.get("affects"):
            body.append(f"- **Affects:** {d['affects']}")
        (folder / name).write_text("\n".join(body) + "\n", encoding="utf-8")
        written.append(f"{folder.name}/{name}")
    return written


ZONE = (
    "staged files in a prohibited zone (another in-progress step's Touches, a contract, a spec or "
    "a protected file): nothing committed. Undo those changes, or block with kind `zone` if the "
    "step needs them."
)


def prohibited_staged(root: Path, cfg: dict, state: dict) -> list[str]:
    """1.2 (G9): the zone gate at commit time. The hook only sees Edit/Write, and the builder also
    writes through Bash (`python3 - <<EOF … open(p, "w")`, `sed -i`), which went past it."""
    if not state or "touches" not in state:
        return []
    from touches import classify

    names = run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMRD"],
        cwd=root,
        check=False,
    ).splitlines()
    return [
        n
        for n in names
        if n
        and classify(
            n,
            state.get("touches") or [],
            cfg,
            state.get("issue"),
            state.get("other_touches") or [],
            state.get("allow_spec_fix", False),
        )
        == "prohibited"
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--issue", type=int, required=True)
    ap.add_argument("--message", required=True)
    ap.add_argument("--plan-step", type=int)
    ap.add_argument("--step-status")
    ap.add_argument("--status")
    ap.add_argument("--decisions-file")
    ap.add_argument("--progress")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument(
        "--require-green",
        action="store_true",
        help="refuse to commit unless checks.py recorded a green run for this exact tree",
    )
    ap.add_argument(
        "--run-checks",
        action="store_true",
        help="run checks.py (targeted) first and commit only if green (implies --require-green)",
    )
    ap.add_argument("--exclude", action="append", default=[], help="with --run-checks")
    ap.add_argument(
        "--allow-test-change",
        metavar="REASON",
        help="commit even though committed tests changed; the reason goes into the commit",
    )
    a = ap.parse_args(argv)
    root = repo_root()
    cfg = load_config(root)
    state = current_run(root) or {}
    out: dict = {"ok": True, "files": []}
    branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root).strip()
    if branch in (
        "main",
        "master",
    ):  # never commit or push there (checked before any change)
        emit({"ok": False, "error": "refusing to commit or push on main/master"})
        return 1
    if a.run_checks:
        from checks import log_run, run_checks

        report = run_checks(root, cfg, state, False, a.exclude, None, 60)
        try:
            log_run(root, a.issue, report)
        except OSError:
            pass
        report.pop("_excluded", None)
        if not report["ok"]:
            emit(
                {
                    "ok": False,
                    "error": "checks are red: nothing committed",
                    "checks": report,
                }
            )
            return 1
        a.require_green = True
    if a.require_green:
        tree = tree_id(root)
        green = green_for_tree(root, a.issue, tree)
        if not green:
            emit({"ok": False, "error": NO_GREEN, "tree_id": tree})
            return 1
        out["green"] = {"mode": green.get("mode"), "time": green.get("time")}
    message = a.message
    frozen = frozen_changes(root)
    if frozen:
        reason = (a.allow_test_change or "").strip()
        if not reason:
            emit({"ok": False, "error": FROZEN, "tests": frozen, "hint": hint()})
            return 1
        message = f"{message}\n\n{trailer(frozen, reason)}"
        out["test_changes"] = frozen
    if a.decisions_file:
        items = json.loads(Path(a.decisions_file).read_text(encoding="utf-8") or "[]")
        out["files"] += write_decisions(root, cfg, items, a.issue)
    spec_rel = state.get("spec") or state.get("plan")
    if spec_rel and (root / spec_rel).exists() and (a.status or a.step_status):
        p = root / spec_rel
        p.write_text(
            update_progress(
                p.read_text(encoding="utf-8"), a.plan_step, a.step_status, a.status
            ),
            encoding="utf-8",
        )
        out["files"].append(spec_rel)
    run(["git", "add", "-A"], cwd=root)
    bad = prohibited_staged(root, cfg, state)
    if bad:
        run(["git", "reset", "-q"], cwd=root)
        emit({"ok": False, "error": ZONE, "files": bad})
        return 1
    if run(["git", "diff", "--cached", "--name-only"], cwd=root).strip():
        # The message goes through stdin as UTF-8: on Windows, argv is re-encoded with the ANSI
        # code page and non-ASCII text (the trailer's dash, accents) would be mangled.
        run(["git", "commit", "-F", "-"], cwd=root, input_text=message)
        out["committed"] = True
    else:
        out["committed"] = False
    out["sha"] = run(["git", "rev-parse", "--short", "HEAD"], cwd=root).strip()
    if not a.no_push:
        run(["git", "push", "-u", "origin", branch], cwd=root)
        out["pushed"] = branch
    if a.progress and cfg.get("notifications", {}).get("progress", True):
        out["notified"] = notify_progress(root, a.issue, a.progress).get("sent", False)
    from control import stop_request  # "stop now" is reported to the builder

    out["stop"] = stop_request(root)
    emit(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
