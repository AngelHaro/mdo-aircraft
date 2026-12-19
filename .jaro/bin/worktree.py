"""The queue in its own git worktree, so Ángel's copy of the repository stays free (1.5, B3).
Deterministic: 0 tokens. Opt-in per project: `worktree: {enabled: true}` in .jaro/config.yml.

  worktree.py ensure [--name N]     create or reuse ~/.jaro/worktrees/<project>, print its path
  worktree.py remove [--name N] [--force]
  worktree.py status [--name N]

- One fixed path per project (the builder's prompt prefix contains paths: a fixed one keeps its
  cache warm across steps).
- Ignored folders the builder needs (`worktree.link`, by default `.venv` and `venv` when they
  exist) are linked from Ángel's copy: a symlink on Linux/WSL, a directory junction on Windows
  (no administrator rights needed).
- The run state stays in Ángel's copy: the worktree's `.jaro/runs` is a link to it, so the
  builder's relative paths, `jaro status`, the hub, takeover and the metrics all see one folder.
- `remove` runs when the queue ends: only when nothing would be lost (clean tree, no local commit
  that is not on the remote); otherwise the worktree is kept and the reason returned. Links are
  removed first, so their targets are never touched.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path

from jaro_lib import emit, load_config, repo_root

DEFAULT_LINKS = (".venv", "venv")
RUNS = ".jaro/runs"  # always linked


def home() -> Path:
    return Path(os.environ.get("JARO_HOME") or Path.home() / ".jaro")


def path_for(name: str) -> Path:
    return home() / "worktrees" / name


def enabled(cfg: dict) -> bool:
    return bool((cfg.get("worktree") or {}).get("enabled"))


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)  # fmt: skip


def main_checkout(root: Path) -> Path:
    """The main working copy of a repository, from any of its worktrees."""
    common = _git(
        root, "rev-parse", "--path-format=absolute", "--git-common-dir"
    ).stdout.strip()
    return Path(common).parent if common else root


def _is_worktree_of(root: Path, wt: Path) -> bool:
    out = _git(root, "worktree", "list", "--porcelain").stdout
    want = str(wt.resolve())
    return any(
        ln.startswith("worktree ") and str(Path(ln[9:]).resolve()) == want
        for ln in out.splitlines()
    )


def make_link(target: Path, link: Path) -> None:
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def is_link(p: Path) -> bool:
    if p.is_symlink():
        return True
    is_junction = getattr(p, "is_junction", None)  # Python 3.12+
    if is_junction:
        return is_junction()
    try:  # older Python on Windows: a junction is a reparse point
        return bool(
            os.lstat(p).st_file_attributes & 0x400
        )  # FILE_ATTRIBUTE_REPARSE_POINT
    except (AttributeError, OSError):
        return False


def unlink(p: Path) -> None:
    """Remove a link without touching what it points to."""
    if p.is_symlink():
        p.unlink()
    else:
        os.rmdir(p)  # a junction: removes the link only


def links(root: Path, cfg: dict) -> list[str]:
    wanted = (cfg.get("worktree") or {}).get("link") or list(DEFAULT_LINKS)
    (root / RUNS).mkdir(parents=True, exist_ok=True)
    return [RUNS, *(x for x in wanted if (root / x).exists() and x != RUNS)]


def ensure(root: Path, name: str, cfg: dict | None = None) -> dict:
    cfg = cfg if cfg is not None else load_config(root)
    wt = path_for(name)
    if wt.exists() and not _is_worktree_of(root, wt):
        return {"ok": False, "error": f"{wt} exists and is not a worktree of {root}"}
    created = False
    if not wt.exists():
        wt.parent.mkdir(parents=True, exist_ok=True)
        r = _git(root, "worktree", "add", "--detach", str(wt), "HEAD")
        if r.returncode != 0:
            return {"ok": False, "error": (r.stderr or r.stdout)[-400:]}
        created = True
    linked = []
    for rel in links(root, cfg):
        dst = wt / rel
        if is_link(dst):
            continue
        if dst.is_dir() and rel == RUNS and not any(dst.iterdir()):
            dst.rmdir()  # an empty runs folder made before the link
        elif dst.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            make_link((root / rel).resolve(), dst)
            linked.append(rel)
        except OSError as exc:
            return {"ok": False, "error": f"cannot link {rel}: {exc}", "path": str(wt)}
    return {"ok": True, "path": str(wt), "created": created, "linked": linked}


def what_would_be_lost(wt: Path, linked: list[str]) -> str:
    st = [
        ln for ln in _git(wt, "status", "--porcelain").stdout.splitlines()
        if ln[3:].rstrip("/") not in linked and not ln[3:].startswith(".jaro/runs")
    ]  # fmt: skip
    if st:
        return f"{len(st)} uncommitted file(s)"
    unpushed = _git(
        wt, "log", "--branches", "--not", "--remotes", "--oneline"
    ).stdout.strip()
    if unpushed:
        return f"{len(unpushed.splitlines())} commit(s) not pushed"
    return ""


def remove(root: Path, name: str, force: bool = False, cfg: dict | None = None) -> dict:
    wt = path_for(name)
    main = main_checkout(root)
    if not wt.exists():
        _git(main, "worktree", "prune")
        return {"ok": True, "removed": False, "detail": "no worktree"}
    cfg = cfg if cfg is not None else load_config(main)
    wanted = [RUNS, *((cfg.get("worktree") or {}).get("link") or DEFAULT_LINKS)]
    linked = [x for x in dict.fromkeys(wanted) if is_link(wt / x)]
    lost = what_would_be_lost(wt, linked)
    if lost and not force:
        return {
            "ok": True,
            "removed": False,
            "kept": str(wt),
            "detail": f"kept: {lost}",
        }
    for rel in linked:
        unlink(wt / rel)
    r = _git(main, "worktree", "remove", "--force", str(wt))
    if r.returncode != 0:  # e.g. Windows: a process still has it as its folder
        return {
            "ok": False,
            "removed": False,
            "kept": str(wt),
            "detail": (r.stderr or "")[-300:],
        }
    _git(main, "worktree", "prune")
    if wt.exists():
        shutil.rmtree(wt, ignore_errors=True)
    return {"ok": True, "removed": True, "detail": f"removed {wt}"}


def wait_exit(pid: int, timeout_s: float = 600, step_s: float = 2.0) -> None:
    import time

    from jaro_step import _alive

    end = time.time() + timeout_s
    while _alive(pid) and time.time() < end:
        time.sleep(step_s)


def left_behind(root: Path, name: str) -> str:
    """The worktree path if it exists while no queue of the project runs ('' otherwise)."""
    wt = path_for(name)
    if not wt.exists():
        return ""
    from projects import _queue_running

    return "" if _queue_running(main_checkout(root)) else str(wt)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=["ensure", "remove", "status"])
    ap.add_argument("--name", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument(
        "--after-pid", type=int, default=0, help="wait for this process to exit"
    )
    ap.add_argument(
        "--notify", action="store_true", help="phone line when the worktree is kept"
    )
    a = ap.parse_args(argv)
    if a.after_pid:
        wait_exit(a.after_pid)
    root = main_checkout(repo_root())
    name = a.name or root.name
    if a.action == "ensure":
        res = ensure(root, name)
    elif a.action == "remove":
        res = remove(root, name, a.force)
        if a.notify and res.get("kept"):
            from notify import notify_event

            notify_event(root, "queue", None,
                         f"Worktree de la cola conservado: {res.get('detail')}"[:300])  # fmt: skip
    else:
        res = {"ok": True, "path": str(path_for(name)), "exists": path_for(name).exists(),
               "left_behind": left_behind(root, name)}  # fmt: skip
    emit(res)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
