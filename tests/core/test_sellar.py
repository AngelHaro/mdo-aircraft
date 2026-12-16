"""Sellar MDA against the OpenMDAO reference values (contract 2.2 §Sellar reference)."""

import math

import numpy
import pytest
from scipy import optimize

from mdo.core import (
    IDF,
    MDF,
    Broyden,
    Constraint,
    DesignVariable,
    Discipline,
    DriverOptions,
    GaussSeidel,
    Jacobi,
    Newton,
    Objective,
    Problem,
    fd_step_study,
    multistart,
)
from mdo.core.drivers import KKT_TOL
from mdo.core.examples.sellar import SELLAR_YAML, SellarDis1, SellarDis2, SellarObjective
from mdo.core.examples.toys import Affine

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


# Partials check points of spec #10 Validation: the MDA reference and the second local optimum
# of #11.
PARTIALS_POINTS = [
    {"z": numpy.array([5.0, 2.0]), "x": 1.0, "y1": Y1_REF, "y2": Y2_REF},
    {"z": numpy.array([-1.71714, 0.13846]), "x": 0.11276, "y1": 3.16, "y2": 0.19895},
]
FD_STEP = 1e-7  # relative forward-difference step of spec #10 Validation
PARTIALS_ABS_TOL = 1e-6


def fd_partials(discipline: Discipline, point: dict) -> dict[tuple[str, str], numpy.ndarray]:
    """Forward FD of every (output, input) pair, step 1e-7 * max(|u_i|, 1), written here."""
    local = {variable.name: point[variable.name] for variable in discipline.inputs}
    base = discipline.evaluate(local)
    partials = {}
    for variable in discipline.inputs:
        flat = numpy.atleast_1d(numpy.asarray(local[variable.name], dtype=float))
        for output in discipline.outputs:
            partials[(output.name, variable.name)] = numpy.zeros((1, flat.size))
        for i in range(flat.size):
            moved = flat.copy()
            step = FD_STEP * max(abs(moved[i]), 1.0)
            moved[i] += step
            value = moved if variable.shape else float(moved[0])
            result = discipline.evaluate({**local, variable.name: value})
            for output in discipline.outputs:
                partials[(output.name, variable.name)][0, i] = (
                    result[output.name] - base[output.name]
                ) / step
    return partials


def partials_error(discipline: Discipline, point: dict, analytic: dict) -> float:
    """Largest absolute difference between ``analytic`` (missing pairs zero) and forward FD."""
    reference = fd_partials(discipline, point)
    assert set(analytic) <= set(reference)
    return max(
        float(numpy.max(numpy.abs(analytic.get(key, numpy.zeros_like(fd)) - fd)))
        for key, fd in reference.items()
    )


@pytest.mark.parametrize("point", PARTIALS_POINTS)
@pytest.mark.parametrize(
    "discipline",
    [SellarDis1(), SellarDis2(), SellarObjective(), Affine("y", {"a": 0.975, "b": -2.0}, 1.0)],
)
def test_partials_match_fd(discipline: Discipline, point: dict) -> None:
    point = {**point, "a": point["y1"], "b": point["y2"]}
    local = {variable.name: point[variable.name] for variable in discipline.inputs}
    analytic = discipline.compute_partials(local)
    assert analytic is not None
    for (output, variable), array in analytic.items():
        sizes = {
            v.name: int(numpy.prod(v.shape)) for v in (*discipline.inputs, *discipline.outputs)
        }
        assert array.shape == (sizes[output], sizes[variable])
    assert partials_error(discipline, point, analytic) <= PARTIALS_ABS_TOL
    # Negative control: every analytic partial with a flipped sign fails the check (all the
    # nonzero partials of these disciplines are >= 0.1 in magnitude at both points, except
    # df/dy2 = -exp(-y2), so it is skipped at the reference point where exp(-12) ~ 6e-6).
    for key, array in analytic.items():
        if float(numpy.max(numpy.abs(array))) < 10 * PARTIALS_ABS_TOL:
            continue
        flipped = {**analytic, key: -array}
        assert partials_error(discipline, point, flipped) > PARTIALS_ABS_TOL, key


def test_newton_reference() -> None:
    newton = Newton(sellar_problem()).solve(X_REF)
    check_reference_state(newton.values)
    assert newton.converged
    # Iterations from the design-session prototype (spec #10 Validation), tol 1e-8.
    assert newton.iterations == 4
    assert len(newton.residual_history) == 4
    assert newton.residual_history[-1] <= 1e-8 < newton.residual_history[-2]
    assert newton.iterations < GaussSeidel(sellar_problem()).solve(X_REF).iterations
    # One evaluation per block discipline per iteration (analytic partials, no FD calls).
    assert newton.n_evaluations == {"dis1": 4, "SellarDis2": 4, "SellarObjective": 1}


def test_broyden_reference() -> None:
    broyden = Broyden(sellar_problem()).solve(X_REF)
    check_reference_state(broyden.values)
    assert broyden.converged
    # Iterations from the design-session prototype (spec #10 Validation), tol 1e-8.
    assert broyden.iterations == 5
    assert broyden.residual_history[-1] <= 1e-8 < broyden.residual_history[-2]
    assert broyden.iterations < GaussSeidel(sellar_problem()).solve(X_REF).iterations
    # F(y_0) and B_0 before iterating, then one F per iteration: iterations + 1.
    assert broyden.n_evaluations == {"dis1": 6, "SellarDis2": 6, "SellarObjective": 1}


# Sellar optimum of spec #11 Validation (design-session prototype, numpy 2.5.3, scipy 1.18.1);
# tolerances of SPECIFICATIONS §7: 1e-4 relative on f*, 1e-3 absolute on the design.
F_STAR = 3.1833939516
Z_STAR = (1.97764, 0.0)


def sellar_mdf(options: DriverOptions | None = None) -> MDF:
    problem = Problem.from_yaml(SELLAR_YAML)
    return MDF(problem, GaussSeidel(problem), options or DriverOptions(fd_step=1e-8))


def test_mdf_optimum() -> None:
    result = sellar_mdf().run()
    assert result.converged
    assert result.objective == pytest.approx(F_STAR, rel=1e-4)
    assert result.x["z"] == pytest.approx(Z_STAR, abs=1e-3)
    assert result.x["x"] == pytest.approx(0.0, abs=1e-3)
    assert result.outputs["y1"] == pytest.approx(3.16, abs=1e-6)
    assert result.kkt_residual <= 1e-6
    assert result.fd_step == 1e-8


def test_mdf_multipliers_and_active_set() -> None:
    result = sellar_mdf().run()
    assert set(result.active) == {"g1:upper", "z[1]:lb", "x:lb"}
    # 3 active constraints in 3 variables make the KKT system square, so the residual is ~1e-15
    # here whatever the gradient error; the error goes into the multipliers instead (x:lb is
    # FD-sensitive: 0.00720 with step 1e-4, hence its wider tolerance).
    expected = {"g1:upper": 0.98684, "z[1]:lb": 0.98159, "x:lb": 0.00623}
    tolerance = {"g1:upper": 1e-3, "z[1]:lb": 1e-3, "x:lb": 5e-4}
    for label, value in result.multipliers.items():
        if label in expected:
            assert value == pytest.approx(expected[label], abs=tolerance[label]), label
        else:
            assert value == 0.0, label
    assert result.kkt_residual <= 1e-6


def test_mdf_interior_local_optimum() -> None:
    # Non-vertex optimum (only g1 active): here the KKT residual measures stationarity.
    result = sellar_mdf().run({"z": [-6.251, 1.577], "x": 8.352})
    assert result.converged
    assert result.objective == pytest.approx(4.1307589, abs=1e-6)
    assert result.x["z"] == pytest.approx((-1.71714, 0.13846), abs=1e-3)
    assert result.x["x"] == pytest.approx(0.11276, abs=1e-3)
    assert set(result.active) == {"g1:upper"}
    assert result.multipliers["g1:upper"] == pytest.approx(1.00767, abs=1e-3)
    assert result.kkt_residual <= 1e-6


def test_multistart_sellar() -> None:
    driver = sellar_mdf(DriverOptions())
    results = multistart(driver, n_starts=10, seed=0)
    # The step study runs once at the problem's initial design, before the starts.
    assert driver.step_study is not None
    assert driver.step_study.chosen == 1e-8
    assert len(results) == 10
    # Prototype: 6 at the global optimum, 4 at the interior local one; the split is not asserted.
    local = 4.1307589
    for result in results:
        assert result.converged
        assert result.fd_step == 1e-8
        assert min(abs(result.objective - F_STAR), abs(result.objective - local)) <= 1e-6
        assert max(result.g) <= 1e-6  # feasibility rule: converged implies feasible rows
        assert max(abs(result.h), default=0.0) <= 1e-6
    assert any(abs(result.objective - F_STAR) <= 1e-6 for result in results)


# IDF of spec #12 Validation (design-session prototype, numpy 2.5.3, scipy 1.18.1): the same
# optimum, active set and inequality multipliers as MDF, from the YAML start with copies = 1.
Y2_STAR = 3.75528
MULTIPLIERS_STAR = {"g1:upper": 0.98684, "z[1]:lb": 0.98159, "x:lb": 0.00623}
MULTIPLIER_TOL = {"g1:upper": 1e-3, "z[1]:lb": 1e-3, "x:lb": 5e-4}


def sellar_idf(options: DriverOptions | None = None) -> IDF:
    return IDF(Problem.from_yaml(SELLAR_YAML), options or DriverOptions())


def test_idf_matches_mdf() -> None:
    mdf = sellar_mdf().run()
    driver = sellar_idf()
    idf = driver.run()
    assert idf.converged
    assert idf.formulation == "IDF"
    assert idf.objective == pytest.approx(mdf.objective, rel=1e-4)
    assert idf.objective == pytest.approx(3.18339, rel=1e-4)
    assert idf.x["z"] == pytest.approx(mdf.x["z"], abs=1e-3)
    assert idf.x["z"] == pytest.approx(Z_STAR, abs=1e-3)
    assert idf.x["x"] == pytest.approx(mdf.x["x"], abs=1e-3)
    assert idf.x["x"] == pytest.approx(0.0, abs=1e-3)
    assert idf.outputs["y1"] == pytest.approx(3.16, abs=1e-3)
    assert idf.outputs["y2"] == pytest.approx(Y2_STAR, abs=1e-3)
    # Step study of the prototype: plateau 1e-5…1e-10, chosen 1e-7.
    assert driver.step_study is not None
    assert driver.step_study.plateau == (1e-5, 1e-10)
    assert idf.fd_step == driver.step_study.chosen == 1e-7
    # No MDA: each discipline once per point, so the three counts are equal.
    assert idf.n_mda_iterations == 0
    assert set(idf.n_evaluations) == {"dis1", "SellarDis2", "SellarObjective"}
    assert len(set(idf.n_evaluations.values())) == 1
    assert idf.n_evaluations["dis1"] > 0


def test_idf_consistency_and_multipliers() -> None:
    mdf = sellar_mdf().run()
    idf = sellar_idf().run()
    assert idf.h.shape == (2,)  # consistency rows y1:cons, y2:cons (Sellar has no h rows)
    assert max(abs(idf.h)) <= 1e-6
    assert set(idf.active) == set(mdf.active) == set(MULTIPLIERS_STAR)
    # Multipliers are sensitivities of the same optimum: equal to MDF's (spec #12 Validation).
    for label, expected in MULTIPLIERS_STAR.items():
        tolerance = MULTIPLIER_TOL[label]
        assert idf.multipliers[label] == pytest.approx(expected, abs=tolerance), label
        assert idf.multipliers[label] == pytest.approx(mdf.multipliers[label], abs=tolerance)
    # Consistency multipliers exist (free sign, not asserted); every other label is inactive.
    assert {"y1:cons", "y2:cons"} <= set(idf.multipliers)
    for label, value in idf.multipliers.items():
        if label not in MULTIPLIERS_STAR and not label.endswith(":cons"):
            assert value == 0.0, label
    assert idf.kkt_residual <= 1e-6


INTERIOR_F = 4.1307589  # second local optimum (spec #11/#12 Validation)


def test_idf_interior_optimum() -> None:
    # Non-vertex optimum (only g1 active): the KKT residual measures stationarity here.
    result = sellar_idf().run({"z": [-6.251, 1.577], "x": 8.352})
    assert result.converged
    assert result.objective == pytest.approx(INTERIOR_F, abs=1e-6)
    assert result.x["z"] == pytest.approx((-1.71714, 0.13846), abs=1e-3)
    assert result.x["x"] == pytest.approx(0.11276, abs=1e-3)
    assert result.outputs["y1"] == pytest.approx(3.16, abs=1e-3)
    assert result.outputs["y2"] == pytest.approx(0.19895, abs=1e-3)
    assert set(result.active) == {"g1:upper"}
    assert result.multipliers["g1:upper"] == pytest.approx(1.00767, abs=1e-3)
    assert result.kkt_residual <= 1e-6
    assert max(abs(result.h)) <= 1e-6


def test_idf_multistart() -> None:
    driver = sellar_idf()
    results = multistart(driver, n_starts=10, seed=0)
    assert driver.step_study is not None
    assert driver.step_study.chosen == 1e-7
    assert len(results) == 10
    for result in results:
        # Every start reaches one of the two optima, feasible, with SLSQP success.
        assert min(abs(result.objective - F_STAR), abs(result.objective - INTERIOR_F)) <= 1e-6
        assert result.message.startswith("Optimization terminated successfully")
        assert max(result.g) <= 1e-6
        assert max(abs(result.h)) <= 1e-6
    # Data fact (2.2 §Drivers, IDF): start 10 (z = (-8.72, 4.35), x = 2.36) ends at the interior
    # optimum with a forward-FD KKT residual of 1.03e-6, just above KKT_TOL, so it may be not
    # converged, and only by that margin; every other start converges. The point itself is
    # stationary: the excess is forward-FD truncation (test_idf_start10_stationary_by_central_fd).
    assert all(result.converged for result in results[:9])
    if not results[9].converged:
        assert abs(results[9].objective - INTERIOR_F) <= 1e-6
        assert results[9].kkt_residual <= 2e-6
    assert any(abs(result.objective - F_STAR) <= 1e-6 for result in results)


def test_idf_start10_stationary_by_central_fd() -> None:
    # Review of queue B: the end point of start 10 is stationary to 2.2e-7 by central FD at every
    # step 1e-5...1e-8, while its forward-FD residual grows with the step (O(h) truncation). The
    # KKT system is rebuilt here from public pieces (central step study + NNLS), not from the
    # driver's own report.
    problem = Problem.from_yaml(SELLAR_YAML)
    end = multistart(sellar_idf(), n_starts=10, seed=0)[9]
    assert abs(end.objective - INTERIOR_F) <= 1e-6
    point = {**end.x, "y1": end.outputs["y1"], "y2": end.outputs["y2"]}  # copies = outputs
    steps = (1e-5, 1e-6, 1e-7, 1e-8)
    central = fd_step_study(IDF(problem, DriverOptions(fd_scheme="central")), point, steps)
    forward = fd_step_study(IDF(problem), point, steps)

    def kkt(jacobian: numpy.ndarray) -> float:
        # Rows [f, g1, g2, y1:cons, y2:cons]; at this interior point only g1 is active and no
        # bound is active, so the columns are grad g1 and +/- grad of the consistency rows.
        grad_f, grad_g1, grad_h = jacobian[0], jacobian[1], jacobian[3:5]
        matrix = numpy.column_stack([grad_g1, *grad_h, *(-grad_h)])
        solution, _ = optimize.nnls(matrix, -grad_f)
        return float(numpy.max(numpy.abs(grad_f + matrix @ solution)))

    central_kkt = [kkt(jacobian) for jacobian in central.derivatives]
    forward_kkt = [kkt(jacobian) for jacobian in forward.derivatives]
    assert max(central_kkt) <= 5e-7 < KKT_TOL
    # Control: the forward residual exceeds KKT_TOL at the larger steps and falls ~10x per decade.
    assert forward_kkt[0] > 10 * KKT_TOL and forward_kkt[1] > KKT_TOL
    assert forward_kkt[0] / forward_kkt[1] > 5.0


def test_mdf_idf_evaluation_report() -> None:
    # Learning output for #41: discipline calls of the whole run from the YAML start, step study
    # included in both (default options).
    problem = Problem.from_yaml(SELLAR_YAML)
    mdf = MDF(problem, GaussSeidel(problem)).run()
    idf = sellar_idf().run()
    print(f"MDF n_evaluations: {mdf.n_evaluations} (MDA iterations {mdf.n_mda_iterations})")
    print(f"IDF n_evaluations: {idf.n_evaluations}")
    assert mdf.converged and idf.converged
    assert idf.n_evaluations["dis1"] < mdf.n_evaluations["dis1"]
    assert (
        idf.n_evaluations["dis1"]
        == idf.n_evaluations["SellarDis2"]
        == idf.n_evaluations["SellarObjective"]
    )
