"""Launch a queue from the phone: one Remote Control server per project (1.3, J1–J3). 0 tokens.

  jaro hub start [proyecto…]   a server per registered project (all if none named), each under a
                               supervisor that restarts it; on the phone (Claude app → Code) every
                               project shows up as «Jaro · <proyecto>»: open a session there and
                               write `/jaro:queue` (or "lanza la cola")
  jaro hub status              supervisors, servers, restarts
  jaro hub stop [proyecto…]

Why: with several projects, a queue that ends while Ángel is out could not start the next project's
queue: that needs the preflight, an interactive session in that repository. `claude remote-control`
in server mode creates sessions on demand from claude.ai/code or the app, and runs them locally.

The supervisor (`hub.py supervise --project <name>`) restarts its server when it exits (the server
mode closes after ~10 min without network) and when `claude` is updated (a server keeps running the
old executable). The sessions use the queue session's permissions: default mode with the queue
skill's tools allowed (`~/.jaro/hub/settings.json`, as `--allowedTools` cannot be passed to a
server). Each environment (Windows, WSL) runs the servers of its own projects.
Before the first `hub start`, run `claude remote-control` once by hand in each environment and
accept its one-time confirmation.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):  # 1.3 (X1)
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):
        pass

sys.path.insert(0, str(Path(__file__).resolve().parent))
import projects

RESTART_WAIT_S = 30.0
VERSION_CHECK_S = 600.0
MAX_QUICK_FAILS = (
    5  # exits within QUICK_S in a row → the supervisor gives up (e.g. not logged in)
)
QUICK_S = 60.0


def hub_dir() -> Path:
    d = projects.home() / "hub"
    d.mkdir(parents=True, exist_ok=True)
    return d


def settings_file() -> Path:
    """The permissions of a hub session: those of the queue session (`jaro`, 1.2 I2)."""
    f = hub_dir() / "settings.json"
    data = {
        "permissions": {"allow": projects.QUEUE_ALLOWED.split(",")},
        "env": {
            "JARO_QUEUE_SESSION": "1",
            "CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS": "1",
        },
    }
    f.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return f


def server_command(name: str) -> list[str]:
    exe = shutil.which("claude") or "claude"
    return [
        exe, "remote-control", "--name", f"Jaro · {name}", "--spawn", "same-dir",
        "--permission-mode", "default", "--settings", str(settings_file()),
    ]  # fmt: skip


def _claude_version() -> str:
    exe = shutil.which("claude")
    if not exe:
        return ""
    try:
        res = subprocess.run([exe, "--version"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=30, check=False)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (res.stdout or "").strip()


def _state_path(name: str) -> Path:
    return hub_dir() / f"{name}.json"


def _write_state(name: str, **kw) -> None:
    f = _state_path(name)
    try:
        cur = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cur = {}
    cur.update(kw, at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    f.write_text(json.dumps(cur, indent=2), encoding="utf-8")


def _stop_proc(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
        proc.wait(20)
    except (OSError, subprocess.TimeoutExpired):
        try:
            proc.kill()
        except OSError:
            pass


def supervise(name: str, once: bool = False) -> int:
    """Keep the project's server running (J2)."""
    info = projects.registry().get(name)
    if not info:
        print(f"hub: unknown project {name}", flush=True)
        return 1
    root = Path(info["path"])
    restarts, quick = 0, 0
    _write_state(name, supervisor=os.getpid(), restarts=0, state="starting")
    while True:
        version = _claude_version()
        started = time.time()
        proc = subprocess.Popen(
            server_command(name), cwd=root, stdin=subprocess.DEVNULL
        )
        _write_state(name, server=proc.pid, state="running", claude=version)
        print(
            json.dumps({"time": time.strftime("%H:%M:%S"), "server": proc.pid}),
            flush=True,
        )
        reason = "exited"
        while proc.poll() is None:
            try:
                proc.wait(VERSION_CHECK_S)
            except subprocess.TimeoutExpired:
                now = _claude_version()
                if now and version and now != version:
                    reason = f"claude {version} → {now}"
                    _stop_proc(proc)
        if once:
            return proc.returncode or 0
        quick = quick + 1 if time.time() - started < QUICK_S else 0
        restarts += 1
        _write_state(name, restarts=restarts, last_exit=reason, state="restarting")
        print(
            json.dumps({"time": time.strftime("%H:%M:%S"), "restart": reason}),
            flush=True,
        )
        if quick >= MAX_QUICK_FAILS:
            _write_state(
                name, state="gave up: the server keeps exiting (logged in? accepted?)"
            )
            return 1
        time.sleep(RESTART_WAIT_S)


def _alive(pid) -> bool:
    from jaro_lib import pid_alive

    return pid_alive(pid)


def start(names: list[str]) -> dict:
    from jaro_lib import py_env, spawn_detached

    reg = projects.registry()
    out = {}
    for name in names or sorted(reg):
        if name not in reg or not Path(reg[name]["path"]).is_dir():
            out[name] = "not a registered project here"
            continue
        st = _read(name)
        if st.get("supervisor") and _alive(st["supervisor"]):
            out[name] = f"already running (pid {st['supervisor']})"
            continue
        log = open(hub_dir() / f"{name}.log", "ab")  # noqa: SIM115 - handed to the child
        proc = spawn_detached(
            [sys.executable, str(Path(__file__).resolve()), "supervise", "--project", name],
            cwd=reg[name]["path"], stdout=log, stderr=log, env=py_env(),
        )  # fmt: skip
        _write_state(name, supervisor=proc.pid, state="starting")
        out[name] = f"started (pid {proc.pid})"
    return {"ok": True, "hub": out}


def _read(name: str) -> dict:
    try:
        return json.loads(_state_path(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def status() -> dict:
    rows = {}
    for f in sorted(hub_dir().glob("*.json")):
        if f.name == "settings.json":
            continue
        st = json.loads(f.read_text(encoding="utf-8"))
        st["supervisor_alive"] = bool(st.get("supervisor") and _alive(st["supervisor"]))
        st["server_alive"] = bool(st.get("server") and _alive(st["server"]))
        rows[f.stem] = st
    return {"ok": True, "hub": rows}


def _kill_tree(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False
        )
        return
    try:
        os.killpg(
            os.getpgid(pid), signal.SIGTERM
        )  # the supervisor leads its own session
    except (OSError, ProcessLookupError):
        pass


def stop(names: list[str]) -> dict:
    out = {}
    for name in names or [
        f.stem for f in hub_dir().glob("*.json") if f.name != "settings.json"
    ]:
        st = _read(name)
        pid = st.get("supervisor")
        if pid and _alive(pid):
            _kill_tree(int(pid))
            out[name] = "stopped"
        else:
            out[name] = "not running"
        _write_state(name, state="stopped")
    return {"ok": True, "hub": out}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd, rest = (argv[0], argv[1:]) if argv else ("status", [])
    if cmd == "supervise":
        name = rest[rest.index("--project") + 1] if "--project" in rest else ""
        return supervise(name)
    res = {"start": start, "stop": stop}.get(cmd, lambda _n: status())(rest)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
