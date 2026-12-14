"""Smoke test: the package imports and exposes its version."""

import mdo


def test_version_is_set() -> None:
    assert mdo.__version__
