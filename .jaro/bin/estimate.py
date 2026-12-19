"""Cost and duration of a queue before it runs, from this repository's own history (1.5, B5).
Deterministic: 0 tokens.

  estimate.py [--only 7,8] [--deadline 18:00]     one line for the end of the preflight

Each finished step leaves `.jaro/runs/<N>/cost.json` (units, minutes, plan steps; jaro_metrics).
The estimate is the median per plan step of that history times the plan steps of the queued specs,
plus the median preflight. With fewer than MIN_HISTORY steps it says so instead of guessing.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
from datetime import datetime, timedelta
from pathlib import Path

from jaro_lib import emit, repo_root, runs_dir

MIN_HISTORY = 3
PLAN_HEAD = re.compile(r"(?m)^###\s+P\d+\b")


def history(root: Path) -> list[dict]:
    out = []
    for f in runs_dir(root).glob("*/cost.json"):
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if rec.get("plan_steps") and rec.get("units"):
            out.append(rec)
    return out


def per_plan_step(hist: list[dict]) -> dict | None:
    if len(hist) < MIN_HISTORY:
        return None
    return {
        "units": statistics.median(h["units"] / h["plan_steps"] for h in hist),
        "minutes": statistics.median(h["minutes"] / h["plan_steps"] for h in hist),
        "preflight": statistics.median(h.get("preflight_units", 0) for h in hist),
    }


def plan_steps(body: str) -> int:
    return max(1, len(PLAN_HEAD.findall(body or "")))


def estimate(root: Path, bodies: dict[int, str], rate: dict | None = None) -> dict:
    """bodies: issue -> issue body of the steps to run."""
    rate = rate if rate is not None else per_plan_step(history(root))
    if not rate:
        return {"ok": True, "enough_history": False, "steps": len(bodies)}
    ps = {n: plan_steps(b) for n, b in bodies.items()}
    units = sum(ps.values()) * rate["units"]
    minutes = sum(ps.values()) * rate["minutes"]
    return {
        "ok": True,
        "enough_history": True,
        "steps": len(bodies),
        "plan_steps": sum(ps.values()),
        "per_step_units": {n: round(p * rate["units"]) for n, p in ps.items()},
        "units": round(units),
        "preflight_units": round(rate["preflight"]),
        "minutes": round(minutes),
    }


def _m(units: float) -> str:
    return f"{units / 1e6:.1f} M".replace(".", ",")


def line(est: dict, now: datetime | None = None, deadline: str = "") -> str:
    """The Spanish line shown at the end of the preflight."""
    if not est.get("enough_history"):
        return (
            f"{est['steps']} steps · estimación: sin datos suficientes "
            f"(hacen falta {MIN_HISTORY} steps terminados en este repo)"
        )
    now = now or datetime.now().astimezone()
    end = now + timedelta(minutes=est["minutes"])
    h, m = divmod(int(est["minutes"]), 60)
    text = (
        f"{est['steps']} steps · ~{_m(est['units'])} unidades · ~{h} h {m:02d} min · "
        f"termina ~{end:%H:%M}"
    )
    if deadline:
        try:
            hh, mm = (int(x) for x in deadline.split(":"))
            lim = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if lim < now:
                lim += timedelta(days=1)
            text += f" · cabe antes de las {deadline}: {'sí' if end <= lim else 'no'}"
        except ValueError:
            pass
    return text


def parse_units(text: str) -> int:
    """'6M', '6,5 M', '800k', '6000000' -> units."""
    t = (text or "").strip().lower().replace(",", ".").replace(" ", "")
    mult = 1e6 if t.endswith("m") else 1e3 if t.endswith("k") else 1
    return int(float(t.rstrip("mk")) * mult)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--only", default="")
    ap.add_argument("--deadline", default="")
    a = ap.parse_args(argv)
    root = repo_root()
    import gh_rest as gh
    from queue_state import LABEL_QUEUED

    only = [int(x) for x in re.findall(r"\d+", a.only)]
    items = gh.issue_list(label=LABEL_QUEUED)
    bodies = {
        int(i["number"]): i.get("body", "")
        for i in items
        if not only or int(i["number"]) in only
    }
    est = estimate(root, bodies)
    est["line"] = line(est, deadline=a.deadline)
    emit(est)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
