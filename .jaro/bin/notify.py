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
    # 1.6 (V2): what a running step is doing, every notify.pulse_min (no sound, no vibration);
    # cleared from the phone's drawer when the step ends
    "pulse": {"priority": 2, "tags": ["hourglass_flowing_sand"], "label": "En marcha"},
    # 1.6 (V3): a running step with no activity for notify.stall_min outside a known wait
    "stall": {"priority": 4, "tags": ["warning"], "label": "Sin actividad"},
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


def notify_event(
    root, event: str, issue, message: str, url: str | None = None, sequence: str = ""
) -> dict:
    """Send any event from a script (block, PR). Never raises: a notification never breaks a run.
    `sequence` (1.6): an ntfy sequence ID, so that the message can be cleared later."""
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        return {"sent": False, "reason": "NTFY_TOPIC not set"}
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
    try:
        payload = build_payload(
            topic, event, repo_slug(root), str(issue) if issue else None, message, url
        )
        if sequence:
            payload["sequence_id"] = sequence
        ok, info = send(payload, server)
    except Exception as exc:  # noqa: BLE001 - a ping must never break a run
        return {"sent": False, "info": str(exc)}
    if ok:
        flush_outbox(root, server)
    elif not info.startswith("HTTP") and event not in QUIET_EVENTS:
        _outbox_add(root, payload)  # 1.6 (R-c): no network: sent when it comes back
    return {"sent": ok, "info": info}


def clear(sequence: str) -> bool:
    """1.6 (V2): mark a message read and take it out of the phone's drawer (ntfy `/clear`)."""
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic or not sequence:
        return False
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    req = urllib.request.Request(
        f"{server}/{topic}/{sequence}/clear", data=b"", method="PUT"
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return 200 <= resp.status < 300
    except Exception:  # noqa: BLE001 - a clear never breaks a run
        return False


# 1.6 (R-c): a message that could not leave (no network) waits here and goes out, with the time it
# was written, with the next one that does. Progress pulses are not kept: they are stale later.
OUTBOX = "notify-outbox.jsonl"
QUIET_EVENTS = ("progress", "pulse")


def _outbox(root) -> Path:
    from jaro_lib import runs_dir

    return runs_dir(Path(root) if root else None) / OUTBOX


def _outbox_add(root, payload: dict) -> None:
    import datetime as dt

    try:
        f = _outbox(root)
        f.parent.mkdir(parents=True, exist_ok=True)
        rec = {**payload, "written": dt.datetime.now().astimezone().strftime("%H:%M")}
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def flush_outbox(root, server: str | None = None) -> int:
    """Send what waited in the outbox, oldest first; returns how many left. Never raises."""
    server = server or os.environ.get("NTFY_SERVER", "https://ntfy.sh")
    try:
        f = _outbox(root)
        lines = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
    except OSError:
        return 0
    if not lines:
        return 0
    left = []
    for ln in lines:
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        written = rec.pop("written", "")
        rec["message"] = (f"({written}, sin conexión) " if written else "") + rec.get(
            "message", ""
        )
        ok, _ = send(rec, server)
        if not ok:
            left.append(ln)
    try:
        if left:
            f.write_text("\n".join(left) + "\n", encoding="utf-8")
        else:
            f.unlink(missing_ok=True)
    except OSError:
        pass
    return len(left)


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
