"""Take a step out of the queue to finish it by hand, then hand it back (1.4, Y3). 0 tokens.

  takeover.py start  --issue N     label `jaro-manual` (the queue skips it, like a blocked step)
                                   and record when the manual work started
  takeover.py finish --issue N --pr P
                                   result.json for the step, process metrics of the interactive
                                   sessions since `start` on PR P, label removed

In commonroad-planner #167 and #150 Ángel finished steps from interactive sessions: the queue took
#150 again while another session wrote on its branch, the body of PR #175 still described the
first pass, and #175 and #179 had no metrics. The PR body is rewritten by the skill (write-pr).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from jaro_lib import emit, py_env, repo_root, runs_dir, utf8_stdio

LABEL_MANUAL = "jaro-manual"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def start(root: Path, issue: int) -> dict:
    import gh_rest as gh

    gh.label_ensure(LABEL_MANUAL, "fbca04")
    gh.labels(issue, add=[LABEL_MANUAL])
    d = runs_dir(root) / str(issue)
    d.mkdir(parents=True, exist_ok=True)
    rec = {"issue": issue, "since": _now()}
    (d / "takeover.json").write_text(json.dumps(rec), encoding="utf-8")
    return {"ok": True, **rec, "label": LABEL_MANUAL}


def finish(
    root: Path, issue: int, pr: int, gate: str = "", summary_es: str = ""
) -> dict:
    import gh_rest as gh

    d = runs_dir(root) / str(issue)
    try:
        rec = json.loads((d / "takeover.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {
            "ok": False,
            "error": f"no takeover started for #{issue}: run `start` first",
        }
    p = gh.pr_view(pr)
    result = {
        "status": "pr_opened",
        "pr_number": pr,
        "pr_url": p.get("url"),
        "manual": True,
        **({"gate": gate} if gate else {}),
        **({"summary_es": summary_es} if summary_es else {}),
    }
    (d / "result.json").write_text(json.dumps(result), encoding="utf-8")
    cmd = [
        sys.executable, str(Path(__file__).resolve().parent / "jaro_metrics.py"),
        "--issue", str(issue), "--since", rec["since"], "--label", f"#{issue} (manual)",
        "--base", f"origin/{p.get('baseRefName') or 'main'}",
        "--out", str(d / "metrics-manual.md"), "--post-pr", str(pr),
    ]  # fmt: skip
    res = subprocess.run(cmd, cwd=root, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=300, check=False, env=py_env())  # fmt: skip
    gh.labels(issue, remove=[LABEL_MANUAL])
    return {
        "ok": True,
        "result": str((d / "result.json").relative_to(root)),
        "metrics": res.returncode == 0,
        **({"metrics_error": (res.stderr or "")[-500:]} if res.returncode else {}),
    }


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--issue", type=int, required=True)
    f = sub.add_parser("finish")
    f.add_argument("--issue", type=int, required=True)
    f.add_argument("--pr", type=int, required=True)
    f.add_argument("--gate", default="")
    f.add_argument("--summary-es", default="")
    a = ap.parse_args(argv)
    root = repo_root()
    out = (
        start(root, a.issue)
        if a.cmd == "start"
        else finish(root, a.issue, a.pr, a.gate, a.summary_es)
    )
    emit(out)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
