"""Shared helpers for Jaro scripts.

Standard library only, so every script runs on a fresh Python 3.9+ on
Windows, macOS, Linux and in Claude Code cloud sessions.

Configuration: .jaro/config.yml; if it does not exist, .olympus/config.yml (a repository
that used AI Olympus works without migrating). Run state always lives in .jaro/runs/.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


def utf8_stdio() -> None:
    """1.3 (X1): every Jaro script writes UTF-8, whatever the console or the file it writes to.
    On Windows a redirected stdout uses the ANSI code page (cp1252): the 1.2 daemon died in
    mdo-aircraft on the first log line with "→" (`#6 → <PR url>`), right after each PR, and
    `jaro_metrics.py` died on its `print` before posting (no metrics on #58, #59, #61)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if (getattr(stream, "encoding", "") or "").lower().replace(
                "-", ""
            ) != "utf8":
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


utf8_stdio()

JARO_DIR = ".jaro"
LEGACY_DIR = ".olympus"  # AI Olympus config, read when .jaro/config.yml is missing
CONFIG_NAME = "config.yml"
RUNS_DIR = "runs"
CURRENT_RUN = "current.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "mode": "solo",  # solo | team
    "language": "en",  # language of generated artifacts
    # 1.5 (B1): language of the preflight questions to Ángel (plain words; the spec stays English)
    "preflight": {"language": "en"},
    "python_cmd": "python3",
    # test: full suite; test_files: same runner limited to files ({files});
    # lint: full lint; lint_files: lint limited to files ({files}). Empty = derive or use full.
    # smoke: an end-to-end command on a small input, run by checks.py --full after tests and lint
    # (a step spec's own "Smoke:" line wins over it).
    "commands": {
        "test": "",
        "test_files": "",
        "lint": "",
        "lint_files": "",
        "smoke": "",
    },
    # base_health: run the full checks on the base when a step starts (cached per base commit).
    "checks": {"base_health": True},
    # second_opinion: off (default) | codex = one read-only Codex review of the branch, given to
    # the builder next to the reviewer's findings (skipped if codex is missing; never blocks).
    # summarize_globs / summarize_kb: data and generated files that review_bundle.py summarises
    # instead of showing their diff; max_diff_kb: size cap of the diff it prints (code first).
    "review": {
        "second_opinion": "off",
        "summarize_globs": [],
        "summarize_kb": 200,
        "max_diff_kb": 60,
    },
    # The builder: one headless `claude -p` session per step (jaro_step.py).
    # cache_ttl: prompt-cache lifetime of its session: "5m" (default; "auto" of 1.0.3 means 5m) or
    # "1h"; passed as promptCacheTtl and CLAUDE_CODE_PROMPT_CACHE_TTL. lean_context: no skills, no MCP servers
    # and only the built-in tools it uses.
    "builder": {
        "model": "opus",
        "effort": "medium",
        "cache_ttl": "5m",
        "lean_context": True,
        # 1.1 (E1): each plan step in a new session with a short hand-off, instead of one session
        # that carries every earlier read and test output (half of block B's cost).
        "session_per_plan_step": False,  # 1.2 (H7)
    },
    # 1.1 (D3): the bullets of each PR's "## Follow-ups" go to one issue per milestone ("issue")
    # or nowhere ("off").
    "follow_ups": "issue",
    # 1.1.1: the chain report at the end of a queue run ("issue" or "off").
    "chain_report": "issue",
    # 1.3 (M1): at the end of a run with ≥ 2 PRs, one reviewer pass over their instructions for
    # people and the docs they touched ("auto" or "off").
    "chain_review": "auto",
    # 1.3 (M3): names the repository's rules use for commands (`PYCR: /path/to/python`), expanded
    # in the spec's Smoke line; PY is always python_cmd.
    "aliases": {},
    # 1.2 (F1): inside WSL, a Windows-side wsl.exe stays attached while the daemon runs.
    "wsl_keepalive": True,
    "commit_format": "S{impl} #{issue} {step}: {summary}",
    "branch_format": "s{impl:02d}-{issue}-{slug}",
    "paths": {
        "steps": "plans",  # one step spec per issue: plans/<issue>-<slug>.md
        "plans": "plans",  # legacy (v1.0/v1.1) plan files
        "decisions": "decisions",
        "log": "log",
        "specs": ["SPECIFICATIONS.md", "docs/knowledge/spec"],
        "contracts": [],
    },
    "member": {"initials": "", "levels": {"C": 3, "D": 3, "W": 3}, "slots": 0},
    "pr": {"ready": True, "large_file_kb": 100},
    "decisions": {"obvious_without_asking": True, "data_facts": "accept"},
    "gates": {"long_run_minutes": 45},
    "iterations": {"max_per_plan_step": 3},
    "notifications": {"progress": True},  # low-priority progress pings (0 tokens)
    "claim_command": "",  # team mode: e.g. scripts/claim.sh
    "plugin_repo": "AngelHaro/jaro",
    "approved_packages": [],
}

# AI Olympus keys that Jaro ignores when it reads .olympus/config.yml.
LEGACY_IGNORED = ("tiers", "agents_tier", "queue_model", "lessons", "plugin_repo")


# --------------------------------------------------------------------------- #
# Minimal YAML subset (mappings, block lists, inline lists, scalars, comments)
# --------------------------------------------------------------------------- #
def _scalar(text: str) -> Any:
    t = text.strip()
    if t == "" or t in ("~", "null", "Null", "NULL"):
        return None
    if t in ("true", "True", "TRUE", "yes", "on"):
        return True
    if t in ("false", "False", "FALSE", "no", "off"):
        return False
    if (t.startswith('"') and t.endswith('"')) or (
        t.startswith("'") and t.endswith("'")
    ):
        inner = t[1:-1]
        return inner.replace('\\"', '"') if t[0] == '"' else inner.replace("''", "'")
    if t.startswith("[") and t.endswith("]"):
        body = t[1:-1].strip()
        if not body:
            return []
        return [_scalar(p) for p in _split_inline(body)]
    if t.startswith("{") and t.endswith("}"):
        body = t[1:-1].strip()
        out: dict[str, Any] = {}
        for part in _split_inline(body):
            if ":" in part:
                k, v = part.split(":", 1)
                out[k.strip().strip("\"'")] = _scalar(v)
        return out
    if re.fullmatch(r"-?\d+", t):
        return int(t)
    if re.fullmatch(r"-?\d+\.\d*", t):
        return float(t)
    return t


def _split_inline(body: str) -> list[str]:
    parts, depth, cur, quote = [], 0, "", None
    for ch in body:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
            cur += ch
        elif ch in "[{":
            depth += 1
            cur += ch
        elif ch in "]}":
            depth -= 1
            cur += ch
        elif ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _strip_comment(line: str) -> str:
    out, quote = "", None
    for i, ch in enumerate(line):
        if quote:
            out += ch
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out += ch
    return out.rstrip()


def parse_yaml(text: str) -> Any:
    """Parse the YAML subset Jaro writes. Raises ValueError on anything else."""
    lines = []
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise ValueError("tabs are not allowed for indentation")
        stripped = _strip_comment(raw)
        if stripped.strip():
            lines.append((len(stripped) - len(stripped.lstrip()), stripped.strip()))
    if not lines:
        return {}
    value, idx = _parse_block(lines, 0, lines[0][0])
    if idx != len(lines):
        raise ValueError(f"unexpected indentation near: {lines[idx][1]!r}")
    return value


def _parse_block(lines, idx, indent):
    if lines[idx][1].startswith("- ") or lines[idx][1] == "-":
        return _parse_list(lines, idx, indent)
    return _parse_map(lines, idx, indent)


def _parse_map(lines, idx, indent):
    out: dict[str, Any] = {}
    while idx < len(lines):
        ind, content = lines[idx]
        if ind < indent:
            break
        if ind > indent:
            raise ValueError(f"unexpected indentation near: {content!r}")
        m = re.match(r'^("[^"]*"|\'[^\']*\'|[^:]+?)\s*:(\s+(.*))?$', content)
        if not m:
            raise ValueError(f"expected 'key: value' near: {content!r}")
        key = m.group(1).strip().strip("\"'")
        rest = (m.group(3) or "").strip()
        idx += 1
        if rest:
            out[key] = _scalar(rest)
        elif idx < len(lines) and lines[idx][0] > indent:
            out[key], idx = _parse_block(lines, idx, lines[idx][0])
        elif (
            idx < len(lines)
            and lines[idx][0] == indent
            and lines[idx][1].startswith("- ")
        ):
            out[key], idx = _parse_list(lines, idx, indent)
        else:
            out[key] = None
    return out, idx


def _parse_list(lines, idx, indent):
    out: list[Any] = []
    while idx < len(lines):
        ind, content = lines[idx]
        if ind != indent or not (content.startswith("- ") or content == "-"):
            break
        item = content[2:].strip() if content != "-" else ""
        idx += 1
        if (
            item
            and re.match(r'^[^"\'\[{][^:]*:\s', item + " ")
            and not item.startswith("http")
        ):
            # "- key: value" -> mapping item; following deeper lines belong to it
            sub = [(indent + 2, item)]
            while idx < len(lines) and lines[idx][0] > indent:
                sub.append(lines[idx])
                idx += 1
            val, _ = _parse_map(sub, 0, indent + 2)
            out.append(val)
        elif item:
            out.append(_scalar(item))
        elif idx < len(lines) and lines[idx][0] > indent:
            val, idx = _parse_block(lines, idx, lines[idx][0])
            out.append(val)
        else:
            out.append(None)
    return out, idx


def dump_yaml(data: Any, indent: int = 0) -> str:
    pad = " " * indent
    out: list[str] = []
    if isinstance(data, dict):
        for k, v in data.items():
            if (
                isinstance(v, dict)
                and v
                or (
                    isinstance(v, list)
                    and v
                    and any(isinstance(x, (dict, list)) for x in v)
                )
            ):
                out.append(f"{pad}{k}:")
                out.append(dump_yaml(v, indent + 2))
            else:
                out.append(f"{pad}{k}: {_fmt(v)}")
    elif isinstance(data, list):
        for v in data:
            if isinstance(v, dict):
                first = True
                for k, vv in v.items():
                    prefix = f"{pad}- " if first else f"{pad}  "
                    first = False
                    if isinstance(vv, (dict, list)) and vv and not _flat(vv):
                        out.append(f"{prefix}{k}:")
                        out.append(dump_yaml(vv, indent + 4))
                    else:
                        out.append(f"{prefix}{k}: {_fmt(vv)}")
            else:
                out.append(f"{pad}- {_fmt(v)}")
    return "\n".join(x for x in out if x != "")


def _flat(v: Any) -> bool:
    return isinstance(v, list) and all(not isinstance(x, (dict, list)) for x in v)


def _fmt(v: Any) -> str:
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(_fmt(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {_fmt(x)}" for k, x in v.items()) + "}"
    s = str(v)
    if (
        s == ""
        or re.search(r"[:#\[\]{},&*!|>'\"%@`]", s)
        or s.strip() != s
        or s.lower() in ("true", "false", "null", "yes", "no", "on", "off")
        or re.fullmatch(r"-?\d+(\.\d*)?", s)
    ):
        return '"' + s.replace('"', '\\"') + '"'
    return s


# --------------------------------------------------------------------------- #
# Repo, config and run state
# --------------------------------------------------------------------------- #
def repo_root(start: str | os.PathLike | None = None) -> Path:
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if start is None and env:
        return Path(env).resolve()
    p = Path(start or os.getcwd()).resolve()
    for cand in [p, *p.parents]:
        if (cand / ".git").exists():
            return cand
    return p


def deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def jaro_dir(root: Path | None = None) -> Path:
    return (root or repo_root()) / JARO_DIR


def config_path(root: Path | None = None) -> Path:
    """.jaro/config.yml, or .olympus/config.yml when only that one exists."""
    root = root or repo_root()
    own = root / JARO_DIR / CONFIG_NAME
    legacy = root / LEGACY_DIR / CONFIG_NAME
    return legacy if (not own.exists() and legacy.exists()) else own


def is_legacy_config(root: Path | None = None) -> bool:
    return config_path(root).parent.name == LEGACY_DIR


def is_jaro_project(root: Path | None = None) -> bool:
    return config_path(root).exists()


def load_config(root: Path | None = None) -> dict:
    path = config_path(root)
    if not path.exists():
        return deep_merge(DEFAULT_CONFIG, {})
    data = parse_yaml(path.read_text(encoding="utf-8")) or {}
    if path.parent.name == LEGACY_DIR:
        data = {k: v for k, v in data.items() if k not in LEGACY_IGNORED}
        review = dict(data.get("review") or {})
        review.pop("second_opinion", None)  # Olympus default was codex; Jaro's is off
        data["review"] = review
    return deep_merge(DEFAULT_CONFIG, data)


def runs_dir(root: Path | None = None) -> Path:
    d = jaro_dir(root) / RUNS_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


# --------------------------------------------------------------------------- evidence
def tree_id(root: Path) -> str:
    """Exact fingerprint of the working tree, untracked files included (ignored files and
    .jaro/runs/ excluded). Uses a copy of the index, never the real one."""
    import shutil
    import tempfile

    index = Path(run(["git", "rev-parse", "--git-path", "index"], cwd=root).strip())
    if not index.is_absolute():
        index = root / index
    with tempfile.TemporaryDirectory() as tmp:
        tmp_index = Path(tmp) / "index"
        if index.exists():
            shutil.copy2(index, tmp_index)
        env = dict(os.environ, GIT_INDEX_FILE=str(tmp_index))
        for cmd in (
            ["git", "add", "-A"],
            ["git", "rm", "-r", "-q", "--cached", "--ignore-unmatch", ".jaro/runs"],
            ["git", "rm", "-r", "-q", "--cached", "--ignore-unmatch", ".olympus/runs"],
        ):
            subprocess.run(
                cmd, cwd=str(root), env=env, capture_output=True, check=False
            )
        res = subprocess.run(
            ["git", "write-tree"],
            cwd=str(root),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    return res.stdout.strip()


def checks_log_path(root: Path, issue: int | str | None) -> Path:
    d = runs_dir(root) / (str(issue) if issue else "manual")
    d.mkdir(parents=True, exist_ok=True)
    return d / "checks.jsonl"


def read_checks_log(root: Path, issue: int | str | None) -> list[dict]:
    p = checks_log_path(root, issue)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def green_for_tree(root: Path, issue: int | str | None, tree: str) -> dict | None:
    """The last green checks run recorded for exactly this working tree, if any."""
    for rec in reversed(read_checks_log(root, issue)):
        if rec.get("ok") and rec.get("tree_id") == tree:
            return rec
    return None


def record_prefixes(cfg: dict) -> tuple[tuple[str, ...], set[str]]:
    """Paths that only hold records (session logs, step specs, decisions, STRATEGY.md): a change
    there cannot change what the checks test."""
    paths = cfg.get("paths", {})
    dirs = tuple(
        str(paths.get(k, k)).rstrip("/") + "/" for k in ("log", "steps", "decisions")
    )
    return dirs, {"STRATEGY.md"}


def changed_paths(root: Path, a: str, b: str) -> list[str] | None:
    """Files that differ between two trees or commits; None if either is unknown."""
    if not a or not b:
        return None
    for rev in (a, b):
        if not run(["git", "cat-file", "-t", rev], cwd=root, check=False).strip():
            return None
    out = run(["git", "diff", "--name-only", a, b], cwd=root, check=False)
    return [f for f in out.splitlines() if f]


def only_records(cfg: dict, files: list[str]) -> bool:
    dirs, names = record_prefixes(cfg)
    return all(f.startswith(dirs) or f in names for f in files)


def commit_of_tree(root: Path, tree: str, rev: str = "HEAD", depth: int = 30) -> str:
    """The newest of the last `depth` commits of `rev` whose tree is exactly `tree` ('' if none)."""
    if not tree:
        return ""
    out = run(
        ["git", "log", f"-n{depth}", "--format=%H %T", rev], cwd=root, check=False
    ).splitlines()
    for line in out:
        sha, _, t = line.partition(" ")
        if t == tree:
            return sha
    return ""


def green_run_covering(root: Path, cfg: dict, rev: str = "HEAD") -> dict | None:
    """A green full checks run of any step whose tested tree equals `rev`'s, or differs from it
    only in records. 1.0.5: a step stacked on the PR just opened reuses the run its builder
    recorded, instead of running the whole suite again on the same code (commonroad-planner #16:
    ~4 min before its builder could start)."""
    base = runs_dir(root)
    if not base.is_dir():
        return None
    logs = sorted(
        base.glob("*/checks.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    for log in logs[:5]:
        for rec in reversed(read_checks_log(root, log.parent.name)):
            if rec.get("mode") != "full" or not rec.get("ok") or rec.get("excluded"):
                continue
            tested = rec.get("tree_id") or rec.get("head_sha") or ""
            files = changed_paths(root, tested, rev)
            if files is not None and only_records(cfg, files):
                return rec
    return None


def current_run(root: Path | None = None) -> dict | None:
    p = jaro_dir(root) / RUNS_DIR / CURRENT_RUN
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def write_current_run(data: dict | None, root: Path | None = None) -> None:
    p = runs_dir(root) / CURRENT_RUN
    if data is None:
        if p.exists():
            p.unlink()
        return
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def repo_slug(root: Path | None = None) -> str:
    """owner/name of the origin remote, or the folder name."""
    try:
        url = run(["git", "remote", "get-url", "origin"], cwd=root, check=False).strip()
    except FileNotFoundError:
        url = ""
    m = re.search(r"[:/]([^/:]+/[^/]+?)(\.git)?$", url)
    return m.group(1) if m else (root or repo_root()).name


# --------------------------------------------------------------------------- #
# Subprocess helpers
# --------------------------------------------------------------------------- #
def run(
    cmd: list[str],
    cwd: Path | None = None,
    check: bool = True,
    input_text: str | None = None,
) -> str:
    res = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if check and res.returncode != 0:
        raise RuntimeError(
            f"{' '.join(cmd)} failed ({res.returncode}): {res.stderr.strip()}"
        )
    return res.stdout


def emit(data: Any) -> None:
    sys.stdout.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def slugify(text: str, max_len: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:max_len].rstrip("-") or "step"


# --------------------------------------------------------------------------- #
# Issue body fields (Blocked by / Touches / Needs / Plan / Implementation)
# --------------------------------------------------------------------------- #
FIELD_RE = re.compile(
    r"^\s*(Blocked by|After|Touches|Needs|Spec|Plan|Implementation|Done when|Runs if)\s*:\s*(.*)$",
    re.IGNORECASE | re.MULTILINE,
)


def parse_issue_fields(body: str) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for m in FIELD_RE.finditer(body or ""):
        key = m.group(1).lower().replace(" ", "_")
        fields[key] = m.group(2).strip()
    blocked = fields.get("blocked_by", "none")
    fields["blocked_by"] = (
        []
        if blocked.lower() in ("", "none", "-")
        else [int(x) for x in re.findall(r"#(\d+)", blocked)]
    )
    # 1.6 (D3): `After: #N` orders a step after #N without using anything #N writes. It waits and
    # stacks like `Blocked by`, but an unmet criterion of #N never stops it (see queue_consumers).
    after = fields.get("after", "none")
    fields["after"] = (
        []
        if after.lower() in ("", "none", "-")
        else [int(x) for x in re.findall(r"#(\d+)", after)]
    )
    fields["order_after"] = list(dict.fromkeys(fields["blocked_by"] + fields["after"]))
    touches = fields.get("touches", "")
    fields["touches"] = [
        t.strip().strip("`")
        for t in re.split(r"[,\s]+", touches)
        if t.strip().strip("`")
    ]
    impl = fields.get("implementation", "")
    m = re.search(r"S(\d+(?:\.\d+)?)", impl)
    fields["impl"] = m.group(1) if m else "0"
    return fields


# --------------------------------------------------------------------------- processes (1.2)
def _win_pid_alive(pid: int) -> bool | None:
    """Windows: ask the kernel, not `tasklist`. None if the API cannot answer."""
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.GetExitCodeProcess.argtypes = (
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
        )
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            # 87 = invalid parameter: no such process; 5 = access denied: it exists
            return ctypes.get_last_error() == 5
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return None
            return code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    except (OSError, AttributeError, ValueError):
        return None


def _tasklist_alive(pid: int) -> bool:
    """Fallback: `tasklist` in CSV, decoded in the console's OEM code page (never UTF-8: a
    Spanish Windows prints «INFORMACIÓN: no hay tareas…» in cp850, which broke the 1.1 daemon)."""
    res = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        encoding="oem" if os.name == "nt" else "utf-8",
        errors="replace",
        check=False,
    )
    for line in (res.stdout or "").splitlines():
        cells = [c.strip('"') for c in line.split('","')]
        if len(cells) > 1 and cells[1].strip('"') == str(pid):
            return True
    return False


PROBE_HOSTS = ("api.github.com", "api.anthropic.com")


def online(timeout: float = 5.0) -> bool:
    """1.6 (R-c): whether this machine reaches GitHub or the Claude API (a TCP connection to port
    443; through the configured proxy when there is one). `JARO_ONLINE` (1/0) overrides it in tests
    and for a dry run. A failed look is offline: the callers only wait and look again."""
    forced = os.environ.get("JARO_ONLINE", "").strip()
    if forced in ("0", "1"):
        return forced == "1"
    import socket
    import urllib.error
    import urllib.request

    proxy = urllib.request.getproxies().get("https")
    for host in PROBE_HOSTS:
        try:
            if proxy:
                req = urllib.request.Request(f"https://{host}", method="HEAD")
                urllib.request.urlopen(req, timeout=timeout).close()
            else:
                socket.create_connection((host, 443), timeout=timeout).close()
            return True
        except urllib.error.HTTPError:
            return True  # an HTTP answer is a connection
        except Exception:  # noqa: BLE001, S112 - try the next host
            continue
    return False


def pid_alive(pid) -> bool:
    """Whether a process exists, on every OS, without parsing localised text (1.2).
    Never os.kill on Windows: there it terminates the process. On POSIX it also reaps the
    process if it is our own finished child."""
    try:
        pid = int(str(pid).strip())
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        alive = _win_pid_alive(pid)
        return _tasklist_alive(pid) if alive is None else alive
    try:
        os.waitpid(pid, os.WNOHANG)
    except (ChildProcessError, OSError, ValueError):
        pass
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, ValueError):
        return False
    return True


# --------------------------------------------------------------------------- detached processes (1.3)
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def py_env(extra: dict | None = None) -> dict:
    """Environment for a Python child of Jaro: UTF-8 in and out (1.3, X1)."""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env.update(extra or {})
    return env


def spawn_detached(cmd: list[str], cwd: Path | str | None = None, stdout=None, stderr=None,
                   env: dict | None = None) -> subprocess.Popen:  # fmt: skip
    """Start a process that outlives its caller (the daemon, the builder, a long run).

    Windows (1.3, W1/W2): a new process group with its own *hidden* console
    (`CREATE_NO_WINDOW`), never `DETACHED_PROCESS`. A process without a console makes Windows open
    a visible console for every console program it starts (git, python, claude): hundreds of
    windows that Ángel closed, killing what was behind them. Children inherit the hidden console.
    It also asks to leave the caller's job (`CREATE_BREAKAWAY_FROM_JOB`), so closing the terminal
    or the Claude Code session that started it does not take it down; a job that forbids that
    answers "access denied", and the process is started inside it instead.
    POSIX: a new session (`setsid`), out of the terminal's process group and its SIGHUP."""
    kw: dict = {
        "cwd": str(cwd) if cwd else None,
        "stdin": subprocess.DEVNULL,
        "stdout": stdout if stdout is not None else subprocess.DEVNULL,
        "stderr": stderr if stderr is not None else subprocess.DEVNULL,
        "env": env,
    }
    if os.name != "nt":
        return subprocess.Popen(cmd, start_new_session=True, **kw)
    base = CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    try:
        return subprocess.Popen(
            cmd, creationflags=base | CREATE_BREAKAWAY_FROM_JOB, **kw
        )
    except OSError:
        return subprocess.Popen(cmd, creationflags=base, **kw)


# --------------------------------------------------------------------------- smoke lines (1.3, M3)
ALIAS_RE = re.compile(r"(?:^|&&|\|\||;|\|)\s*([A-Z][A-Z0-9_]{1,})(?=\s)")


def expand_aliases(cmd: str, cfg: dict) -> str:
    """Replace the aliases of `.jaro/config.yml` (`aliases: {PYCR: <python>}`) in a command line.
    A repository's rules may call its Python `PYCR`; no shell knows that name (commonroad-planner
    #131: the builder had to patch its spec's smoke line, outside Touches)."""
    aliases = dict(cfg.get("aliases") or {})
    py = cfg.get("python_cmd") or ""
    if py:
        aliases.setdefault("PY", py)

    def sub(m):
        name = m.group(1)
        if name not in aliases:
            return m.group(0)
        return m.group(0).replace(name, str(aliases[name]), 1)

    return ALIAS_RE.sub(sub, cmd)


def unknown_aliases(cmd: str, cfg: dict) -> list[str]:
    known = set((cfg.get("aliases") or {}).keys()) | {"PY"}
    return [n for n in ALIAS_RE.findall(cmd) if n not in known]
