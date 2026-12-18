"""Commit and configuration hash recorded by the studies (step spec #32, *Interfaces*)."""

import hashlib
import re
import subprocess

import pytest

from mdo.common.provenance import config_hash, git_commit


def test_config_hash_order_and_change(tmp_path):
    (tmp_path / "sub").mkdir()
    first, second = tmp_path / "b.yaml", tmp_path / "sub" / "a.yaml"
    first.write_bytes(b"x_nd: 1\ny_nd: 2\n")
    second.write_bytes(b"z_nd: 3\n")
    # The byte stream of the contract, written by hand.
    expected = hashlib.sha256(b"b.yaml\0x_nd: 1\ny_nd: 2\nsub/a.yaml\0z_nd: 3\n").hexdigest()
    assert config_hash([first, second], tmp_path) == expected
    assert config_hash([second, first], tmp_path) == expected
    assert config_hash(["sub/a.yaml", "b.yaml"], tmp_path) == expected  # relative to root

    first.write_bytes(b"x_nd: 1\r\ny_nd: 2\r\n")  # a Windows checkout of the same file
    assert config_hash([first, second], tmp_path) == expected

    first.write_bytes(b"x_nd: 1\ny_nd: 3\n")  # one byte
    assert config_hash([first, second], tmp_path) != expected

    with pytest.raises(FileNotFoundError):
        config_hash([first, tmp_path / "missing.yaml"], tmp_path)


def test_git_commit_formats(tmp_path, monkeypatch):
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):  # set inside git hooks
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    outside = tmp_path / "outside"
    outside.mkdir()
    assert git_commit(outside) == "unknown"
    assert git_commit(tmp_path / "missing") == "unknown"

    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*arguments):
        identity = ["-c", "user.name=test", "-c", "user.email=test@example.invalid"]
        subprocess.run(["git", *identity, *arguments], cwd=repo, check=True, capture_output=True)

    git("init")
    tracked = repo / "tracked.txt"
    tracked.write_text("1\n")
    git("add", "tracked.txt")
    git("-c", "commit.gpgsign=false", "commit", "-m", "first")
    clean = git_commit(repo)
    assert re.fullmatch(r"[0-9a-f]{40}", clean)
    (repo / "untracked.txt").write_text("new\n")
    assert git_commit(repo) == clean  # untracked files do not make the tree dirty
    tracked.write_text("2\n")
    assert git_commit(repo) == f"{clean}-dirty"
