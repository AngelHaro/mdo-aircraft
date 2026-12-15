"""Environment checks: runtime dependencies, optional extras and results layout."""

import importlib

import pytest


def test_runtime_dependencies_import() -> None:
    for name in ("numpy", "scipy", "scipy.optimize", "scipy.stats.qmc", "yaml", "matplotlib"):
        importlib.import_module(name)
    import numpy

    assert int(numpy.__version__.split(".")[0]) == 2


@pytest.mark.parametrize("name", ["pymoo", "openmdao"])
def test_optional_extras_import(name: str) -> None:
    pytest.importorskip(name)
