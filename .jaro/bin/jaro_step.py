"""Run one step with the builder: a single headless Claude Code session. Deterministic: 0 tokens.

  jaro_step.py start  --issue N [--base B]     branch + spec (queue_state start), solo-mode sync
                                               commits, builder task and settings, then the builder
                                               launched detached; returns at once
  jaro_step.py wait   --issue N [--max 540]    blocks up to --max s (under the 10-min limit of a Bash
                                               call): {state: running|finished, elapsed_s,
                                               last_commit, progress}
  jaro_step.py result --issue N                {status: pr_opened|blocked|paused|waiting-long-run|
                                               error, ...}: the builder's result.json, or an error
                                               with the tail of its output if it died without one
  jaro_step.py resume --issue N [--message M]  relaunch the builder on its own session (--resume),
                                               after a long run it handed off (plan B) or a crash
  jaro_step.py stop   --issue N                kill the builder (only when it does not answer;
                                               the normal way is `control.py set --stop now`)

Files in .jaro/runs/N/: builder-task.md (the data part of the prompt), builder-prompt.md (the message
fed on stdin: the task; with builder.rules_in_system_prompt false, rules + task), builder-settings.json, builder.json (the session's JSON output), builder.err,
builder.pid, builder.exit, step.json (spec path, base, started_at, session ids) and result.json
(written by the builder at the end).
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from jaro_lib import emit, load_config, repo_root, run, runs_dir

PLUGIN_HOME = (
    Path(__file__).resolve().parent.parent
)  # plugin root, or .jaro/ when vendored
BUILDER_PROMPT = PLUGIN_HOME / "prompts" / "builder.md"
STATUSES = (
    "pr_opened",
    "blocked",
    "paused",
    "waiting-long-run",
    "plan-step-done",
    "error",
)
# Runs the builder with its prompt on stdin and writes its exit code when it ends, so `wait`
# needs no process handle (same technique as long_run.py; no shell, so it works on Windows).
WRAPPER = (
    "import subprocess, sys\n"
    "exit_f, prompt_f, out_f, err_f = sys.argv[1:5]\n"
    "with open(prompt_f, 'rb') as i, open(out_f, 'wb') as o, open(err_f, 'wb') as e:\n"
    "    try:\n"
    "        code = subprocess.call(sys.argv[5:], stdin=i, stdout=o, stderr=e)\n"
    "    except OSError as exc:\n"
    "        e.write(f'jaro_step: cannot start the builder: {exc}'.encode())\n"
    "        code = 127\n"
    "open(exit_f, 'w').write(str(code))\n"
)


def run_dir(root: Path, issue: int) -> Path:
    d = runs_dir(root) / str(issue)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_json(p: Path, data: dict) -> None:
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def claude_exe() -> str | None:
    """`claude` on PATH (claude.cmd / claude.exe on Windows)."""
    return shutil.which("claude")


# The builder needs only these built-in tools; no skills, no MCP servers: a smaller system prompt
# that every one of its turns re-reads.
BUILDER_TOOLS = ("Bash", "Read", "Edit", "Write", "Glob", "Grep", "Agent", "TodoWrite")


def cache_ttl(cfg: dict, spec_text: str = "") -> str:
    """builder.cache_ttl: "5m" by default (also for "auto", its 1.0.3 value) or "1h".

    1.0.4: always 5 minutes. A 1-hour cache costs x2 instead of x1.25 on every cache write of the
    session (commonroad-planner #94: ~116k units for 4 min of long runs), while `long_run.py wait`
    now returns every 4 minutes, so the 5-minute cache never expires during a wait; each extra
    wake-up costs one cached turn (~10k)."""
    ttl = str((cfg.get("builder") or {}).get("cache_ttl") or "5m")
    return "1h" if ttl == "1h" else "5m"


def builder_settings(cfg: dict, spec_text: str = "") -> dict:
    """Settings layered on top of the project's for the builder session only."""
    tpl = (
        json.loads(
            (PLUGIN_HOME / "templates" / "claude-settings.json").read_text(
                encoding="utf-8"
            )
        )
        if (PLUGIN_HOME / "templates" / "claude-settings.json").exists()
        else {}
    )
    out: dict = {
        "permissions": tpl.get("permissions")
        or {"allow": ["Bash", "Read", "Edit", "Write", "Glob", "Grep", "Agent"]}
    }
    # 1.0.5: no built-in git instructions and no git status snapshot in the builder's system prompt:
    # the snapshot (branch, recent commits) changes every step and would break the cached prefix
    # that every builder shares. The builder commits and opens PRs through scripts and gets its
    # branch in the task. Before, it only lacked them when the queue had been started by `jaro`.
    out["includeGitInstructions"] = False
    env: dict = {"CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS": "1"}
    import ci_check

    if ci_check.settings(cfg)["wait"]:
        env["JARO_DEFER_PR_NOTIFY"] = (
            "1"  # the queue notifies the PR once its CI is known
        )
    ttl = cache_ttl(cfg, spec_text)
    if ttl:
        # Main-conversation cache TTL of the builder session (the variable wins over the setting).
        out["promptCacheTtl"] = ttl
        env["CLAUDE_CODE_PROMPT_CACHE_TTL"] = ttl
    py = cfg.get("python_cmd") or ""
    if py:
        env["JARO_PYTHON"] = py
    if env:
        out["env"] = env
    return out


def rules_in_system_prompt(cfg: dict) -> bool:
    """builder.rules_in_system_prompt (true): builder.md goes to the system prompt.

    1.0.5: in commonroad-planner #14–#16 the first turn of each builder found only 0/36/46 % of
    its prompt in the cache. The prompt was one user message (AGENTS.md as context, builder.md,
    then the step's data) whose only cache breakpoint is at its end, after the data that changes
    every step, so only the tools and Claude Code's system prompt were reused. In the system prompt
    the rules are part of the prefix every builder shares."""
    return bool((cfg.get("builder") or {}).get("rules_in_system_prompt", True))


def builder_command(exe: str, cfg: dict, settings: Path, resume: str = "") -> list[str]:
    b = cfg.get("builder") or {}
    cmd = [exe, "-p", "--model", b.get("model") or "opus"]
    if rules_in_system_prompt(cfg):
        cmd += ["--append-system-prompt-file", str(BUILDER_PROMPT)]
    if b.get("effort"):
        cmd += ["--effort", str(b["effort"])]
    cmd += [
        "--output-format", "json",
        "--permission-mode", "dontAsk",
        "--settings", str(settings),
    ]  # fmt: skip
    if b.get("lean_context", True):
        cmd += [
            "--disable-slash-commands",
            "--strict-mcp-config",
            "--tools",
            *BUILDER_TOOLS,
        ]
    if resume:
        cmd += ["--resume", resume]
    return cmd


def _alive(pid) -> bool:
    """Whether the process still exists (1.2: `jaro_lib.pid_alive`, no `tasklist` text)."""
    from jaro_lib import pid_alive

    return pid_alive(pid)


def prefix_hash(root: Path, cmd: list[str]) -> str:
    """1.4 (C2): a hash of what forms the cached prefix of a builder session: the command line
    (model, tools, flags), the appended system prompt and settings files it names, and the
    repository's rule files. Two sessions with different hashes cannot share the cache; with the
    same hash and a cold first turn, the cause is elsewhere (TTL, the API)."""
    import hashlib

    h = hashlib.sha256()
    names = [c for c in cmd[1:] if c != "--resume"]
    resume = cmd[cmd.index("--resume") + 1] if "--resume" in cmd else None
    for c in names:
        if c == resume:
            continue
        h.update(c.encode("utf-8", "replace"))
        f = Path(c)
        if len(c) < 400 and f.suffix in (".md", ".json") and f.is_file():
            h.update(f.read_bytes())
    for rel in ("CLAUDE.md", "AGENTS.md", ".jaro/conventions.md"):
        f = root / rel
        if f.is_file():
            h.update(f.read_bytes())
    return h.hexdigest()[:12]


def launch(root: Path, issue: int, cmd: list[str], prompt: Path) -> int:
    d = run_dir(root, issue)
    try:
        step = _read_json(d / "step.json")
        step.setdefault("prefixes", []).append(prefix_hash(root, cmd))
        _write_json(d / "step.json", step)
    except Exception:  # noqa: BLE001, S110 - a diagnostic never stops the builder
        pass
    exit_f = d / "builder.exit"
    exit_f.unlink(missing_ok=True)
    (d / "result.json").unlink(missing_ok=True)
    files = [str(exit_f), str(prompt), str(d / "builder.json"), str(d / "builder.err")]
    from jaro_lib import spawn_detached

    proc = spawn_detached([sys.executable, "-c", WRAPPER, *files, *cmd], cwd=root)
    (d / "builder.pid").write_text(str(proc.pid), encoding="utf-8")
    return proc.pid


def _quiet(fn, *args) -> dict:
    """Call a script's main-like function and parse its printed JSON."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            fn(*args)
        except SystemExit:
            pass
    try:
        return json.loads(buf.getvalue() or "{}")
    except json.JSONDecodeError:
        return {"raw": buf.getvalue()[-500:]}


def solo_sync_commits(root: Path, cfg: dict) -> dict:
    """Solo mode: a newer plugin version, a refreshed rules hash and the STRATEGY rows of merged
    steps are committed on the step branch before the builder starts, so they never mix with the
    step's own commits."""
    if cfg.get("mode") == "team":
        return {}
    import self_update

    out = {"self_update": _quiet(self_update.main, ["apply", "--commit"])}
    import rules_hash

    old = sys.argv
    sys.argv = ["rules_hash.py", "commit"]
    try:
        out["rules_hash"] = _quiet(rules_hash.main)
    finally:
        sys.argv = old
    out["strategy"] = strategy_commit(root, cfg)
    return out


def strategy_commit(root: Path, cfg: dict) -> list[int]:
    """Mark the merged steps done in STRATEGY.md in one chore commit on the new branch."""
    from session_log import mark_merged_done

    try:
        updated = mark_merged_done(root, cfg)
    except Exception:  # noqa: BLE001 - bookkeeping never stops a step
        updated = []
    try:  # 1.4 (Y5): Status and Blocked by of every row, derived from GitHub
        import strategy_sync

        updated = sorted(set(updated) | set(strategy_sync.sync(root)["changed"]))
    except Exception:  # noqa: BLE001, S110
        pass
    if updated:
        run(["git", "add", "STRATEGY.md"], cwd=root)
        refs = ", ".join(f"#{n}" for n in updated)
        run(
            [
                "git",
                "commit",
                "-q",
                "-m",
                f"chore: sync STRATEGY status ({refs})",
            ],
            cwd=root,
        )
    return updated


def start(
    root: Path,
    cfg: dict,
    issue: int,
    base: str,
    inherit_red: int = 0,
    queue_prev: int = 0,
) -> dict:
    exe = claude_exe()
    if not exe:
        return {
            "ok": False,
            "status": "error",
            "error": "the `claude` CLI is not on PATH: in a cloud session use the jaro:build skill",
        }
    if not BUILDER_PROMPT.exists():
        return {"ok": False, "status": "error", "error": f"missing {BUILDER_PROMPT}"}
    import queue_state

    extra = {"queue_prev": queue_prev} if queue_prev else {}
    started = (
        queue_state.start(root, cfg, issue, base, inherit_red, **extra)
        if inherit_red
        else queue_state.start(root, cfg, issue, base, **extra)
    )
    if not started.get("ok"):
        return {**started, "ok": False}
    res = started.get("resume") or {}
    # 1.6 (R-e): Jaro's own commits (a sync, the rules hash, STRATEGY) only go on a step branch
    # before its first commit; a resumed step keeps only its own (a mid-step sync landed between
    # P1 and P2 of a step resumed after a block). The next new step carries them.
    sync = (
        {}
        if res.get("done_steps") or res.get("blocked_before")
        else solo_sync_commits(root, cfg)
    )
    launched = _launch_fresh(root, cfg, issue, started.get("spec"))
    if not launched.get("ok"):
        return launched
    d = run_dir(root, issue)
    old = _read_json(d / "step.json")
    resumed = old.get("issue") == issue and bool(old.get("started_at"))
    step = {
        "issue": issue,
        "spec": started.get("spec"),
        "base": started.get("base"),
        "branch": started.get("branch"),
        # 1.1 (A5): a resumed step keeps its first start and every earlier session, so its
        # metrics cover the whole step (#19 in commonroad-planner lost P1–P3 from them).
        "started_at": old.get("started_at") if resumed else started.get("started_at"),
        "launched": time.time(),
        "sessions": old.get("sessions", []) if resumed else [],
        "pauses": old.get("pauses", []) if resumed else [],
        "prefixes": old.get("prefixes", [])
        if resumed
        else old.get("prefixes", [])[-1:],
    }
    _write_json(d / "step.json", step)
    return {
        "ok": True,
        "status": "running",
        "issue": issue,
        "pid": launched["pid"],
        "branch": started.get("branch"),
        "base": started.get("base"),
        "started_at": step["started_at"],
        "resumed": bool((started.get("resume") or {}).get("done_steps")),
        **({"sync": sync} if any(v for v in sync.values()) else {}),
    }


def _launch_fresh(
    root: Path, cfg: dict, issue: int, spec_rel: str | None, note: str = ""
) -> dict:
    """A new builder session for the started step (current.json): its task, settings and the
    detached launch. `note` is appended to the task (the hand-off of 1.1 E1, or why it restarts)."""
    import queue_state

    task = queue_state.builder_task(root, cfg, issue)
    if not task.get("ok"):
        return {"ok": False, "status": "error", "error": task.get("error")}
    if note:
        task["task"] = task["task"].rstrip() + "\n\n" + note.strip() + "\n"
    d = run_dir(root, issue)
    (d / "builder-task.md").write_text(task["task"], encoding="utf-8")
    prompt = d / "builder-prompt.md"
    if rules_in_system_prompt(cfg):
        # 1.0.5: the rules go to the system prompt (--append-system-prompt-file), the message is
        # only the step's data. The marker line keeps the metrics' fallback attribution.
        prompt.write_text("# TASK builder\n\n" + task["task"], encoding="utf-8")
    else:
        prompt.write_text(
            BUILDER_PROMPT.read_text(encoding="utf-8").rstrip()
            + "\n\n---\n\n"
            + task["task"],
            encoding="utf-8",
        )
    settings = d / "builder-settings.json"
    spec_path = root / (spec_rel or "")
    spec_text = (
        spec_path.read_text(encoding="utf-8", errors="replace")
        if spec_path.is_file()
        else ""
    )
    _write_json(settings, builder_settings(cfg, spec_text))
    exe = claude_exe()
    if not exe:
        return {
            "ok": False,
            "status": "error",
            "error": "the `claude` CLI is not on PATH",
        }
    pid = launch(root, issue, builder_command(exe, cfg, settings), prompt)
    return {"ok": True, "pid": pid}


def fresh_session(root: Path, cfg: dict, issue: int, note: str) -> dict:
    """1.1: a new builder session for a step that is already running on its branch, after a plan
    step (E1) or after the usage limit cut a session between plan steps (A4). The committed plan
    steps are in the task (queue_state resume data); `note` says where to go on from."""
    import queue_state

    d = run_dir(root, issue)
    step = _read_json(d / "step.json")
    if not finished(d):
        return {"ok": False, "error": "the builder is still running"}
    cur = queue_state.current_run(root) or {}
    if int(cur.get("issue") or 0) != issue:
        return {"ok": False, "error": f"no current run for #{issue}"}
    subjects = run(
        ["git", "log", f"origin/{cur.get('base') or 'main'}..HEAD", "--format=%s"],
        cwd=root,
        check=False,
    ).splitlines()
    done = queue_state.done_from_subjects(subjects, issue)
    cur.setdefault("resume", {}).update(done)
    queue_state.write_current_run(cur, root)
    res = _launch_fresh(root, cfg, issue, step.get("spec") or cur.get("spec"), note)
    if not res.get("ok"):
        return res
    step["prefixes"] = _read_json(d / "step.json").get("prefixes", [])
    step["launched"] = time.time()
    _write_json(d / "step.json", step)
    return {"ok": True, "status": "running", "pid": res["pid"], "fresh": True}


def _progress(root: Path, spec: str | None) -> str:
    if not spec or not (root / spec).exists():
        return ""
    text = (root / spec).read_text(encoding="utf-8", errors="replace")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("- P")]
    return " · ".join(lines)[-300:]


def _dead_confirm_s() -> float:
    try:
        return float(os.environ.get("JARO_DEAD_CONFIRM_S", "15"))
    except ValueError:
        return 15.0


def finished(d: Path) -> bool:
    """Whether the builder of a run folder has ended. Its wrapper writes builder.exit when it does;
    without that file the builder only counts as ended after two looks at its pid
    `JARO_DEAD_CONFIRM_S` apart (15 s) with no new output in between (1.3, X2). In mdo-aircraft #6
    a single wrong look (1.1.1) blocked a live builder: the queue made its `wip` commit at 09:30:49
    while the builder kept working and committed P1 and P2 at 09:33 and 09:34."""
    exit_f = d / "builder.exit"
    if exit_f.exists() and exit_f.read_text().strip():
        return True
    pid_f = d / "builder.pid"
    pid = pid_f.read_text().strip() if pid_f.exists() else ""
    if _alive(pid):
        return False
    if not pid:
        return True
    out_f = d / "builder.json"
    before = out_f.stat().st_mtime if out_f.exists() else 0.0
    wait_s = _dead_confirm_s()
    if wait_s > 0:
        time.sleep(wait_s)
    if exit_f.exists() and exit_f.read_text().strip():
        return True
    if _alive(pid):
        return False
    after = out_f.stat().st_mtime if out_f.exists() else 0.0
    return after == before


def wait(root: Path, issue: int, max_s: float = 540, poll_s: float = 5.0) -> dict:
    d = run_dir(root, issue)
    step = _read_json(d / "step.json")
    if not step:
        return {"ok": False, "error": f"#{issue} was not started with jaro_step.py"}
    deadline = time.time() + max_s
    while not finished(d) and time.time() < deadline:
        time.sleep(poll_s)
    last = run(["git", "log", "-1", "--format=%h %s"], cwd=root, check=False).strip()
    return {
        "ok": True,
        "state": "finished" if finished(d) else "running",
        "elapsed_s": round(time.time() - step.get("launched", time.time())),
        "last_commit": last[:100],
        "progress": _progress(root, step.get("spec")),
    }


def _session_output(d: Path) -> dict:
    """The builder's final JSON (the last JSON object in builder.json)."""
    text = (
        (d / "builder.json").read_text(encoding="utf-8", errors="replace")
        if (d / "builder.json").exists()
        else ""
    )
    for line in reversed(text.strip().splitlines()):
        try:
            data = json.loads(line)
            if isinstance(data, dict):
                return data
        except ValueError:
            continue
    try:
        return json.loads(text) if text.strip() else {}
    except ValueError:
        return {}


LIMIT_RE = re.compile(
    r"hit your (?:(?P<kind>[\w -]+?) )?limit\s*[·•\-|]\s*resets\s+(?P<when>[^()\n]+?)\s*"
    r"(?:\((?P<tz>[^)\n]+)\))?\s*(?:$|\n|[.])",
    re.IGNORECASE,
)
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
)}  # fmt: skip


def _parse_clock(text: str) -> tuple[int, int] | None:
    m = re.search(r"(?i)\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", text)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if ap == "pm" and h != 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    return (h, mi) if 0 <= h < 24 and 0 <= mi < 60 else None


def usage_limit(text: str, now: datetime | None = None) -> dict | None:
    """1.1 (A4): the usage-limit message Claude Code prints when a session hits the plan's limit,
    e.g. "You've hit your 5-hour limit · resets 5am (Europe/Berlin)" (commonroad-planner #19, 14
    Dec 2026). Returns {kind, resets_at (ISO or None), raw} or None. A time already past today means
    tomorrow; a date ("Dec 20, 5am") is used as given."""
    m = LIMIT_RE.search(text or "")
    if not m:
        if re.search(
            r"(?i)usage limit reached|hit your (?:[\w -]+ )?limit", text or ""
        ):
            return {"kind": "usage", "resets_at": None, "raw": "usage limit"}
        return None
    kind = (m.group("kind") or "usage").strip().lower()
    when = m.group("when").strip()
    tzname = (m.group("tz") or "").strip()
    resets = None
    try:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo(tzname) if tzname else None
    except Exception:  # noqa: BLE001 - unknown zone: local time
        tz = None
    md = re.search(
        r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b,?",
        when,
    )
    clock = _parse_clock(when[md.end() :] if md else when)
    if clock:
        here = now or datetime.now().astimezone()
        # Without the zone's data (Windows without tzdata) the local zone is used: the queue runs
        # on the machine whose clock the message refers to.
        base = here.astimezone(tz) if tz else here
        cand = base.replace(hour=clock[0], minute=clock[1], second=0, microsecond=0)
        if md:
            cand = cand.replace(
                month=MONTHS[md.group(1).lower()[:3]], day=int(md.group(2))
            )
            if cand < base - timedelta(days=1):
                cand = cand.replace(year=cand.year + 1)
        elif cand <= base:
            cand += timedelta(days=1)
        resets = cand.isoformat(timespec="minutes")
    return {"kind": kind, "resets_at": resets, "raw": m.group(0).strip()[:200]}


CONNECTION_RE = re.compile(
    r"(?i)(API Error: Connection error|Unable to connect to API|connection (?:error|refused|reset)"
    r"|ECONNRESET|ECONNREFUSED|ENOTFOUND|ETIMEDOUT|EAI_AGAIN|getaddrinfo|fetch failed"
    r"|network (?:is )?unreachable|socket hang up)"
)


def connection_error(text: str) -> str:
    """1.6 (R-c): the network error Claude Code printed when a session lost its connection
    ('' if none)."""
    m = CONNECTION_RE.search(text or "")
    return m.group(0) if m else ""


def _online() -> bool:
    from jaro_lib import online

    return online()


def result(root: Path, issue: int) -> dict:
    d = run_dir(root, issue)
    if not finished(d):
        return {
            "ok": False,
            "status": "running",
            "error": "the builder is still running",
        }
    out = _session_output(d)
    step = _read_json(d / "step.json")
    if out.get("session_id") and out["session_id"] not in step.get("sessions", []):
        step.setdefault("sessions", []).append(out["session_id"])
        _write_json(d / "step.json", step)
    res = _read_json(d / "result.json")
    if res.get("status") in STATUSES:
        return {"ok": True, **res, "session_id": out.get("session_id", "")}
    err_tail = (
        (d / "builder.err").read_text(encoding="utf-8", errors="replace")[-800:]
        if (d / "builder.err").exists()
        else ""
    )
    raw_tail = (
        (d / "builder.json").read_text(encoding="utf-8", errors="replace")[-2000:]
        if (d / "builder.json").exists()
        else ""
    )
    tail = "\n".join([str(out.get("result") or ""), err_tail, raw_tail])
    lim = usage_limit(tail)
    if lim:
        return {
            "ok": True,
            "status": "paused-limit",
            **lim,
            "session_id": out.get("session_id", ""),
        }
    if connection_error(tail) or not _online():
        # 1.6 (R-c): the builder lost the network: a pause until it comes back, never an error
        return {
            "ok": True,
            "status": "paused-offline",
            "raw": (connection_error(tail) or "offline")[:200],
            "session_id": out.get("session_id", ""),
        }
    return {
        "ok": True,
        "status": "error",
        "where": "builder ended without result.json",
        "builder_result": str(out.get("result") or "")[-800:],
        "builder_error": err_tail,
        "session_id": out.get("session_id", ""),
    }


WAIT_COLD_S = 300  # the builder's prompt cache lives 5 minutes


def fresh_instead_of_resume(root: Path, cfg: dict, d: Path, session: str) -> str:
    """1.5 (C3, off by default): '' or why a new session with the hand-off is cheaper than
    resuming this one. A session resumed after more than 5 minutes writes its whole context into
    the cache again (1.25 × context); a new one reads the hand-off and the ranges it names. On only
    with `builder.fresh_after_wait_k` (context size in thousands of tokens), to be measured."""
    k = float((cfg.get("builder") or {}).get("fresh_after_wait_k") or 0)
    out = d / "builder.json"
    if not k or not (d / "handoff.md").exists() or not out.exists():
        return ""
    waited = time.time() - out.stat().st_mtime
    if waited < WAIT_COLD_S:
        return ""
    try:
        import jaro_metrics

        folder = jaro_metrics.project_dir(Path.home() / ".claude" / "projects", root)
        prof = jaro_metrics.context_profile(folder, [session])
        last = prof[-1]["last"] if prof else 0
    except Exception:  # noqa: BLE001 - unknown size: resume as before
        return ""
    if last <= k * 1000:
        return ""
    return f"waited {waited / 60:.0f} min with {last / 1000:.0f}k of context"


def resume(root: Path, cfg: dict, issue: int, message: str) -> dict:
    exe = claude_exe()
    d = run_dir(root, issue)
    step = _read_json(d / "step.json")
    session = (step.get("sessions") or [""])[-1] or _session_output(d).get("session_id")
    why = fresh_instead_of_resume(root, cfg, d, session) if session else ""
    if why and finished(d):
        note = (
            (message or "Continue the step.")
            + f"\n\nThis is a new session ({why}): read `.jaro/runs/{issue}/handoff.md` first."
        )
        res = fresh_session(root, cfg, issue, note)
        if res.get("ok"):
            step = _read_json(d / "step.json")
            step.setdefault("fresh_after_wait", []).append(why)
            _write_json(d / "step.json", step)
            return {**res, "instead_of_resume": why}
    if not exe or not session:
        return {"ok": False, "error": "no claude CLI or no builder session to resume"}
    if not finished(d):
        return {"ok": False, "error": "the builder is still running"}
    prompt = d / "builder-resume.md"
    prompt.write_text(
        message
        or f"Continue the step from .jaro/runs/{issue}/handoff.md, following your rules.",
        encoding="utf-8",
    )
    settings = d / "builder-settings.json"
    pid = launch(root, issue, builder_command(exe, cfg, settings, session), prompt)
    step = _read_json(d / "step.json")  # launch() added the prefix hash
    step["launched"] = time.time()
    _write_json(d / "step.json", step)
    return {"ok": True, "status": "running", "pid": pid, "resumed_session": session}


def stop(root: Path, issue: int) -> dict:
    d = run_dir(root, issue)
    pid = (
        (d / "builder.pid").read_text().strip() if (d / "builder.pid").exists() else ""
    )
    if not _alive(pid):
        return {"ok": True, "stopped": False, "reason": "not running"}
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", pid, "/T", "/F"], capture_output=True, check=False
        )
    else:
        with contextlib.suppress(OSError):
            os.killpg(int(pid), signal.SIGTERM)
    return {
        "ok": True,
        "stopped": True,
        "pid": int(pid),
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("start", "wait", "result", "resume", "stop"):
        p = sub.add_parser(n)
        p.add_argument("--issue", type=int, required=True)
    sub.choices["start"].add_argument("--base", default="main")
    sub.choices["wait"].add_argument("--max", type=float, default=540)
    sub.choices["resume"].add_argument("--message", default="")
    a = ap.parse_args(argv)
    root = repo_root()
    cfg = load_config(root)
    if a.cmd == "start":
        res = start(root, cfg, a.issue, a.base)
    elif a.cmd == "wait":
        res = wait(root, a.issue, min(a.max, 570))
    elif a.cmd == "result":
        res = result(root, a.issue)
    elif a.cmd == "resume":
        res = resume(root, cfg, a.issue, a.message)
    else:
        res = stop(root, a.issue)
    emit(res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
