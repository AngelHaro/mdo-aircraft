"""MDA semantics: blocks, discipline output checks, non-convergence (contract 2.2 §MDA)."""

from collections.abc import Mapping

import numpy
import pytest

from mdo.core import (
    Broyden,
    DesignVariable,
    Discipline,
    DisciplineEvaluationError,
    GaussSeidel,
    Jacobi,
    MDANotConverged,
    N2Report,
    Newton,
    Objective,
    Problem,
    ProblemDefinitionError,
    UnitMismatchError,
    Value,
    Variable,
    n2_report,
)
from mdo.core.examples.sellar import SellarDis1, SellarDis2, SellarObjective
from mdo.core.examples.toys import Affine
from mdo.core.mda import N2_EXHAUSTIVE_MAX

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
        ([("y", 1.0)], (), "list"),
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
    with pytest.raises(UnitMismatchError, match="'a'"):
        GaussSeidel(problem).solve({}, guess={"a": [1.0, 2.0]})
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


def test_jacobi_uses_previous_iterate() -> None:
    # Default guess a = b = 1 (ref * ones). Jacobi, iteration 1, both from the guess:
    # a1 = 1 + k * 1, b1 = 2 + k * 1. Gauss-Seidel would give b1 = 2 + k * a1 instead.
    with pytest.raises(MDANotConverged) as caught:
        Jacobi(stiff_pair(), max_iter=1).solve({})
    values = caught.value.result.values
    assert values["a"] == pytest.approx(1.0 + K, rel=1e-15)
    assert values["b"] == pytest.approx(2.0 + K, rel=1e-15)
    # Residual of iteration 1: max(|a1 - 1| / 1, |b1 - 1| / 1) = 1 + k (2.2 formula, ref = 1).
    assert caught.value.result.residual_history == pytest.approx((1.0 + K,), rel=1e-15)
    assert "Jacobi" in str(caught.value)
    # Control: Gauss-Seidel uses the new a for b in the same iteration.
    with pytest.raises(MDANotConverged) as caught_gs:
        GaussSeidel(stiff_pair(), max_iter=1).solve({})
    assert caught_gs.value.result.values["b"] == pytest.approx(2.0 + K * (1.0 + K), rel=1e-15)


def sellar_problem() -> Problem:
    return Problem(
        [SellarDis1(name="dis1"), SellarDis2(), SellarObjective()],
        [
            DesignVariable("z", [-10.0, 0.0], [10.0, 10.0], [5.0, 2.0]),
            DesignVariable("x", 0.0, 10.0, 1.0),
        ],
        Objective("f"),
    )


def test_n2_report_sellar() -> None:
    report = n2_report(sellar_problem())
    # y2 is produced by SellarDis2 after its consumer dis1; a 2-cycle keeps one feedback in any
    # order, so the given (optimal) order is returned unchanged.
    assert report == N2Report(
        order=("dis1", "SellarDis2", "SellarObjective"),
        feedbacks=1,
        reordered=("dis1", "SellarDis2", "SellarObjective"),
        feedbacks_reordered=1,
    )


def reversed_chain(extra: int = 0) -> Problem:
    """Build the chain x -> a -> b -> c given in reverse, plus ``extra`` independent toys."""
    disciplines = [
        Affine("c", {"b": 1.0}, name="dc"),
        Affine("b", {"a": 1.0}, name="db"),
        Affine("a", {"x": 1.0}, name="da"),
    ]
    disciplines += [Affine(f"e{i}", {"x": 1.0}, name=f"de{i}") for i in range(extra)]
    return Problem(disciplines, [DesignVariable("x", 0.0, 10.0, 1.0)], Objective("c"))


def test_n2_report_reordering() -> None:
    problem = reversed_chain()
    report = n2_report(problem)
    assert report.order == ("dc", "db", "da")
    assert report.feedbacks == 2  # b and a are produced after their consumers
    assert report.reordered == ("da", "db", "dc")
    assert report.feedbacks_reordered == 0
    # The report does not change the MDA order: still no iteration, each discipline once.
    result = GaussSeidel(problem).solve({"x": 1.0})
    assert result.iterations == 0
    assert result.n_evaluations == {"dc": 1, "db": 1, "da": 1}
    # Above N2_EXHAUSTIVE_MAX the reordering is the MDA block order (6 + 3 = 9 disciplines).
    large = n2_report(reversed_chain(extra=N2_EXHAUSTIVE_MAX + 1 - 3))
    assert len(large.order) == N2_EXHAUSTIVE_MAX + 1
    assert large.feedbacks == 2
    assert large.reordered[:3] == ("da", "db", "dc")
    assert large.feedbacks_reordered == 0
    # Ties: several orders have 0 feedbacks (dp may go anywhere); the first one in
    # itertools.permutations of the given order (dc, db, da, dp) is (da, db, dc, dp).
    tied = n2_report(reversed_chain(extra=1))
    assert tied.reordered == ("da", "db", "dc", "de0")
    assert tied.feedbacks_reordered == 0


def pair(k: float, cls: type[Affine] = Affine) -> Problem:
    """Build the pair a = 1 + k b, b = 2 + k a with disciplines of class ``cls``, plus ``obj``."""
    return Problem(
        [
            cls("a", {"b": k}, 1.0, name="da"),
            cls("b", {"a": k}, 2.0, name="db"),
            Affine("f", {"a": 1.0}, name="obj"),
        ],
        [],
        Objective("f"),
    )


class AffineFD(Affine):
    """``Affine`` without analytic partials: the core falls back to finite differences."""

    def compute_partials(self, inputs: Mapping[str, Value]) -> None:
        """Return ``None``."""
        return None


class AffineBadShape(Affine):
    """``Affine`` whose partials have shape (2, 1) where (1, 1) is declared."""

    def compute_partials(self, inputs: Mapping[str, Value]) -> dict:
        """Return arrays of the wrong shape."""
        return {(self.outputs[0].name, key): numpy.zeros((2, 1)) for key in inputs}


def test_newton_stiff_pair() -> None:
    result = Newton(stiff_pair()).solve({})
    # Linear pair: the first Newton step lands on the exact solution, the second is s = 0.
    assert result.iterations == 2
    assert result.values["a"] == pytest.approx(A_EXACT, rel=1e-9)
    assert result.values["b"] == pytest.approx(B_EXACT, rel=1e-9)
    assert result.values["f"] == pytest.approx(A_EXACT, rel=1e-9)
    assert result.n_evaluations == {"da": 2, "db": 2, "obj": 1}
    # Gauss-Seidel needs ~306 iterations on the same pair (test_feed_forward_evaluated_once).
    assert result.iterations < GaussSeidel(stiff_pair(), max_iter=1000).solve({}).iterations


def test_newton_fd_fallback() -> None:
    analytic = Newton(pair(K)).solve({})
    fd = Newton(pair(K, AffineFD)).solve({})
    assert fd.iterations == analytic.iterations == 2
    # 1e-8 relative (the MDA tol), not 1e-9: the FD Jacobian at the guess a = b = 1 has a
    # rounding error ~ eps * |F| / h ~ 2e-16 * 2 / 1e-7 ~ 4e-9 per element, so the first step
    # misses the exact solution by ~6.4e-9 relative (measured), and the second step (6.6e-9,
    # below tol) stops there. The analytic Newton lands on it to 1e-16.
    for name in ("a", "b", "f"):
        assert fd.values[name] == pytest.approx(analytic.values[name], rel=1e-8)
    # One FD call per internal-coupling input (one scalar each) per iteration.
    assert fd.n_evaluations == {"da": 4, "db": 4, "obj": 1}
    assert analytic.n_evaluations == {"da": 2, "db": 2, "obj": 1}
    # Negative control: partials of the wrong shape are refused.
    with pytest.raises(DisciplineEvaluationError, match=r"shape \(2, 1\)") as caught:
        Newton(pair(K, AffineBadShape)).solve({})
    assert caught.value.discipline == "da"


def test_newton_singular_raises() -> None:
    # k = 1: J = I - dF/dy = [[1, -1], [-1, 1]] is singular.
    with pytest.raises(MDANotConverged, match="singular") as caught:
        Newton(pair(1.0)).solve({})
    result = caught.value.result
    assert result.converged is False
    assert result.iterations == 0
    assert result.n_evaluations == {"da": 1, "db": 1, "obj": 0}
    message = str(caught.value)
    for fragment in ("Newton", "'da'", "'db'"):
        assert fragment in message
    # Control: the same pair with k = 0.5 is regular and converges.
    assert Newton(pair(0.5)).solve({}).converged


def test_newton_fd_fallback_regular_pair() -> None:
    # On a well-conditioned pair (k = 0.5, cond(J) = 3) the FD fallback meets the 1e-9 of the
    # spec's P1 criterion; the stiff pair (cond(J) = 79) needs 1e-8 (test_newton_fd_fallback).
    analytic = Newton(pair(0.5)).solve({})
    fd = Newton(pair(0.5, AffineFD)).solve({})
    assert fd.iterations == analytic.iterations == 2
    for name in ("a", "b", "f"):
        assert fd.values[name] == pytest.approx(analytic.values[name], rel=1e-9)
    assert fd.n_evaluations["da"] > analytic.n_evaluations["da"]


class Returns2(Affine):
    """``Affine`` whose ``compute_partials`` returns a fixed mapping."""

    def __init__(self, partials: dict, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self._partials = partials

    def compute_partials(self, inputs: Mapping[str, Value]) -> dict:
        """Return the fixed mapping."""
        return self._partials


@pytest.mark.parametrize(
    ("partials", "fragment"),
    [
        ({("a", "q"): numpy.ones((1, 1))}, "not a declared"),
        ({("z", "b"): numpy.ones((1, 1))}, "not a declared"),
        ({("a", "b"): numpy.array([[numpy.nan]])}, "not finite"),
        ({("a", "b"): numpy.array([[numpy.inf]])}, "not finite"),
    ],
)
def test_partials_rejected(partials: dict, fragment: str) -> None:
    problem = Problem(
        [Returns2(partials, "a", {"b": K}, 1.0, name="da"), Affine("b", {"a": K}, 2.0, name="db")],
        [],
        Objective("a"),
    )
    for solver in (Newton, Broyden):
        with pytest.raises(DisciplineEvaluationError, match=fragment) as caught:
            solver(problem).solve({})
        assert caught.value.discipline == "da"
    # Control: the declared, finite partial of the same discipline is accepted.
    good = Problem(
        [
            Returns2({("a", "b"): numpy.array([[K]])}, "a", {"b": K}, 1.0, name="da"),
            Affine("b", {"a": K}, 2.0, name="db"),
        ],
        [],
        Objective("a"),
    )
    assert Newton(good).solve({}).values["a"] == pytest.approx(A_EXACT, rel=1e-9)


class Linear(Discipline):
    """``out = constant + matrix @ inp`` on array variables; partials optional."""

    def __init__(
        self, out: str, inp: str, matrix: numpy.ndarray, constant: numpy.ndarray, analytic: bool
    ) -> None:
        super().__init__(name=f"d{out}")
        self._matrix, self._constant, self._analytic = matrix, constant, analytic
        self._in = Variable(inp, "1", shape=(matrix.shape[1],))
        self._out = Variable(out, "1", shape=(matrix.shape[0],))

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """The array input."""
        return (self._in,)

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """The array output."""
        return (self._out,)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``constant + matrix @ inp``."""
        return {self._out.name: self._constant + self._matrix @ inputs[self._in.name]}

    def compute_partials(self, inputs: Mapping[str, Value]) -> dict | None:
        """Return ``matrix`` if analytic, else ``None``."""
        if not self._analytic:
            return None
        return {(self._out.name, self._in.name): self._matrix}


@pytest.mark.parametrize("analytic", [True, False])
@pytest.mark.parametrize("solver", [Newton, Broyden])
def test_array_couplings(solver: type, analytic: bool) -> None:
    # v (2,) = c + M w, w (3,) = d + N v: the linear solution is v = (I - M N)^-1 (c + M d).
    m = numpy.array([[0.3, -0.2, 0.1], [0.4, 0.0, -0.5]])
    n = numpy.array([[0.2, 0.1], [-0.3, 0.6], [0.5, -0.4]])
    c, d = numpy.array([1.0, -2.0]), numpy.array([0.5, 3.0, -1.0])
    v = numpy.linalg.solve(numpy.eye(2) - m @ n, c + m @ d)
    w = d + n @ v
    problem = Problem(
        [Linear("v", "w", m, c, analytic), Linear("w", "v", n, d, analytic), SumOf("v")],
        [],
        Objective("s"),
    )
    result = solver(problem).solve({})
    assert result.values["v"] == pytest.approx(v, rel=1e-9 if analytic else 1e-8)
    assert result.values["w"] == pytest.approx(w, rel=1e-9 if analytic else 1e-8)
    # Same iterates as Gauss-Seidel's fixed point.
    gs = GaussSeidel(problem).solve({})
    assert result.values["v"] == pytest.approx(gs.values["v"], rel=1e-7)
    assert result.iterations == 2
    # FD: one extra call per element of the internal-coupling input (w: 3, v: 2) per Jacobian;
    # Newton builds one per iteration, Broyden one (B_0).
    jacobians = result.iterations if solver is Newton else 1
    calls = result.iterations + (0 if solver is Newton else 1)
    extra = (3, 2) if not analytic else (0, 0)
    assert result.n_evaluations["dv"] == calls + jacobians * extra[0]
    assert result.n_evaluations["dw"] == calls + jacobians * extra[1]


class SumOf(Discipline):
    """Scalar ``s = sum(v)`` of a (2,) array, a feed-forward objective."""

    def __init__(self, inp: str) -> None:
        super().__init__(name="dsum")
        self._in = Variable(inp, "1", shape=(2,))

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """The (2,) array."""
        return (self._in,)

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """``s``."""
        return (Variable("s", "1"),)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return the sum."""
        return {"s": float(numpy.sum(inputs[self._in.name]))}


def test_sellar_dis2_partials_at_zero() -> None:
    # sqrt(|y1|) has no derivative at y1 = 0: SellarDis2 returns None there (FD in the core).
    z = numpy.array([5.0, 2.0])
    assert SellarDis2().compute_partials({"z": z, "y1": 0.0}) is None
    # Control: both signs of y1 give the analytic partial sign(y1) * 0.5 / sqrt(|y1|).
    for y1 in (4.0, -4.0):
        partials = SellarDis2().compute_partials({"z": z, "y1": y1})
        assert partials[("y2", "y1")] == pytest.approx(
            numpy.array([[numpy.sign(y1) * 0.25]]), rel=1e-15
        )


def test_broyden_stiff_pair() -> None:
    result = Broyden(stiff_pair()).solve({})
    # B_0 is the exact Jacobian of the linear pair: the first step is exact, the second s = 0
    # (to rounding: 0.0 locally, one ulp of a = 1.2e-16 relative with CI's BLAS) converges
    # before the update (which, at s = 0 exactly, would divide by s^T s = 0).
    assert result.iterations == 2
    assert result.residual_history[-1] <= 1e-15
    assert result.values["a"] == pytest.approx(A_EXACT, rel=1e-9)
    assert result.values["b"] == pytest.approx(B_EXACT, rel=1e-9)
    # F(y_0) once before iterating, then one F per iteration.
    assert result.n_evaluations == {"da": 3, "db": 3, "obj": 1}
    # Singular B_0 (k = 1) is reported, as for Newton.
    with pytest.raises(MDANotConverged, match="singular"):
        Broyden(pair(1.0)).solve({})


def test_gauss_seidel_rate_diagnostic() -> None:
    result = GaussSeidel(stiff_pair(), max_iter=1000).solve({})
    # Spec #10 Validation: 306 +- 3 iterations.
    assert abs(result.iterations - 306) <= 3
    # The tail ratio of the residuals is the spectral radius of GS on the linear 2-cycle, k**2.
    ratio = result.residual_history[-1] / result.residual_history[-2]
    assert ratio == pytest.approx(K**2, abs=1e-3)
    # The change-based stop underestimates the error by ~ rho / (1 - rho) ~ 19: the last step
    # is <= 1e-8 but the error against the exact solution is ~1.9e-7, hence 1e-6 here.
    assert result.values["a"] == pytest.approx(A_EXACT, rel=1e-6)
    assert abs(result.values["a"] - A_EXACT) / A_EXACT > result.residual_history[-1]


@pytest.mark.parametrize("solver", [GaussSeidel, Newton, Broyden])
def test_not_converged_message(solver: type) -> None:
    max_iter = 100 if solver is GaussSeidel else 1
    problem = stiff_pair() if solver is GaussSeidel else sellar_problem()
    x = {} if solver is GaussSeidel else {"z": [5.0, 2.0], "x": 1.0}
    with pytest.raises(MDANotConverged) as caught:
        solver(problem, max_iter=max_iter).solve(x)
    result = caught.value.result
    assert result.converged is False
    assert result.iterations == max_iter
    message = str(caught.value)
    block = ("'da'", "'db'") if solver is GaussSeidel else ("'dis1'", "'SellarDis2'")
    for fragment in (solver.__name__, *block, f"after {max_iter} iterations"):
        assert fragment in message
    assert f"residual {result.residual_history[-1]:.3e}" in message
    # The coupling named is the one with the largest residual element of the last iteration.
    if solver is GaussSeidel:
        # e_a = e_b / k after each sweep (test_max_iter_raises): a has the larger step.
        assert "coupling 'a'" in message
    else:
        steps = sellar_first_newton_step()
        worst = max(steps, key=steps.__getitem__)
        assert f"coupling {worst!r}" in message
        assert result.residual_history[-1] == pytest.approx(steps[worst], rel=1e-12)


def sellar_first_newton_step() -> dict[str, float]:
    """Relative step of each coupling in the first Newton (= Broyden, B_0 = J) iteration.

    Sellar at z = (5, 2), x = 1 from the guess y = (1, 1), written by hand: F1 = 25 + 2 + 1 -
    0.2 y2, F2 = sqrt(y1) + 7, J = I - dF/dy = [[1, 0.2], [-0.5 / sqrt(y1), 1]].
    """
    y = numpy.array([1.0, 1.0])
    f = numpy.array([28.0 - 0.2 * y[1], numpy.sqrt(y[0]) + 7.0])
    jacobian = numpy.array([[1.0, 0.2], [-0.5 / numpy.sqrt(y[0]), 1.0]])
    s = numpy.linalg.solve(jacobian, f - y)
    # 2.2 residual: |new - old| / max(|old|, ref) with old = 1 = ref.
    return {"y1": abs(s[0]), "y2": abs(s[1])}


class _InPlaceEditor(Discipline):
    """Writes into its array input before reading it: a badly behaved discipline."""

    inputs = property(lambda self: (Variable("v", "1", shape=(2,)),))
    outputs = property(lambda self: (Variable("w", "1"),))

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``w = v[0] + v[1]`` after zeroing ``v`` in place."""
        v = inputs["v"]
        total = float(v[0] + v[1])
        v[:] = 0.0  # the in-place edit that must not reach the caller
        return {"w": total}


def test_inputs_are_copies() -> None:
    # Review of queue B: evaluate passes copies of array inputs, so an in-place edit inside
    # compute changes neither the caller's state nor the problem's parameters.
    discipline = _InPlaceEditor()
    state = {"v": numpy.array([1.0, 2.0])}
    assert discipline.evaluate(state) == {"w": 3.0}
    numpy.testing.assert_array_equal(state["v"], [1.0, 2.0])  # control: compute zeroed its copy
    problem = Problem(
        [discipline],
        [],
        Objective("w"),
        parameters={"v": [1.0, 2.0]},
    )
    first = GaussSeidel(problem).solve({})
    second = GaussSeidel(problem).solve({})
    assert first.values["w"] == second.values["w"] == 3.0
    numpy.testing.assert_array_equal(problem.parameters["v"], [1.0, 2.0])
