"""MDA semantics: blocks, discipline output checks, non-convergence (contract 2.2 §MDA)."""

from collections.abc import Mapping

import numpy
import pytest

from mdo.core import (
    DesignVariable,
    Discipline,
    DisciplineEvaluationError,
    GaussSeidel,
    MDANotConverged,
    Objective,
    Problem,
    ProblemDefinitionError,
    UnitMismatchError,
    Value,
    Variable,
)
from mdo.core.examples.toys import Affine

# Stiff pair of spec #9 Validation: a = 1 + k b, b = 2 + k a.
K = 0.975
A_EXACT = (1.0 + 2.0 * K) / (1.0 - K**2)  # 59.74683544
B_EXACT = (2.0 + K) / (1.0 - K**2)  # 60.25316456


def stiff_pair() -> Problem:
    return Problem(
        [
            Affine("a", {"b": K}, 1.0, name="da"),
            Affine("b", {"a": K}, 2.0, name="db"),
            Affine("f", {"a": 1.0}, name="obj"),
        ],
        [],
        Objective("f"),
    )


class Returns(Discipline):
    """Test discipline returning a fixed mapping for a scalar output ``y`` of shape ``shape``."""

    def __init__(self, returned: object, shape: tuple[int, ...] = ()) -> None:
        super().__init__()
        self._returned = returned
        self._shape = shape

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Scalar ``x``."""
        return (Variable("x", "1"),)

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """``y`` of shape ``shape``."""
        return (Variable("y", "1", shape=self._shape),)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return the fixed mapping."""
        return self._returned


@pytest.mark.parametrize(
    ("returned", "shape", "fragment"),
    [
        ({}, (), "missing"),
        ({"y": 1.0, "q": 2.0}, (), "undeclared"),
        ({"y": [1.0, 2.0, 3.0]}, (2,), "shape"),
        ({"y": float("nan")}, (), "not finite"),
        ({"y": float("inf")}, (), "not finite"),
        ({"y": [1.0, -numpy.inf]}, (2,), "not finite"),
    ],
)
def test_discipline_output_errors(returned: object, shape: tuple[int, ...], fragment: str) -> None:
    discipline = Returns(returned, shape)
    with pytest.raises(DisciplineEvaluationError, match=fragment) as caught:
        discipline.evaluate({"x": 1.0})
    assert caught.value.discipline == "Returns"
    assert "Returns" in str(caught.value)
    if shape == ():
        # An invalid output propagates unchanged through an MDA.
        problem = Problem(
            [Returns(returned, shape)], [DesignVariable("x", 0.0, 1.0, 0.5)], Objective("y")
        )
        with pytest.raises(DisciplineEvaluationError, match=fragment):
            GaussSeidel(problem).solve({"x": 0.5})


def test_discipline_evaluate_types() -> None:
    """Scalars come back as float, arrays as new float64 arrays; inputs are exactly declared."""
    seen: dict = {}

    class Spy(Discipline):
        """Records its inputs and returns numpy and int types."""

        @property
        def inputs(self) -> tuple[Variable, ...]:
            """``x``."""
            return (Variable("x", "1"),)

        @property
        def outputs(self) -> tuple[Variable, ...]:
            """``y``, ``v`` (2,)."""
            return (Variable("y", "1"), Variable("v", "1", shape=(2,)))

        def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
            """Return ``y`` as numpy.float64 and ``v`` as an int array."""
            seen.update(inputs)
            return {"y": numpy.float64(2.0), "v": self.stored}

    spy = Spy()
    spy.stored = numpy.array([1, 2])
    out = spy.evaluate({"x": 1.0, "unrelated": 5.0})
    assert seen == {"x": 1.0}
    assert type(out["y"]) is float
    assert out["v"].dtype == numpy.float64 and out["v"] is not spy.stored
    assert spy.n_evaluations == 1
    with pytest.raises(KeyError, match="'x'"):
        spy.evaluate({})


def test_feed_forward_evaluated_once() -> None:
    # Reversed chain of spec #9 Validation: no cycle, every discipline once, in block order.
    problem = Problem(
        [
            Affine("c", {"b": 1.0}, name="dc"),
            Affine("b", {"a": 1.0}, name="db"),
            Affine("a", {"x": 1.0}, name="da"),
        ],
        [DesignVariable("x", 0.0, 10.0, 1.0)],
        Objective("c"),
    )
    result = GaussSeidel(problem).solve({"x": 3.0})
    assert result.converged
    assert result.iterations == 0
    assert result.residual_history == ()
    assert result.n_evaluations == {"dc": 1, "db": 1, "da": 1}
    assert result.values == {"x": 3.0, "a": 3.0, "b": 3.0, "c": 3.0}
    # Counts belong to one solve.
    assert GaussSeidel(problem).solve({"x": 1.0}).n_evaluations == {"dc": 1, "db": 1, "da": 1}

    # Sellar-like: feed-forward objective after the cycle evaluated once (test_sellar checks it).
    # The stiff pair converges with enough iterations to the exact solution.
    converged = GaussSeidel(stiff_pair(), max_iter=1000).solve({})
    # 1e-6 relative: the stopping test is a relative step of 1e-8 and the contraction factor
    # k**2 = 0.95 multiplies the remaining error by 1 / (1 - k**2) ~ 20.
    assert converged.values["a"] == pytest.approx(A_EXACT, rel=1e-6)
    assert converged.values["b"] == pytest.approx(B_EXACT, rel=1e-6)
    assert converged.n_evaluations["obj"] == 1


def test_solve_input_errors() -> None:
    problem = stiff_pair()
    with pytest.raises(ProblemDefinitionError, match="'q'"):
        GaussSeidel(problem).solve({"q": 1.0})
    with pytest.raises(ProblemDefinitionError, match="'f'"):
        GaussSeidel(problem).solve({}, guess={"f": 1.0})
    with pytest.raises(ValueError, match="tol"):
        GaussSeidel(problem, tol=0.0)
    with pytest.raises(ValueError, match="max_iter"):
        GaussSeidel(problem, max_iter=0)
    chain = Problem(
        [Affine("a", {"x": 1.0}, name="da")], [DesignVariable("x", 0.0, 1.0, 0.5)], Objective("a")
    )
    with pytest.raises(ProblemDefinitionError, match="'x'"):
        GaussSeidel(chain).solve({})
    with pytest.raises(UnitMismatchError, match="'x'"):
        GaussSeidel(chain).solve({"x": [1.0, 2.0]})
    # A guess at the exact solution converges in one iteration.
    exact = GaussSeidel(problem).solve({}, guess={"a": A_EXACT, "b": B_EXACT})
    assert exact.iterations == 1


def test_max_iter_raises() -> None:
    # Gauss-Seidel contracts by k**2 = 0.950625 per iteration: ~306 iterations at tol 1e-8.
    with pytest.raises(MDANotConverged) as caught:
        GaussSeidel(stiff_pair(), max_iter=100).solve({})
    result = caught.value.result
    assert result.converged is False
    assert result.iterations == 100
    assert len(result.residual_history) == 100
    assert result.residual_history[-1] > 1e-8
    assert result.n_evaluations == {"da": 100, "db": 100, "obj": 0}
    message = str(caught.value)
    # The coupling with the largest residual is a: e_a = e_b / k after each sweep (a is
    # computed from the old b, then b = 2 + k a), so its step is 1/k times larger.
    for fragment in ("GaussSeidel", "'da'", "'db'", "100", "'a'"):
        assert fragment in message
