"""Detect changes in the repository's rule files (spec §10.1). 0 tokens.

rules_hash.py check    -> {"changed": bool, "files": [...]}
rules_hash.py update   -> stores the current hash in .jaro/state/rules.hash (not versioned)
rules_hash.py commit   -> solo mode: commits the config file, when the queue refreshed it from
                          changed rules, on the current (step) branch, so that update never leaks
                          into a step commit; refuses on the base branches (main/master).

1.1 (D2): the hash is local state, outside git. In 1.0.x it was committed as
"chore: update Jaro rules hash" on step branches and every stacked PR carried that commit
(commonroad-planner #20 and #19). A hash stored at the old place (.jaro/rules.hash) is still read.
"""

from __future__ import annotations

import argparse
import hashlib

from jaro_lib import config_path, emit, jaro_dir, load_config, repo_root, run

RULE_FILES = [
    "AGENTS.md",
    "CLAUDE.md",
    "TEAM.md",
    "CONTRIBUTING.md",
    "COMMANDS.md",
    "SPECIFICATIONS.md",
    ".github/CODEOWNERS",
    ".github/pull_request_template.md",
    ".github/PULL_REQUEST_TEMPLATE.md",
]


def compute(root) -> tuple[str, list[str]]:
    h = hashlib.sha256()
    present = []
    for rel in RULE_FILES:
        p = root / rel
        if p.exists():
            present.append(rel)
            h.update(rel.encode())
            h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest(), present


def store_path(root):
    return jaro_dir(root) / "state" / "rules.hash"


def stored(root) -> str:
    for f in (store_path(root), jaro_dir(root) / "rules.hash"):
        if f.exists():
            return f.read_text(encoding="utf-8").strip()
    return ""


def commit(root, store=None) -> dict:
    """Commit the config refreshed from changed rules on the current branch (solo mode only).
    The hash itself is never committed."""
    if load_config(root).get("mode") == "team":
        return {"committed": False, "reason": "team mode"}
    branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root).strip()
    if branch in ("main", "master", "HEAD"):
        return {"committed": False, "reason": f"refusing to commit on {branch}"}
    rels = [
        rel
        for rel in (config_path(root).relative_to(root).as_posix(),)
        if run(["git", "status", "--porcelain", "--", rel], cwd=root).strip()
    ]
    if not rels:
        return {"committed": False, "reason": "unchanged"}
    run(["git", "add", "--", *rels], cwd=root)
    run(
        [
            "git",
            "commit",
            "-m",
            "chore: refresh Jaro config from the repo rules",
            "--",
            *rels,
        ],
        cwd=root,
    )
    return {"committed": True, "files": rels}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["check", "update", "commit"])
    a = ap.parse_args()
    root = repo_root()
    digest, files = compute(root)
    if a.cmd == "commit":
        emit(commit(root))
        return
    if a.cmd == "update":
        store = store_path(root)
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(digest, encoding="utf-8")
        emit({"updated": True, "files": files})
        return
    emit({"changed": stored(root) != digest, "files": files})


if __name__ == "__main__":
    main()
