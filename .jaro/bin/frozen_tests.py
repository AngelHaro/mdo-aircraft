"""Frozen tests: a committed test may only change with a stated reason (v1.0.2). 0 tokens.

Once a test is in a commit (an earlier plan step of this step, or the base), the builder must not
edit or delete it to make the checks pass: the test is the oracle of a criterion it no longer
controls. `step_commit.py` calls `frozen_changes()` before it writes anything and refuses the
commit when a committed test changed, unless `--allow-test-change "<reason>"` is given; the reason
goes into the commit as a `Test-change:` trailer, and `review_bundle.py` lists every trailer of
the branch for the reviewer (and Ángel, in the PR history).

What is frozen, per Python test file (`checks.is_test_file`) of HEAD:
  * every top-level function and class, and every method of a top-level class;
  * every top-level assignment (expected values, parameter tables, `pytestmark`), by target name.
Imports, docstrings and formatting never count: items are compared as `ast.dump` without
positions, with docstrings removed. Adding new tests, helpers or files is always free.
"""

from __future__ import annotations

import ast
import copy
from pathlib import Path

from checks import is_test_file
from jaro_lib import run

TRAILER = "Test-change:"


def _strip_docstring(node: ast.AST) -> ast.AST:
    body = getattr(node, "body", None)
    if (
        isinstance(body, list)
        and body
        and isinstance(body[0], ast.Expr)
        and isinstance(getattr(body[0], "value", None), ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        node.body = body[1:] or [ast.Pass()]
    return node


def _dump(node: ast.AST) -> str:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        node = _strip_docstring(node)
    return ast.dump(node, annotate_fields=True, include_attributes=False)


def _targets(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
        targets = [node.target]
    else:
        return []
    names = []
    for t in targets:
        for sub in ast.walk(t):
            if isinstance(sub, ast.Name):
                names.append(sub.id)
    return names


def collect_items(source: str) -> dict[str, str] | None:
    """Frozen items of one test file: qualified name -> normalised AST. None if it does not parse."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    items: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            items[node.name] = _dump(node)
        elif isinstance(node, ast.ClassDef):
            methods = [
                n
                for n in node.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            for m in methods:
                items[f"{node.name}::{m.name}"] = _dump(m)
            rest = [n for n in node.body if n not in methods]
            shell = copy.copy(node)
            shell.body = rest or [ast.Pass()]
            items[node.name] = _dump(shell)
        else:
            for name in _targets(node):
                items[name] = _dump(node)
    return items


def compare(path: str, old: str, new: str | None) -> list[str]:
    """Node ids ('path::name') of the frozen items of `old` that `new` changed or removed.
    `new` None = the file was deleted. A file that no longer parses counts as all changed."""
    before = collect_items(old)
    if not before:
        return []  # nothing frozen (empty, or HEAD itself did not parse)
    after = collect_items(new) if new is not None else {}
    if after is None:
        after = {}
    return [f"{path}::{k}" for k, v in before.items() if after.get(k) != v]


def frozen_changes(root: Path) -> list[str]:
    """Frozen items of HEAD that the working tree (staged or not) changed or removed."""
    out = run(
        ["git", "diff", "--name-status", "--no-renames", "HEAD"], cwd=root, check=False
    )
    changed: list[str] = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) != 2:
            continue
        status, path = parts[0][:1], parts[1]
        if status not in ("M", "D") or not is_test_file(path):
            continue
        old = run(["git", "show", f"HEAD:{path}"], cwd=root, check=False)
        file = root / path
        new = file.read_text(encoding="utf-8") if file.exists() else None
        changed += compare(path, old, new)
    return sorted(changed)


def trailer(changes: list[str], reason: str) -> str:
    """The commit-message trailer that records an allowed change (one line)."""
    reason = " ".join(reason.split())
    return f"{TRAILER} {', '.join(changes)} — {reason}"


def branch_test_changes(root: Path, base: str) -> list[dict]:
    """Every `Test-change:` trailer of the branch since its merge-base with origin/<base>."""
    start = run(
        ["git", "merge-base", f"origin/{base}", "HEAD"], cwd=root, check=False
    ).strip()
    if not start:
        return []
    log = run(
        ["git", "log", "--format=%h%x00%s%x00%B%x1e", f"{start}..HEAD"],
        cwd=root,
        check=False,
    )
    found = []
    for entry in log.split("\x1e"):
        fields = entry.strip("\n").split("\x00")
        if len(fields) != 3:
            continue
        sha, subject, body = fields
        for ln in body.splitlines():
            if ln.startswith(TRAILER):
                found.append(
                    {
                        "commit": sha,
                        "subject": subject,
                        "change": ln[len(TRAILER) :].strip(),
                    }
                )
    return found


def hint() -> str:
    return (
        "A committed test changed. Restore it (git checkout HEAD -- <file>) and fix the code; "
        "if the test itself is wrong (the spec says otherwise, or the review asked for a "
        'stronger test), commit again with --allow-test-change "<reason>": the reason goes '
        "into the commit and the reviewer judges it."
    )
