"""MDF of a core problem in OpenMDAO: solver, total derivatives and optimisers are theirs.

Contract: ``docs/knowledge/spec/2.12-openmdao.md``. OpenMDAO: Gray et al. (2019), "OpenMDAO: an
open-source framework for multidisciplinary design, analysis, and optimization", Structural and
Multidisciplinary Optimization 59, 1075-1104.
"""

from __future__ import annotations

import time
import warnings
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, get_args

import numpy
import openmdao.api as om

from mdo.core.problem import Problem
from mdo.core.variables import Value
from mdo.omdao.component import FD_STEP, DisciplineComponent

__all__ = [
    "COBYLA_RHOBEG",
    "COBYLA_TOL",
    "FD_STEP",
    "SLSQP_TOL",
    "SOLVER_TOL",
    "OpenMDAORun",
    "Optimizer",
    "run_openmdao",
    "to_openmdao",
]

SLSQP_TOL: float = 1e-9
"""``tol`` of SLSQP on the scaled problem."""

COBYLA_TOL: float = 1e-8
"""``tol`` of COBYLA: final radius of its trust region, scaled variables."""

COBYLA_RHOBEG: float = 0.02
"""First step of COBYLA, scaled; a larger one leaves the validity range of the aerodynamics."""

SOLVER_TOL: float = 1e-10
"""Relative and absolute tolerance of the block Gauss-Seidel solver."""

Optimizer = Literal["SLSQP", "COBYLA"]
"""The optimisers of the check: with gradients and without."""

_SOLVER_MAX_ITER = 100
_WHOLE_MODEL = "The top level group has a nonlinear solver that computes gradients"
_TOL: Mapping[str, float] = {"SLSQP": SLSQP_TOL, "COBYLA": COBYLA_TOL}
_MAX_ITER: Mapping[str, int] = {"SLSQP": 200, "COBYLA": 5000}


@dataclass(frozen=True)
class OpenMDAORun:
    """One optimisation in OpenMDAO, SI values.

    ``max_violation`` is the largest scaled violation of a row or bound (0 when feasible);
    ``evaluations`` the ``evaluate`` calls of each discipline, those of its finite differences
    included; ``wall_time_s`` the time of the optimisation, in s, the set-up apart.
    """

    optimizer: str
    objective: float
    design: Mapping[str, Value]
    success: bool
    max_violation: float  # largest scaled violation of a row or bound, >= 0
    evaluations: Mapping[str, int]  # calls per discipline
    wall_time_s: float


def _check(problem: Problem, optimizer: str) -> None:
    """Refuse what :func:`to_openmdao` does not translate."""
    if optimizer not in get_args(Optimizer):
        raise ValueError(f"optimizer must be one of {get_args(Optimizer)}, got {optimizer!r}")
    if problem.objective.sense != "min":
        raise ValueError(f"objective {problem.objective.name!r}: only sense 'min' is supported")
    equalities = [c.name for c in problem.constraints if c.equals is not None]
    if equalities:
        raise ValueError(f"constraints {equalities}: 'equals' is not supported")


def _ref(problem: Problem, name: str, ref: float | None) -> float:
    """Return the scaling reference of a design variable, by the rule of ``mdo.core``."""
    return problem.variables[name].ref if ref is None else ref


def to_openmdao(problem: Problem, optimizer: Optimizer = "SLSQP") -> om.Problem:
    """Return the set-up OpenMDAO problem at the initial design of ``problem``.

    One :class:`~mdo.omdao.component.DisciplineComponent` per discipline, in order, with every
    name promoted; ``NonlinearBlockGS`` (``SOLVER_TOL`` relative and absolute, 100 iterations, an
    error if it does not converge), ``DirectSolver``, and the design variables, the objective and
    the constraint rows with their ``ref``.

    Parameters
    ----------
    problem : Problem
        Minimised objective, inequality constraints only.
    optimizer : {"SLSQP", "COBYLA"}
        Optimiser of the driver.

    Returns
    -------
    openmdao.api.Problem

    Raises
    ------
    ValueError
        An optimizer outside ``Optimizer``, an objective with sense ``"max"`` or a constraint
        with ``equals``.
    """
    _check(problem, optimizer)
    prob = om.Problem(reports=False)
    model = prob.model
    for discipline in problem.disciplines:
        component = DisciplineComponent(discipline=discipline)
        model.add_subsystem(discipline.name, component, promotes=["*"])
    model.nonlinear_solver = om.NonlinearBlockGS(
        rtol=SOLVER_TOL,
        atol=SOLVER_TOL,
        maxiter=_SOLVER_MAX_ITER,
        err_on_non_converge=True,
        iprint=-1,
    )
    model.linear_solver = om.DirectSolver()

    for dv in problem.design_variables:
        ref = _ref(problem, dv.name, dv.ref)
        model.add_design_var(dv.name, lower=dv.lower, upper=dv.upper, ref=ref)
    model.add_objective(problem.objective.name, ref=problem.objective.ref)
    for row in problem.constraints:
        model.add_constraint(row.name, lower=row.lower, upper=row.upper, ref=row.ref)

    driver = om.ScipyOptimizeDriver(
        optimizer=optimizer, tol=_TOL[optimizer], maxiter=_MAX_ITER[optimizer], disp=False
    )
    if optimizer == "COBYLA":
        driver.opt_settings["rhobeg"] = COBYLA_RHOBEG
    prob.driver = driver

    fixed = {dv.name: dv.initial for dv in problem.design_variables} | problem.parameters
    for name, value in fixed.items():  # one start value for the inputs that share a name
        model.set_input_defaults(name, val=value)
    prob.setup()
    return prob


def _core_value(problem: Problem, prob: om.Problem, name: str) -> Value:
    """Return the value of ``name`` in ``prob`` as a core value."""
    value = numpy.asarray(prob.get_val(name), dtype=float)
    shape = problem.variables[name].shape
    return float(value.reshape(-1)[0]) if shape == () else value.reshape(shape).copy()


def _max_violation(problem: Problem, prob: om.Problem) -> float:
    """Return the largest scaled violation of a row or bound at the state of ``prob``, >= 0."""
    values = {name: _core_value(problem, prob, name) for name in problem.variables}
    _, rows, _ = problem.evaluate_functions(values)
    violations = [rows]
    for dv in problem.design_variables:
        ref = _ref(problem, dv.name, dv.ref)
        value = numpy.asarray(values[dv.name])
        violations.append(numpy.ravel(value - dv.upper) / ref)
        violations.append(numpy.ravel(dv.lower - value) / ref)
    return float(numpy.max(numpy.concatenate(violations), initial=0.0))


def run_openmdao(problem: Problem, optimizer: Optimizer = "SLSQP") -> OpenMDAORun:
    """Optimise in OpenMDAO from the initial design of ``problem``.

    Parameters
    ----------
    problem, optimizer
        As :func:`to_openmdao`.

    Returns
    -------
    OpenMDAORun
        The state in which the driver leaves the model; ``success=False`` when the optimiser
        stops without success.

    Raises
    ------
    ValueError
        As :func:`to_openmdao`.
    openmdao.api.AnalysisError
        The coupling loop does not converge. An error of a discipline propagates as well.
    """
    prob = to_openmdao(problem, optimizer)
    before = {d.name: d.n_evaluations for d in problem.disciplines}
    with warnings.catch_warnings():
        # The coupled model has one solver at the top, so all of it is in the iteration: expected.
        warnings.filterwarnings("ignore", message=_WHOLE_MODEL, category=om.OpenMDAOWarning)
        start_s = time.perf_counter()
        result = prob.run_driver()
        wall_time_s = time.perf_counter() - start_s
    return OpenMDAORun(
        optimizer=optimizer,
        objective=float(_core_value(problem, prob, problem.objective.name)),
        design={dv.name: _core_value(problem, prob, dv.name) for dv in problem.design_variables},
        success=bool(result.success),
        max_violation=_max_violation(problem, prob),
        evaluations={d.name: d.n_evaluations - before[d.name] for d in problem.disciplines},
        wall_time_s=wall_time_s,
    )
