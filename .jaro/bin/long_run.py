"""Long runs without waiting turns. Deterministic: 0 tokens.

  long_run.py start --issue N --name baseline --expected-min 12 -- <command> [args ...]
  long_run.py wait  --issue N --name baseline [--max S]
  long_run.py show  --issue N

`start` launches the command detached (new session, output to .jaro/runs/N/long-<name>.log) and
returns at once. `start` refuses a working tree with modified tracked files (the results must come
from a committed tree; `--allow-dirty "<reason>"` records an exception). `wait` blocks for up to --max
seconds (default 240 under the builder's 5-minute prompt cache, so the cache never expires while it
waits; 540 with a 1-hour cache, under the 10-minute limit of a foreground Bash call) and returns {state: running|done, exit_code, duration_s, tail}: a 14-minute run
costs two waiting turns instead of a polling loop. The record (.jaro/runs/N/long-<name>.json) also
feeds the "Long runs" column of jaro_metrics.py.

Gate: `start` refuses a run expected to last longer than `gates.long_run_minutes` (the repository's
approval threshold, 45 by default) when the step's `Pre-approved:` line lists no long run. Shorter
runs need no approval and always go through here, so no foreground call hits the 10-minute limit.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from jaro_lib import current_run, emit, load_config, repo_root, run, runs_dir

TAIL_LINES = 20
# The wrapper opens the log itself (a detached process on Windows may not inherit usable standard
# handles), runs the command with it as stdout/stderr and writes the exit code when it ends.
# 1.4 (T2): the wrapper also measures how long the machine slept while the command ran
# (commonroad-planner #183: ~2 h of a suspended laptop inside a measured run, found by the builder
# with `uptime`). Linux/WSL: CLOCK_BOOTTIME counts suspend, CLOCK_MONOTONIC does not. Windows:
# GetTickCount64 counts sleep, QueryUnbiasedInterruptTime does not. Written to <exit>.sleep.
SLEEP_CLOCK = (
    "def _asleep():\n"
    "    import time, os\n"
    "    try:\n"
    "        if os.name == 'nt':\n"
    "            import ctypes\n"
    "            k = ctypes.windll.kernel32\n"
    "            k.GetTickCount64.restype = ctypes.c_ulonglong\n"
    "            u = ctypes.c_ulonglong()\n"
    "            if not k.QueryUnbiasedInterruptTime(ctypes.byref(u)):\n"
    "                return None\n"
    "            return k.GetTickCount64() / 1e3 - u.value / 1e7\n"
    "        return time.clock_gettime(time.CLOCK_BOOTTIME) - time.clock_gettime(time.CLOCK_MONOTONIC)\n"
    "    except Exception:\n"
    "        return None\n"
)
WRAPPER = (
    "import subprocess, sys\n" + SLEEP_CLOCK + "exit_f, log_f = sys.argv[1:3]\n"
    "s0 = _asleep()\n"
    "with open(log_f, 'ab') as log:\n"
    "    try:\n"
    "        code = subprocess.call(sys.argv[3:], stdin=subprocess.DEVNULL, stdout=log, stderr=log)\n"
    "    except OSError as e:\n"
    "        log.write(f'long_run: cannot start command: {e}\\n'.encode())\n"
    "        code = 127\n"
    "s1 = _asleep()\n"
    "if s0 is not None and s1 is not None:\n"
    "    open(exit_f + '.sleep', 'w').write(str(max(0.0, s1 - s0)))\n"
    "open(exit_f, 'w').write(str(code))\n"
)
ASLEEP_MIN_S = 60.0  # below this, clock jitter, not a suspension


def asleep_s(exit_p: Path) -> float:
    """Seconds the machine slept while the run's command ran (0 if unknown)."""
    f = Path(str(exit_p) + ".sleep")
    try:
        s = float(f.read_text().strip())
    except (OSError, ValueError):
        return 0.0
    return round(s, 1) if s >= ASLEEP_MIN_S else 0.0


def paths(root: Path, issue: int, name: str) -> tuple[Path, Path, Path]:
    d = runs_dir(root) / str(issue)
    d.mkdir(parents=True, exist_ok=True)
    return d / f"long-{name}.json", d / f"long-{name}.log", d / f"long-{name}.exit"


def tail(log: Path, n: int = TAIL_LINES) -> str:
    if not log.exists():
        return ""
    return "\n".join(
        log.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
    )


def start(
    root: Path,
    issue: int,
    name: str,
    cmd: list[str],
    check_gate: bool = True,
    expected_min: float = 0.0,
    allow_dirty: str = "",
) -> dict:
    if not cmd:
        return {"ok": False, "error": "no command after --"}
    exe = resolve_exe(root, cmd[0])
    if not exe:
        return {
            "ok": False,
            "error": (
                f"cannot find the executable `{cmd[0]}` (searched the repository root and PATH): "
                "use the PY command of your task, or a path relative to the repository root"
            ),
        }
    cmd = [exe, *cmd[1:]]
    state = current_run(root) or {}
    limit = float((load_config(root).get("gates") or {}).get("long_run_minutes") or 45)
    if (
        check_gate
        and state
        and expected_min > limit
        and not state.get("pre_approved_long_runs")
    ):
        return {
            "ok": False,
            "error": (
                f"GATE: a run of ~{expected_min:g} min is over the {limit:g}-min approval threshold "
                "and the step pre-approves no long run: block the step with kind gate"
            ),
        }
    rec_p, log_p, exit_p = paths(root, issue, name)
    if rec_p.exists():
        old = json.loads(rec_p.read_text(encoding="utf-8"))
        if old.get("state") == "running" and _alive(old.get("pid")):
            return {
                "ok": False,
                "error": f"long run '{name}' is already running (pid {old['pid']})",
            }
    dirty = dirty_tracked(root)
    if dirty and not allow_dirty:
        return {
            "ok": False,
            "error": (
                "the working tree has uncommitted or untracked files ("
                + ", ".join(dirty[:5])
                + "): commit them (new tests too) or add the run's outputs to .gitignore first, "
                "so the run's results come from a committed tree"
            ),
        }
    exit_p.unlink(missing_ok=True)
    # A small Python wrapper (no shell: works on Linux, macOS and Windows) runs the command and writes its
    # exit code when it ends, so `wait` needs no process handle.
    log_p.write_text("", encoding="utf-8")
    # Detached (jaro_lib.spawn_detached) so the run survives the end of the Bash call that started it.
    from jaro_lib import spawn_detached

    proc = spawn_detached(
        [sys.executable, "-c", WRAPPER, str(exit_p), str(log_p), *cmd], cwd=root
    )
    rec = {
        "name": name,
        "expected_min": expected_min,
        "cmd": cmd,
        "pid": proc.pid,
        "started": time.time(),
        "state": "running",
        "head": run(["git", "rev-parse", "HEAD"], cwd=root, check=False).strip(),
        **({"dirty_reason": allow_dirty, "dirty": dirty} if dirty else {}),
    }
    rec_p.write_text(json.dumps(rec), encoding="utf-8")
    return {
        "ok": True,
        "state": "running",
        "pid": proc.pid,
        "log": str(log_p.relative_to(root)),
    }


def resolve_exe(root: Path, name: str) -> str:
    """1.5 (A9): the run's executable, found before launching. A detached command that does not
    exist only showed up later as an exit code (127, or WinError 2 on Windows). A name with a
    directory part is resolved against the repository root; a bare name through PATH (PATHEXT
    included on Windows). Returns '' when nothing runnable is found."""
    import shutil

    p = Path(name)
    if p.parent != Path(".") or p.is_absolute():
        cand = p if p.is_absolute() else root / p
        for c in (
            cand,
            *(cand.with_name(cand.name + e) for e in (".exe", ".cmd", ".bat")),
        ):
            if c.is_file():
                return str(c)
        return shutil.which(str(cand)) or ""
    return shutil.which(name) or ""


def dirty_tracked(root: Path) -> list[str]:
    """Uncommitted changes that would make the run's results not come from a committed tree:
    tracked files and, since 1.1.1, untracked files that git does not ignore (the same test as a
    harness that records `git status --porcelain`). Only `.jaro/` is left out. In 1.1 untracked
    files did not count here while the harness of commonroad-planner marked the run dirty, so
    three full runs (#23, #24, #31) were made, discarded and repeated."""
    out = run(["git", "status", "--porcelain"], cwd=root, check=False)
    return [
        ln[3:].strip().strip('"')
        for ln in out.splitlines()
        if ln[3:].strip() and not ln[3:].strip().strip('"').startswith(".jaro/")
    ]


def default_wait_s() -> float:
    """Heartbeat of `wait`: under the builder's 5-minute prompt cache (CLAUDE_CODE_PROMPT_CACHE_TTL,
    set by jaro_step.py) a wait returns before the cache expires; with a 1-hour cache it can block
    for 9 minutes."""
    return (
        540.0 if os.environ.get("CLAUDE_CODE_PROMPT_CACHE_TTL", "") == "1h" else 240.0
    )


def _alive(pid) -> bool:
    """Whether the process still exists (1.2: `jaro_lib.pid_alive`, no `tasklist` text)."""
    from jaro_lib import pid_alive

    return pid_alive(pid)


def _with_tree_check(root: Path, rec: dict, out: dict) -> dict:
    """1.2 (G10): the tree must not change while a run is going. In commonroad-planner #119 a full
    run passed the start check and still came out `git_dirty: true` (an untracked test file):
    a harness that records `git status` at the end sees what was written meanwhile. The builder
    learns it here, not after reading the run's metadata."""
    if rec.get("dirty_reason"):
        return out  # started dirty on purpose (--allow-dirty)
    changed = dirty_tracked(root)
    if changed:
        out["tree_changed"] = changed[:10]
        out["warning"] = (
            "the working tree changed while the run was going ("
            + ", ".join(changed[:5])
            + "): a harness that records git status at the end marks this run dirty; check "
            "it, and next time draft new files under .jaro/runs/<N>/ until the run ends"
        )
    return out


def wait(
    root: Path, issue: int, name: str, max_s: float = 540, poll_s: float = 2.0
) -> dict:
    rec_p, log_p, exit_p = paths(root, issue, name)
    if not rec_p.exists():
        return {"ok": False, "error": f"no long run '{name}' for #{issue}"}
    rec = json.loads(rec_p.read_text(encoding="utf-8"))
    deadline = time.time() + max_s
    while True:
        if exit_p.exists() and exit_p.read_text().strip():
            code = int(exit_p.read_text().strip())
            # The exit file is written when the command ends: its mtime is the end time.
            slept = asleep_s(exit_p)
            rec.update(
                state="done",
                exit_code=code,
                duration_s=round(exit_p.stat().st_mtime - rec["started"], 1),
                **({"suspended_s": slept} if slept else {}),
            )
            rec_p.write_text(json.dumps(rec), encoding="utf-8")
            out = {
                "ok": True,
                "state": "done",
                "exit_code": code,
                "duration_s": rec["duration_s"],
                "tail": tail(log_p),
            }
            if slept:
                out["suspended_s"] = slept
                out["note"] = (
                    f"the machine slept {slept / 60:.0f} min during this run: its wall-clock "
                    "timings are not reliable (builder rules, measurement)"
                )
                try:
                    from notify import notify_event

                    notify_event(root, "asleep", issue,
                                 f"#{issue}: el portátil durmió {slept / 60:.0f} min durante "
                                 f"'{name}'; sus tiempos no son fiables")  # fmt: skip
                except Exception:  # noqa: BLE001, S110
                    pass
            return _with_tree_check(root, rec, out)
        if not _alive(rec.get("pid")) and not (
            exit_p.exists() and exit_p.read_text().strip()
        ):
            rec.update(
                state="done",
                exit_code=None,
                duration_s=round(time.time() - rec["started"], 1),
            )
            rec_p.write_text(json.dumps(rec), encoding="utf-8")
            return {
                "ok": True,
                "state": "done",
                "exit_code": None,
                "duration_s": rec["duration_s"],
                "tail": tail(log_p),
                "note": "process ended without writing its exit code (killed?)",
            }
        if time.time() >= deadline:
            return {
                "ok": True,
                "state": "running",
                "elapsed_s": round(time.time() - rec["started"], 1),
                "tail": tail(log_p, 5),
            }
        time.sleep(poll_s)


def show(root: Path, issue: int) -> dict:
    d = runs_dir(root) / str(issue)
    out = []
    for f in sorted(d.glob("long-*.json")):
        out.append(json.loads(f.read_text(encoding="utf-8")))
    return {"ok": True, "runs": out}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, cmd = argv[:i], argv[i + 1 :]
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="action", required=True)
    for n in ("start", "wait", "show"):
        p = sub.add_parser(n)
        p.add_argument("--issue", type=int, required=True)
        if n != "show":
            p.add_argument("--name", required=True)
    sub.choices["wait"].add_argument("--max", type=float, default=None)
    sub.choices["start"].add_argument(
        "--allow-dirty",
        default="",
        help="reason to start with uncommitted tracked changes (recorded with the run)",
    )
    sub.choices["start"].add_argument(
        "--expected-min",
        type=float,
        required=True,
        help="expected duration in minutes (the spec's Run duration, else your estimate)",
    )
    a = ap.parse_args(argv)
    root = repo_root()
    if a.action == "start":
        res = start(
            root,
            a.issue,
            a.name,
            cmd,
            expected_min=a.expected_min,
            allow_dirty=a.allow_dirty,
        )
    elif a.action == "wait":
        res = wait(root, a.issue, a.name, min(a.max or default_wait_s(), 570))
    else:
        res = show(root, a.issue)
    emit(res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
