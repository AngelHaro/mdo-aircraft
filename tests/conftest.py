"""Fixtures shared by the test folders."""

import functools
import importlib.util
from pathlib import Path

import pytest

REPO_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def q3_study():
    """Return the module of studies/q3_remodelled/run.py (studies is not a package)."""
    path = REPO_DIR / "studies" / "q3_remodelled" / "run.py"
    spec = importlib.util.spec_from_file_location("q3_remodelled_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def q3_fresh(q3_study, tmp_path_factory):
    """Return a function: part of the study -> folder of a fresh run of it.

    Each part takes minutes and is compared both with the prototype (tests/aircraft) and with the
    committed files (tests/studies), so it is run once per session.
    """

    @functools.cache
    def run(part):
        out = tmp_path_factory.mktemp(f"q3_{part}") / "new" / "folder"
        q3_study.main(["--out", str(out), "--only", part])
        return out

    return run
