"""Tests and lint for the Jaro builder, targeted and trimmed. 0 tokens.

  checks.py                 targeted: tests related to the files changed on the branch + lint of
                            those files (default; used by the builder in every iteration)
  checks.py --full          full test suite + full lint + smoke (before the review and after the fixes)
  checks.py --exclude F     tests that must not run now (repeatable): node ids or files owned by
                            later plan steps; in targeted mode the active run's expected_failing
                            list (if any) is added automatically; in both modes the run's
                            known_failing list (failures already on the base, accepted by Ángel)

Evidence: every run appends one line to .jaro/runs/<issue>/checks.jsonl (mode, ok, head_sha,
tree_id = fingerprint of the exact working tree, excluded tests, test counts, time).
step_commit.py --require-green and pr_check.py read it; the printed JSON is unchanged.

Smoke (--full only): the step spec's "Smoke:" line, else commands.smoke; skipped if neither.

Output: one JSON object with ok, the commands run and, for failures only, the last lines of the
output (at most --max-lines). Exit code 0 if everything passed, 1 otherwise.

Test selection (targeted): changed test files, plus test files whose name contains the stem of a
changed source file (test_<stem>.py / <stem>_test.py), plus test files that import a changed
module. If nothing matches, no tests run (reported as such). pytest commands get the files
appended; other runners use commands.test_files (with {files}) or, if it is empty, run the full
suite. Lint is limited to the changed Python files through commands.lint_files (with {files}) or by
replacing the trailing " ." of each "&&" segment of commands.lint; otherwise the full lint runs.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path, PurePosixPath

from jaro_lib import (
    checks_log_path,
    current_run,
    load_config,
    repo_root,
    run,
    tree_id,
)
from touches import changed_files

TEST_FILE = re.compile(r"(^|/)(test_[^/]+|[^/]+_test)\.py$")


def is_test_file(path: str) -> bool:
    return bool(TEST_FILE.search(path))


def module_of(path: str) -> str:
    """'crplanner/eval/catalogue.py' -> 'crplanner.eval.catalogue'."""
    p = PurePosixPath(path)
    parts = list(p.with_suffix("").parts)
    if parts and parts[0] in ("src", "lib"):
        parts = parts[1:]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def select_tests(changed: list[str], all_tests: list[str], read=None) -> list[str]:
    """Test files related to the changed files (see module docstring)."""
    read = read or (lambda f: Path(f).read_text(encoding="utf-8", errors="replace"))
    selected = {f for f in changed if is_test_file(f) and f in all_tests}
    sources = [f for f in changed if f.endswith(".py") and not is_test_file(f)]
    for src in sources:
        stem = PurePosixPath(src).stem
        mod = module_of(src)
        for t in all_tests:
            name = PurePosixPath(t).name
            if stem != "__init__" and (
                f"test_{stem}" in name or name.startswith(f"{stem}_test")
            ):
                selected.add(t)
                continue
            if not mod:
                continue
            try:
                text = read(t)
            except OSError:
                continue
            if re.search(
                rf"(^|\n)\s*(from\s+{re.escape(mod)}(\s|\.)|import\s+{re.escape(mod)}\b)",
                text,
            ):
                selected.add(t)
    return sorted(selected)


def files_command(
    full_cmd: str, files_cmd: str, files: list[str], md_files: list[str] = ()
) -> str | None:
    """Command limited to files: explicit files_cmd with {files}, or derived from a full command
    whose segments end in ' .' (e.g. 'ruff check . && ruff format --check .'); segments that do not
    end in ' .' are left to --full. None = not derivable.
    md_files go only to 'ruff format' segments (ruff formats the python blocks of Markdown; another
    tool could fail on a .md). Ruff segments get --force-exclude: a path passed explicitly would
    otherwise skip the project's exclude list and fail where the full run passes."""

    def with_files(seg: str, placeholder: str) -> str | None:
        seg_files = list(files) + (list(md_files) if "ruff format" in seg else [])
        if not seg_files:
            return None
        quoted = " ".join(shlex.quote(f) for f in seg_files)
        if re.search(r"\bruff\b", seg) and "--force-exclude" not in seg:
            quoted = "--force-exclude " + quoted
        if placeholder == "{files}":
            return seg.replace("{files}", quoted)
        return re.sub(r"\s\.$", lambda _: " " + quoted, seg)

    template = files_cmd or full_cmd
    segments = [s.strip() for s in template.split("&&") if s.strip()]
    if files_cmd:
        per_file = [with_files(s, "{files}") if "{files}" in s else s for s in segments]
    else:
        # Segments that do not take files (e.g. a docs build) are project-level checks: they run
        # in --full (final review), not in every iteration.
        per_file = [with_files(s, " .") for s in segments if re.search(r"\s\.$", s)]
    per_file = [s for s in per_file if s]
    return " && ".join(per_file) if per_file else None


def test_files_command(cfg: dict, files: list[str], exclude: list[str]) -> str | None:
    cmds = cfg.get("commands", {})
    full = cmds.get("test", "")
    quoted = " ".join(shlex.quote(f) for f in files)
    if cmds.get("test_files"):
        cmd = cmds["test_files"].replace("{files}", quoted)
    elif "pytest" in full:
        cmd = f"{full} {quoted}"
    else:
        return None
    return cmd + _pytest_excludes(cmd, exclude)


def _pytest_excludes(cmd: str, exclude: list[str]) -> str:
    if "pytest" not in cmd or not exclude:
        return ""
    out = []
    for e in exclude:
        flag = "--deselect" if "::" in e else "--ignore"
        out.append(f"{flag}={shlex.quote(e)}")
    return " " + " ".join(out)


def command_output(cmd: str, root: Path, max_lines: int, timeout: float = 600) -> str:
    """The last `max_lines` lines of a report command's output (stdout, then stderr), whatever its
    exit code. 1.1.1: `run_shell` keeps a tail only for failed commands, so a green
    `commands.results_summary` (1.1, C6) never reached the PR."""
    try:
        res = subprocess.run(
            cmd,
            cwd=str(root),
            shell=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return f"(timed out after {timeout:g} s)"
    lines = (res.stdout + "\n" + res.stderr).strip().splitlines()
    text = "\n".join(lines[-max_lines:])
    return text if res.returncode == 0 else f"{text}\n(exit {res.returncode})".strip()


SLOW_MARKER = re.compile(
    r"(?s)markers.{0,600}?\bslow\b|addinivalue_line\(\s*[\"']markers[\"']\s*,\s*[\"']slow"
)
DURATION = re.compile(r"^\s*([\d.]+)s\s+call\s+(\S+::\S+)")


def slow_registered(root: Path) -> bool:
    """1.5 (C2): the project registers the pytest marker `slow` (only then is it filtered out)."""
    for name in ("pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini", "conftest.py",
                 "tests/conftest.py"):  # fmt: skip
        f = root / name
        if f.is_file() and SLOW_MARKER.search(
            f.read_text(encoding="utf-8", errors="replace")
        ):
            return True
    return False


def with_slow_filter(cmd: str, root: Path) -> str:
    toks = cmd.split()
    marks = any(
        t == "-m" and toks[i + 1 : i + 2] != ["pytest"] for i, t in enumerate(toks)
    )
    if "pytest" not in cmd or marks or not slow_registered(root):
        return cmd
    return cmd + ' -m "not slow"'


PYTEST_LINE = re.compile(r"\bpytest\b[^\n]*")


def ci_runs_slow(root: Path) -> bool:
    """1.6 (T1): a workflow runs the `slow` tests: a pytest call without `not slow` (plain, or
    `-m slow` in a job of its own)."""
    wf = root / ".github" / "workflows"
    if not wf.is_dir():
        return False
    for f in wf.glob("*.y*ml"):
        text = f.read_text(encoding="utf-8", errors="replace")
        for m in PYTEST_LINE.finditer(text):
            line = m.group(0)
            if (
                "pip install" in text[max(0, m.start() - 40) : m.start()]
                or "not slow" in line
            ):
                continue
            return True
    return False


def slow_place(root: Path, cfg: dict) -> str:
    """'ci' (the full checks leave the `slow` tests to the CI, which runs them) or 'local'.
    `checks.slow_in: ci | local` wins; by default 'ci' when the marker is registered and a workflow
    runs them. 1.6 (T1): in 1.5 the full checks ran them twice per step on the laptop, repeating a
    study the step had just run there, while only another platform (the CI) could tell more."""
    forced = str((cfg.get("checks") or {}).get("slow_in") or "auto")
    if forced in ("ci", "local"):
        return forced if slow_registered(root) else "local"
    return "ci" if slow_registered(root) and ci_runs_slow(root) else "local"


def reusable_full(
    root: Path, cfg: dict, state: dict, exclude: list[str]
) -> dict | None:
    """1.6 (T2): the step's last green full checks of exactly this working tree, with the same
    excluded tests and the same place for the slow tests ({} if none): the checks are not run
    again on code they already passed (after a review with nothing to fix, for example)."""
    from jaro_lib import read_checks_log

    tree = tree_id(root)
    if not tree:
        return None
    slow = slow_place(root, cfg)
    for rec in reversed(read_checks_log(root, state.get("issue"))):
        if (
            rec.get("mode") == "full"
            and rec.get("ok")
            and rec.get("tree_id") == tree
            and sorted(rec.get("excluded") or []) == sorted(exclude)
            and rec.get("slow", "local") == slow
        ):
            return rec
    return None


def with_durations(cmd: str) -> str:
    return (
        cmd if "pytest" not in cmd or "--durations" in cmd else cmd + " --durations=15"
    )


def run_shell(cmd: str, root: Path, max_lines: int) -> dict:
    res = subprocess.run(
        cmd,
        cwd=str(root),
        shell=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    out = (res.stdout + "\n" + res.stderr).strip().splitlines()
    result = {"cmd": cmd, "ok": res.returncode == 0, "exit": res.returncode}
    summary = [
        ln
        for ln in out
        if re.search(r"\b(passed|failed|error|errors|no tests ran)\b", ln)
    ]
    if summary:
        result["summary"] = summary[-1].strip()
        for key in ("passed", "failed", "skipped", "error"):
            m = re.search(rf"(\d+) {key}", result["summary"])
            if m:
                result.setdefault("counts", {})[key] = int(m.group(1))
    failed_ids = []
    for ln in out:
        m = re.match(r"^(FAILED|ERROR) (\S+)", ln)
        if m and ("::" in m.group(2) or m.group(2).endswith(".py")):
            failed_ids.append(m.group(2))
    if failed_ids:
        result["failed_ids"] = list(dict.fromkeys(failed_ids))
    slowest = [
        (float(m.group(1)), m.group(2)) for ln in out if (m := DURATION.match(ln))
    ]
    if slowest:
        result["slowest"] = [{"test": t, "s": s} for s, t in slowest]
    if res.returncode != 0:
        keep = [
            ln
            for ln in out
            if re.search(
                r"(FAILED|ERROR|Error|error:|^E\s|assert|Traceback|"
                r"would reformat|\.py:\d+)",
                ln,
            )
        ]
        result["tail"] = "\n".join((keep or out)[-max_lines:])
    return result


def step_smoke(root: Path, state: dict) -> str:
    """The 'Smoke:' line of the active step spec ('' if absent or 'None')."""
    spec = state.get("spec") or ""
    p = root / spec if spec else None
    if not p or not p.is_file():
        return ""
    text = re.sub(r"<!--.*?-->", "", p.read_text(encoding="utf-8"), flags=re.DOTALL)
    m = re.search(r"(?mi)^Smoke:[ \t]*(.*?)[ \t]*$", text)
    if not m:
        return ""
    cmd = m.group(1).strip().strip("`").strip()
    if cmd.lower().rstrip(".") in ("", "none", "-", "n/a"):
        return ""
    from jaro_lib import expand_aliases, load_config

    issue = state.get("issue") or "x"
    # 1.3 (M3): aliases of the config, and `{run}` = a fresh folder of this run, so a smoke with an
    # output folder can run twice (commonroad-planner #32's fixed --out failed the second time).
    cmd = expand_aliases(cmd, load_config(root))
    return cmd.replace("{run}", f".jaro/runs/{issue}/smoke-{int(time.time())}")


def run_checks(
    root: Path,
    cfg: dict,
    state: dict,
    full: bool,
    exclude_extra: list[str] | None = None,
    base: str | None = None,
    max_lines: int = 60,
    smoke: str = "step",
    skip_slow: bool = False,
) -> dict:
    """smoke (--full only): 'step' = the spec's Smoke: line, else commands.smoke; 'project' = only
    commands.smoke (the base health check: the step's smoke tests code that does not exist yet)."""
    base = base or f"origin/{state.get('base', 'main')}"
    # Tests owned by later plan steps are expected to fail until then; at the end (--full) every
    # test must pass, so only explicit --exclude values and the base's known failures apply there.
    exclude = list(
        dict.fromkeys(
            (exclude_extra or [])
            + (state.get("known_failing") or [])
            + ([] if full else state.get("expected_failing") or [])
        )
    )
    cmds = cfg.get("commands", {})
    report: dict = {"mode": "full" if full else "targeted"}

    if full and not skip_slow:
        rec = reusable_full(root, cfg, state, exclude)
        if rec:  # 1.6 (T2)
            return {
                "mode": "full",
                "ok": True,
                "reused": {k: rec.get(k) for k in ("time", "head_sha", "duration_s")},
                "tests": {
                    "ok": True,
                    "counts": rec.get("counts") or {},
                    "summary": "reused: green on this exact tree",
                },
                "slow": rec.get("slow", "local"),
                "_excluded": exclude,
            }
    if full:
        test_cmd = with_durations(
            (cmds.get("test") or "") + _pytest_excludes(cmds.get("test") or "", exclude)
        )
        report["slow"] = slow_place(root, cfg)
        if (
            skip_slow or report["slow"] == "ci"
        ):  # 1.5.2 base check; 1.6 (T1) the CI runs them
            test_cmd = with_slow_filter(test_cmd, root)
        report["tests"] = (
            run_shell(test_cmd, root, max_lines)
            if cmds.get("test")
            else {"ok": True, "skipped": "no test command"}
        )
        report["lint"] = (
            run_shell(cmds["lint"], root, max_lines)
            if cmds.get("lint")
            else {"ok": True, "skipped": "no lint command"}
        )
        smoke_cmd = (step_smoke(root, state) if smoke == "step" else "") or cmds.get(
            "smoke", ""
        )
        if smoke_cmd:
            report["smoke"] = run_shell(smoke_cmd, root, max_lines)
    else:
        changed = [f for f in changed_files(base, root) if (root / f).exists()]
        report["changed"] = changed
        all_tests = [
            f
            for f in subprocess.run(
                ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                cwd=str(root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            ).stdout.splitlines()
            if is_test_file(f)
        ]
        with_root = lambda f: (root / f).read_text(encoding="utf-8", errors="replace")
        tests = [
            t for t in select_tests(changed, all_tests, with_root) if t not in exclude
        ]
        report["selected_tests"] = tests
        if not cmds.get("test"):
            report["tests"] = {"ok": True, "skipped": "no test command"}
        elif not tests:
            report["tests"] = {
                "ok": True,
                "skipped": "no tests related to the changed files",
            }
        else:
            cmd = test_files_command(cfg, tests, exclude)
            report["tests"] = run_shell(
                with_slow_filter(
                    cmd or (cmds["test"] + _pytest_excludes(cmds["test"], exclude)),
                    root,
                ),
                root,
                max_lines,
            )
        own = [f for f in changed if not f.startswith((".jaro/", ".olympus/"))]
        py = [f for f in own if f.endswith(".py")]
        lint_full = cmds.get("lint", "")
        lint_files = cmds.get("lint_files", "")
        # The final review runs 'ruff format --check .', which also formats the python blocks of
        # the changed Markdown (specs, docs): check them here so the failure shows up in P1.
        md = (
            [f for f in own if f.endswith(".md")]
            if "ruff format" in (lint_files or lint_full)
            else []
        )
        lint_cmd = files_command(lint_full, lint_files, py, md) if (py or md) else None
        if not lint_full:
            report["lint"] = {"ok": True, "skipped": "no lint command"}
        elif not (py or md):
            report["lint"] = {"ok": True, "skipped": "no Python files changed"}
        elif not py and not lint_cmd:
            # Only Markdown changed and the lint command cannot be limited to files.
            report["lint"] = {"ok": True, "skipped": "only Markdown changed"}
        else:
            report["lint"] = run_shell(lint_cmd or lint_full, root, max_lines)
    report["ok"] = all(
        report[k].get("ok", True) for k in ("tests", "lint", "smoke") if k in report
    )
    if full:  # 1.5 (C2): tests slow enough to leave out of every plan step's checks
        limit = float((cfg.get("checks") or {}).get("slow_s", 60))
        slow = [
            x["test"]
            for x in (report.get("tests") or {}).pop("slowest", [])
            if x["s"] >= limit
        ]
        if slow:
            report["slow_candidates"] = slow
    report["_excluded"] = exclude
    return report


def log_run(root: Path, issue, report: dict, duration_s: float = 0.0) -> dict:
    """Append the evidence line of this run to .jaro/runs/<issue>/checks.jsonl."""
    import datetime as dt

    rec = {
        "time": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": report["mode"],
        "ok": report["ok"],
        "head_sha": run(["git", "rev-parse", "HEAD"], cwd=root, check=False).strip(),
        "tree_id": tree_id(root),
        "excluded": report.get("_excluded", []),
        "counts": (report.get("tests") or {}).get("counts", {}),
        "smoke": None if "smoke" not in report else report["smoke"].get("ok"),
        **({"slow": report["slow"]} if report.get("slow") else {}),
        **({"reused": True} if report.get("reused") else {}),
        **({"duration_s": round(duration_s, 1)} if duration_s else {}),
    }
    with checks_log_path(root, issue).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")
    return rec


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--base", default=None)
    ap.add_argument("--exclude", action="append", default=[])
    ap.add_argument("--max-lines", type=int, default=60)
    ap.add_argument(
        "--wait", action="store_true", help="wait for checks running in the background"
    )
    raw = list(sys.argv[1:] if argv is None else argv)
    a = ap.parse_args(raw)
    root = repo_root()
    cfg = load_config(root)
    state = current_run(root) or {}
    if (
        a.full
        and not reusable_full(
            root,
            cfg,
            state,
            list(dict.fromkeys(a.exclude + (state.get("known_failing") or []))),
        )
    ):  # 1.5 (C1): a slow full suite runs in the background; 1.6 (T2): not one already green
        import bg

        own = [
            sys.executable,
            str(Path(__file__).resolve()),
            *(x for x in raw if x != "--wait"),
        ]
        code = bg.maybe(root, cfg, state.get("issue"), "checks-full", own, a.wait)
        if code is not None:
            return code
    t0 = time.time()
    report = run_checks(root, cfg, state, a.full, a.exclude, a.base, a.max_lines)
    try:
        log_run(root, state.get("issue"), report, time.time() - t0)
    except OSError:
        pass  # the evidence log never breaks the checks themselves
    report.pop("_excluded", None)
    sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
