"""Second opinion on the whole branch by Codex, read-only. Never blocks. 0 Claude tokens.

  second_opinion.py --issue N [--base main] [--timeout 540]

Off (review.second_opinion: off), Codex not installed or not logged in, a timeout, a quota error
or unreadable output -> {"ok": true, "skipped": "<why>"}. Otherwise Codex reviews
`git diff origin/<base>...HEAD` against the step spec in a read-only sandbox and writes its findings
(title, file_line, evidence, severity) to .jaro/runs/<N>/second-opinion.json:
{"ok": true, "found": n, "file": "<that file>"}. The final reviewer judges every finding; Codex never
decides anything on its own.

The timeout (9 min by default) stays under the 10-minute limit of one tool call.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from jaro_lib import current_run, emit, load_config, repo_root, runs_dir

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["findings"],
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "file_line", "evidence", "severity"],
                "properties": {
                    "title": {"type": "string"},
                    "file_line": {"type": "string"},
                    "evidence": {"type": "string"},
                    "severity": {
                        "type": "string",
                        "enum": ["blocker", "major", "minor"],
                    },
                },
            },
        }
    },
}

PROMPT = """You are a second reviewer of one finished step of a project. Read-only: change nothing.
Run `git diff origin/{base}...HEAD` (and open the files it touches if you need context) and compare the
change with the step spec below. Report only defects with evidence: a `file:line` and the concrete input
or scenario that makes it fail, or the spec sentence it breaks. No style, naming or preference comments,
no suggestions without a failing case. An empty list is a good answer when you find no defect.
severity: blocker = wrong result, crash or spec not met; major = will fail later or under a stated
condition; minor = a small real fault.

STEP SPEC
{spec}
"""


def skipped(why: str) -> dict:
    return {"ok": True, "skipped": why}


def review(root: Path, cfg: dict, issue: int, base: str, timeout: int) -> dict:
    mode = str(cfg.get("review", {}).get("second_opinion", "codex")).lower()
    if mode in ("off", "false", "no", ""):
        return skipped("off in the Jaro config (review.second_opinion)")
    codex = shutil.which("codex")
    if not codex:
        return skipped("codex is not installed")
    status = subprocess.run(
        [codex, "login", "status"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if status.returncode != 0:
        return skipped("codex is not logged in (run `codex login`)")
    state = current_run(root) or {}
    spec_rel = state.get("spec") or ""
    spec = (
        (root / spec_rel).read_text(encoding="utf-8")
        if spec_rel and (root / spec_rel).exists()
        else "(no step spec found)"
    )
    out_dir = runs_dir(root) / str(issue)
    out_dir.mkdir(parents=True, exist_ok=True)
    schema = out_dir / "second-opinion.schema.json"
    schema.write_text(json.dumps(SCHEMA), encoding="utf-8")
    result = out_dir / "second-opinion.json"
    if result.exists():
        result.unlink()
    cmd = [
        codex,
        "exec",
        "--sandbox",
        "read-only",
        "--ephemeral",
        "--color",
        "never",
        "-C",
        str(root),
        "--output-schema",
        str(schema),
        "-o",
        str(result),
        "-",
    ]
    try:
        res = subprocess.run(
            cmd,
            input=PROMPT.format(base=base, spec=spec[:60000]),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return skipped(f"codex took longer than {timeout} s")
    if res.returncode != 0:
        tail = (res.stderr or res.stdout).strip().splitlines()[-3:]
        return skipped("codex failed: " + " | ".join(tail)[:300])
    try:
        findings = json.loads(result.read_text(encoding="utf-8"))["findings"]
    except (OSError, ValueError, KeyError, TypeError):
        return skipped("codex output unreadable")
    result.write_text(json.dumps({"findings": findings}, indent=1), encoding="utf-8")
    return {"ok": True, "found": len(findings), "file": str(result.relative_to(root))}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--issue", type=int, required=True)
    ap.add_argument("--base", default="main")
    ap.add_argument("--timeout", type=int, default=540)
    a = ap.parse_args(argv)
    root = repo_root()
    try:
        emit(review(root, load_config(root), a.issue, a.base, a.timeout))
    except Exception as exc:  # noqa: BLE001 - a second opinion never breaks the step
        emit(skipped(f"error: {exc}"[:300]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
