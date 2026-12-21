"""The CI of a step's PR: wait for its check runs, read the failing logs, warn on the PR. 0 tokens.

  ci_check.py status --pr N                   check runs of the PR's head commit, classified
  ci_check.py wait --pr N [--max 540] [--since EPOCH]
                                              poll until CI is final, the call's budget ends
                                              (state pending: call again) or the ci.timeout_min
                                              counted from --since (default: now) passes
  ci_check.py log --pr N --out FILE           the failing jobs and their relevant log lines
  ci_check.py warn --pr N --text "..."        put "> ⚠️ **CI <text>" at the top of the PR body

States: green (every run ended well), red (one ended in failure, timeout, cancellation…), pending,
none (the repository has no workflow, or no run appeared within ci.appear_min: a branch filter, a
stacked base that CI ignores) and timeout. 1.0.5: before, the step ended when the PR opened and
commonroad-planner #103 reached review red (a test needed a package only the laptop had).

Config (`.jaro/config.yml`): ci.wait (true), ci.timeout_min (15), ci.appear_min (3),
ci.fix_attempts (1).
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

import gh_rest as gh
from jaro_lib import emit, load_config, repo_root

FAILED = {
    "failure",
    "timed_out",
    "cancelled",
    "action_required",
    "startup_failure",
    "stale",
}
# 1.6 (T5): a job stopped by its own time limit, or cancelled, says nothing about the code: it never
# goes to the builder's fix round (in 1.5 it did, and the fix round could only fail the same way).
NOT_CODE = {"timed_out", "cancelled"}
DEFAULT_JOB_MIN = 360.0  # GitHub's limit for a job without timeout-minutes
TIMEOUT_SHARE = (
    0.95  # a cancelled job that ran this share of its limit was stopped by it
)
TS_RE = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ")
KEEP_RE = re.compile(
    r"(FAILED |^E\s|Error|error:|##\[error\]|Traceback|AssertionError|ModuleNotFoundError|"
    r"ImportError| failed| passed|^\S+:\d+:\d+: [A-Z]+\d+ )"
)
WARN_MARK = "> ⚠️ **CI"


def job_limits(root: Path | None) -> dict[str, float]:
    """1.6 (T5): each workflow job's `timeout-minutes`, by its display name and by its id. Read
    from the files with a line scan (GitHub's YAML needs no full parser for this)."""
    out: dict[str, float] = {}
    wf = (root or Path(".")) / ".github" / "workflows"
    if not wf.is_dir():
        return out
    for f in sorted(wf.glob("*.y*ml")):
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        jobs: list[dict] = []
        in_jobs, job_indent = False, None
        for ln in lines:
            if not ln.strip() or ln.lstrip().startswith("#"):
                continue
            indent = len(ln) - len(ln.lstrip())
            if indent == 0:
                in_jobs, job_indent = ln.rstrip() == "jobs:", None
                continue
            if not in_jobs:
                continue
            if job_indent is None:
                job_indent = indent
            if indent == job_indent and ln.rstrip().endswith(":"):
                jobs.append({"id": ln.strip()[:-1], "name": None, "limit": None})
            elif jobs and indent == job_indent + 2:
                m = re.match(r"\s*name:\s*[\"']?(.+?)[\"']?\s*$", ln)
                if m:
                    jobs[-1]["name"] = m.group(1)
                m = re.match(r"\s*timeout-minutes:\s*(\d+(?:\.\d+)?)", ln)
                if m:
                    jobs[-1]["limit"] = float(m.group(1))
        for j in jobs:
            minutes = j["limit"] if j["limit"] is not None else DEFAULT_JOB_MIN
            out[j["id"]] = minutes
            if j["name"]:
                out[j["name"]] = minutes
    return out


def settings(cfg: dict, root: Path | None = None) -> dict:
    """`timeout_s`: how long the queue waits for a PR's CI. 1.6 (T5): never less than the longest
    job's own `timeout-minutes` plus the time for it to appear and a margin; `ci.timeout_min` is
    only a floor (1.5 waited a fixed 15 minutes, less than the CI it waited for)."""
    c = cfg.get("ci") or {}
    appear = 60 * float(c.get("appear_min", 3))
    floor = 60 * float(c.get("timeout_min", 15))
    limits = job_limits(root) if root else {}
    longest = 60 * max(limits.values()) if limits else 0.0
    return {
        "wait": bool(c.get("wait", True)),
        "timeout_s": max(floor, longest + appear + 300) if longest else floor,
        "appear_s": appear,
        "fix_attempts": int(c.get("fix_attempts", 1)),
    }


def has_workflows(root: Path) -> bool:
    wf = root / ".github" / "workflows"
    return wf.is_dir() and any(wf.glob("*.y*ml"))


def head_sha(pr: int) -> str:
    return gh.api("GET", f"repos/{gh.repo()}/pulls/{pr}")["head"]["sha"]


def check_runs(sha: str) -> list[dict]:
    data = gh.api("GET", f"repos/{gh.repo()}/commits/{sha}/check-runs?per_page=100")
    return [
        {
            "id": r["id"],
            "name": r.get("name", ""),
            "status": r.get("status", ""),
            "conclusion": r.get("conclusion") or "",
            "url": r.get("html_url", ""),
            "app": ((r.get("app") or {}).get("slug") or ""),
            "started_at": r.get("started_at") or "",
            "completed_at": r.get("completed_at") or "",
        }
        for r in (data or {}).get("check_runs", [])
    ]


def _minutes(r: dict) -> float:
    from datetime import datetime

    try:
        a = datetime.fromisoformat(r["started_at"].replace("Z", "+00:00"))
        b = datetime.fromisoformat(r["completed_at"].replace("Z", "+00:00"))
    except (KeyError, ValueError, AttributeError):
        return 0.0
    return (b - a).total_seconds() / 60


def stopped_by_limit(r: dict, limits: dict[str, float] | None = None) -> bool:
    """1.6 (T5): a job ended `timed_out`, or `cancelled` after running ≥ 95 % of its limit."""
    if r.get("conclusion") == "timed_out":
        return True
    if r.get("conclusion") != "cancelled":
        return False
    limits = limits or {}
    limit = limits.get(
        r.get("name", ""), max(limits.values()) if limits else DEFAULT_JOB_MIN
    )
    return _minutes(r) >= TIMEOUT_SHARE * limit


def classify(runs: list[dict], limits: dict[str, float] | None = None) -> str:
    """green | red | pending | none | ci-timeout (a job stopped by its time limit, 1.6) |
    cancelled (cancelled early, by hand: nothing to judge)."""
    if not runs:
        return "none"
    done = [r for r in runs if r["status"] == "completed"]
    if any(r["conclusion"] in FAILED - NOT_CODE for r in done):
        return "red"  # one failure is enough: no need to wait for the others
    if any(stopped_by_limit(r, limits) for r in done):
        return "ci-timeout"
    if any(r["status"] != "completed" for r in runs):
        return "pending"
    if any(r["conclusion"] == "cancelled" for r in done):
        return "cancelled"
    return "green"


def status(root: Path, pr: int) -> dict:
    sha = head_sha(pr)
    runs = check_runs(sha)
    limits = job_limits(root)
    st = {
        "ok": True,
        "pr": pr,
        "sha": sha,
        "state": classify(runs, limits),
        "runs": runs,
        "failed": [
            r for r in runs if r["status"] == "completed" and r["conclusion"] in FAILED
        ],
    }
    if st["state"] == "ci-timeout":
        st["stopped"] = [
            {"name": r["name"], "minutes": round(_minutes(r), 1),
             "limit": limits.get(r["name"], DEFAULT_JOB_MIN), "url": r["url"]}
            for r in runs if r["status"] == "completed" and stopped_by_limit(r, limits)
        ]  # fmt: skip
    return st


def wait(
    root: Path,
    cfg: dict,
    pr: int,
    since: float | None = None,
    max_s: float = 540,
    poll_s: float = 20.0,
) -> dict:
    """Poll the PR's checks. `since` (epoch) is when the PR was opened or last pushed: the timeout
    and the time for a first run to appear count from it."""
    s = settings(cfg, root)
    since = since or time.time()
    if not has_workflows(root):
        return {
            "ok": True,
            "pr": pr,
            "state": "none",
            "why": "no workflow in the repository",
        }
    end = time.time() + max_s
    while True:
        try:
            st = status(root, pr)
        except (
            RuntimeError
        ) as exc:  # GitHub unreachable: keep waiting until the timeout
            st = {
                "ok": True,
                "pr": pr,
                "state": "pending",
                "runs": [],
                "error": str(exc)[:300],
            }
        age = time.time() - since
        if st["state"] == "none" and age < s["appear_s"]:
            st["state"] = "pending"
        elif st["state"] == "none":
            st["why"] = f"no check run appeared within {s['appear_s'] / 60:.0f} min"
        if st["state"] != "pending":
            return st
        if age >= s["timeout_s"]:
            return {**st, "state": "timeout"}
        if time.time() + poll_s > end:
            return st
        time.sleep(poll_s)


def failure_log(failed: list[dict], max_lines: int = 80) -> str:
    """Markdown: each failing check with its relevant log lines (GitHub Actions jobs only; the
    check run id is the job id). The pytest summary, when there is one, comes first."""
    parts = []
    for r in failed:
        parts.append(f"## {r['name']} — {r['conclusion']}\n{r['url']}")
        raw = (
            gh.api_text(f"repos/{gh.repo()}/actions/jobs/{r['id']}/logs")
            if r.get("app") in ("", "github-actions")
            else ""
        )
        lines = [TS_RE.sub("", ln.rstrip()) for ln in raw.splitlines()]
        summary: list[str] = []
        if any("short test summary info" in ln for ln in lines):
            i = next(i for i, ln in enumerate(lines) if "short test summary info" in ln)
            summary = [
                ln for ln in lines[i + 1 :] if ln.startswith(("FAILED", "ERROR"))
            ][:30]
        kept = [ln for ln in lines if KEEP_RE.search(ln) and ln not in summary]
        body = (summary + kept)[:max_lines]
        if body:
            parts.append("```\n" + "\n".join(body)[-8000:] + "\n```")
        elif r.get("app") not in ("", "github-actions"):
            parts.append("(not a GitHub Actions job: open the link)")
        else:
            parts.append("(no log lines matched: open the link)")
    return "\n\n".join(parts) + "\n"


def warn(pr: int, text: str) -> dict:
    """A warning line at the top of the PR body (a later warning replaces the earlier one)."""
    body = gh.pr_view(pr).get("body") or ""
    lines = body.split("\n")
    if lines and lines[0].startswith(WARN_MARK):
        lines = lines[1:]
        while lines and not lines[0].strip():
            lines = lines[1:]
    gh.pr_edit(pr, body=f"{WARN_MARK} {text}\n\n" + "\n".join(lines))
    return {"ok": True, "pr": pr}


def clear_warning(pr: int) -> dict:
    """1.6 (T6): remove the warning line once the CI it warned about ended green."""
    body = gh.pr_view(pr).get("body") or ""
    lines = body.split("\n")
    if not (lines and lines[0].startswith(WARN_MARK)):
        return {"ok": True, "pr": pr, "changed": False}
    lines = lines[1:]
    while lines and not lines[0].strip():
        lines = lines[1:]
    gh.pr_edit(pr, body="\n".join(lines))
    return {"ok": True, "pr": pr, "changed": True}


def warn_text(st: dict, attempts: int) -> str:
    """The text after "> ⚠️ **CI" for a red or unfinished CI."""
    sha = (st.get("sha") or "")[:7]
    if st.get("state") == "timeout":
        return f"had not finished** at `{sha}` when the time limit passed: check it before merging."
    if st.get("state") == "ci-timeout":
        return (
            f"was stopped by its own time limit** at `{sha}` ({infra_text(st)}): not a code "
            "failure, but the tests did not run to the end. Do not merge before it is green."
        )
    if st.get("state") == "cancelled":
        return f"was cancelled** at `{sha}`: re-run it before merging."
    names = ", ".join(r["name"] for r in st.get("failed", [])) or "a check"
    tried = (
        f" after {attempts} fix attempt{'s' if attempts != 1 else ''}"
        if attempts
        else ""
    )
    return f"is red** at `{sha}`{tried}: {names}. Do not merge before it is green."


def infra_text(st: dict) -> str:
    """1.6 (T5): which job hit its limit and the fix, in one line (for the PR, phone, follow-up)."""
    parts = [
        f"{x['name']} {x['minutes']:g} of {x['limit']:g} min"
        for x in st.get("stopped", [])
    ]
    return (", ".join(parts) or "a job hit its limit") + (
        "; mark the tests that repeat whole studies `slow` and run them in a job of their own, "
        "or raise that job's timeout-minutes"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("status", "wait", "log", "warn"):
        p = sub.add_parser(name)
        p.add_argument("--pr", type=int, required=True)
        if name == "wait":
            p.add_argument("--max", type=float, default=540)
            p.add_argument("--since", type=float, default=None)
        if name == "log":
            p.add_argument("--out", required=True)
        if name == "warn":
            p.add_argument("--text", required=True)
    a = ap.parse_args(argv)
    root = repo_root()
    cfg = load_config(root)
    if a.cmd == "status":
        res = status(root, a.pr)
    elif a.cmd == "wait":
        res = wait(root, cfg, a.pr, a.since, min(a.max, 570))
    elif a.cmd == "log":
        st = status(root, a.pr)
        Path(a.out).write_text(failure_log(st["failed"]), encoding="utf-8")
        res = {
            "ok": True,
            "state": st["state"],
            "out": a.out,
            "failed": [r["name"] for r in st["failed"]],
        }
    else:
        res = warn(a.pr, a.text)
    emit(res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
