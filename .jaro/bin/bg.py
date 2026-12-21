"""Long checks without letting the builder's prompt cache expire (1.5, C1). 0 tokens.

The builder's cache lives 5 minutes after its last use. A full suite that runs longer in the
foreground makes the next turn write the whole context again (1.25 × context, ~250k per suite in
the pilots, 32 % of the builder's cost). `long_run.py wait` already avoids it for long runs; this
does the same for `checks.py --full` and `review_bundle.py --mode final`:

- when the last recorded full run of the step took longer than `checks.background_min`
  (default 3.5), the command runs detached and the caller waits for at most WAIT_S;
- done → its output and exit code, exactly as in the foreground;
- not done → `{"state": "running", "wait": "<the same command> --wait"}` (exit 3): the builder
  runs it again, one cheap turn every ≤ 4 minutes, until the result comes.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

WAIT_S = 240
CHILD_ENV = "JARO_BG_CHILD"
RUNNING_EXIT = 3


def _paths(root: Path, issue, name: str) -> tuple[Path, Path, Path]:
    from jaro_lib import runs_dir

    d = runs_dir(root) / str(issue or "x")
    d.mkdir(parents=True, exist_ok=True)
    return d / f"bg-{name}.json", d / f"bg-{name}.out", d / f"bg-{name}.exit"


def last_full_s(root: Path, issue) -> float:
    """Duration of the step's last full checks run (0 if none recorded)."""
    from jaro_lib import checks_log_path

    try:
        lines = checks_log_path(root, issue).read_text(encoding="utf-8").splitlines()
    except OSError:
        return 0.0
    for ln in reversed(lines):
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        if (
            rec.get("mode") == "full"
            and rec.get("duration_s")
            and not rec.get("reused")
        ):
            return float(rec["duration_s"])
    return 0.0


def repo_full_s(root: Path) -> float:
    """1.6 (T3): the newest full checks duration recorded in this repository (any step, the base
    check included), for a step's first full run: in 1.5 that run always went in the foreground."""
    from jaro_lib import runs_dir

    best_t, best_s = "", 0.0
    for log in runs_dir(root).glob("*/checks.jsonl"):
        try:
            lines = log.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for ln in lines:
            try:
                rec = json.loads(ln)
            except ValueError:
                continue
            full = (
                rec.get("mode") == "full"
                and rec.get("duration_s")
                and not rec.get("reused")
            )
            if full and str(rec.get("time") or "") >= best_t:
                best_t, best_s = str(rec.get("time") or ""), float(rec["duration_s"])
    return best_s


def expected_full_s(root: Path, issue) -> float:
    """The step's last full checks duration, else the repository's newest one."""
    return last_full_s(root, issue) or repo_full_s(root)


def threshold_s(cfg: dict) -> float:
    return 60.0 * float((cfg.get("checks") or {}).get("background_min", 3.5))


def _alive(pid: int) -> bool:
    from jaro_step import _alive as alive

    return alive(pid)


def start(root: Path, issue, name: str, argv: list[str]) -> dict:
    from jaro_lib import spawn_detached

    job, out, ex = _paths(root, issue, name)
    ex.unlink(missing_ok=True)
    wrapper = (
        "import subprocess, sys\n"
        "out, ex = sys.argv[1:3]\n"
        "with open(out, 'wb') as fh:\n"
        "    code = subprocess.call(sys.argv[3:], stdout=fh, stderr=subprocess.DEVNULL)\n"
        "open(ex, 'w').write(str(code))\n"
    )
    env = {**os.environ, CHILD_ENV: "1"}
    proc = spawn_detached([sys.executable, "-c", wrapper, str(out), str(ex), *argv], cwd=root,
                          env=env)  # fmt: skip
    rec = {"pid": proc.pid, "argv": argv, "started": time.time()}
    job.write_text(json.dumps(rec), encoding="utf-8")
    return rec


def wait(
    root: Path, issue, name: str, max_s: float | None = None, poll_s: float = 0.5
) -> dict:
    """{'done': True, 'exit', 'stdout'} | {'done': False} | {'missing': True}."""
    job, out, ex = _paths(root, issue, name)
    if not job.exists():
        return {"missing": True}
    rec = json.loads(job.read_text(encoding="utf-8"))
    end = time.time() + (WAIT_S if max_s is None else max_s)
    while True:
        if ex.exists():
            code = int(ex.read_text(encoding="utf-8").strip() or 1)
            text = (
                out.read_text(encoding="utf-8", errors="replace")
                if out.exists()
                else ""
            )
            for p in (job, out, ex):
                p.unlink(missing_ok=True)
            return {"done": True, "exit": code, "stdout": text,
                    "minutes": round((time.time() - rec["started"]) / 60, 1)}  # fmt: skip
        if not _alive(int(rec["pid"])):
            job.unlink(missing_ok=True)
            return {"done": True, "exit": 1, "stdout": json.dumps(
                {"ok": False, "error": "the background checks stopped without a result"})}  # fmt: skip
        if time.time() >= end:
            return {"done": False}
        time.sleep(poll_s)


def maybe(
    root: Path, cfg: dict, issue, name: str, argv: list[str], waiting: bool
) -> int | None:
    """Run the caller in the background when it is slow, or attach to a running one.
    Returns the exit code to end the caller with, or None to run it in the foreground."""
    if os.environ.get(CHILD_ENV):
        return None
    job, _out, _ex = _paths(root, issue, name)
    if not waiting and not job.exists():
        if expected_full_s(root, issue) <= threshold_s(cfg):
            return None
        start(root, issue, name, argv)
    res = wait(root, issue, name)
    if res.get("missing"):
        if waiting:
            return None  # nothing running: run it now
        return None
    if not res["done"]:
        cmd = " ".join([Path(argv[1]).name, *argv[2:], "--wait"])
        sys.stdout.write(json.dumps({"ok": True, "state": "running",
                                     "wait": f"PY .jaro/bin/{cmd}"}) + "\n")  # fmt: skip
        return RUNNING_EXIT
    sys.stdout.write(res["stdout"])
    return res["exit"]
