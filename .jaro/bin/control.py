"""Live control of a running queue (v1.3). Deterministic: 0 tokens.

  control.py set --stop after-step       finish the current step, then the queue stops
  control.py set --stop now              stop at the next safe point (after the current plan step's commit)
  control.py set --deadline 18:00 [--margin 10]
                                         no new step starts after deadline - margin (minutes, default 10)
  control.py clear [--stale]             forget everything (--stale: only stop flags and past deadlines)
  control.py show                        the current control state
  control.py check                       {"proceed": bool, "reason": ...} - the queue asks before each step

The state lives in .jaro/runs/control.json (git-ignored). Ángel asks in plain words in the queue
session (terminal or Remote Control from the phone) and the queue runner calls this script.
step_commit.py reports a "stop now" request in its JSON so the builder pauses after the commit.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

from jaro_lib import emit, repo_root, runs_dir

DEFAULT_MARGIN_MIN = 10


def _path(root: Path) -> Path:
    return runs_dir(root) / "control.json"


def load(root: Path) -> dict:
    try:
        return json.loads(_path(root).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save(root: Path, state: dict) -> dict:
    p = _path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return state


def parse_deadline(text: str, now: datetime) -> datetime:
    """'18:00' -> today 18:00 local (tomorrow if already past); an ISO time is taken as given."""
    if len(text) <= 5 and ":" in text:
        h, m = (int(x) for x in text.split(":"))
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        return t if t > now else t + timedelta(days=1)
    t = datetime.fromisoformat(text)
    return t if t.tzinfo else t.astimezone()


def check(state: dict, now: datetime) -> dict:
    stop = state.get("stop") or ""
    if stop in ("now", "after-step"):
        return {"proceed": False, "reason": f"stop requested ({stop})", "stop": stop}
    if state.get("deadline"):
        deadline = datetime.fromisoformat(state["deadline"])
        margin = int(state.get("margin_min", DEFAULT_MARGIN_MIN))
        if now >= deadline - timedelta(minutes=margin):
            return {
                "proceed": False,
                "reason": f"deadline {deadline:%H:%M} (margin {margin} min)",
                "stop": "deadline",
            }
        return {
            "proceed": True,
            "reason": f"until {deadline:%H:%M} (margin {margin} min)",
            "stop": "",
        }
    return {"proceed": True, "reason": "no limit", "stop": ""}


def stop_request(root: Path) -> str:
    """'now' when Ángel asked to stop at the next safe point, else ''. Used by step_commit.py."""
    return "now" if load(root).get("stop") == "now" else ""


def clear(state: dict, now: datetime, stale_only: bool) -> dict:
    if not stale_only:
        return {}
    out = {k: v for k, v in state.items() if k not in ("stop",)}
    if out.get("deadline") and datetime.fromisoformat(out["deadline"]) <= now:
        out.pop("deadline", None)
        out.pop("margin_min", None)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("set")
    s.add_argument("--stop", choices=["now", "after-step"])
    s.add_argument("--deadline")
    s.add_argument("--margin", type=int)
    c = sub.add_parser("clear")
    c.add_argument("--stale", action="store_true")
    sub.add_parser("show")
    sub.add_parser("check")
    a = ap.parse_args(argv)
    root = repo_root()
    now = datetime.now().astimezone()
    state = load(root)
    if a.cmd == "set":
        if a.stop:
            state["stop"] = a.stop
        if a.deadline:
            state["deadline"] = parse_deadline(a.deadline, now).isoformat(
                timespec="minutes"
            )
        if a.margin is not None:
            state["margin_min"] = a.margin
        emit(save(root, state))
    elif a.cmd == "clear":
        emit(save(root, clear(state, now, a.stale)))
    elif a.cmd == "show":
        emit(state)
    else:
        emit(check(state, now))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
