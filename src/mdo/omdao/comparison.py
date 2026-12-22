"""Our MDF beside the two optimisers of OpenMDAO on one problem, and the gate of G5.

Contract: ``docs/knowledge/spec/2.12-openmdao.md``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import get_args

from mdo.core.drivers import MDF, DriverOptions
from mdo.core.mda import GaussSeidel
from mdo.core.problem import Problem
from mdo.core.result import OptResult
from mdo.omdao.mdf import (
    OpenMDAORun,
    Optimizer,
    derivative_difference,
    multipliers_openmdao,
    run_openmdao,
)

MAX_VIOLATION: float = 1e-6
"""Largest scaled violation of a row or bound that the gate accepts."""

_OUR_FD_STEP = 1e-6  # fraction of the range


@dataclass(frozen=True)
class Comparison:
    """Our optimum and those of OpenMDAO on one problem, all from its initial design.

    ``objective_difference`` is OpenMDAO / ours - 1 by optimizer; ``derivative_difference`` that
    of :func:`~mdo.omdao.mdf.derivative_difference` at our optimum; ``multiplier_difference`` the
    largest absolute difference of a scaled multiplier over the labels of either.
    """

    name: str
    ours: OptResult
    ours_wall_time_s: float
    runs: Mapping[str, OpenMDAORun]  # by optimizer
    objective_difference: Mapping[str, float]  # by optimizer: OpenMDAO / ours - 1
    derivative_difference: float  # at our optimum
    multiplier_difference: float  # largest |difference| over the labels of either, scaled


def compare(name: str, problem: Problem) -> Comparison:
    """Solve ``problem`` with our MDF and with both optimisers of OpenMDAO.

    Ours is MDF on Gauss-Seidel with ``DriverOptions(fd_step=1e-6)``. Every run starts from the
    initial design of ``problem``.

    Parameters
    ----------
    name : str
        Name of the comparison.
    problem : Problem
        Minimised objective, inequality constraints only.

    Returns
    -------
    Comparison

    Raises
    ------
    ValueError
        As :func:`~mdo.omdao.mdf.to_openmdao`. An error of a discipline or a coupling loop that
        does not converge propagates.
    """
    ours = MDF(problem, GaussSeidel(problem), DriverOptions(fd_step=_OUR_FD_STEP)).run()
    runs = {optimizer: run_openmdao(problem, optimizer) for optimizer in get_args(Optimizer)}
    theirs = multipliers_openmdao(problem, ours.x)
    return Comparison(
        name=name,
        ours=ours,
        ours_wall_time_s=ours.wall_time_s,
        runs=runs,
        objective_difference={
            optimizer: run.objective / ours.objective - 1.0 for optimizer, run in runs.items()
        },
        derivative_difference=derivative_difference(problem, ours.x),
        multiplier_difference=max(
            (
                abs(theirs.get(label, 0.0) - ours.multipliers.get(label, 0.0))
                for label in {*theirs, *ours.multipliers}
            ),
            default=0.0,
        ),
    )


def gate_failures(comparison: Comparison, tolerance: float) -> list[str]:
    """Return why a comparison misses the gate; empty when it is met.

    Parameters
    ----------
    comparison : Comparison
        Result of :func:`compare`.
    tolerance : float
        Largest accepted ``|objective_difference|``, relative.

    Returns
    -------
    list[str]
        One reason per defect, starting with the name of the comparison: ours not converged; a
        run without success, further than ``tolerance`` (or not a number) or with a scaled
        violation above ``MAX_VIOLATION``.
    """
    failures = []
    if not comparison.ours.converged:
        failures.append(f"{comparison.name}: ours not converged")
    for optimizer, run in comparison.runs.items():
        label = f"{comparison.name} {optimizer}"
        difference = comparison.objective_difference[optimizer]
        if not run.success:
            failures.append(f"{label}: no success")
        if not abs(difference) <= tolerance:
            failures.append(f"{label}: objective difference {difference:+.2e}")
        if not run.max_violation <= MAX_VIOLATION:
            failures.append(f"{label}: violation {run.max_violation:.2e}")
    return failures
