"""Environment checks: runtime dependencies, optional extras and results layout."""

import importlib
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_runtime_dependencies_import() -> None:
    for name in ("numpy", "scipy", "scipy.optimize", "scipy.stats.qmc", "yaml", "matplotlib"):
        importlib.import_module(name)
    import numpy

    assert int(numpy.__version__.split(".")[0]) == 2


@pytest.mark.parametrize("name", ["pymoo", "openmdao"])
def test_optional_extras_import(name: str) -> None:
    pytest.importorskip(name)


def _check_ignore(relative_path: str) -> int:
    if shutil.which("git") is None:
        pytest.skip("git is not on PATH")
    result = subprocess.run(
        # --no-index: test the ignore rules even for tracked files (results/README.md)
        ["git", "check-ignore", "-q", "--no-index", relative_path],
        cwd=REPO_ROOT,
        capture_output=True,
        check=False,
    )
    return result.returncode


def test_raw_results_are_ignored() -> None:
    assert _check_ignore("results/q2_bpr/raw/sweep.csv") == 0


@pytest.mark.parametrize(
    "relative_path",
    [
        "results/q2_bpr/summary.csv",
        "results/q1_validation/summary.json",
        "results/q2_bpr/figures/bpr_sweep.png",
        "results/README.md",
    ],
)
def test_result_summaries_are_tracked(relative_path: str) -> None:
    assert _check_ignore(relative_path) == 1


# SPECIFICATIONS §4 *Boundaries*: only `studies/` and the `mdo.core` drivers import scipy.optimize.
_SCIPY_OPTIMIZE_ALLOWED = {Path("src/mdo/core/drivers.py")}


def test_scipy_optimize_only_in_core_drivers() -> None:
    """No module of ``src/`` outside the core drivers imports ``scipy.optimize`` (#22 review)."""
    offenders = []
    for path in sorted((REPO_ROOT / "src").rglob("*.py")):
        relative = path.relative_to(REPO_ROOT)
        if relative in _SCIPY_OPTIMIZE_ALLOWED:
            continue
        text = path.read_text(encoding="utf-8")
        if "from scipy.optimize" in text or "import scipy.optimize" in text:
            offenders.append(relative.as_posix())
    assert offenders == []
