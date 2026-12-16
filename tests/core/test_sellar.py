"""Sellar MDA against the OpenMDAO reference values (contract 2.2 §Sellar reference)."""

import math

import pytest

from mdo.core import Constraint, DesignVariable, GaussSeidel, Jacobi, Objective, Problem
from mdo.core.examples.sellar import SellarDis1, SellarDis2, SellarObjective

# OpenMDAO Sellar documentation, MDA at z = (5, 2), x = 1 (2.2 §Sellar reference).
Y1_REF = 25.58830237
Y2_REF = 12.05848815
# The reference is given to 8 decimals and the MDA tolerance is 1e-8: 1e-6 relative is the
# tolerance fixed by the contract and absorbs both.
REL_TOL = 1e-6
X_REF = {"z": [5.0, 2.0], "x": 1.0}


def sellar_problem() -> Problem:
    return Problem(
        [SellarDis1(name="dis1"), SellarDis2(), SellarObjective()],
        [
            DesignVariable("z", [-10.0, 0.0], [10.0, 10.0], [5.0, 2.0]),
            DesignVariable("x", 0.0, 10.0, 1.0),
        ],
        Objective("f"),
        [Constraint("g1", upper=0.0), Constraint("g2", upper=0.0)],
        name="sellar",
    )


def check_reference_state(values: dict) -> None:
    """Check the reference values, the two Sellar equations and the objective outputs."""
    y1, y2 = values["y1"], values["y2"]
    assert y1 == pytest.approx(Y1_REF, rel=REL_TOL)
    assert y2 == pytest.approx(Y2_REF, rel=REL_TOL)
    # Both equations hold at the solution (hand-written, independent of the disciplines);
    # 1e-7 absolute: the MDA stops at a relative step of 1e-8 on values of order 10.
    assert y1 == pytest.approx(5.0**2 + 2.0 + 1.0 - 0.2 * y2, abs=1e-7)
    assert y2 == pytest.approx(math.sqrt(y1) + 5.0 + 2.0, abs=1e-7)
    assert values["f"] == pytest.approx(1.0 + 2.0 + Y1_REF + math.exp(-Y2_REF), rel=REL_TOL)
    assert values["g1"] == pytest.approx(3.16 - Y1_REF, rel=REL_TOL)
    assert values["g2"] == pytest.approx(Y2_REF - 24.0, rel=REL_TOL)
    assert isinstance(y1, float)
    assert isinstance(values["f"], float)


def test_gauss_seidel_reference() -> None:
    result = GaussSeidel(sellar_problem()).solve(X_REF)
    check_reference_state(result.values)
    assert result.converged
    # Iterations from the design-session prototype (spec #9 Validation), tol 1e-8.
    assert result.iterations == 7
    assert len(result.residual_history) == 7
    assert result.residual_history[-1] <= 1e-8 < result.residual_history[-2]
    assert result.n_evaluations == {"dis1": 7, "SellarDis2": 7, "SellarObjective": 1}


def test_jacobi_reference() -> None:
    result = Jacobi(sellar_problem()).solve(X_REF)
    check_reference_state(result.values)
    # Iterations from the design-session prototype (spec #9 Validation), tol 1e-8.
    assert result.iterations == 11
    assert result.n_evaluations == {"dis1": 11, "SellarDis2": 11, "SellarObjective": 1}
