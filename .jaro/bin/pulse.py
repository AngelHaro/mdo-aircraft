"""What the running step is doing, in one line, and the phone pulses that carry it (1.6, V2–V4).
0 tokens.

  pulse.py now [--json]     the line for the step that runs now (the same as the pulse)

`now(root)` builds the line from files the queue and the hooks already write: the queue's phase,
the step's last tool call (`activity.json`), its background checks (`bg-*.json`), long runs
(`long-*.json`), the step branch's commits and, while it waits for CI, its jobs.

`tick(root)` runs in the queue process's heartbeat thread (every 30 s, throttled here):
- every `notify.pulse_min` (5; 0 = off) while a step runs: a low-priority message (no sound) with
  that line and what changed since the previous pulse (commits, tool calls), so two pulses compare;
- `notify.stall_min` (15) without any tool call while no known wait runs (background checks, a long
  run, CI, the usage limit, no network): one warning, with sound, with the last action and what to do.
  It only warns: a stalled builder that is restarted without being looked at fails again;
- when the step ends, its pulses are cleared from the phone's drawer (ntfy sequence IDs), so only
  the messages that matter stay.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from jaro_lib import emit, load_config, repo_root, repo_slug, run, runs_dir

PULSES = "pulses.json"
QUEUE = "queue.json"


def settings(cfg: dict) -> dict:
    n = cfg.get("notifications") or {}
    return {
        "pulse_s": 60 * float(n.get("pulse_min", 5)),
        "stall_s": 60 * float(n.get("stall_min", 15)),
    }


def _load(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(p: Path, data: dict) -> None:
    try:
        p.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass


def _min(s: float) -> str:
    return f"{s / 60:.0f} min" if s >= 60 else f"{s:.0f} s"


def _jobs(d: Path, prefix: str) -> list[dict]:
    """Background jobs of a step (`bg-*` checks, `long-*` runs) still running."""
    out = []
    for f in sorted(d.glob(f"{prefix}-*.json")):
        name = f.stem[len(prefix) + 1 :]
        ex = d / f"{prefix}-{name}.exit"
        if ex.exists() and ex.read_text(encoding="utf-8").strip():
            continue
        rec = _load(f)
        if rec.get("started"):
            out.append({"name": name, **rec})
    return out


def _known_wait(root: Path, cur: dict) -> str:
    """The wait the step is in, in words ('' when it is only building)."""
    n = cur.get("issue")
    phase = cur.get("phase") or ""
    d = runs_dir(root) / str(n)
    now = time.time()
    if phase == "limit" and cur.get("resume_at"):
        at = time.strftime("%H:%M", time.localtime(float(cur["resume_at"])))
        return f"pausa por el límite de uso hasta las {at}"
    if phase == "offline":
        since = time.strftime(
            "%H:%M", time.localtime(float(cur.get("offline_since") or now))
        )
        return f"sin conexión desde las {since}; sigue sola al volver"
    if phase == "ci":
        return _ci_text(root, cur)
    for job in _jobs(d, "long"):
        exp = float(job.get("expected_min") or 0)
        return f"ejecución larga «{job['name']}» {_min(now - job['started'])}" + (
            f" de ~{exp:g} min" if exp else ""
        )
    for job in _jobs(d, "bg"):
        what = (
            "revisión final (checks completos)"
            if "bundle" in job["name"]
            else "checks completos"
        )
        try:
            from bg import last_full_s

            before = last_full_s(root, n)
        except Exception:  # noqa: BLE001
            before = 0
        return f"{what} en segundo plano {_min(now - job['started'])}" + (
            f" (la última vez {_min(before)})" if before else ""
        )
    act = _activity(root, n)
    sub = act.get("subagent") or {}
    if sub:
        return f"revisión ({sub.get('what', 'subagente')}) desde hace {_min(now - sub['since'])}"
    return ""


def _ci_text(root: Path, cur: dict) -> str:
    pr = cur.get("pr_number")
    try:
        import ci_check

        st = ci_check.status(root, pr)
        runs = st.get("runs") or []
        done = sum(1 for r in runs if r["status"] == "completed")
        slow = [r for r in runs if r["status"] != "completed"]
        text = f"esperando la CI del PR #{pr}: {done}/{len(runs)} jobs"
        if slow:
            text += f", sigue «{slow[0]['name']}»"
        return text
    except Exception:  # noqa: BLE001 - offline: the phase is enough
        return f"esperando la CI del PR #{pr}"


def _activity(root: Path, n) -> dict:
    try:
        from activity import last

        return last(root, n) if n else {}
    except Exception:  # noqa: BLE001
        return {}


def _commits(root: Path, cur: dict) -> tuple[int, str]:
    base = cur.get("base") or "main"
    for ref in (f"origin/{base}", base):
        out = run(
            ["git", "rev-list", "--count", f"{ref}..HEAD"], cwd=root, check=False
        ).strip()
        if out.isdigit():
            subject = run(
                ["git", "log", "-1", "--format=%s"], cwd=root, check=False
            ).strip()
            return int(out), subject
    return 0, ""


def now(root: Path, state: dict | None = None) -> dict:
    """{issue, phase, wait, commits, last_commit, last_action, last_age_s, calls, line} of the step
    that runs now ({} if none)."""
    state = state if state is not None else _load(runs_dir(root) / QUEUE)
    cur = (state or {}).get("current") or {}
    n = cur.get("issue")
    if not n:
        return {}
    act = _activity(root, n)
    commits, subject = _commits(root, cur)
    wait = _known_wait(root, cur)
    out = {
        "issue": n,
        "phase": cur.get("phase") or "",
        "wait": wait,
        "commits": commits,
        "last_commit": subject,
        "last_action": act.get("what", ""),
        "last_age_s": act.get("age_s"),
        "last_time": act.get("time"),
        "calls": int(act.get("count") or 0),
    }
    parts = [f"#{n}", wait or "construyendo"]
    if subject:
        parts.append(f"último commit: {subject[:70]}")
    if act:
        parts.append(f"última acción hace {_min(act['age_s'])}: {act.get('what', '')}")
    out["line"] = " · ".join(parts)
    return out


def _online() -> bool:
    """No network is not a stall: the queue pauses and resumes the step by itself (R-c)."""
    from jaro_lib import online

    return online()


def _clear_old(p: Path, data: dict) -> None:
    from notify import clear

    for sid in data.get("ids") or []:
        clear(sid)
    p.unlink(missing_ok=True)


def tick(root: Path, t: float | None = None) -> dict:
    """One look; returns what was sent ({} if nothing). Never raises."""
    try:
        return _tick(root, t if t is not None else time.time())
    except Exception:  # noqa: BLE001 - a pulse never stops the queue
        return {}


def _tick(root: Path, t: float) -> dict:
    from notify import notify_event

    s = settings(load_config(root))
    p = runs_dir(root) / PULSES
    data = _load(p)
    state = _load(runs_dir(root) / QUEUE)
    cur = state.get("current") or {}
    n = cur.get("issue")
    if data and data.get("issue") != n:  # the step ended: its pulses leave the drawer
        _clear_old(p, data)
        data = {}
    if not n or s["pulse_s"] <= 0:
        return {}
    if not data:
        data = {"issue": n, "k": 0, "sent_at": t, "ids": [], "prev": {}}
        _save(p, data)
        return {}
    due = t - float(data.get("sent_at") or 0) >= s["pulse_s"]
    if not due and cur.get("phase") != "building":
        return {}  # nothing to send, and the CI's line would cost a GitHub call every 30 s
    info = now(root, state)
    sent: dict = {}
    if due:
        prev = data.get("prev") or {}
        delta = []
        if prev:
            dc = info["commits"] - int(prev.get("commits") or 0)
            da = info["calls"] - int(prev.get("calls") or 0)
            delta.append(
                f"en estos {_min(t - data['sent_at'])}: {dc:+d} commits, {da} acciones"
            )
        sid = f"jaro-{repo_slug(root).replace('/', '-')}-{n}-{data['k'] + 1}"
        msg = " · ".join([info["line"], *delta])
        notify_event(root, "pulse", n, msg[:400], sequence=sid)
        data.update(
            k=data["k"] + 1,
            sent_at=t,
            prev={"commits": info["commits"], "calls": info["calls"]},
            ids=[*data.get("ids", []), sid][-200:],
        )
        sent["pulse"] = msg
    age = info.get("last_age_s")
    if (
        cur.get("phase") == "building"
        and _online()
        and not info["wait"]
        and age is not None
        and age >= s["stall_s"] > 0
        and data.get("stall_for") != info.get("last_time")
    ):
        msg = (
            f"#{n} sin actividad desde hace {_min(age)} (última: {info['last_action']}). "
            "Si sigue así, escribe «para en seco» a la cola por Remote Control: para el builder "
            "y el step queda bloqueado con su trabajo guardado, para que lo mires."
        )
        notify_event(root, "stall", n, msg[:400])
        data["stall_for"] = info.get("last_time")  # one warning per silence
        sent["stall"] = msg
    _save(p, data)
    return sent


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("now")
    ap.parse_args(argv)
    emit(now(repo_root()) or {"line": "no step is running"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
