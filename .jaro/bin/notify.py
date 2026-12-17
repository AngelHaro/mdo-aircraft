"""Send an Jaro notification to Ángel's phone through ntfy (spec §12).

Usage:
  notify.py --event pr|blocker|decision|zone|gate|queue|question|progress|test --issue N --message "..." [--url URL]

The topic is read from the NTFY_TOPIC environment variable and never written
anywhere. Notifications are in Spanish. Exit code 0 even if sending fails
(the failure is printed), so a notification problem never stops a run.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from jaro_lib import repo_root, repo_slug

EVENTS = {
    "pr": {"priority": 3, "tags": ["white_check_mark"], "label": "PR listo"},
    "blocker": {"priority": 5, "tags": ["rotating_light"], "label": "BLOCKER"},
    "decision": {"priority": 5, "tags": ["thinking"], "label": "Decisión abierta"},
    "zone": {"priority": 5, "tags": ["no_entry"], "label": "Zona prohibida"},
    "gate": {"priority": 5, "tags": ["lock"], "label": "Puerta de aprobación"},
    "queue": {"priority": 3, "tags": ["checkered_flag"], "label": "Cola"},
    # the spec reviewer has questions (does not depend on Claude's own push settings)
    "question": {"priority": 4, "tags": ["question"], "label": "Preguntas"},
    "test": {"priority": 3, "tags": ["bell"], "label": "Prueba"},
    # 1.4 (Y2): a step not launched because its `Runs if:` condition does not hold
    "skipped": {"priority": 3, "tags": ["fast_forward"], "label": "Step saltado"},
    # 1.4 (V1): the daemon came back after dying without a clean stop (power cut, sleep)
    "revived": {"priority": 4, "tags": ["zap"], "label": "Cola reanudada tras caída"},
    # 1.4 (V2): laptop battery while a queue runs (only warns, never stops anything)
    "battery-30": {"priority": 3, "tags": ["battery"], "label": "Batería 30 %"},
    "battery-20": {"priority": 4, "tags": ["battery"], "label": "Batería 20 %"},
    "battery-10": {"priority": 5, "tags": ["battery"], "label": "Batería 10 %"},
    # 1.4 (T2): the laptop slept during a long run (timings of that run are not reliable)
    "asleep": {"priority": 3, "tags": ["sleeping"], "label": "Portátil suspendido"},
    # v1.2: low priority (no sound, no vibration): "everything is on track" pings
    "progress": {
        "priority": 2,
        "tags": ["hourglass_flowing_sand"],
        "label": "Progreso",
    },
}


def build_payload(
    topic: str,
    event: str,
    repo: str,
    issue: str | None,
    message: str,
    url: str | None = None,
) -> dict:
    meta = EVENTS[event]
    title = f"Jaro · {repo}" + (f" · #{issue}" if issue else "") + f" · {meta['label']}"
    payload = {
        "topic": topic,
        "title": title,
        "message": message[:3800],
        "priority": meta["priority"],
        "tags": meta["tags"],
    }
    if url:
        payload["click"] = url
    return payload


def send(payload: dict, server: str = "https://ntfy.sh") -> tuple[bool, str]:
    req = urllib.request.Request(
        server,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return 200 <= resp.status < 300, f"HTTP {resp.status}"
    except (
        urllib.error.HTTPError
    ) as exc:  # show ntfy's own explanation (e.g. "topic invalid")
        detail = exc.read().decode("utf-8", errors="replace").strip()
        return False, f"HTTP {exc.code}: {detail or exc.reason}"
    except Exception as exc:  # noqa: BLE001 - network errors must not break the run
        return False, str(exc)


def notify_progress(root, issue, message: str) -> dict:
    """Low-priority progress ping used by the scripts (0 tokens). Never raises."""
    return notify_event(root, "progress", issue, message)


def notify_event(root, event: str, issue, message: str, url: str | None = None) -> dict:
    """Send any event from a script (block, PR). Never raises: a notification never breaks a run."""
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        return {"sent": False, "reason": "NTFY_TOPIC not set"}
    try:
        payload = build_payload(
            topic, event, repo_slug(root), str(issue) if issue else None, message, url
        )
        ok, info = send(payload, os.environ.get("NTFY_SERVER", "https://ntfy.sh"))
        return {"sent": ok, "info": info}
    except Exception as exc:  # noqa: BLE001 - a ping must never break a run
        return {"sent": False, "info": str(exc)}


def remote_control_state() -> str:
    """v1.3.1: whether Claude Code in THIS environment (WSL and Windows have separate ~/.claude)
    starts sessions with Remote Control: "on", "off" or "missing"."""
    base = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    f = Path(base) / "settings.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "missing"
    return "on" if data.get("remoteControlAtStartup") is True else "off"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--event", choices=sorted(EVENTS), required=True)
    ap.add_argument("--issue", default=None)
    ap.add_argument("--message", required=True)
    ap.add_argument("--url", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        print("NTFY_TOPIC is not set: notification skipped.", file=sys.stderr)
        print(json.dumps({"sent": False, "reason": "NTFY_TOPIC not set"}))
        return
    payload = build_payload(
        topic, a.event, repo_slug(repo_root()), a.issue, a.message, a.url
    )
    if a.dry_run:
        shown = dict(payload, topic="***")
        print(
            json.dumps(
                {"sent": False, "dry_run": True, "payload": shown}, ensure_ascii=False
            )
        )
        return
    ok, info = send(payload, os.environ.get("NTFY_SERVER", "https://ntfy.sh"))
    out = {"sent": ok, "info": info}
    if a.event == "test":
        out["remote_control_at_startup"] = remote_control_state()
    print(json.dumps(out))


if __name__ == "__main__":
    main()
