"""Keep Jaro up to date without Ángel. 0 tokens.

  self_update.py check            {"local": "1.1.0", "remote": "1.2.0", "newer": true}
  self_update.py apply [--commit] if the plugin repo has a newer version:
                                    1. updates the installed plugin when the `claude` CLI exists
                                       (best effort; not available inside cloud sessions)
                                    2. downloads the plugin from GitHub and refreshes this repo's
                                       copy with its sync_vendor.py (scripts, general
                                       conventions, method, prompts; solo mode also agents, skills
                                       and settings)
                                    3. --commit (solo mode): commits the refreshed copy on the
                                       current branch as "chore: sync Jaro <version>"

The queue runs `apply --commit` right after a step branch is created, so the update travels in
that step's PR and nothing is ever committed to main. A version merged in the plugin repo
in the middle of a session arrives the same way before the next step.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from gh_rest import api
from jaro_lib import emit, jaro_dir, load_config, repo_root, run

MARKETPLACE = (
    "angel"  # Ángel's marketplace (AngelHaro/skills) lists jaro with a GitHub source
)


def version_tuple(v: str) -> tuple:
    out = []
    for part in (v or "0").strip().split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        out.append(int(digits) if digits else 0)
    return tuple(out)


def local_version(root: Path) -> str:
    p = jaro_dir(root) / "plugin-version"
    return p.read_text(encoding="utf-8").strip() if p.exists() else "0"


def remote_version(repo: str) -> tuple[str, str]:
    meta = api("GET", f"repos/{repo}")
    branch = meta["default_branch"]
    content = api(
        "GET", f"repos/{repo}/contents/.claude-plugin/plugin.json?ref={branch}"
    )
    data = json.loads(base64.b64decode(content["content"]).decode("utf-8"))
    return data["version"], branch


def download(repo: str, branch: str, dest: Path) -> Path:
    raw = subprocess.run(
        ["gh", "api", f"repos/{repo}/tarball/{branch}"], capture_output=True, check=True
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        members = [
            m
            for m in tar.getmembers()
            if not (m.name.startswith("/") or ".." in m.name)
        ]
        tar.extractall(dest, members=members)
    tops = [p for p in dest.iterdir() if p.is_dir()]
    return tops[0]


def update_installed_plugin() -> bool:
    if not shutil.which("claude"):
        return False
    ok = True
    for cmd in (
        ["claude", "plugin", "marketplace", "update", MARKETPLACE],
        ["claude", "plugin", "update", f"jaro@{MARKETPLACE}"],
    ):
        ok &= subprocess.run(cmd, capture_output=True, check=False).returncode == 0
    return ok


def apply(root: Path, cfg: dict, commit: bool) -> dict:
    repo = cfg.get("plugin_repo", "AngelHaro/jaro")
    remote, branch = remote_version(repo)
    local = local_version(root)
    result = {
        "local": local,
        "remote": remote,
        "newer": version_tuple(remote) > version_tuple(local),
    }
    if not result["newer"]:
        return result
    result["installed_plugin_updated"] = update_installed_plugin()
    with tempfile.TemporaryDirectory() as tmp:
        plugin = download(repo, branch, Path(tmp))
        res = subprocess.run(
            [
                sys.executable,
                str(plugin / "scripts" / "sync_vendor.py"),
                "--mode",
                cfg.get("mode", "solo"),
                "--project",
                str(root),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if res.returncode != 0:
            return {**result, "ok": False, "error": res.stderr.strip()[-1500:]}
        try:
            synced = json.loads(res.stdout)
        except json.JSONDecodeError:
            synced = {}
        if synced.get("claude_md"):
            result["claude_md"] = synced["claude_md"]
    result["synced"] = True
    if commit and cfg.get("mode") != "team":
        run(
            ["git", "add", "-A", ".jaro", ".claude", ".gitignore"],
            cwd=root,
            check=False,
        )
        for extra in ("pyproject.toml", "ruff.toml", ".ruff.toml"):
            if (root / extra).exists():
                run(["git", "add", extra], cwd=root, check=False)
        if run(["git", "diff", "--cached", "--name-only"], cwd=root).strip():
            run(["git", "commit", "-m", f"chore: sync Jaro {remote}"], cwd=root)
            result["committed"] = True
    return {**result, "ok": True}


SYNC_PREFIX = "jaro/sync-"
SYNC_FILE = (
    "sync-branch.json"  # .jaro/runs/: the open sync PR the steps of this run stack on
)


def sync_branch(root: Path) -> str:
    """1.3 (X6): the branch of an open sync PR ('' if none or merged): ready steps start from it
    instead of `main`, so the queue runs the new Jaro from its first step."""
    from jaro_lib import runs_dir

    f = runs_dir(root) / SYNC_FILE
    try:
        info = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    branch = info.get("branch") or ""
    if not branch:
        return ""
    try:
        import gh_rest as gh

        pr = gh.pr_view(int(info["pr"])) if info.get("pr") else {}
        if pr and pr.get("state") != "OPEN":
            f.unlink(missing_ok=True)
            return ""
    except Exception:  # noqa: BLE001, S110 - offline: keep the branch, the step still runs
        pass
    exists = run(
        ["git", "ls-remote", "--heads", "origin", branch], cwd=root, check=False
    )
    return branch if exists.strip() else ""


def apply_pr(root: Path, cfg: dict) -> dict:
    """1.3 (X6, K3): before the preflight, a newer plugin is synced in a PR of its own
    (`jaro/sync-<version>`), not inside the first step's PR (mdo-aircraft #58 carried
    `chore: sync Jaro 1.2.0`). The queue's steps stack on it until Ángel merges it."""
    repo = cfg.get("plugin_repo", "AngelHaro/jaro")
    remote, _ = remote_version(repo)
    local = local_version(root)
    if version_tuple(remote) <= version_tuple(local):
        return {"ok": True, "local": local, "remote": remote, "newer": False}
    back = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root).strip()
    branch = f"{SYNC_PREFIX}{remote}"
    run(["git", "fetch", "origin"], cwd=root, check=False)
    run(["git", "checkout", "-B", branch, "origin/main"], cwd=root)
    res = apply(root, cfg, commit=True)
    if not res.get("ok") or not res.get("committed"):
        run(["git", "checkout", back], cwd=root, check=False)
        return {**res, "ok": bool(res.get("ok")), "pr": None}
    run(["git", "push", "-u", "origin", branch], cwd=root, check=False)
    pr = None
    try:
        import gh_rest as gh

        made = gh.pr_create(
            title=f"Sync Jaro {remote}",
            body=f"Jaro {local} → {remote} (`/jaro:sync`, before the queue's preflight). "
            "Merge it first: the queue's steps are stacked on this branch until then.",
            base="main",
            head=branch,
        )
        pr = made.get("number")
    except Exception as exc:  # noqa: BLE001 - the branch is pushed; the PR can be opened by hand
        res["pr_error"] = str(exc)[:200]
    from jaro_lib import runs_dir

    (runs_dir(root) / SYNC_FILE).write_text(
        json.dumps({"branch": branch, "pr": pr, "version": remote}), encoding="utf-8"
    )
    run(["git", "checkout", back], cwd=root, check=False)
    return {**res, "ok": True, "branch": branch, "pr": pr}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["check", "apply", "apply-pr"])
    ap.add_argument("--commit", action="store_true")
    a = ap.parse_args(argv)
    root = repo_root()
    cfg = load_config(root)
    try:
        if a.cmd == "check":
            remote, _ = remote_version(cfg.get("plugin_repo", "AngelHaro/jaro"))
            local = local_version(root)
            emit(
                {
                    "local": local,
                    "remote": remote,
                    "newer": version_tuple(remote) > version_tuple(local),
                }
            )
        elif a.cmd == "apply-pr":
            emit(apply_pr(root, cfg))
        else:
            emit(apply(root, cfg, a.commit))
    except Exception as exc:  # noqa: BLE001 - an update problem must never stop the queue
        emit({"ok": False, "error": str(exc)[:1500]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
