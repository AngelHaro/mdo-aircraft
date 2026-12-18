"""Provenance of a result file: the git commit and the hash of its configuration.

Every study writes both next to its numbers (SPECIFICATIONS §4, *Data, configuration and inputs*).
"""

import hashlib
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path


def _git(repo_dir: str | os.PathLike[str], *arguments: str) -> str:
    """Run a git command and return its output; OSError or CalledProcessError if it fails."""
    completed = subprocess.run(
        ["git", *arguments],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return completed.stdout.strip()


def git_commit(repo_dir: str | os.PathLike[str] = ".") -> str:
    """Return the SHA of the checked-out commit.

    Parameters
    ----------
    repo_dir : str or os.PathLike
        A directory of the repository.

    Returns
    -------
    str
        40 hexadecimal characters, with ``"-dirty"`` appended if tracked files have uncommitted
        changes (untracked files do not count); ``"unknown"`` if git fails.
    """
    try:
        sha = _git(repo_dir, "rev-parse", "HEAD")
        changes = _git(repo_dir, "status", "--porcelain", "--untracked-files=no")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return f"{sha}-dirty" if changes else sha


def config_hash(paths: Sequence[str | os.PathLike[str]], root: str | os.PathLike[str] = ".") -> str:
    """SHA-256 of a set of configuration files, equal on every platform.

    The files are taken in the order of their POSIX path relative to ``root``. Each one adds that
    path, a NUL byte and its content with CRLF replaced by LF, so a Windows checkout
    (``core.autocrlf``) and a Linux one give the same hash.

    Parameters
    ----------
    paths : Sequence[str or os.PathLike]
        Files inside ``root``, absolute or relative to it, in any order.
    root : str or os.PathLike

    Returns
    -------
    str
        64 hexadecimal characters.

    Raises
    ------
    FileNotFoundError
        A path that does not exist.
    ValueError
        A path outside ``root``.
    """
    base = Path(root).resolve()
    files = {}
    for path in paths:
        file = (base / path).resolve()
        files[file.relative_to(base).as_posix()] = file
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(files[name].read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()
