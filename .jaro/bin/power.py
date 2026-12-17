"""Laptop battery while a queue runs (1.4, V2). Deterministic: 0 tokens.

  power.py show        the battery as Jaro reads it here ({} without a battery)

On 17/12 the laptop ran out of battery in the middle of a commonroad-planner queue (WSL) and the
queue died without a word. The daemon now reads the battery every ~2 min and warns the phone at
30 %, 20 % and 10 % while it is not charging, once each per discharge, with the minutes it
estimates the queue has left. It only warns: nothing is paused or stopped.

Readings: Windows through `GetSystemPowerStatus`; Linux through /sys/class/power_supply; WSL
through Windows (`powershell.exe`, `Win32_Battery`). No battery (a desktop) or no reading: off.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

THRESHOLDS = (30, 20, 10)
EVENT = {30: "battery-30", 20: "battery-20", 10: "battery-10"}
CHECK_EVERY_S = 120.0
SLOPE_MIN_SPAN_S = 600.0  # at least 10 min of readings before estimating from the slope
MAX_SAMPLES = 40
STATE_FILE = "battery.json"


def _windows() -> dict | None:
    import ctypes
    from ctypes import wintypes

    class SPS(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", wintypes.BYTE),
            ("BatteryFlag", wintypes.BYTE),
            ("BatteryLifePercent", wintypes.BYTE),
            ("SystemStatusFlag", wintypes.BYTE),
            ("BatteryLifeTime", wintypes.DWORD),
            ("BatteryFullLifeTime", wintypes.DWORD),
        ]

    s = SPS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
        return None
    flag = s.BatteryFlag & 0xFF
    pct = s.BatteryLifePercent & 0xFF
    if flag == 128 or pct == 255:  # no system battery / unknown
        return None
    life = s.BatteryLifeTime
    return {
        "percent": pct,
        "on_ac": (s.ACLineStatus & 0xFF) == 1,
        "minutes_left": round(life / 60) if life not in (0xFFFFFFFF, -1) else None,
    }


def _linux_sys() -> dict | None:
    base = Path("/sys/class/power_supply")
    if not base.is_dir():
        return None
    bats = [p for p in base.iterdir() if (p / "type").exists()
            and (p / "type").read_text().strip() == "Battery"]  # fmt: skip
    if not bats:
        return None
    b = bats[0]
    try:
        pct = int((b / "capacity").read_text().strip())
        status = (b / "status").read_text().strip().lower()
    except (OSError, ValueError):
        return None
    return {"percent": pct, "on_ac": status in ("charging", "full", "not charging"),
            "minutes_left": None}  # fmt: skip


PS_QUERY = (
    "Get-CimInstance Win32_Battery | Select-Object EstimatedChargeRemaining,BatteryStatus,"
    "EstimatedRunTime | ConvertTo-Json -Compress"
)


def _wsl_windows() -> dict | None:
    try:
        out = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", PS_QUERY],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=20, check=False,
        ).stdout.strip()  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_win32_battery(out)


def parse_win32_battery(text: str) -> dict | None:
    """`Win32_Battery` as JSON (one object or a list) → reading. BatteryStatus 2 = on AC;
    EstimatedRunTime 71582788 means "unknown / charging"."""
    try:
        d = json.loads(text) if text else None
    except ValueError:
        return None
    if isinstance(d, list):
        d = d[0] if d else None
    if not isinstance(d, dict) or d.get("EstimatedChargeRemaining") is None:
        return None
    run_min = d.get("EstimatedRunTime")
    return {
        "percent": int(d["EstimatedChargeRemaining"]),
        "on_ac": int(d.get("BatteryStatus") or 0) in (2, 6, 7, 8, 9),
        "minutes_left": int(run_min) if run_min and int(run_min) < 24 * 60 else None,
    }


def read_battery() -> dict | None:
    """The battery here, or None (no battery, no reading)."""
    try:
        if os.name == "nt":
            return _windows()
        r = _linux_sys()
        if r is None and os.environ.get("WSL_DISTRO_NAME"):
            r = _wsl_windows()
        return r
    except Exception:  # noqa: BLE001 - a reading never breaks the queue
        return None


def estimate_minutes(reading: dict, samples: list[list[float]]) -> int | None:
    """Minutes left: the system's own estimate when it has one, else the slope of the readings of
    the last ≥ 10 min of this discharge."""
    if reading.get("minutes_left"):
        return int(reading["minutes_left"])
    if len(samples) < 2 or samples[-1][0] - samples[0][0] < SLOPE_MIN_SPAN_S:
        return None
    (t0, p0), (t1, p1) = samples[0], samples[-1]
    rate = (p0 - p1) / ((t1 - t0) / 60)  # % per minute
    if rate <= 0:
        return None
    return int(p1 / rate)


def tick(
    state: dict, reading: dict | None, now: float | None = None
) -> tuple[dict, list[dict]]:
    """One reading → (new state, warnings to send). Pure: the caller sends and saves."""
    now = time.time() if now is None else now
    if not reading:
        return state, []
    if reading["on_ac"]:
        return {"sent": [], "samples": []}, []  # charging: re-arm everything
    samples = (state.get("samples") or []) + [[now, float(reading["percent"])]]
    samples = samples[-MAX_SAMPLES:]
    sent = list(state.get("sent") or [])
    crossed = [t for t in THRESHOLDS if reading["percent"] <= t and t not in sent]
    out = []
    if crossed:
        lowest = min(crossed)  # 35 % → 9 % in one look: one warning, the most urgent
        sent += crossed
        out.append({
            "threshold": lowest,
            "event": EVENT[lowest],
            "percent": reading["percent"],
            "minutes": estimate_minutes(reading, samples),
        })  # fmt: skip
    return {"sent": sent, "samples": samples}, out


def message(w: dict, step: str = "") -> str:
    mins = f"~{w['minutes']} min" if w.get("minutes") else "un tiempo no estimable"
    where = f" ({step})" if step else ""
    return (
        f"Batería al {w['percent']} %, sin cargar. La cola morirá en {mins}{where}. "
        "Conecta el cargador."
    )


def check(root: Path, step: str = "") -> list[dict]:
    """Read, decide and warn; the state lives in .jaro/runs/battery.json. Never raises."""
    from jaro_lib import runs_dir

    f = runs_dir(root) / STATE_FILE
    try:
        state = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        state = {}
    state, warns = tick(state, read_battery())
    try:
        f.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass
    for w in warns:
        try:
            from notify import notify_event

            notify_event(root, w["event"], None, message(w, step))
        except Exception:  # noqa: BLE001, S110
            pass
    return warns


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from jaro_lib import emit, utf8_stdio

    utf8_stdio()
    emit(read_battery() or {})
