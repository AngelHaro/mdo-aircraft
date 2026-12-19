"""Process metrics of a run from Claude Code transcripts and git (deterministic, 0 tokens).

Claude Code stores every session and every subagent as JSONL under
``~/.claude/projects/<repo-path-with-dashes>/`` (sub-agents in ``<session>/subagents/``).
Each assistant message carries ``usage`` (input, cache creation, cache read and output
tokens; thinking is part of the output tokens) and a timestamp. This script groups them
by role and adds the lines changed per commit from git.

Roles: queue (the `jaro` session), builder (the step's headless session), reviewer (its clean-context
subagent), spec-reviewer (review = the gate on Opus, write = recording Ángel's answers on Sonnet),
subagent (read-only helpers such as Explore).

  jaro_metrics.py --since 2026-11-25T19:40 [--until ...] [--repo .]
                     [--base origin/main --head HEAD] [--label "S1 #5"] [--out FILE]

Run it twice (pilot window, then the window of an earlier manual session) to compare.
Attribution: an explicit agent field in the transcript (or its ``.meta.json`` sidecar) if present,
otherwise the "# TASK <role>" marker that every Jaro prompt starts with. Unknown subagents are
reported as ``subagent``; a main session without a marker as ``queue``.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

# 1.3 (X1): UTF-8 output on every console and redirect (Windows writes cp1252 otherwise).
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):
        pass

# spec-reviewer before reviewer: a field "spec-reviewer" also contains "reviewer".
AGENT_NAMES = ("spec-reviewer", "builder", "reviewer")
PROMPT_RULES = (
    (re.compile(r"(?i)Gate this step spec|Record [^\n]*answers"), "spec-reviewer"),
    (re.compile(r"(?i)Review this step"), "reviewer"),
)
# The spec reviewer's two calls: the gate (Opus) and recording the answers (Sonnet).
SPEC_REVIEWER_ROLES = (
    (re.compile(r"Gate this step spec"), "review"),
    (re.compile(r"(?i)Record [^\n]*answers"), "write"),
)
PREFLIGHT = "preflight: "
TASK_MARKER = re.compile(r"(?m)^[ \t]*# TASK (" + "|".join(AGENT_NAMES) + r")[ \t]*$")
AGENT_FIELDS = ("agentType", "subagent_type", "agentName", "subagentType")


def parse_time(text: str) -> datetime:
    """Parse an ISO time; naive values are taken as local time."""
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t if t.tzinfo else t.astimezone()


def project_dir(projects: Path, repo: Path) -> Path:
    """Claude Code's folder for a repository: absolute path with non-alphanumerics as '-'."""
    return projects / re.sub(r"[^A-Za-z0-9]", "-", str(repo.resolve()))


def text_of(message: dict) -> str:
    """Plain text of a transcript message (string or list of content blocks)."""
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    parts = []
    for block in content or []:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text", ""))
    return "\n".join(parts)


def first_prompts(lines: list[dict]) -> list[str]:
    """Texts of the user entries up to and including the first real prompt (meta entries, hook
    output and snapshots can come before it in a headless session)."""
    out = []
    for entry in lines:
        if entry.get("type") != "user":
            continue
        out.append(text_of(entry.get("message") or {}))
        if not entry.get("isMeta") and out[-1].strip():
            break
    return out


def attribute(
    lines: list[dict],
    meta: dict | None = None,
    builder_sessions: frozenset = frozenset(),
) -> tuple[str, str]:
    """Name the agent of one transcript file and say how: session, field, marker, rule or none."""
    sidechain = any(entry.get("isSidechain") for entry in lines)
    sessions = {e.get("sessionId") for e in lines[:20] if e.get("sessionId")}
    if not sidechain and sessions & builder_sessions:
        return "builder", "session"
    for entry in [meta or {}, *lines]:
        for field in AGENT_FIELDS:
            value = str(entry.get(field) or "").lower()
            for name in AGENT_NAMES:
                if name in value:
                    return name, "field"
    for prompt in first_prompts(lines):
        marker = TASK_MARKER.search(prompt)
        if marker:
            return marker.group(1), "marker"
        for pattern, name in PROMPT_RULES:
            if pattern.search(prompt):
                return name, "rule"
    if sidechain:
        return "subagent", "none"
    # 1.2 (G5): a main session is the queue only if it is one (it ran /jaro:queue or the queue's
    # script). Any other session open in the repository in the window (Ángel's own, on Opus) is
    # "other": in 1.1.1 it was counted as the queue (commonroad-planner #119: 132k on Opus).
    if is_queue_session(lines):
        return "queue", "main"
    return "other", "main"


def is_queue_session(lines: list[dict]) -> bool:
    for entry in lines:
        msg = entry.get("message") or {}
        if entry.get("type") == "user" and "/jaro:queue" in text_of(msg):
            return True
        if entry.get("type") == "assistant":
            for c in msg.get("content") or []:
                if (
                    isinstance(c, dict)
                    and c.get("type") == "tool_use"
                    and "jaro_queue.py"
                    in str((c.get("input") or {}).get("command") or "")
                ):
                    return True
    return False


def find_agent(lines: list[dict]) -> str:
    """Name the agent of one transcript file."""
    return attribute(lines)[0]


def load_meta(path: Path) -> dict:
    """Sidecar metadata of a subagent transcript (``<stem>.meta.json``), if Claude Code wrote one."""
    meta = path.with_name(path.stem + ".meta.json")
    try:
        return json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def load(path: Path) -> list[dict]:
    """Read a JSONL file, skipping broken lines."""
    out = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return out


def base_agent(key: str) -> str:
    """'preflight: spec-reviewer (review)' -> 'spec-reviewer'."""
    return key.removeprefix(PREFLIGHT).split(" (")[0]


def spec_reviewer_role(lines: list[dict]) -> str:
    """'review' or 'write' from the first prompt of a spec-reviewer call ('' if neither)."""
    for prompt in first_prompts(lines):
        for pattern, role in SPEC_REVIEWER_ROLES:
            if pattern.search(prompt):
                return role
    return ""


def builder_sessions(repo: Path) -> frozenset:
    """Session ids of the builder runs (jaro_step.py records them in .jaro/runs/<N>/)."""
    ids: set = set()
    for d in (repo / ".jaro" / "runs").glob("*"):
        try:
            ids |= set(
                json.loads((d / "step.json").read_text(encoding="utf-8")).get(
                    "sessions"
                )
                or []
            )
        except (OSError, ValueError):
            pass
        out = d / "builder.json"
        if out.exists():
            for raw in reversed(
                out.read_text(encoding="utf-8", errors="replace").splitlines()
            ):
                try:
                    sid = json.loads(raw).get("session_id")
                except (ValueError, AttributeError):
                    continue
                if sid:
                    ids.add(sid)
                    break
    return frozenset(ids)


def collect(
    folder: Path,
    since: datetime,
    until: datetime | None,
    step_start: datetime | None = None,
    builders: frozenset = frozenset(),
    only_builders: frozenset = frozenset(),
) -> dict:
    """Aggregate usage per agent for the messages inside the time window. With step_start, the
    messages before it (the queue's preflight) go to their own 'preflight: <agent>' rows, so they
    never count as the step's fixed cost or cost per plan step. The spec reviewer gets one row per role."""
    stats: dict = defaultdict(lambda: defaultdict(float))
    models: dict = defaultdict(set)
    how: dict = defaultdict(int)
    probe: list = []
    has_1h = False
    sessions: dict = defaultdict(list)
    others = builders - only_builders if only_builders else frozenset()
    for path in sorted(folder.rglob("*.jsonl")):
        # 1.1 (A5): with the step's own sessions given, other steps' builders (and their
        # reviewer subagents, stored under the builder session's folder) stay out of its table.
        if others and (
            path.stem in others or any(p.name in others for p in path.parents)
        ):
            continue
        lines = load(path)
        inside = []
        for entry in lines:
            stamp = entry.get("timestamp")
            if not stamp:
                continue
            t = parse_time(stamp)
            if t >= since and (until is None or t <= until):
                inside.append((t, entry))
        if not inside:
            continue
        agent, method = attribute(lines, load_meta(path), builders)
        if (
            path.stem in builders and agent == "queue"
        ):  # transcript file named after the session
            agent, method = "builder", "session"
        how[method] += 1
        if agent == "spec-reviewer" and (role := spec_reviewer_role(lines)):
            agent = f"spec-reviewer ({role})"
        groups: dict = defaultdict(list)
        for t, entry in inside:
            pre = step_start is not None and t < step_start
            groups[(PREFLIGHT if pre else "") + agent].append((t, entry))
        for key, part in groups.items():
            has_1h |= add_call(stats[key], models[key], key, part, lines, probe)
            if path.stem not in sessions[key]:
                sessions[key].append(path.stem)
    return {
        "sessions": sessions,
        "stats": stats,
        "models": models,
        "how": how,
        "probe": probe,
        "has_1h": has_1h,
    }


def add_call(
    s: dict, models: set, agent: str, inside: list, lines: list, probe: list
) -> bool:
    """Add one call (the messages of one transcript inside one bucket) to its row. Returns
    whether the usage reported the 1-hour cache split."""
    has_1h = False
    first = next(
        (
            e["message"]
            for _, e in inside
            if e.get("type") == "assistant" and (e.get("message") or {}).get("usage")
        ),
        None,
    )
    if first:
        u = first["usage"]
        s["first_read"] += u.get("cache_read_input_tokens", 0)
        s["first_write"] += u.get("cache_creation_input_tokens", 0)
        head = next(
            (text_of(e.get("message") or {}) for e in lines if e.get("type") == "user"),
            "",
        )
        probe.append(
            {
                "time": inside[0][0].astimezone().strftime("%H:%M:%S"),
                "agent": agent,
                "write": u.get("cache_creation_input_tokens", 0),
                "read": u.get("cache_read_input_tokens", 0),
                "head": " ".join(head.split())[:100],
            }
        )
    s["calls"] += 1
    s["wall_s"] += (inside[-1][0] - inside[0][0]).total_seconds()
    seen: dict = {}
    tools: dict = defaultdict(set)
    for _, entry in inside:
        msg = entry.get("message") or {}
        if entry.get("type") != "assistant" or not msg.get("usage"):
            continue
        key = msg.get("id") or id(entry)
        seen[key] = (
            msg  # streaming repeats the same id; the last line has the final usage
        )
        for i, block in enumerate(msg.get("content") or []):
            if isinstance(block, dict) and block.get("type") == "tool_use":
                tools[key].add(block.get("id") or (len(tools[key]), i))
    for key, msg in seen.items():
        u = msg["usage"]
        s["turns"] += 1
        s["input"] += u.get("input_tokens", 0)
        s["cache_write"] += u.get("cache_creation_input_tokens", 0)
        s["cache_read"] += u.get("cache_read_input_tokens", 0)
        s["output"] += u.get("output_tokens", 0)
        cc = u.get("cache_creation")
        if isinstance(cc, dict) and "ephemeral_1h_input_tokens" in cc:
            has_1h = True
            s["cache_write_1h"] += cc.get("ephemeral_1h_input_tokens") or 0
        s["tool_calls"] += len(tools[key])
        if msg.get("model"):
            models.add(msg["model"])
    return has_1h


def git_lines(repo: Path, base: str, head: str) -> list[dict]:
    """Lines added/removed per commit between base and head, split into tests and other."""
    out = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "log",
            "--reverse",
            "--numstat",
            "--format=@@%s",
            f"{base}..{head}",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    ).stdout
    commits: list[dict] = []
    for line in out.splitlines():
        if line.startswith("@@"):
            commits.append({"subject": line[2:], "tests": [0, 0], "other": [0, 0]})
        elif line.strip() and commits:
            added, removed, name = (line.split("\t") + ["", ""])[:3]
            bucket = "tests" if re.search(r"(^|/)tests?/|test_", name) else "other"
            commits[-1][bucket][0] += int(added) if added.isdigit() else 0
            commits[-1][bucket][1] += int(removed) if removed.isdigit() else 0
    return commits


MODEL_WEIGHT = (
    ("haiku", 0.25),
    ("sonnet", 0.5),
    ("opus", 1.0),
    ("fable", 2.0),
    ("mythos", 2.0),
)


def cost_units(s: dict, models: set) -> float:
    """Usage in 'Opus input-token units': cache read x0.1, cache write x1.25 (x2 for the 1-hour
    cache), output x5, scaled by the model's price relative to Opus (Sonnet 0.5, Haiku 0.25).
    Approximates how a call weighs on the plan's limits; good for comparing agents and runs, not
    for billing."""
    weight = max(
        (w for name, w in MODEL_WEIGHT for m in models if name in m.lower()),
        default=1.0,
    )
    return weight * (
        s["input"]
        + 1.25 * s["cache_write"]
        + 0.75 * s.get("cache_write_1h", 0)
        + 0.1 * s["cache_read"]
        + 5 * s["output"]
    )


def first_hit(s: dict) -> str:
    """Share of the first turn's prompt that came from the cache: low values on roles called
    several times mean the shared prefix is rewritten on every call."""
    total = s.get("first_read", 0) + s.get("first_write", 0)
    return f"{100 * s.get('first_read', 0) / total:.0f} %" if total else "-"


def render_probe(probe: list) -> str:
    """One line per call: first-turn cache write/read and the start of the prompt (--probe)."""
    rows = [
        "| Time | Agent | 1st-turn cache write | 1st-turn cache read | Prompt start |",
        "|---|---|---|---|---|",
    ]
    for p in sorted(probe, key=lambda x: x["time"]):
        head = p["head"].replace("|", "\\|")
        rows.append(
            f"| {p['time']} | {p['agent']} | {p['write']:,} | {p['read']:,} | {head} |"
        )
    return "\n".join(rows) + "\n"


def attribution_note(how: dict) -> str:
    """One line on how the calls were attributed; a warning when any relied on guesswork."""
    names = (
        ("session", "builder session id"),
        ("field", "agent field"),
        ("marker", "# TASK marker"),
        ("rule", "prompt rule"),
        ("none", "unattributed"),
    )
    parts = [f"{how[k]} by {label}" for k, label in names if how.get(k)]
    line = "Attribution of calls: " + (", ".join(parts) or "none") + "."
    if how.get("rule") or how.get("none"):
        line += " **Warning:** some calls were not attributed by agent field or marker; check the split per role."
    return line


def model_warnings(models: dict) -> list[str]:
    """The queue is meant to run on Sonnet (it only starts, waits and measures)."""
    out = []
    for key, ms in models.items():
        if (
            base_agent(key) == "queue"
            and ms
            and not all("sonnet" in m.lower() for m in ms)
        ):
            out.append(
                f"**Warning:** `{key}` ran on {', '.join(sorted(ms))}, not Sonnet: start the queue "
                "with the `jaro` command."
            )
    return out


FIXED = ("queue",)  # starting, waiting, metrics, notifications: paid by every step
VARIABLE = ("builder", "reviewer", "subagent")  # grows with the size of the step


def split_line(units: dict, commits: list[dict]) -> str:
    """Fixed vs variable cost and the cost per plan step (to compare steps of different size).
    The preflight (spec reviewer before the step starts) is reported apart and is in neither."""
    pre = sum(u for k, u in units.items() if k.startswith(PREFLIGHT))
    run_units = {
        k: u
        for k, u in units.items()
        if not k.startswith(PREFLIGHT) and base_agent(k) != "other"
    }
    fixed = sum(u for k, u in run_units.items() if base_agent(k) in FIXED)
    var = sum(u for k, u in run_units.items() if base_agent(k) in VARIABLE)
    # 1.1.1: distinct plan steps, not commits (#27 of commonroad-planner has 9 `P` commits for 5
    # plan steps: its "per plan step" was 272k instead of 489k).
    n = len(
        {
            m.group(1)
            for c in commits
            if (m := re.search(r"#\d+ P(\d+):", c.get("subject", "")))
        }
    )
    per = f" · per plan step ({n}): {var / n / 1000:,.0f}k" if n else ""
    other = sum(run_units.values()) - fixed - var
    rest = f" · other: {other / 1000:,.0f}k" if other > 0.5 else ""
    pre_txt = f" · preflight (apart): {pre / 1000:,.0f}k" if pre else ""
    return (
        f"Fixed cost (queue): {fixed / 1000:,.0f}k · "
        f"variable (builder, reviewer, subagents): {var / 1000:,.0f}k{per}{rest}{pre_txt}."
    )


def row_order(keys) -> list[str]:
    """Preflight rows first, then the queue and the roles in step order."""
    names = ("queue", "spec-reviewer", "builder", "reviewer", "subagent")
    rank = {n: i for i, n in enumerate(names)}
    return sorted(
        keys,
        key=lambda k: (
            not k.startswith(PREFLIGHT),
            rank.get(base_agent(k), len(names)),
            k,
        ),
    )


def long_runs_min(run_dir: Path | None, asleep: bool = False) -> float:
    """Minutes of long runs recorded by long_run.py in the step's run directory, without the
    time the machine slept (1.4, T2); `asleep=True` returns that slept time instead."""
    if not run_dir or not run_dir.is_dir():
        return 0.0
    total = 0.0
    for f in run_dir.glob("long-*.json"):
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
            slept = float(rec.get("suspended_s") or 0)
            total += slept if asleep else float(rec.get("duration_s") or 0) - slept
        except (ValueError, OSError, AttributeError):
            pass
    return max(0.0, total) / 60


def waiting_min(comments: list[dict], since: datetime | None = None) -> float:
    """Minutes between each block comment and the next comment that is not from Jaro."""
    total, start = 0.0, None
    for c in comments:
        body = (c.get("body") or "").lstrip()
        t = parse_time(c["created_at"])
        if since and t < since:
            continue
        if body.startswith(("**Jaro — step blocked", "**AI Olympus — step blocked")):
            start = t
        elif start and not body.startswith(("**Jaro", "**AI Olympus")):
            total += (t - start).total_seconds() / 60
            start = None
    return total


def _content_len(content) -> int:
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        return sum(
            _content_len(c.get("text", "") if isinstance(c, dict) else c)
            for c in content
        )
    return 0


EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
# 1.2 (G2): the builder also edits through Bash (`python3 - <<EOF … open(p, "w")`, `sed -i`,
# `cat > f`); in 1.1.1 those sessions showed "no edit" or ~95 % orientation (commonroad-planner
# #25, #120). A redirect to a file (not a file descriptor or /dev/null) counts as a write.
BASH_WRITE = re.compile(
    r"(?<![0-9&])>{1,2}\s*(?!/dev/null|&)[^\s|&;<>]+"
    r"|\btee\b|\bsed\s+(-[a-zA-Z]*i|--in-place)|\.write_text\(|\.write\("
    r"|\bopen\([^)]*,\s*['\"](w|a|x)|\bgit\s+apply\b|\bpatch\s+-"
)


def _is_edit(name: str, inp: dict) -> bool:
    if name in EDIT_TOOLS:
        return True
    return name == "Bash" and bool(BASH_WRITE.search(str(inp.get("command") or "")))


def _weight(model: str) -> float:
    return next((w for n, w in MODEL_WEIGHT if n in (model or "").lower()), 1.0)


def _turn_units(u: dict, model: str = "") -> float:
    """One turn's usage in Opus input-token units (the weights of cost_units; 1.2: times the
    model's weight, so a Sonnet queue session is not counted as Opus)."""
    return _weight(model) * (
        u.get("input_tokens", 0)
        + 1.25 * u.get("cache_creation_input_tokens", 0)
        + 0.1 * u.get("cache_read_input_tokens", 0)
        + 5 * u.get("output_tokens", 0)
    )


def jaro_version() -> str:
    """1.3 (K2): the version of the Jaro copy that ran (.jaro/plugin-version), not the release
    where a table was added (1.2 printed «(1.1.1)» on every table of commonroad-planner M4)."""
    f = Path(".jaro") / "plugin-version"
    try:
        return f.read_text(encoding="utf-8").strip() or "?"
    except OSError:
        return "?"


def context_profile(folder: Path, sessions: list[str], top: int = 5) -> list[dict]:
    """1.1 (E0): where each builder session of the step spends its context — turns, context per
    turn (first, max, mean), first-turn cache hit and the largest tool results (≈ tokens = chars/4).
    In commonroad-planner block B, half of the cost was the builder re-reading ~100k of context per
    turn; this shows what fills it.
    1.1.1: also each session's units and its **orientation** — turns and units before its first
    file edit — and the split of its units into cache reads, cache writes and output. With one
    session per plan step (E1), commonroad-planner S3 had 30 turns per plan step (20 in block B)
    and a higher cost per plan step; the orientation of each new session tells whether E1 is why."""
    out = []
    for sid in sessions:
        files = list(folder.glob(f"{sid}.jsonl")) or list(folder.rglob(f"{sid}.jsonl"))
        if not files:
            continue
        calls, results, ctx, first_hit = {}, [], [], None
        usage: dict = {}  # message id -> last usage (streaming repeats the same id)
        order: list = []
        first_edit = None
        for entry in load(files[0]):
            msg = entry.get("message") or {}
            if entry.get("type") == "assistant":
                u = msg.get("usage") or {}
                key = msg.get("id") or id(entry)
                if u:
                    if key not in usage:
                        order.append(key)
                    usage[key] = {**u, "_model": msg.get("model") or ""}
                    total = (
                        u.get("input_tokens", 0)
                        + u.get("cache_read_input_tokens", 0)
                        + u.get("cache_creation_input_tokens", 0)
                    )
                    if not ctx or ctx[-1] != total:
                        ctx.append(total)
                        if first_hit is None and total:
                            first_hit = round(
                                100 * u.get("cache_read_input_tokens", 0) / total
                            )
                for c in msg.get("content") or []:
                    if isinstance(c, dict) and c.get("type") == "tool_use":
                        inp = c.get("input") or {}
                        if first_edit is None and _is_edit(c.get("name") or "", inp):
                            first_edit = key
                        arg = (
                            inp.get("command")
                            or inp.get("file_path")
                            or inp.get("pattern")
                            or inp.get("description")
                            or ""
                        )
                        calls[c.get("id")] = (c.get("name") or "?", str(arg)[:70])
            elif entry.get("type") == "user" and isinstance(msg.get("content"), list):
                for c in msg["content"]:
                    if isinstance(c, dict) and c.get("type") == "tool_result":
                        name, arg = calls.get(c.get("tool_use_id"), ("?", ""))
                        results.append((_content_len(c.get("content")) // 4, name, arg))
        if not ctx:
            continue
        units = sum(_turn_units(usage[k], usage[k]["_model"]) for k in order)
        upto = order.index(first_edit) if first_edit in usage else len(order)

        def part(key: str, factor: float, usage=usage, order=order) -> float:
            return sum(
                factor * _weight(usage[k]["_model"]) * usage[k].get(key, 0)
                for k in order
            )

        reads = part("cache_read_input_tokens", 0.1)
        writes = part("cache_creation_input_tokens", 1.25)
        outs = part("output_tokens", 5)
        out.append(
            {
                "session": sid[:8],
                "turns": len(ctx),
                "first": ctx[0],
                "max": max(ctx),
                "last": ctx[-1],
                "mean": sum(ctx) // len(ctx),
                "first_hit": first_hit or 0,
                "top": sorted(results, reverse=True)[:top],
                "units": units,
                "orient_turns": upto,
                "orient_units": sum(
                    _turn_units(usage[k], usage[k]["_model"]) for k in order[:upto]
                ),
                "edited": first_edit in usage,
                "split": tuple(
                    round(100 * x / units) if units else 0
                    for x in (reads, writes, outs)
                ),
            }
        )
    return out


def render_profile(prof: list[dict], title: str = "Builder context per session") -> str:
    if not prof:
        return ""
    lines = [
        f"<details><summary>{title} (Jaro {jaro_version()})</summary>",
        "",
        (
            "| Session | Turns | Context first / max / mean | 1st-turn cache hit | Units | "
            "Orientation (turns / units before the first edit) | Read / write / output | "
            "Largest tool results (≈ tokens) |"
        ),
        "|---|---|---|---|---|---|---|---|",
    ]
    for p in prof:
        top = "<br>".join(f"{t:,} {n} `{a.replace('|', '/')}`" for t, n, a in p["top"])
        orient = (
            f"{p['orient_turns']} / {p['orient_units'] / 1000:,.0f}k "
            f"({100 * p['orient_units'] / p['units']:.0f} %)"
            if p.get("edited") and p.get("units")
            else "no edit"
        )
        r, w, o = p.get("split") or (0, 0, 0)
        lines.append(
            f"| {p['session']} | {p['turns']} | {p['first']:,} / {p['max']:,} / {p['mean']:,} "
            f"| {p['first_hit']} % | {p.get('units', 0) / 1000:,.0f}k | {orient} "
            f"| {r} / {w} / {o} % | {top} |"
        )
    edited = [p for p in prof if p.get("edited") and p.get("units")]
    if len(edited) > 1:
        later = edited[1:]
        share = sum(p["orient_units"] for p in later) / sum(p["units"] for p in later)
        lines += [
            "",
            (
                f"Orientation of the sessions after the first: {100 * share:.0f} % of their "
                "units (compare with the first session's: the cost of starting a new one)."
            ),
        ]
    lines += ["", "</details>"]
    return "\n".join(lines)


def preflight_value(runs: Path) -> str:
    """1.2 (G7): what the preflight found and changed per spec, to judge its cost with data (it is
    ~20 % of a chain; the pilot proposed Sonnet, rejected three times on this kind of evidence)."""
    d = runs / "preflight"
    parts = []
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        if f.stem.startswith("applied-"):
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        probs = data.get("problems") or []
        kinds = defaultdict(int)
        for p in probs:
            kinds[p.get("kind") or "?"] += 1
        issue = data.get("issue") or f.stem
        written = ""
        try:
            ap = json.loads((d / f"applied-{issue}.json").read_text(encoding="utf-8"))
            written = f" → {len(ap.get('applied') or []) + int(ap.get('needs_writer') or 0)} written"
        except (OSError, ValueError):
            pass
        kind_txt = ", ".join(f"{k} {v}" for k, v in sorted(kinds.items()))
        parts.append(
            f"#{issue} {len(probs)} question(s)"
            + (f" ({kind_txt})" if probs else "")
            + written
        )
    try:  # 1.5 (B1): questions that lean on code names (measured, not rewritten)
        pl = json.loads(
            (runs / "preflight-plain-language.json").read_text(encoding="utf-8")
        )
        if pl.get("warnings"):
            parts.append(
                f"plain_language_warnings {len(pl['warnings'])} of {pl.get('questions')} "
                "question(s) with > 2 code names outside parentheses"
            )
    except (OSError, ValueError):
        pass
    return ("Preflight findings: " + "; ".join(parts) + ".") if parts else ""


def follow_ups_line(run_dir: Path) -> str:
    """1.1.1: whether the PR's follow-ups reached the milestone's issue (a silent 0 hid the D3 bug
    of 1.1 for five PRs)."""
    f = run_dir / "follow-ups.json"
    if not f.exists():
        return ""
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if d.get("issue"):
        res = f", {d['resolved']} resolved" if d.get("resolved") else ""
        return f"Follow-ups: {d.get('lines', 0)}{res} → #{d['issue']}."
    if d.get("error"):
        return f"Follow-ups: not filed ({d['error'][:120]})."
    if d.get("skipped"):
        return "Follow-ups: off."
    return "Follow-ups: 0 (the PR has no `## Follow-ups` bullets)."


def pauses_min(pauses: list[dict], kind: str = "usage-limit") -> float:
    """Minutes the step spent paused: by the usage limit (1.1, A4) or with the daemon down
    (`kind="daemon-down"`, 1.4 V1: from the last heartbeat to the daemon's return)."""
    total = 0.0
    for p in pauses:
        if p.get("kind", "usage-limit") != kind:
            continue
        try:
            a, b = parse_time(p["from"]), parse_time(p["to"])
        except (KeyError, ValueError):
            continue
        total += max(0.0, (b - a).total_seconds() / 60)
    return total


REWRITE_WARN = 0.15  # 1.5 (C4): the plan's acceptance line


def cache_rewrites(data: dict, prof: list[dict]) -> dict:
    """1.5 (C4): cache writes beyond what the builder's sessions needed. A healthy session writes
    about its largest context once; the excess is context written again after the cache expired
    (a wait of more than 5 minutes outside `long_run wait` or the background checks)."""
    stats, models = data["stats"], data["models"]
    rows = [
        a for a in stats if base_agent(a) == "builder" and not a.startswith(PREFLIGHT)
    ]
    if not rows or not prof:
        return {}
    written = sum(
        stats[a]["cache_write"] + stats[a].get("cache_write_1h", 0) for a in rows
    )
    needed = sum(p["max"] for p in prof)
    excess = max(0, written - needed)
    weight = max((w for name, w in MODEL_WEIGHT for a in rows for m in models[a]
                  if name in m.lower()), default=1.0)  # fmt: skip
    units = 1.25 * weight * excess
    total = sum(cost_units(stats[a], models[a]) for a in rows) or 1.0
    return {"tokens": excess, "units": units, "share": units / total}


def rewrites_line(r: dict) -> str:
    if not r:
        return ""
    line = (
        f"Cache rewrites (builder): {r['units'] / 1000:,.0f}k units, "
        f"{100 * r['share']:.0f} % of the builder"
    )
    if r["share"] > REWRITE_WARN:
        line += (
            f" — **over {100 * REWRITE_WARN:.0f} %**: a wait longer than 5 min outside "
            "`long_run wait` or the background checks"
        )
    return line + "."


PLAN_STEP_SUBJECT = re.compile(r"\bP\d+\b")


def cost_record(data: dict, commits: list[dict], step_start: datetime | None) -> dict:
    """1.5 (B5): the step's totals for the next estimate (`estimate.py`): units of the step and of
    the preflight, minutes since the step started and plan steps committed."""
    stats, models = data["stats"], data["models"]
    step = pre = 0.0
    for agent, s in stats.items():
        if base_agent(agent) == "other":
            continue
        u = cost_units(s, models[agent])
        if agent.startswith(PREFLIGHT):
            pre += u
        else:
            step += u
    minutes = (
        (datetime.now(timezone.utc) - step_start).total_seconds() / 60
        if step_start
        else 0.0
    )
    plan = {
        m.group(0) for c in commits for m in PLAN_STEP_SUBJECT.finditer(c["subject"])
    }
    return {
        "units": round(step),
        "preflight_units": round(pre),
        "minutes": round(minutes, 1),
        "plan_steps": len(plan),
    }


def render(
    label: str,
    data: dict,
    commits: list[dict],
    window: str = "",
    waits: dict | None = None,
) -> str:
    """Markdown report."""
    stats, models = data["stats"], data["models"]
    has_1h = data.get("has_1h", False)
    cols = (
        "calls",
        "turns",
        "tool_calls",
        "wall_s",
        "input",
        "cache_write",
        "cache_read",
        "output",
        "cache_write_1h",
    )
    # The 1-hour column only when the usage reports the split: it shows whether the builder's
    # 1-hour cache TTL is really applied (cache writes in that column, not in the 5-minute one).
    w1h = " Cache write 1h |" if has_1h else ""
    rows = [
        "| Role | Calls | Turns | Tool calls | Wall time (min) | Input | Cache write |"
        + w1h
        + " Cache read | Output | Cost units | Share | 1st-turn cache hit | Models |",
        "|---|---|---|---|---|---|---|"
        + ("---|" if has_1h else "")
        + "---|---|---|---|---|---|",
    ]
    total = defaultdict(float)
    others = [a for a in row_order(stats) if base_agent(a) == "other"]
    order = [
        a
        for a in row_order(stats)
        if not a.startswith(PREFLIGHT) and base_agent(a) != "other"
    ]
    pre_order = [
        a
        for a in row_order(stats)
        if a.startswith(PREFLIGHT) and base_agent(a) != "other"
    ]
    units = {a: cost_units(stats[a], models[a]) for a in order}
    all_units = sum(units.values()) or 1.0
    for agent in order:
        s = stats[agent]
        for c in cols:
            total[c] += s.get(c, 0)
        rows.append(
            f"| {agent} | {int(s['calls'])} | {int(s['turns'])} | {int(s['tool_calls'])} | {s['wall_s'] / 60:.1f} | "
            f"{int(s['input']):,} | {int(s['cache_write']):,} | "
            + (f"{int(s.get('cache_write_1h', 0)):,} | " if has_1h else "")
            + f"{int(s['cache_read']):,} | {int(s['output']):,} | "
            f"{units[agent] / 1000:,.0f}k | {100 * units[agent] / all_units:.0f} % | "
            f"{first_hit(s)} | {', '.join(sorted(models[agent]))} |"
        )
    rows.append(
        f"| **total** | {int(total['calls'])} | {int(total['turns'])} | {int(total['tool_calls'])} | "
        f"{total['wall_s'] / 60:.1f} | {int(total['input']):,} | {int(total['cache_write']):,} | "
        + (f"{int(total['cache_write_1h']):,} | " if has_1h else "")
        + f"{int(total['cache_read']):,} | {int(total['output']):,} | {all_units / 1000:,.0f}k | 100 % | | |"
    )
    text = [
        f"# Process metrics — {label}",
        "",
        *rows,
        "",
        *model_warnings(models),
        *(
            [
                "Other sessions in the repository during the window (not Jaro, not counted): "
                + ", ".join(
                    f"{int(stats[a]['calls'])} call(s), {cost_units(stats[a], models[a]) / 1000:,.0f}k "
                    f"on {', '.join(sorted(models[a])) or '?'}"
                    for a in others
                )
                + "."
            ]
            if others
            else []
        ),
        (
            "Wall time is summed per call (the queue waits while the builder works). "
            "Output tokens include thinking."
        ),
        attribution_note(data.get("how", {})),
        split_line(units, commits),
    ]
    if waits:
        text.append(
            f"Waiting (not model work): long runs {waits.get('long_runs', 0):.1f} min · "
            f"waiting for Ángel's answer {waits.get('answer', 0):.1f} min"
            + (
                f" · waiting for the usage limit {waits['limit']:.1f} min"
                if waits.get("limit")
                else ""
            )
            + (f" · daemon down {waits['down']:.1f} min" if waits.get("down") else "")
            + (
                f" · laptop asleep during long runs {waits['asleep']:.1f} min"
                if waits.get("asleep")
                else ""
            )
            + "."
        )
    if pre_order:
        pre_units = {a: cost_units(stats[a], models[a]) for a in pre_order}
        text += [
            "",
            "## Queue preflight (every spec of this queue run, before the first step)",
            "",
            "| Role | Calls | Turns | Cost units | Models |",
            "|---|---|---|---|---|",
            *[
                f"| {a.removeprefix(PREFLIGHT)} | {int(stats[a]['calls'])} | {int(stats[a]['turns'])} | "
                f"{pre_units[a] / 1000:,.0f}k | {', '.join(sorted(models[a]))} |"
                for a in pre_order
            ],
            f"| **total** | | | {sum(pre_units.values()) / 1000:,.0f}k | |",
        ]
    if window:
        text.append(f"Window: {window}.")
    if commits:
        text += ["", "| Commit | Tests +/− | Other +/− |", "|---|---|---|"]
        for c in commits:
            text.append(
                f"| {c['subject']} | +{c['tests'][0]} / −{c['tests'][1]} | +{c['other'][0]} / −{c['other'][1]} |"
            )
    return "\n".join(text) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--since", required=True)
    ap.add_argument("--until")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--projects", default=str(Path.home() / ".claude" / "projects"))
    ap.add_argument("--base")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--label", default="run")
    ap.add_argument(
        "--step-start",
        help="start of the step (queue: started_at); earlier messages are the preflight",
    )
    ap.add_argument("--out")
    ap.add_argument(
        "--step-json",
        help="the step's .jaro/runs/N/step.json: only its builder sessions, and its pauses",
    )
    ap.add_argument(
        "--post-pr", type=int, help="also post the report as a comment on this PR"
    )
    ap.add_argument(
        "--issue", type=int, help="step issue: long-run and block-wait columns (v1.3.1)"
    )
    ap.add_argument(
        "--probe",
        action="store_true",
        help="also print one line per call (first-turn cache use and prompt start)",
    )
    a = ap.parse_args(argv)
    repo = Path(a.repo)
    folder = project_dir(Path(a.projects), repo)
    if not folder.is_dir():
        print(f"No transcripts at {folder}")
        return 1
    since = parse_time(a.since)
    until = parse_time(a.until) if a.until else None
    step = {}
    if a.step_json:
        try:
            step = json.loads(Path(a.step_json).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            step = {}
    data = collect(
        folder,
        since.astimezone(timezone.utc),
        until.astimezone(timezone.utc) if until else None,
        parse_time(a.step_start).astimezone(timezone.utc) if a.step_start else None,
        builder_sessions(repo),
        frozenset(step.get("sessions") or []),
    )
    commits = git_lines(repo, a.base, a.head) if a.base else []
    window = f"--since {a.since}" + (
        f" --until {a.until}"
        if a.until
        else f" (until {datetime.now().astimezone():%Y-%m-%dT%H:%M})"
    )
    waits = {}
    if a.issue:
        run_dir = (
            Path(a.out).parent if a.out else repo / ".jaro" / "runs" / str(a.issue)
        )
        waits["long_runs"] = long_runs_min(run_dir)
        try:
            import gh_rest

            waits["answer"] = waiting_min(gh_rest.issue_comments(a.issue), since)
        except Exception:  # noqa: BLE001 - metrics never fail on GitHub problems
            waits["answer"] = 0.0
        waits["limit"] = pauses_min(step.get("pauses") or [])
        waits["down"] = pauses_min(step.get("pauses") or [], "daemon-down")
        waits["asleep"] = long_runs_min(run_dir, asleep=True)
    report = render(a.label, data, commits, window, waits)
    if a.issue:
        fu = follow_ups_line(
            Path(a.out).parent if a.out else repo / ".jaro" / "runs" / str(a.issue)
        )
        if fu:
            report += "\n" + fu + "\n"
    if step.get("sessions"):
        raw_prof = context_profile(folder, list(step["sessions"]))
        rw = rewrites_line(cache_rewrites(data, raw_prof))
        if rw:
            report += "\n" + rw + "\n"
        prof = render_profile(raw_prof)
        if prof:
            report += "\n" + prof + "\n"
    if step.get("prefixes"):  # 1.4 (C2): what invalidates the first turn's cache
        uniq = list(dict.fromkeys(step["prefixes"]))
        report += (
            "\nBuilder prompt prefix: "
            + ", ".join(f"`{h}`" for h in uniq)
            + (" (changed between sessions)" if len(uniq) > 1 else "")
            + ".\n"
        )
    queue = (data.get("sessions") or {}).get(PREFLIGHT + "queue") or []
    if queue:
        pv = preflight_value(repo / ".jaro" / "runs")
        if pv:
            report += "\n" + pv + "\n"
        # 1.1.1: D1 left the queue session at 163k in 24 turns (186k before): what fills it.
        prof = render_profile(
            context_profile(folder, queue), "Queue session of the preflight"
        )
        if prof:
            report += "\n" + prof + "\n"
    probe = render_probe(data["probe"])
    if a.probe:
        report += "\n" + probe
    if a.issue and a.step_start:
        try:
            rec = cost_record(
                data, commits, parse_time(a.step_start).astimezone(timezone.utc)
            )
            d = Path(a.out).parent if a.out else repo / ".jaro" / "runs" / str(a.issue)
            (d / "cost.json").write_text(json.dumps(rec), encoding="utf-8")
        except (OSError, ValueError, KeyError):
            pass
    if a.out:
        Path(a.out).write_text(report, encoding="utf-8")
        # The per-call cache probe is always kept next to the report (diagnosis of prefix caching).
        (Path(a.out).parent / "probe.md").write_text(probe, encoding="utf-8")
    if (
        a.post_pr
    ):  # 1.3 (X3): post first; a failing print must never cost the PR its metrics
        import gh_rest  # local import: the script also works without gh for plain reports

        gh_rest.issue_comment(a.post_pr, report)
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
