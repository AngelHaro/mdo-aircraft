"""Jaro projects of this environment, and the `jaro` command across them (1.1, B). 0 tokens.

  projects.py list                         the registered projects (~/.jaro/projects.json)
  projects.py add --path P [--name N]      register a repository (/jaro:init and /jaro:sync do it)
  projects.py remove --name N
  projects.py status                       per project: queued, in progress, blocked, open PRs,
                                           whether its queue is running (GitHub REST, no model)
  projects.py launch [args...]             what the `jaro` shell command runs:
      jaro                    the queue of the repository you are in (as before)
      jaro <texto>            idem, with the text for the queue ("solo el 12", "cloud", …)
      jaro <proyecto> [texto] the queue of that project, from any folder
      jaro <p1> <p2> …        one after the other: the preflight of each project first, with
                              Ángel present; then the queues run in that order
      jaro <p1> <p2> --parallel  the same preflights, then the queues at once (1.2)
      jaro <p2> --after <p1>  the preflight of p2 now; its queue starts when p1's ends (1.3)
      jaro hub start|status|stop  one Remote Control server per project, to launch from the
                              phone (1.3, hub.py)
      jaro status             projects.py status
      jaro inbox [proyecto]   what needs Ángel now, every project (1.5, inbox.py)
      jaro merge <PR> [proyecto]   merge a chain of stacked PRs in order (1.5, merge_chain.py)
      jaro redo <N> "<nota>" [proyecto]   redo a step with a note (1.5, redo.py)
      jaro doctor [--fix]     health of this environment and of each project (1.5, doctor.py)
      jaro help [command]     the manual of these commands (1.6, manual.py)

The registry and the chain live in ~/.jaro/ (JARO_HOME overrides it), outside every repository.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

# 1.3 (X1): UTF-8 output on every console and redirect (Windows writes cp1252 otherwise).
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):
        pass


def home() -> Path:
    d = Path(os.environ.get("JARO_HOME") or Path.home() / ".jaro")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load(name: str) -> dict:
    try:
        return json.loads((home() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(name: str, data: dict) -> None:
    (home() / name).write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def registry() -> dict:
    return _load("projects.json").get("projects", {})


def add(path: Path, name: str = "") -> dict:
    path = Path(path).resolve()
    name = name or path.name
    reg = registry()
    for other, info in list(reg.items()):
        if Path(info["path"]) == path and other != name:
            del reg[other]  # one name per repository
    reg[name] = {"path": str(path)}
    _save("projects.json", {"projects": reg})
    return {"ok": True, "name": name, "path": str(path)}


def remove(name: str) -> dict:
    reg = registry()
    found = reg.pop(name, None)
    _save("projects.json", {"projects": reg})
    return {"ok": bool(found), "removed": name if found else None}


def _repo_slug(path: Path) -> str:
    url = subprocess.run(
        ["git", "-C", str(path), "remote", "get-url", "origin"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    ).stdout.strip()  # fmt: skip
    url = url.removesuffix(".git")
    for sep in ("github.com/", "github.com:"):
        if sep in url:
            return url.split(sep, 1)[1]
    return ""


def _queue_running(path: Path) -> bool:
    pid_f = path / ".jaro" / "runs" / "daemon.pid"
    if not pid_f.exists():
        return False
    try:
        pid = int(pid_f.read_text(encoding="utf-8").strip())
    except ValueError:
        return False
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from jaro_step import _alive

    return _alive(pid)


def _count(slug: str, label: str) -> int:
    import gh_rest as gh

    items = (
        gh.api("GET", f"repos/{slug}/issues?state=open&labels={label}&per_page=100")
        or []
    )
    return sum(1 for i in items if "pull_request" not in i)


def status() -> dict:
    rows = []
    installed = installed_plugin()[0]
    for name, info in sorted(registry().items()):
        path = Path(info["path"])
        row = {"project": name, "path": str(path), "exists": path.is_dir()}
        if path.is_dir():
            row["queue_running"] = _queue_running(path)
            try:  # 1.5 (B3): a queue worktree left behind
                import worktree

                left = worktree.left_behind(path, name)
                if left:
                    row["worktree_left"] = f"{left}: jaro doctor --fix lo borra"
            except Exception:  # noqa: BLE001, S110
                pass
            # 1.3 (K3): a project behind the installed plugin (mdo-aircraft stayed on 1.1.1 after
            # the 1.2 release and its 1.1.1 daemon kept failing on Windows).
            row["jaro"] = project_version(path)
            if installed and row["jaro"] and _vt(row["jaro"]) < _vt(installed):
                row["behind"] = (
                    f"{row['jaro']} < {installed}: `jaro {name}` lo sincroniza"
                )
            slug = _repo_slug(path)
            try:
                if slug:
                    import gh_rest as gh

                    row["queued"] = _count(slug, "queued")
                    row["in_progress"] = _count(slug, "in-progress")
                    row["blocked"] = _count(slug, "blocked-jaro")
                    row["open_prs"] = len(
                        gh.api("GET", f"repos/{slug}/pulls?state=open&per_page=100")
                        or []
                    )
            except Exception as exc:  # noqa: BLE001 - one row's error never hides the others
                row["error"] = str(exc)[:120]
            try:
                q = json.loads(
                    (path / ".jaro/runs/queue.json").read_text(encoding="utf-8")
                )
                row["last_event"] = (q.get("log") or [{}])[-1].get("text", "")
                cur = q.get("current") or {}
                if cur and not q.get("ended") and not row.get("queue_running"):
                    # 1.2 (F2): `jaro <project>` (or daemon start) resumes it
                    row["interrupted"] = (
                        f"#{cur.get('issue')} a medias ({cur.get('phase')})"
                    )
            except (OSError, ValueError):
                pass
        rows.append(row)
    return {"ok": True, "projects": rows}


# --------------------------------------------------------------------------- versions (1.3)
def _vt(v: str) -> tuple:
    return tuple(
        int("".join(c for c in p if c.isdigit()) or 0) for p in (v or "0").split(".")
    )


def plugin_version(plugin_root: Path) -> str:
    try:
        data = json.loads(
            (plugin_root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return ""
    return data.get("version", "") if data.get("name", "jaro") == "jaro" else ""


def installed_plugin() -> tuple[str, Path | None]:
    """The newest installed copy of the Jaro plugin (Claude Code's plugin folder)."""
    base = Path(
        os.environ.get("JARO_PLUGINS_DIR") or Path.home() / ".claude" / "plugins"
    )
    best: tuple[str, Path | None] = ("", None)
    if not base.is_dir():
        return best
    for script in base.glob("**/scripts/projects.py"):
        root = script.parent.parent
        ver = plugin_version(root)
        if ver and _vt(ver) > _vt(best[0]):
            best = (ver, root)
    return best


def refresh_launcher(argv: list[str]) -> int | None:
    """1.3 (K1): the `jaro` command runs ~/.jaro/bin/projects.py, which only a sync used to
    refresh: the first `jaro` after a release ran the old launcher (WSL, 15/12: the 1.1 queue
    session in don't-ask mode after the 1.2 merge). If the installed plugin is newer, copy its
    scripts here and run the new launcher. None = nothing to do (go on in this process)."""
    here = Path(__file__).resolve().parent
    if here != (home() / "bin").resolve() or os.environ.get("JARO_REFRESHED"):
        return None
    ver, plugin = installed_plugin()
    mine = (
        (here / "VERSION").read_text(encoding="utf-8").strip()
        if (here / "VERSION").exists()
        else "0"
    )
    if not plugin or _vt(ver) <= _vt(mine):
        return None
    import shutil

    for f in (plugin / "scripts").glob("*.py"):
        shutil.copy2(f, here / f.name)
    (here / "VERSION").write_text(ver, encoding="utf-8")
    print(f"jaro: lanzador actualizado {mine} → {ver}")
    env = {**os.environ, "JARO_REFRESHED": "1"}
    return subprocess.call([sys.executable, str(here / "projects.py"), *argv], env=env)


def project_version(path: Path) -> str:
    f = path / ".jaro" / "plugin-version"
    return f.read_text(encoding="utf-8").strip() if f.exists() else ""


# --------------------------------------------------------------------------- launching
def _claude_env(root: Path) -> dict:
    env = dict(os.environ)
    env.update(
        JARO_QUEUE_SESSION="1",
        CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS="1",
        CLAUDE_REMOTE_CONTROL_SESSION_NAME_PREFIX=f"jaro-{root.name}",
    )
    return env


# Tools the queue session uses: the skill's scripts (Bash), reading specs and answers, the
# spec-reviewer (Agent) and the questions to Ángel.
QUEUE_ALLOWED = "AskUserQuestion,Bash,Read,Grep,Glob,Edit,Write,Agent,TaskCreate,TaskUpdate,TodoWrite"
LEAN_FLAGS = [
    "--strict-mcp-config"
]  # no MCP servers: none of their tools is needed here


def name_of(root: Path) -> str:
    """The registered name of a repository (its folder name if not registered)."""
    root = root.resolve()
    return next(
        (k for k, v in registry().items() if Path(v["path"]).resolve() == root),
        root.name,
    )


def work_root(root: Path) -> Path:
    """1.5 (B3): where the queue runs: its worktree when the project enables it, else the repo."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import worktree
        from jaro_lib import load_config

        cfg = load_config(root)
        if not worktree.enabled(cfg):
            return root
        res = worktree.ensure(root, name_of(root), cfg)
    except Exception as exc:  # noqa: BLE001 - the queue still runs, in the repository
        print(f"jaro: worktree no disponible ({exc}); la cola corre en {root}")
        return root
    if not res.get("ok"):
        print(
            f"jaro: worktree no disponible ({res.get('error')}); la cola corre en {root}"
        )
        return root
    return Path(res["path"])


def prelaunch(root: Path, quiet: bool = False) -> list[str]:
    """1.6 (X1–X4): what `jaro` does by itself before the queue session, so Ángel does not have to
    remember it. Each part is best effort and silent when there is nothing to say:
    - the hub (Remote Control servers) of this environment, once it was started here once;
    - what waits for him in this project (`jaro inbox`), shown before the preflight;
    - the doctor's red lines (only red);
    - housekeeping: PRs stacked on a merged branch back to `main`, queue labels of steps closed
      with their PR merged, and a queue worktree left behind when nothing would be lost."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    if os.environ.get("JARO_NO_PRELAUNCH"):
        return []
    name = name_of(root)
    out: list[str] = []

    def part(fn):
        try:
            fn()
        except Exception:  # noqa: BLE001, S110 - never stops the launch
            pass

    def hub_part():
        import hub

        if not any(f.name != "settings.json" for f in hub.hub_dir().glob("*.json")):
            return  # never started here: the one-time Remote Control acceptance comes first
        res = hub.start([])["hub"]
        started = [k for k, v in res.items() if str(v).startswith("started")]
        if started:
            out.append("Hub: control remoto en marcha para " + ", ".join(started))

    def inbox_part():
        import inbox

        items = [{**i, "project": name} for i in inbox.collect(name, root)]
        if items:
            out.append("Te espera:\n" + inbox.render(items))

    def doctor_part():
        import doctor

        red = [r for r in doctor.env_checks() + doctor.project_checks(name, root)
               if r["level"] == doctor.RED]  # fmt: skip
        out.extend(f"Doctor: {r['name']}: {r['detail']}" for r in red)

    def cleanup_part():
        import inbox
        import queue_state
        import worktree

        with inbox.in_project(root):
            moved = queue_state.retarget(root).get("retargeted") or []
            queue_state.closed_queued(root)  # cleans the labels of steps merged by hand
        if moved:
            out.append(
                "PRs movidos a main tras un merge: " + ", ".join(f"#{n}" for n in moved)
            )
        if worktree.left_behind(root, name):
            worktree.remove(root, name, force=False)

    for fn in (hub_part, cleanup_part, doctor_part, inbox_part):
        part(fn)
    if not quiet:
        for line in out:
            print(f"jaro: {line}")
    return out


def _queue_session(root: Path, text: str) -> int:
    """The interactive queue session (Sonnet) in `root`.
    1.2 (I2): no longer in don't-ask mode, which denies AskUserQuestion even with an allow rule
    (Ángel saw "Permission to use AskUserQuestion has been denied" and got the preflight questions
    as plain text). Ángel is present during this session (it ends once the daemon starts), so it
    runs in the default mode with the skill's tools allowed: those run without a prompt, anything
    else asks him. The session starts lean (no MCP servers), like the builder: its first turn
    carried 49.6k of context (H6)."""
    cmd = [
        "claude",
        "--model",
        "sonnet",
        "--permission-mode",
        "default",
        "--allowedTools",
        QUEUE_ALLOWED,
        *LEAN_FLAGS,
        f"/jaro:queue {text}".strip(),
    ]
    prelaunch(root)
    root = work_root(root)
    return subprocess.call(cmd, cwd=root, env=_claude_env(root))


def _git_root() -> Path | None:
    out = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return (
        Path(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip() else None
    )


def plan(args: list[str]) -> dict:
    """What `jaro <args>` means: {'mode': 'status'|'here'|'one'|'chain'|'parallel', ...}.
    1.2: `--parallel` anywhere runs the named projects' queues at the same time after every
    preflight; without it they run one after the other."""
    reg = registry()
    if args[:1] == ["status"]:
        return {"mode": "status"}
    if args[:1] in (["inbox"], ["merge"], ["redo"], ["doctor"]):  # 1.5 (B2, B6, B7)
        rest = args[1:]
        proj = next((a for a in rest if a in reg), "")
        return {
            "mode": "tool",
            "tool": args[0],
            "args": [a for a in rest if a != proj] if args[0] != "inbox" else rest,
            "path": reg[proj]["path"] if proj else "",
        }
    if args[:1] == ["hub"]:
        return {"mode": "hub", "args": args[1:]}
    if args[:1] in (["help"], ["--help"], ["-h"]):  # 1.6 (M1)
        return {"mode": "help", "args": args[1:]}
    after = ""
    if "--after" in args:  # 1.3 (J4): `jaro b --after a`
        i = args.index("--after")
        after = args[i + 1] if i + 1 < len(args) else ""
        args = args[:i] + args[i + 2 :]
        if after not in reg:
            return {
                "mode": "error",
                "error": f"--after: {after or '?'} is not a registered project",
            }
    parallel = "--parallel" in args
    args = [a for a in args if a != "--parallel"]
    names = []
    for a in args:
        if a in reg and a not in names:
            names.append(a)
        else:
            break
    rest = " ".join(args[len(names) :])
    if not names:
        return {"mode": "here", "text": " ".join(args)}
    if len(names) == 1:
        return {
            "mode": "after" if after else "one",
            "project": names[0],
            "path": reg[names[0]]["path"],
            "text": rest,
            **({"after": after, "after_path": reg[after]["path"]} if after else {}),
        }
    return {
        "mode": "parallel" if parallel else "chain",
        "projects": [{"name": n, "path": reg[n]["path"]} for n in names],
        "text": rest,
    }


def _python_for(root: Path) -> str:
    try:
        import re

        cfg = (root / ".jaro" / "config.yml").read_text(encoding="utf-8")
        m = re.search(r"(?m)^python_cmd:\s*['\"]?([^'\"\n#]+)", cfg)
        if m:
            return m.group(1).strip()
    except OSError:
        pass
    return sys.executable


def start_daemon(root: Path) -> dict:
    """Start the queue process of a project whose run was prepared by its preflight."""
    root = work_root(root)
    out = subprocess.run(
        [_python_for(root), str(root / ".jaro" / "bin" / "jaro_queue.py"), "daemon", "start"],
        cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )  # fmt: skip
    try:
        return json.loads(out.stdout or "{}")
    except ValueError:
        return {"ok": False, "error": (out.stderr or out.stdout)[-300:]}


def chain_advance(root: Path) -> dict:
    """Called by a project's queue process when its run ends: start the next project's queue."""
    chain = _load("chain.json")
    order = chain.get("order") or []
    root = Path(root).resolve()
    idx = next(
        (i for i, p in enumerate(order) if Path(p["path"]).resolve() == root), None
    )
    if idx is None:
        return {}
    if idx + 1 >= len(order):
        (home() / "chain.json").unlink(missing_ok=True)
        return {"chain": "done"}
    nxt = order[idx + 1]
    chain["current"] = idx + 1
    _save("chain.json", chain)
    return {"chain": nxt["name"], **start_daemon(Path(nxt["path"]))}


def queue_alive(path: Path) -> bool:
    """The project's queue process is running (pid here, or a fresh heartbeat from the other
    environment, 1.3)."""
    if _queue_running(path):
        return True
    try:
        hb = json.loads(
            (path / ".jaro/runs/daemon.heartbeat").read_text(encoding="utf-8")
        )
        import time

        return time.time() - float(hb.get("time", 0)) < 120
    except (OSError, ValueError, TypeError):
        return False


def after(p: dict) -> int:
    """1.3 (J4): `jaro b --after a`: the preflight of b now, with Ángel present; b's queue starts
    by itself when a's queue ends (through the chain a's queue process already follows), or now
    if a's queue is not running."""
    code = _queue_session(Path(p["path"]), f"preflight-only {p['text']}".strip())
    if code != 0:
        print(f"jaro: el preflight de {p['project']} terminó con código {code}")
        return code
    if not queue_alive(Path(p["after_path"])):
        res = start_daemon(Path(p["path"]))
        print(
            f"jaro: la cola de {p['after']} no está en marcha; arranco {p['project']}: {json.dumps(res)}"
        )
        return 0 if res.get("ok") else 1
    chain = _load("chain.json")
    order = chain.get("order") or []
    names = [x["name"] for x in order]
    entry = {"name": p["project"], "path": p["path"]}
    if p["after"] in names:
        order.insert(names.index(p["after"]) + 1, entry)
    else:
        order = [{"name": p["after"], "path": p["after_path"]}, entry]
        chain["current"] = 0
    chain["order"] = order
    _save("chain.json", chain)
    print(f"jaro: {p['project']} arrancará cuando termine la cola de {p['after']}")
    return 0


def launch(args: list[str]) -> int:
    p = plan(args)
    if p["mode"] == "status":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            from doctor import light_line

            line = light_line()
            if line:
                print(line)
        except Exception:  # noqa: BLE001, S110 - the status itself still prints
            pass
        print(json.dumps(status(), indent=2, ensure_ascii=False))
        return 0
    if p["mode"] == "tool":
        return run_tool(p)
    if p["mode"] == "hub":
        import hub

        return hub.main(p["args"] or ["status"])
    if p["mode"] == "help":
        import manual

        return manual.main(p["args"])
    if p["mode"] == "error":
        print(f"jaro: {p['error']}")
        return 1
    if p["mode"] == "after":
        return after(p)
    if p["mode"] == "here":
        root = _git_root()
        if not root:
            print(
                "jaro: run it inside a repository, or name a project (jaro status lists them)"
            )
            return 1
        return _queue_session(root, p["text"])
    if p["mode"] == "one":
        return _queue_session(Path(p["path"]), p["text"])
    # chain: every preflight first, with Ángel present; then the queues one after the other
    for proj in p["projects"]:
        print(f"jaro: preflight de {proj['name']}")
        code = _queue_session(Path(proj["path"]), f"preflight-only {p['text']}".strip())
        if code != 0:
            print(
                f"jaro: el preflight de {proj['name']} terminó con código {code}; paro la cadena"
            )
            return code
    if p["mode"] == "parallel":
        # 1.2 (F3): with the Max plan, the queues run at the same time (one daemon per repository,
        # each pauses and resumes by itself at the usage limit).
        results = {x["name"]: start_daemon(Path(x["path"])) for x in p["projects"]}
        print(f"jaro: colas en paralelo: {json.dumps(results, ensure_ascii=False)}")
        return 0 if all(r.get("ok") for r in results.values()) else 1
    _save("chain.json", {"order": p["projects"], "current": 0})
    first = p["projects"][0]
    res = start_daemon(Path(first["path"]))
    names = " → ".join(x["name"] for x in p["projects"])
    print(f"jaro: cola en cadena {names}; arranca {first['name']}: {json.dumps(res)}")
    return 0 if res.get("ok") else 1


def run_tool(p: dict) -> int:
    """`jaro inbox|merge|redo|doctor`: Ángel's commands, in this repository or the one named."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    if p["tool"] in ("merge", "redo"):
        root = Path(p["path"]) if p["path"] else _git_root()
        if not root:
            print("jaro: ejecútalo dentro del repositorio o nombra el proyecto")
            return 1
        os.environ["CLAUDE_PROJECT_DIR"] = str(root)
    import importlib

    module = {
        "inbox": "inbox",
        "merge": "merge_chain",
        "redo": "redo",
        "doctor": "doctor",
    }
    return importlib.import_module(module[p["tool"]]).main(p["args"])


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    refreshed = refresh_launcher(argv)
    if refreshed is not None:
        return refreshed
    if argv[:1] == ["launch"]:
        return launch(argv[1:])
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    a_ = sub.add_parser("add")
    a_.add_argument("--path", default=".")
    a_.add_argument("--name", default="")
    r_ = sub.add_parser("remove")
    r_.add_argument("--name", required=True)
    sub.add_parser("status")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        res = {"ok": True, "projects": registry()}
    elif a.cmd == "add":
        res = add(Path(a.path), a.name)
    elif a.cmd == "remove":
        res = remove(a.name)
    else:
        res = status()
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
