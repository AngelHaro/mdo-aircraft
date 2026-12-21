"""What a step is doing right now, and how long its commands take (1.6, V1). 0 tokens.

Called by the hooks of every session in a Jaro project, only while a step runs
(`.jaro/runs/current.json`):

  PreToolUse  (gates.py calls `record_pre`)   .jaro/runs/<N>/activity.json: the last tool call
              (time, tool, a ≤ 80-character summary), the number of calls so far
  PostToolUse (activity.py post, stdin)       .jaro/runs/<N>/durations.jsonl: each Bash command
              with its duration and whether it hit the Bash time limit

Read by the queue's progress pulses and `jaro status` ("now: … · last action 40 s ago"), and by
gates.py, which refuses in the foreground a command known to be long (1.6, T4). Before 1.6 the
status only knew that a builder process existed: a process alive with nothing to do looked the same
as one at work.
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from jaro_lib import current_run, is_jaro_project, repo_root, runs_dir

ACTIVITY = "activity.json"
DURATIONS = "durations.jsonl"
TIMEOUT_RE = re.compile(r"(?i)command timed out|timed out after \d")


def _summary(tool: str, inp: dict) -> str:
    if tool == "Bash":
        what = inp.get("command") or ""
    elif tool in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        what = inp.get("file_path") or inp.get("notebook_path") or ""
    elif tool in ("Grep", "Glob"):
        what = inp.get("pattern") or ""
    elif tool in ("Task", "Agent"):
        what = inp.get("subagent_type") or inp.get("description") or ""
    else:
        what = ""
    what = " ".join(str(what).split())
    return (f"{tool}: {what}" if what else tool)[:80]


def command_key(cmd: str) -> str:
    """A Bash command as it is compared between runs: whitespace collapsed, ≤ 300 characters."""
    return " ".join((cmd or "").split())[:300]


def _step_dir(root: Path) -> Path | None:
    cur = current_run(root) or {}
    n = cur.get("issue")
    if not n:
        return None
    d = runs_dir(root) / str(n)
    d.mkdir(parents=True, exist_ok=True)
    return d


def record_pre(event: dict, root: Path | None = None) -> None:
    """Never raises: the record is a convenience, the guard's decision is what matters."""
    try:
        root = root or repo_root(Path(event.get("cwd") or "."))
        if not is_jaro_project(root):
            return
        d = _step_dir(root)
        if not d:
            return
        f = d / ACTIVITY
        try:
            act = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            act = {}
        call = event.get("tool_use_id") or ""
        if call and call == act.get("id"):
            return  # the same call seen by a second guard entry (plugin and project hooks)
        tool = event.get("tool_name") or ""
        inp = event.get("tool_input") or {}
        act.update(
            time=time.time(),
            tool=tool,
            what=_summary(tool, inp),
            id=call,
            count=int(act.get("count") or 0) + 1,
        )
        if tool in (
            "Task",
            "Agent",
        ):  # a subagent (the reviewer) works until its PostToolUse
            act["subagent"] = {
                "what": _summary(tool, inp).split(": ", 1)[-1],
                "since": time.time(),
            }
        if tool == "Bash":
            act["bash"] = {"id": call, "cmd": command_key(inp.get("command") or ""),
                           "started": time.time(), "bg": bool(inp.get("run_in_background"))}  # fmt: skip
        f.write_text(json.dumps(act), encoding="utf-8")
    except Exception:  # noqa: BLE001, S110 - never break a session for a record
        pass


def record_post(event: dict, root: Path | None = None) -> None:
    try:
        if event.get("tool_name") not in ("Bash", "Task", "Agent"):
            return
        root = root or repo_root(Path(event.get("cwd") or "."))
        if not is_jaro_project(root):
            return
        d = _step_dir(root)
        if not d:
            return
        act = json.loads((d / ACTIVITY).read_text(encoding="utf-8"))
        if event.get("tool_name") in ("Task", "Agent"):
            act.pop("subagent", None)
            (d / ACTIVITY).write_text(json.dumps(act), encoding="utf-8")
            return
        bash = act.get("bash") or {}
        if bash.get("bg") or (
            bash.get("id") and bash["id"] != event.get("tool_use_id")
        ):
            return
        resp = event.get("tool_response")
        text = json.dumps(resp) if not isinstance(resp, str) else resp
        rec = {
            "time": time.time(),
            "cmd": bash.get("cmd")
            or command_key((event.get("tool_input") or {}).get("command") or ""),
            "s": round(time.time() - float(bash.get("started") or time.time()), 1),
            "timed_out": bool(TIMEOUT_RE.search(text or "")),
        }
        with (d / DURATIONS).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
    except Exception:  # noqa: BLE001, S110 - never break a session for a record
        pass


def last(root: Path, issue: int) -> dict:
    """{time, age_s, tool, what, count} of the step's last tool call ({} if none)."""
    try:
        act = json.loads(
            (runs_dir(root) / str(issue) / ACTIVITY).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}
    act["age_s"] = round(time.time() - float(act.get("time") or 0))
    return act


def durations(root: Path) -> list[dict]:
    """Every recorded Bash duration of this repository's runs (all steps)."""
    out = []
    for f in runs_dir(root).glob(f"*/{DURATIONS}"):
        try:
            for ln in f.read_text(encoding="utf-8").splitlines():
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    continue
        except OSError:
            continue
    return out


def known(root: Path, cmd: str) -> dict:
    """{"s": the longest recorded duration, "timed_out": whether it ever hit the time limit} of
    this exact command in this repository ({} if never seen)."""
    key = command_key(cmd)
    seen = [r for r in durations(root) if r.get("cmd") == key]
    if not seen:
        return {}
    return {
        "s": max(float(r.get("s") or 0) for r in seen),
        "timed_out": any(r.get("timed_out") for r in seen),
    }


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "post"
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        event = {}
    if mode == "post":
        record_post(event)
    else:
        record_pre(event)
    print("{}")


if __name__ == "__main__":
    main()
