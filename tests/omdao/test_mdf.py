"""MDF of a core problem in OpenMDAO: Sellar against its published values (step spec #44)."""

import ast
import math
from pathlib import Path

import numpy
import pytest

om = pytest.importorskip("openmdao.api")

from mdo.core import (  # noqa: E402 - after importorskip: openmdao is an optional extra
    MDF,
    Constraint,
    DesignVariable,
    Discipline,
    DisciplineEvaluationError,
    DriverOptions,
    GaussSeidel,
    Objective,
    Problem,
    Variable,
)
from mdo.core.examples.sellar import SELLAR_YAML  # noqa: E402
from mdo.core.examples.toys import Affine  # noqa: E402
from mdo.omdao.component import DisciplineComponent  # noqa: E402
from mdo.omdao.mdf import (  # noqa: E402
    derivative_difference,
    multipliers_openmdao,
    run_openmdao,
    to_openmdao,
)

# Only the CI job of the studies installs openmdao, and it runs `-m slow`.
pytestmark = pytest.mark.slow

SRC_DIR = Path(__file__).resolve().parents[2] / "src"


def sellar():
    return Problem.from_yaml(SELLAR_YAML)


class Quadratic(Discipline):
    """``y = [a**2, a * b[0] * b[1]]``, without analytic partials; ref of ``a`` is 10."""

    @property
    def inputs(self):
        """``a`` and ``b`` (2,)."""
        return (Variable("a", "1", ref=10.0), Variable("b", "1", shape=(2,)))

    @property
    def outputs(self):
        """``y`` (2,)."""
        return (Variable("y", "1", shape=(2,), ref=100.0),)

    def compute(self, inputs):
        """Return ``y``."""
        a, b = inputs["a"], inputs["b"]
        assert isinstance(a, float), "a discipline takes scalars as float"
        return {"y": numpy.array([a**2, a * b[0] * b[1]])}


@pytest.mark.parametrize("optimizer", ["SLSQP", "COBYLA"])
def test_sellar_optimum(optimizer):
    """OpenMDAO Sellar documentation: f* = 3.18339 at z = (1.9776, 0), x = 0."""
    run = run_openmdao(sellar(), optimizer)
    assert run.success and run.optimizer == optimizer
    assert run.objective == pytest.approx(3.18339, abs=1e-5)  # published to 5 decimals
    # Published to 4 decimals; the zeros are bounds.
    assert run.design["z"] == pytest.approx([1.9776, 0.0], abs=1e-4)
    assert run.design["x"] == pytest.approx(0.0, abs=1e-4)
    assert 0.0 <= run.max_violation <= 1e-6  # the limit of the gate
    assert set(run.evaluations) == {"dis1", "SellarDis2", "SellarObjective"}
    assert min(run.evaluations.values()) > 0 and run.wall_time_s > 0.0


def test_sellar_mda():
    """MDA reference of contract 2.2 (OpenMDAO documentation) at the initial design."""
    prob = to_openmdao(sellar())
    prob.run_model()
    assert prob.get_val("z") == pytest.approx([5.0, 2.0], abs=0.0)  # copied, not computed
    assert prob.get_val("y1")[0] == pytest.approx(25.58830237, abs=1e-6)
    assert prob.get_val("y2")[0] == pytest.approx(12.05848815, abs=1e-6)


def test_partials_analytic_and_fd():
    """Analytic partials pass through, omitted pairs are zero; the others are differenced."""
    prob = to_openmdao(sellar())
    prob.run_model()
    y1 = prob.get_val("y1")[0]
    data = prob.check_partials(out_stream=None, method="fd", form="central", step=1e-5)
    # By hand: y1 = z0**2 + z1 + x - 0.2 y2 and y2 = sqrt(y1) + z0 + z1 at z = (5, 2).
    assert data["dis1"]["y1", "z"]["J_fwd"] == pytest.approx(numpy.array([[10.0, 1.0]]))
    assert data["dis1"]["y1", "y2"]["J_fwd"] == pytest.approx(numpy.array([[-0.2]]))
    slope = 0.5 / math.sqrt(y1)
    assert data["SellarDis2"]["y2", "y1"]["J_fwd"] == pytest.approx(numpy.array([[slope]]))

    # Central differences are exact on a quadratic: only round-off, 1e-16 * |y| / step ~ 1e-8.
    prob = om.Problem(reports=False)
    prob.model.add_subsystem("q", DisciplineComponent(discipline=Quadratic()), promotes=["*"])
    prob.setup()
    prob.set_val("a", 3.0)
    prob.set_val("b", [2.0, 5.0])
    prob.run_model()
    totals = prob.compute_totals(of=["y"], wrt=["a", "b"])
    assert totals["y", "a"] == pytest.approx(numpy.array([[6.0], [10.0]]), rel=1e-7)
    expected = numpy.array([[0.0, 0.0], [15.0, 6.0]])  # d(a b0 b1)/db = [a b1, a b0]
    assert totals["y", "b"] == pytest.approx(expected, rel=1e-7, abs=1e-7)


def test_undeclared_optimizer():
    """What the translation does not cover is refused, not approximated."""
    with pytest.raises(ValueError, match="optimizer"):
        to_openmdao(sellar(), "trust-constr")
    with pytest.raises(ValueError, match="optimizer"):
        run_openmdao(sellar(), "slsqp")

    def affine(objective, constraints=()):
        return Problem(
            [Affine("y", {"x": 2.0}, 1.0, name="line")],
            [DesignVariable("x", 0.0, 1.0, 0.5)],
            objective,
            constraints,
        )

    with pytest.raises(ValueError, match="sense"):
        to_openmdao(affine(Objective("y", sense="max")))
    with pytest.raises(ValueError, match="equals"):
        to_openmdao(affine(Objective("y"), [Constraint("y", equals=1.5)]))


def test_loop_that_does_not_converge_raises():
    """``y1 = 1 + 2 y2``, ``y2 = y1`` diverges by Gauss-Seidel: an error, never a result."""
    problem = Problem(
        [
            Affine("y1", {"x": 1.0, "y2": 2.0}, 1.0, name="first"),
            Affine("y2", {"y1": 1.0}, 0.0, name="second"),
        ],
        [DesignVariable("x", 0.0, 1.0, 0.5)],
        Objective("y1"),
    )
    with pytest.raises(om.AnalysisError):
        run_openmdao(problem)


def test_only_omdao_imports_openmdao():
    """SPECIFICATIONS §4: no module of ``src/`` outside ``mdo.omdao`` imports openmdao."""
    importers = set()
    for path in SRC_DIR.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            if any(name.split(".")[0] == "openmdao" for name in names):
                importers.add(path.relative_to(SRC_DIR).parts[:2])
    assert importers == {("mdo", "omdao")}


def _our_optimum(problem):
    return MDF(problem, GaussSeidel(problem), DriverOptions(fd_step=1e-6)).run()


def test_derivatives():
    """Total derivatives of Sellar at its optimum: 1e-5 scaled, and the hand value at (5, 2)."""
    problem = sellar()
    assert 0.0 < derivative_difference(problem, _our_optimum(problem).x) <= 1e-5
    # By hand at z = (5, 2), x = 1: y1 = z0**2 + z1 + x - 0.2 y2, y2 = sqrt(y1) + z0 + z1, so
    # dy1/dx = 1 / (1 + 0.2 s) with s = 0.5 / sqrt(y1); g1 = 3.16 - y1.
    prob = to_openmdao(problem)
    prob.run_model()
    slope = 0.5 / math.sqrt(25.58830237)
    expected = -1.0 / (1.0 + 0.2 * slope)
    assert prob.compute_totals(of=["g1"], wrt=["x"])["g1", "x"][0, 0] == pytest.approx(
        expected, rel=1e-8
    )


def test_multipliers():
    """Multipliers of Sellar under our labels, positive, within 1e-4 of ours."""
    problem = sellar()
    ours = _our_optimum(problem)
    theirs = multipliers_openmdao(problem, ours.x)
    assert set(theirs) == set(ours.active) == {"g1:upper", "z[1]:lb", "x:lb"}
    for label, value in theirs.items():
        assert value > 0.0
        assert value == pytest.approx(ours.multipliers[label], abs=1e-4)


def test_multipliers_of_lower_rows_and_upper_bounds():
    """By hand: min 2 a - 3 b with the row a >= 3 (ref 2) and the bound b <= 1."""
    problem = Problem(
        [Affine("y", {"a": 2.0, "b": -3.0}, 0.0, name="cost"), Affine("r", {"a": 1.0}, 0.0)],
        [DesignVariable("a", 0.0, 10.0, 5.0), DesignVariable("b", 0.0, 1.0, 0.5)],
        Objective("y"),
        [Constraint("r", lower=3.0, ref=2.0)],
    )
    # d y/d a = 2 = lambda d r/d a / ref -> lambda = 4; d y/d b = -3 -> nu_ub = 3.
    theirs = multipliers_openmdao(problem, {"a": 3.0, "b": 1.0})
    assert theirs == pytest.approx({"r:lower": 4.0, "b:ub": 3.0}, rel=1e-5)


class ChangesPartials(Discipline):
    """``y = 2 a + b``; at the start values (1, 1) only dy/da, at ``a = 5`` what ``later`` says."""

    def __init__(self, later):
        super().__init__("changes")
        self.later = later

    @property
    def inputs(self):
        """``a`` and ``b``."""
        return (Variable("a", "1"), Variable("b", "1"))

    @property
    def outputs(self):
        """``y``."""
        return (Variable("y", "1"),)

    def compute(self, inputs):
        """Return ``y``."""
        return {"y": 2.0 * inputs["a"] + inputs["b"]}

    def compute_partials(self, inputs):
        """Return dy/da, or ``later`` at ``a = 5``."""
        return self.later if inputs["a"] == 5.0 else {("y", "a"): numpy.array([[2.0]])}


@pytest.mark.parametrize(
    "later",
    [None, {("y", "a"): numpy.array([[2.0]]), ("y", "b"): numpy.array([[1.0]])}],
    ids=["none", "extra pair"],
)
def test_partials_that_change_raise(later):
    """Partials missing or new after the start values are an error, never stale or lost ones."""
    prob = om.Problem(reports=False)
    component = DisciplineComponent(discipline=ChangesPartials(later))
    prob.model.add_subsystem("c", component, promotes=["*"])
    prob.setup()
    prob.set_val("a", 4.0)
    prob.run_model()
    assert prob.compute_totals(of=["y"], wrt=["a"])["y", "a"][0, 0] == 2.0  # exact: a constant
    prob.set_val("a", 5.0)
    prob.run_model()
    with pytest.raises(DisciplineEvaluationError, match="start values"):
        prob.compute_totals(of=["y"], wrt=["a"])
