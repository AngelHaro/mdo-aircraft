"""Variable validation (contract 2.2 §Values and variables)."""

import pytest

from mdo.core import Variable


def test_variable_validation() -> None:
    variable = Variable("wing_area", "m**2", shape=[2], lower=0.0, upper=10.0, ref=100.0)
    assert variable.shape == (2,)
    assert Variable("x", "1").ref == 1.0
    # Negative controls: each rule fires on its own.
    with pytest.raises(ValueError, match="2x"):
        Variable("2x", "1")
    with pytest.raises(ValueError, match="Area"):
        Variable("Area", "1")
    with pytest.raises(ValueError, match="ref"):
        Variable("x", "1", ref=0.0)
    with pytest.raises(ValueError, match="ref"):
        Variable("x", "1", ref=-1.0)
    with pytest.raises(ValueError, match="lower"):
        Variable("x", "1", lower=2.0, upper=1.0)
    assert Variable("x", "1", lower=1.0, upper=1.0).lower == 1.0
