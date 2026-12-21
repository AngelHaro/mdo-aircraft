"""`jaro doctor`: the health of this environment and of each registered project (1.5, B6).
Deterministic: 0 tokens.

  doctor.py [--fix] [--ntfy-test] [--json]

Environment: GitHub token, `jaro` alias, ntfy topic, Remote Control at start, installed plugin,
battery. Per project: Python command, Jaro version against the plugin, CI workflow, pre-push hook,
queue worktrees left behind (1.5, B3). Each check is green, amber (works, but worth fixing) or red
(the queue will fail). `--fix` repairs, after asking, what has a deterministic fix: alias, Remote
Control, hook, left-behind worktrees. The last result is kept in ~/.jaro/doctor.json, so
`jaro status` shows the traffic light without running the checks again (24 h).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    with contextlib.suppress(AttributeError, ValueError, OSError):
        _stream.reconfigure(encoding="utf-8", errors="replace")

GREEN, AMBER, RED = "green", "amber", "red"
ICON = {GREEN: "🟢", AMBER: "🟡", RED: "🔴"}
CACHE_S = 24 * 3600


def result(name: str, level: str, detail: str = "", fix: Callable[[], str] | None = None,
           fix_text: str = "") -> dict:  # fmt: skip
    return {
        "name": name,
        "level": level,
        "detail": detail,
        "fix": fix,
        "fix_text": fix_text,
    }


# ------------------------------------------------------------------ environment
def check_gh() -> dict:
    try:
        import gh_rest as gh

        return result("GitHub", GREEN, f"token de {gh.me()}")
    except Exception as exc:  # noqa: BLE001
        return result("GitHub", RED, str(exc)[:120], fix_text="gh auth login")


def check_alias() -> dict:
    import install_alias

    c = install_alias.check()
    if c["current"]:
        return result("alias jaro", GREEN)

    def fix() -> str:
        bin_dir = install_alias.copy_scripts(install_alias.jaro_home() / "bin")
        done = [install_alias.install(p, b) for p, b in install_alias.targets()]
        return f"instalado en {', '.join(map(str, done))} (scripts en {bin_dir}); abre una terminal nueva"

    level = AMBER if c["installed"] else RED
    return result(
        "alias jaro", level, "desactualizado" if c["installed"] else "no instalado", fix
    )


def check_ntfy(send_test: bool = False) -> dict:
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        return result("avisos al móvil", AMBER, "NTFY_TOPIC sin definir",
                      fix_text="define NTFY_TOPIC en el perfil de la terminal")  # fmt: skip
    if send_test:
        from notify import notify_event

        r = notify_event(Path.cwd(), "queue", None, "Prueba de jaro doctor")
        return result("avisos al móvil", GREEN if r.get("sent") else RED,
                      "prueba enviada" if r.get("sent") else str(r.get("info"))[:120])  # fmt: skip
    return result("avisos al móvil", GREEN, f"tema {topic[:4]}…")


def check_remote_control() -> dict:
    import install_alias
    from notify import remote_control_state

    st = remote_control_state()
    if st == "on":
        return result("Remote Control", GREEN)
    return result("Remote Control", AMBER, "no arranca con cada sesión",
                  lambda: install_alias.enable_remote_control(install_alias.user_settings_path()))  # fmt: skip


def check_plugin() -> dict:
    from projects import installed_plugin

    ver, _root = installed_plugin()
    return result("plugin", GREEN if ver else RED, ver or "no instalado",
                  fix_text="" if ver else "claude plugin install jaro@angel")  # fmt: skip


def check_power() -> dict:
    from power import read_battery

    b = read_battery()
    if not b:
        return result("energía", GREEN, "sin batería")
    pct = b.get("percent")
    plugged = b.get("on_ac")
    level = GREEN if plugged or (pct or 0) > 50 else AMBER
    return result(
        "energía",
        level,
        f"batería {pct} %, {'enchufado' if plugged else 'sin cargador'}",
    )


# ------------------------------------------------------------------ projects
def check_python(root: Path, cfg: dict) -> dict:
    import shlex

    cmd = cfg.get("python_cmd") or "python3"
    try:
        r = subprocess.run([*shlex.split(cmd, posix=os.name != "nt"), "-c", "print(1)"], cwd=root, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=30,
                           check=False)  # fmt: skip
        ok = r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    return result("python_cmd", GREEN if ok else RED, cmd,
                  fix_text="" if ok else "corrige python_cmd en .jaro/config.yml")  # fmt: skip


def check_version(root: Path) -> dict:
    from projects import _vt, installed_plugin, project_version

    mine, inst = project_version(root), installed_plugin()[0]
    if not mine:
        return result("versión de Jaro", RED, "sin .jaro", fix_text="/jaro:init")
    if inst and _vt(mine) < _vt(inst):
        return result("versión de Jaro", AMBER, f"{mine} < {inst}",
                      fix_text="jaro <proyecto> lo sincroniza")  # fmt: skip
    return result("versión de Jaro", GREEN, mine)


CI_BUDGET = (
    0.8  # 1.6 (T7): a job past this share of its timeout-minutes is warned about
)


def ci_budget(root: Path) -> list[str]:
    """1.6 (T7): CI jobs of the default branch's last commit that used more than 80 % of their own
    time limit (a suite that grows past it is cut, and every PR's CI with it)."""
    import ci_check
    import gh_rest as gh
    from inbox import in_project

    limits = ci_check.job_limits(root)
    if not limits:
        return []
    with in_project(root):
        sha = gh.api("GET", f"repos/{gh.repo()}/commits/main")["sha"]
        runs = ci_check.check_runs(sha)
    out = []
    for r in runs:
        lim = limits.get(r.get("name", ""))
        used = ci_check._minutes(r)
        if lim and used >= CI_BUDGET * lim:
            out.append(f"«{r['name']}» {used:.0f} de {lim:g} min")
    return out


def check_ci(root: Path) -> dict:
    wf = root / ".github" / "workflows"
    ok = wf.is_dir() and any(wf.glob("*.y*ml"))
    if not ok:
        return result("CI", AMBER, "sin workflow: la cola no espera CI")
    try:
        tight = ci_budget(root)
    except Exception:  # noqa: BLE001 - offline: the workflow is there
        tight = []
    if tight:
        return result(
            "CI", AMBER,
            "cerca de su límite de tiempo: " + ", ".join(tight)
            + " (marca `slow` los tests que repiten estudios y llévalos a un job propio, "
            "o sube su timeout-minutes)",
        )  # fmt: skip
    return result("CI", GREEN)


def check_hook(root: Path) -> dict:
    hook = root / ".git" / "hooks" / "pre-push"
    text = hook.read_text(encoding="utf-8", errors="replace") if hook.exists() else ""
    if "Jaro" in text or "AI Olympus" in text:
        return result("hook pre-push", GREEN)

    def fix() -> str:
        from sync_vendor import install_pre_push

        return install_pre_push(root)

    return result(
        "hook pre-push", AMBER, "no instalado: nada impide un push a main", fix
    )


def check_worktrees(root: Path, name: str) -> dict:
    import worktree

    left = worktree.left_behind(root, name)
    if not left:
        return result("worktree de la cola", GREEN)
    return result("worktree de la cola", AMBER, f"{left} sin cola corriendo",
                  lambda: worktree.remove(root, name, force=False).get("detail", ""))  # fmt: skip


def project_checks(name: str, root: Path) -> list[dict]:
    from jaro_lib import load_config

    try:
        cfg = load_config(root)
    except Exception:  # noqa: BLE001
        cfg = {}
    return [check_python(root, cfg), check_version(root), check_ci(root), check_hook(root),
            check_worktrees(root, name)]  # fmt: skip


def env_checks(ntfy_test: bool = False) -> list[dict]:
    return [check_gh(), check_alias(), check_ntfy(ntfy_test), check_remote_control(),
            check_plugin(), check_power()]  # fmt: skip


def worst(rows: list[dict]) -> str:
    levels = {r["level"] for r in rows}
    return RED if RED in levels else AMBER if AMBER in levels else GREEN


def render(env: list[dict], projects: dict[str, list[dict]]) -> str:
    lines = [f"{ICON[worst(env)]} Entorno"]
    lines += [f"   {ICON[r['level']]} {r['name']}" + (f": {r['detail']}" if r["detail"] else "")
              + (f" → {r['fix_text']}" if r["fix_text"] else "") for r in env]  # fmt: skip
    for name, rows in projects.items():
        lines.append(f"{ICON[worst(rows)]} {name}")
        lines += [f"   {ICON[r['level']]} {r['name']}" + (f": {r['detail']}" if r["detail"] else "")
                  + (f" → {r['fix_text']}" if r["fix_text"] else "")
                  for r in rows if r["level"] != GREEN]  # fmt: skip
    return "\n".join(lines)


def light_line() -> str:
    """For `jaro status`: the last doctor result, if under 24 h old."""
    from projects import _load

    d = _load("doctor.json")
    if not d or time.time() - d.get("time", 0) > CACHE_S:
        return ""
    parts = [f"{ICON[d['env']]} entorno"] + [
        f"{ICON[v]} {k}" for k, v in d["projects"].items()
    ]
    return "Doctor: " + " · ".join(parts)


def apply_fixes(rows: list[dict], ask: Callable[[str], str] = input) -> list[str]:
    done = []
    for r in rows:
        if (
            r["level"] != GREEN
            and r["fix"]
            and ask(f"¿Arreglo «{r['name']}» ({r['detail']})? [s/N] ").strip().lower()
            in ("s", "si", "sí", "y", "yes")
        ):
            try:
                done.append(f"{r['name']}: {r['fix']()}")
            except Exception as exc:  # noqa: BLE001
                done.append(f"{r['name']}: error {exc}")
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fix", action="store_true")
    ap.add_argument("--ntfy-test", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    from inbox import in_project
    from projects import _save, registry

    env = env_checks(a.ntfy_test)
    projects: dict[str, list[dict]] = {}
    for name, info in sorted(registry().items()):
        root = Path(info["path"])
        if not root.is_dir():
            projects[name] = [result("carpeta", RED, f"{root} no existe")]
            continue
        with in_project(root):
            projects[name] = project_checks(name, root)
    _save("doctor.json", {"time": time.time(), "env": worst(env),
                          "projects": {k: worst(v) for k, v in projects.items()}})  # fmt: skip
    if a.json:
        strip = lambda rows: [{k: v for k, v in r.items() if k != "fix"} for r in rows]
        print(json.dumps({"env": strip(env), "projects": {k: strip(v) for k, v in projects.items()}},
                         ensure_ascii=False, indent=2))  # fmt: skip
    else:
        print(render(env, projects))
    if a.fix:
        for line in apply_fixes(env + [r for rows in projects.values() for r in rows]):
            print(line)
    all_rows = env + [r for rows in projects.values() for r in rows]
    return 1 if worst(all_rows) == RED else 0


if __name__ == "__main__":
    raise SystemExit(main())
