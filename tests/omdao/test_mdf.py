"""MDF of a core problem in OpenMDAO: Sellar against its published values (step spec #44)."""

import ast
import math
from pathlib import Path

import numpy
import pytest

om = pytest.importorskip("openmdao.api")

from mdo.core import (  # noqa: E402 - after importorskip: openmdao is an optional extra
    Constraint,
    DesignVariable,
    Discipline,
    Objective,
    Problem,
    Variable,
)
from mdo.core.examples.sellar import SELLAR_YAML  # noqa: E402
from mdo.core.examples.toys import Affine  # noqa: E402
from mdo.omdao.component import DisciplineComponent  # noqa: E402
from mdo.omdao.mdf import run_openmdao, to_openmdao  # noqa: E402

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
