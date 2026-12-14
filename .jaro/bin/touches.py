"""Touches zones (spec §7): free, justified, prohibited.

Usage:
  touches.py classify [--base REF] [--touches a,b] [--json]
      Classifies every file changed on the current branch (committed since
      merge-base with REF, staged, unstaged and untracked) using the touches of
      the active run (.jaro/runs/current.json) unless --touches is given.
"""

from __future__ import annotations

import argparse
import fnmatch
from pathlib import PurePosixPath

from jaro_lib import current_run, emit, load_config, repo_root, run

ALWAYS_PROHIBITED = [
    "AGENTS.md",
    "TEAM.md",
    ".github/",
    ".env",
    ".env.*",
    "scripts/claim.sh",
]
ALWAYS_FREE = [
    "tests/",
    "test/",
    "docs/",
    "README.md",
    "COMMANDS.md",
    "decisions/",
    "log/",
    ".jaro/",
    ".olympus/",
]


def norm(path: str) -> str:
    p = path.replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    return p


def matches(path: str, pattern: str) -> bool:
    path, pattern = norm(path), norm(pattern)
    if not pattern:
        return False
    if any(ch in pattern for ch in "*?["):
        return fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(
            path, pattern.rstrip("/") + "/*"
        )
    if pattern.endswith("/"):
        return path.startswith(pattern)
    return path == pattern or path.startswith(pattern + "/")


def classify(
    path: str,
    touches: list[str],
    cfg: dict,
    issue: int | None = None,
    other_touches: list[str] | None = None,
    allow_spec_fix: bool = False,
) -> str:
    """Return 'free', 'justified' or 'prohibited' for one path."""
    p = norm(path)
    prohibited = list(ALWAYS_PROHIBITED)
    prohibited += cfg.get("paths", {}).get("contracts", []) or []
    if not allow_spec_fix:
        prohibited += cfg.get("paths", {}).get("specs", []) or []
    prohibited += other_touches or []
    # Own touches win over another step's touches only if not a protected file.
    if any(matches(p, t) for t in touches) and not any(
        matches(p, x) for x in ALWAYS_PROHIBITED
    ):
        own_specific = max((len(norm(t)) for t in touches if matches(p, t)), default=0)
        other_specific = max(
            (len(norm(t)) for t in (other_touches or []) if matches(p, t)), default=-1
        )
        if own_specific >= other_specific:
            return "free"
    if any(matches(p, x) for x in prohibited):
        return "prohibited"
    paths = cfg.get("paths", {})
    for folder in (paths.get("steps", "steps"), paths.get("plans", "plans")):
        if issue is not None and matches(
            p, f"{folder}/{issue}-*"
        ):  # the step's own spec / plan
            return "free"
    if norm(p) == "STRATEGY.md":  # the step's one line (close_step.py)
        return "free"
    if any(matches(p, x) for x in ALWAYS_FREE):
        return "free"
    if PurePosixPath(p).name.startswith("test_") or PurePosixPath(p).name.endswith(
        ("_test.py", ".test.ts", ".test.js")
    ):
        return "free"
    return "justified"


def changed_files(base: str, root) -> list[str]:
    files: set[str] = set()
    mb = run(["git", "merge-base", base, "HEAD"], cwd=root, check=False).strip()
    if mb:
        files.update(
            run(
                ["git", "diff", "--name-only", mb, "HEAD"], cwd=root, check=False
            ).split()
        )
    files.update(run(["git", "diff", "--name-only"], cwd=root, check=False).split())
    files.update(
        run(["git", "diff", "--name-only", "--cached"], cwd=root, check=False).split()
    )
    files.update(
        run(
            ["git", "ls-files", "--others", "--exclude-standard"], cwd=root, check=False
        ).split()
    )
    return sorted(norm(f) for f in files if f)


def classify_all(root, cfg: dict, run_state: dict, base: str, touches=None) -> dict:
    """Every file the branch changed, by zone: free / justified / prohibited."""
    touches = [t for t in (touches or run_state.get("touches", [])) if t]
    result: dict = {"free": [], "justified": [], "prohibited": []}
    for f in changed_files(base, root):
        result[
            classify(
                f,
                touches,
                cfg,
                run_state.get("issue"),
                run_state.get("other_touches", []),
                run_state.get("allow_spec_fix", False),
            )
        ].append(f)
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("classify")
    c.add_argument("--base", default="origin/main")
    c.add_argument("--touches", default=None)
    a = ap.parse_args()
    root = repo_root()
    cfg = load_config(root)
    run_state = current_run(root) or {}
    emit(
        classify_all(
            root, cfg, run_state, a.base, a.touches.split(",") if a.touches else None
        )
    )


if __name__ == "__main__":
    main()
