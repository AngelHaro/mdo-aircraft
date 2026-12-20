"""MDF driver: optimality report, counts, labels and negative controls (spec #11 Validation)."""

import math
from collections.abc import Mapping

import numpy
import pytest

from mdo.core import (
    IDF,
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
    ProblemDefinitionError,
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


class Gentle(Shifted):
    """Test discipline: ``f = 0.05 (x - 2)**2 + 1e-3 a``, a small first SLSQP step."""

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{"f": ...}``."""
        return {"f": 0.05 * (inputs["x"] - 2.0) ** 2 + 1e-3 * inputs["a"]}


def failing_problem(objective: Discipline, initial: float) -> Problem:
    """Build the problem of :func:`failing_mdf` with another objective discipline and start."""
    return Problem(
        [Product("a", "b", 1.0), Product("b", "a", 2.0), objective],
        [DesignVariable("x", 0.0, 1.5, initial)],
        Objective("f"),
    )


def test_mda_failure_after_accepted_iterate() -> None:
    # The gentle objective makes the first step short (x = 0.64, MDA converges) and the second
    # one long (into x > 0.948, MDA fails): the result is at the accepted iterate.
    problem = failing_problem(Gentle(), 0.5)
    result = MDF(problem, GaussSeidel(problem, max_iter=100), DriverOptions(fd_step=1e-8)).run()
    # Oracle: the iterate after one SLSQP iteration, from a run stopped by maxiter=1.
    one_step = MDF(
        problem, GaussSeidel(problem, max_iter=100), DriverOptions(fd_step=1e-8, maxiter=1)
    ).run()
    assert one_step.message == "Iteration limit reached"
    assert result.converged is False
    assert result.x["x"] == one_step.x["x"]
    assert 0.5 < result.x["x"] < 0.9
    assert result.objective == pytest.approx(0.05 * (result.x["x"] - 2.0) ** 2, abs=1e-1)
    failing = float(result.message.split("{'x': ")[1].split("}")[0])
    assert failing > 0.9


class Nested(Discipline):
    """Test discipline: ``a`` of :func:`failing_problem` at ``x``, solved by its own MDA."""

    def __init__(self) -> None:
        super().__init__()
        self._mda = GaussSeidel(failing_problem(Shifted("inner"), 0.5), max_iter=100)

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Scalar ``x``."""
        return (Variable("x", "1"),)

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """Scalar ``a``."""
        return (Variable("a", "1"),)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{"a": ...}`` of the nested problem; its ``MDANotConverged`` propagates."""
        return {"a": self._mda.solve(inputs).values["a"]}


def test_nested_mda_failure_ends_run() -> None:
    # The MDA that fails (x > 0.948) belongs to a problem inside a discipline: the run ends as in
    # test_mda_failure_ends_run and counts its own disciplines, not "da" and "db" of the nested one.
    problem = Problem([Nested(), Shifted()], [DesignVariable("x", 0.0, 1.5, 0.5)], Objective("f"))
    result = MDF(problem, GaussSeidel(problem), DriverOptions(fd_step=1e-8)).run()
    assert result.converged is False
    assert result.message.startswith("MDANotConverged at {'x': 1.4")
    assert result.x["x"] == 0.5
    # x0 and one forward difference; the third call of Nested raises, before Shifted is called.
    assert result.n_evaluations == {"Nested": 2, "Shifted": 2}
    assert result.n_evaluations == {d.name: d.n_evaluations for d in problem.disciplines}
    assert result.n_mda_iterations == 0  # no cycle in the outer problem


def test_mda_failure_in_step_study() -> None:
    # The MDA converges at x0 = 0.85 but fails at the study point 0.85 + 0.1 * 1.5 = 1.0: the run
    # ends at x0, not converged, with no step.
    problem = failing_problem(Shifted(), 0.5)
    driver = MDF(problem, GaussSeidel(problem, max_iter=100))
    result = driver.run({"x": 0.85})
    assert result.converged is False
    assert result.message.startswith("MDANotConverged at {'x': 1.0}")
    assert result.x["x"] == 0.85
    assert math.isnan(result.fd_step)
    assert result.kkt_residual == math.inf
    assert driver.step_study is None
    # multistart cannot choose a step when the study at the initial design fails: it raises.
    problem = failing_problem(Shifted(), 0.9)
    with pytest.raises(MDANotConverged):
        multistart(MDF(problem, GaussSeidel(problem, max_iter=100)), 3, seed=0)


@pytest.mark.parametrize("scheme", ["forward", "central"])
def test_fd_schemes_and_box(scheme: str) -> None:
    # f = a**2 + b**2 at a on a bound and b = 0.3 inside, step 0.1 of the range 4 (h = 0.4).
    # Inward one-sided at a = +-2: (4 - 1.6**2) / 0.4 = 3.6 (a step out of the box would give
    # 4.4); central at b: exactly 0.6 (a divisor h instead of 2h would give 1.2); forward at b:
    # 0.6 + h = 1.0.
    problem = Problem(
        [Quadratic()],
        [DesignVariable("a", -2.0, 2.0, 2.0), DesignVariable("b", -2.0, 2.0, 0.3)],
        Objective("f"),
        [Constraint("c", lower=1.0)],
    )
    driver = MDF(problem, GaussSeidel(problem), DriverOptions(fd_scheme=scheme))
    expected_b = 0.6 if scheme == "central" else 1.0
    for a, expected_a in [(2.0, 3.6), (-2.0, -3.6)]:
        derivatives = fd_step_study(driver, {"a": a, "b": 0.3}, (1e-1,)).derivatives[0]
        assert derivatives[0] == pytest.approx([expected_a, expected_b], abs=1e-12)
        assert derivatives[1] == pytest.approx([-1.0, -1.0], abs=1e-12)  # c >= 1: row 1 - c
    # The central scheme also reaches the analytic optimum of the first analytic case.
    result = MDF(problem, GaussSeidel(problem), DriverOptions(fd_step=1e-8, fd_scheme=scheme)).run(
        {"a": 1.5, "b": 1.5}
    )
    assert result.converged
    assert result.multipliers["c:lower"] == pytest.approx(1.0, abs=1e-4)


def test_unknown_start_name() -> None:
    with pytest.raises(ProblemDefinitionError, match="y1"):
        sellar_mdf(DriverOptions(fd_step=1e-8)).run({"y1": 1.0})


# -- IDF (spec #12) ------------------------------------------------------------------------------


def sellar_idf(options: DriverOptions | None = None) -> IDF:
    return IDF(Problem.from_yaml(SELLAR_YAML), options or DriverOptions())


# Coupling of the bounded-copy toy: a vector with an upper bound only and ref 2.
B = Variable("b", "1", shape=(2,), upper=2.0, ref=2.0)


class Spread(Discipline):
    """Test discipline: ``b = (x, 0.5 x)``."""

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Scalar ``x``."""
        return (Variable("x", "1"),)

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """``b`` (2,), bounded above by 2."""
        return (B,)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{"b": ...}``."""
        return {"b": numpy.array([inputs["x"], 0.5 * inputs["x"]])}


class Bowl(Discipline):
    """Test discipline: ``f = (b0 - 3)**2 + (b1 - 3)**2``."""

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """``b`` (2,)."""
        return (B,)

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """Scalar ``f``."""
        return (Variable("f", "1"),)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{"f": ...}``."""
        b = inputs["b"]
        return {"f": (b[0] - 3.0) ** 2 + (b[1] - 3.0) ** 2}


def bowl_idf(options: DriverOptions | None = None) -> IDF:
    problem = Problem([Spread(), Bowl()], [DesignVariable("x", 0.0, 10.0, 1.0)], Objective("f"))
    return IDF(problem, options or DriverOptions(fd_step=1e-7))


def test_idf_vector_and_labels() -> None:
    # Vector order through the step-study columns [z0, z1, x, y1^, y2^] and rows
    # [f, g1, g2, y1:cons, y2:cons], at z = (5, 2), x = 1, y1^ = 4, y2^ = 9 (copies from x).
    driver = sellar_idf()
    study = fd_step_study(driver, {"y1": 4.0, "y2": 9.0}, (1e-1, 1e-6))
    assert study.derivatives.shape == (2, 5, 5)
    fine = study.derivatives[1]
    # y1:cons = y1^ - (z0**2 + z1 + x - 0.2 y2^); y2:cons = y2^ - (sqrt(|y1^|) + z0 + z1).
    assert fine[3] == pytest.approx([-10.0, -1.0, -1.0, 1.0, 0.2], abs=1e-4)
    assert fine[4] == pytest.approx([-1.0, -1.0, 0.0, -0.25, 1.0], abs=1e-4)
    # f = x**2 + z1 + y1^ + exp(-y2^) reads the copies (textbook IDF); g1 = 3.16 - y1^.
    assert fine[0] == pytest.approx([0.0, 1.0, 2.0, 1.0, -math.exp(-9.0)], abs=1e-4)
    assert fine[1] == pytest.approx([0.0, 0.0, 0.0, -1.0, 0.0], abs=1e-4)
    # An unbounded copy takes ref as its range: scaled step = fd_step (0.1 here, not 0.1 * inf).
    coarse = study.derivatives[0]
    assert coarse[4, 3] == pytest.approx(-(math.sqrt(4.1) - 2.0) / 0.1, abs=1e-12)
    # Missing copies start at ref * ones: y1^ = 1 gives d(y2:cons)/d(y1^) = -0.5.
    start = fd_step_study(driver, {}, (1e-6,)).derivatives[0]
    assert start[4, 3] == pytest.approx(-0.5, abs=1e-4)
    # Labels through the result: problem rows, consistency rows, design bounds; Sellar's
    # couplings have no bounds, so no copy bound labels.
    result = sellar_idf(DriverOptions(fd_step=1e-7)).run()
    assert set(result.multipliers) == {
        "g1:upper",
        "g2:upper",
        "y1:cons",
        "y2:cons",
        "z[0]:lb",
        "z[0]:ub",
        "z[1]:lb",
        "z[1]:ub",
        "x:lb",
        "x:ub",
    }
    assert list(result.multipliers)[2:4] == ["y1:cons", "y2:cons"]
    assert set(result.x) == {"z", "x"}
    assert set(result.outputs) == {"y1", "y2", "f", "g1", "g2"}
    assert result.h.shape == (2,)
    assert result.g[0] == pytest.approx(3.16 - result.outputs["y1"], abs=1e-6)
    check_feasible_if_converged(result)
    # x0 names must be design variables or couplings.
    with pytest.raises(ProblemDefinitionError, match="design variables or couplings"):
        sellar_idf().run({"f": 1.0})


def test_idf_copy_bounds() -> None:
    # Toy b = (x, x/2), f = |b - 3|**2, b <= 2: the copy bound b[0]:ub is active at x = 2. Scaled
    # u = (x, b0^/2, b1^/2); KKT by hand: grad f = (0, -4, -8), cons rows u1 - x/2, u2 - x/4:
    # x-row -mu0/2 - mu1/4 = 0, u2-row -8 + mu1 = 0, u1-row -4 + mu0 + nu = 0, so
    # mu1 = 8, mu0 = -4, nu = 8 (= -df/dx * dx/du1 = 4 * 2).
    driver = bowl_idf()
    # Copies start at ref * ones = (2, 2), i.e. u = (1, 1): df/du = 4 (2 u - 3) = -4.
    start = fd_step_study(driver, {}, (1e-7,)).derivatives[0]
    assert start[0, 1:] == pytest.approx([-4.0, -4.0], abs=1e-4)
    result = driver.run()
    assert result.converged
    assert result.x["x"] == pytest.approx(2.0, abs=1e-6)
    assert result.outputs["b"] == pytest.approx([2.0, 1.0], abs=1e-6)
    assert result.active == ("b[0]:ub",)
    assert result.multipliers["b[0]:ub"] == pytest.approx(8.0, abs=1e-4)
    assert result.multipliers["b[0]:cons"] == pytest.approx(-4.0, abs=1e-4)
    assert result.multipliers["b[1]:cons"] == pytest.approx(8.0, abs=1e-4)
    # Only the bounds that exist get labels: upper on the copies, both on x.
    assert set(result.multipliers) == {
        "b[0]:cons",
        "b[1]:cons",
        "x:lb",
        "x:ub",
        "b[0]:ub",
        "b[1]:ub",
    }
    assert result.multipliers["b[1]:ub"] == 0.0
    # The copy bound is in the KKT system: without its column the u1 row would keep -4 + mu0.
    assert result.kkt_residual <= 1e-6
    # x0 can start the copies: b^ = (4, 4) gives u = (2, 2) and df/du = 4.
    moved = fd_step_study(driver, {"b": [4.0, 4.0]}, (1e-7,)).derivatives[0]
    assert moved[0, 1:] == pytest.approx([4.0, 4.0], abs=1e-4)


def test_idf_early_stop_not_converged() -> None:
    # Negative control: one SLSQP iteration leaves the consistency rows violated (prototype
    # max |h| ~ 4.3) although the square KKT system gives a residual ~ 1e-15.
    result = sellar_idf(DriverOptions(maxiter=1)).run()
    assert result.converged is False
    assert max(abs(result.h)) > 1e-3
    # Positive control: the default iteration limit converges.
    assert sellar_idf().run().converged is True


def test_idf_success_but_infeasible_not_converged() -> None:
    # Feasibility clause of converged: with ftol = 10, SLSQP reports success while the
    # consistency rows are still violated (spec #12 premise; checked in P1: max |h| = 4.34).
    result = sellar_idf(DriverOptions(ftol=10.0)).run()
    assert result.message.startswith("Optimization terminated successfully")
    assert max(abs(result.h)) > 1e-3
    assert result.kkt_residual <= 1e-6  # only feasibility fails
    assert result.converged is False
