"""MDF driver: optimality report, counts, labels and negative controls (spec #11 Validation)."""

import math
from collections.abc import Mapping

import numpy
import pytest

from mdo.core import (
    MDF,
    Constraint,
    DesignVariable,
    Discipline,
    DriverOptions,
    GaussSeidel,
    MDANotConverged,
    Objective,
    OptResult,
    Problem,
    Value,
    Variable,
    fd_step_study,
    multistart,
)
from mdo.core.drivers import DEFAULT_FD_STEP, DEFAULT_STUDY_STEPS
from mdo.core.examples.sellar import SELLAR_YAML


def sellar_mdf(options: DriverOptions) -> MDF:
    problem = Problem.from_yaml(SELLAR_YAML)
    return MDF(problem, GaussSeidel(problem), options)


def check_feasible_if_converged(result: OptResult, active_tol: float = 1e-6) -> None:
    """Feasibility rule of spec #11: ``converged`` implies feasible scaled rows."""
    if result.converged:
        assert max(result.g, default=-1.0) <= active_tol
        assert max(abs(result.h), default=0.0) <= active_tol


def test_early_stop_is_not_converged() -> None:
    # Negative control: one SLSQP iteration from the YAML start stops far from stationarity
    # (prototype: KKT residual 5.3).
    result = sellar_mdf(DriverOptions(fd_step=1e-8, maxiter=1)).run()
    assert result.converged is False
    assert result.kkt_residual > 1e-2
    # Positive control: the same driver with the default iteration limit converges.
    assert sellar_mdf(DriverOptions(fd_step=1e-8)).run().converged is True


def test_counts_and_labels() -> None:
    problem = Problem.from_yaml(SELLAR_YAML)
    before = {d.name: d.n_evaluations for d in problem.disciplines}
    result = MDF(problem, GaussSeidel(problem), DriverOptions(fd_step=1e-8)).run()
    # Counts per discipline over the run equal the disciplines' own counters.
    assert result.n_evaluations == {
        d.name: d.n_evaluations - before[d.name] for d in problem.disciplines
    }
    assert all(count > 0 for count in result.n_evaluations.values())
    # Sellar's cycle is dis1 <-> SellarDis2: one dis1 call per MDA iteration.
    assert result.n_mda_iterations == result.n_evaluations["dis1"]
    assert result.wall_time_s > 0.0
    assert result.formulation == "MDF"
    assert result.fd_step == 1e-8
    assert set(result.multipliers) == {
        "g1:upper",
        "g2:upper",
        "z[0]:lb",
        "z[0]:ub",
        "z[1]:lb",
        "z[1]:ub",
        "x:lb",
        "x:ub",
    }
    assert set(result.outputs) == {"y1", "y2", "f", "g1", "g2"}
    assert isinstance(result.x["x"], float)
    assert result.x["z"].shape == (2,)
    assert result.g.shape == (2,)
    assert result.h.shape == (0,)
    assert result.g[0] == pytest.approx(3.16 - result.outputs["y1"], abs=1e-12)
    assert result.objective == result.outputs["f"]
    check_feasible_if_converged(result)


class Quadratic(Discipline):
    """Test discipline: ``f = a**2 + b**2``, ``c = a + b`` (no coupling)."""

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Scalars ``a``, ``b``."""
        return (Variable("a", "1"), Variable("b", "1"))

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """Scalars ``f``, ``c``."""
        return (Variable("f", "1"), Variable("c", "1"))

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{"f": ..., "c": ...}``."""
        a, b = inputs["a"], inputs["b"]
        return {"f": a**2 + b**2, "c": a + b}


# KKT by hand (∇f + Σ λ ∇g − ν_lb e + μ ∇h = 0, ∇f = 2 (a, b), ∇c = (1, 1)):
# c >= 1: a = b = 0.5, (1, 1) - λ (1, 1) = 0 -> λ = 1;
# c == 1: same point, (1, 1) + μ (1, 1) = 0 -> μ = -1;
# c >= 1 with a >= 0.75: a = 0.75, b = 0.25, b-row 0.5 - λ = 0 -> λ = 0.5,
#   a-row 1.5 - λ - ν = 0 -> ν = 1.
ANALYTIC_CASES = [
    (
        Constraint("c", lower=1.0),
        -2.0,
        {"a": 0.5, "b": 0.5, "f": 0.5},
        {"c:lower"},
        {"c:lower": 1.0},
    ),
    (Constraint("c", equals=1.0), -2.0, {"a": 0.5, "b": 0.5, "f": 0.5}, set(), {"c:eq": -1.0}),
    (
        Constraint("c", lower=1.0),
        0.75,
        {"a": 0.75, "b": 0.25, "f": 0.625},
        {"c:lower", "a:lb"},
        {"c:lower": 0.5, "a:lb": 1.0},
    ),
]


@pytest.mark.parametrize(
    ("constraint", "a_lower", "optimum", "active", "multipliers"), ANALYTIC_CASES
)
def test_analytic_multipliers(
    constraint: Constraint,
    a_lower: float,
    optimum: dict[str, float],
    active: set[str],
    multipliers: dict[str, float],
) -> None:
    problem = Problem(
        [Quadratic()],
        [DesignVariable("a", a_lower, 2.0, 1.5), DesignVariable("b", -2.0, 2.0, 1.5)],
        Objective("f"),
        [constraint],
    )
    result = MDF(problem, GaussSeidel(problem), DriverOptions(fd_step=1e-8)).run()
    assert result.converged
    assert result.kkt_residual <= 1e-6
    assert result.x["a"] == pytest.approx(optimum["a"], abs=1e-4)
    assert result.x["b"] == pytest.approx(optimum["b"], abs=1e-4)
    assert result.objective == pytest.approx(optimum["f"], abs=1e-4)
    assert set(result.active) == active
    for label, value in result.multipliers.items():
        assert value == pytest.approx(multipliers.get(label, 0.0), abs=1e-4), label
    # Equality sign rule: ours = -λ_scipy, so the cross-check against SLSQP stays silent.
    assert "multipliers differ" not in result.message
    check_feasible_if_converged(result)


SELLAR_START = {"z": [5.0, 2.0], "x": 1.0}


def test_step_study_sellar() -> None:
    study = fd_step_study(sellar_mdf(DriverOptions()), SELLAR_START)
    assert study.steps == DEFAULT_STUDY_STEPS
    assert study.derivatives.shape == (12, 3, 3)  # steps, rows [f, g1, g2], u (z0, z1, x)
    # Design-session prototype: change_k <= 1e-4 for k = 4…9, so the plateau covers 1e-5…1e-11.
    assert study.plateau == (1e-5, 1e-11)
    assert study.chosen == 1e-8
    # Steps that are not strictly decreasing and positive are refused.
    for steps in [(), (1e-3, 1e-3), (1e-4, 1e-3), (1e-3, 0.0)]:
        with pytest.raises(ValueError, match="decreasing"):
            fd_step_study(sellar_mdf(DriverOptions()), SELLAR_START, steps)


class Noisy(Discipline):
    """``y = x + 1e-3 * r(x)``, ``r`` uniform, seeded by the bytes of ``x``.

    Deterministic per point and uncorrelated between points, so derivatives at neighbouring steps
    never agree (design session at x = 0.3: every change between 1e-2 and 9e1).
    """

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Scalar ``x``."""
        return (Variable("x", "1"),)

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """Scalar ``y``."""
        return (Variable("y", "1"),)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{"y": ...}``."""
        x = inputs["x"]
        seed = int.from_bytes(numpy.float64(x).tobytes(), "little")
        return {"y": x + 1e-3 * numpy.random.default_rng(seed).random()}


def test_step_study_no_plateau() -> None:
    problem = Problem([Noisy()], [DesignVariable("x", 0.0, 1.0, 0.3)], Objective("y"))
    study = fd_step_study(MDF(problem, GaussSeidel(problem)), {"x": 0.3})
    assert study.plateau is None
    assert study.chosen == DEFAULT_FD_STEP == 1e-6


def test_default_step_from_study() -> None:
    driver = sellar_mdf(DriverOptions())
    assert driver.step_study is None
    first = driver.run()
    assert driver.step_study is not None
    study = driver.step_study
    assert study.chosen == first.fd_step == 1e-8
    assert first.converged
    assert first.objective == pytest.approx(3.1833939516, rel=1e-4)
    assert first.kkt_residual <= 1e-6
    # A later run reuses the study: same step, no new study, and fewer evaluations than the
    # first run, whose counts include the study's.
    second = driver.run()
    assert driver.step_study is study
    assert second.fd_step == 1e-8
    assert all(second.n_evaluations[k] < first.n_evaluations[k] for k in first.n_evaluations)


class Product(Discipline):
    """Test discipline: ``output = constant + x * other``."""

    def __init__(self, output: str, other: str, constant: float) -> None:
        super().__init__(f"d{output}")
        self._output, self._other, self._constant = output, other, constant

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Scalars ``x`` and ``other``."""
        return (Variable("x", "1"), Variable(self._other, "1"))

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """Scalar ``output``."""
        return (Variable(self._output, "1"),)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{output: constant + x * other}``."""
        return {self._output: self._constant + inputs["x"] * inputs[self._other]}


class Shifted(Discipline):
    """Test discipline: ``f = (x - 2)**2 + 1e-3 a``."""

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Scalars ``x``, ``a``."""
        return (Variable("x", "1"), Variable("a", "1"))

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """Scalar ``f``."""
        return (Variable("f", "1"),)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{"f": ...}``."""
        return {"f": (inputs["x"] - 2.0) ** 2 + 1e-3 * inputs["a"]}


def failing_mdf() -> MDF:
    """Build the MDF of ``a = 1 + x b``, ``b = 2 + x a``, ``f = (x - 2)**2 + 1e-3 a``.

    Gauss-Seidel contracts by x**2, so with 100 iterations it converges at x = 0.881 and fails at
    x = 0.948 (spec #11 Validation); x in [0, 1.5], start 0.5.
    """
    problem = Problem(
        [Product("a", "b", 1.0), Product("b", "a", 2.0), Shifted()],
        [DesignVariable("x", 0.0, 1.5, 0.5)],
        Objective("f"),
    )
    return MDF(problem, GaussSeidel(problem, max_iter=100), DriverOptions(fd_step=1e-8))


def test_mda_failure_ends_run() -> None:
    # SLSQP's first line-search point x = 1.5 fails before any accepted iterate.
    result = failing_mdf().run()
    assert result.converged is False
    assert result.message.startswith("MDANotConverged at {'x': 1.4")
    assert "GaussSeidel did not converge" in result.message
    assert result.x["x"] == 0.5
    assert result.kkt_residual == math.inf
    assert result.multipliers == {}
    assert result.active == ()
    # The failed solve counts: 100 iterations of the failing MDA on top of the converged ones.
    assert result.n_mda_iterations >= 100
    assert result.n_evaluations["da"] == result.n_mda_iterations


def test_mda_failure_at_start() -> None:
    driver = failing_mdf()
    with pytest.raises(MDANotConverged, match="GaussSeidel did not converge"):
        driver.run({"x": 1.2})
    # Hypercube starts 1.209, 0.553, 0.642, 0.881, 0.237, 1.103, 1.491, 0.027, 0.41, 0.948:
    # the four above 0.948 fail at the start and are skipped; the other six end at x = 1.5 in
    # their first line search, at their start.
    results = multistart(driver, 10, seed=0)
    assert len(results) == 6
    assert all(result.converged is False for result in results)
    assert all("MDANotConverged" in result.message for result in results)
    assert all(result.x["x"] < 0.9 for result in results)
