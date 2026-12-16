"""The result of an optimisation driver (contract 2.2 §Drivers and result)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy

from mdo.core.variables import Value


@dataclass(frozen=True)
class OptResult:
    """Optimum, optimality report and cost of one driver run.

    Parameters
    ----------
    formulation : {"MDF", "IDF"}
        The architecture that produced it.
    x : dict[str, Value]
        Final design, unscaled.
    objective : float
        Objective at ``x``, unscaled (the sign of the discipline output, also for ``"max"``).
    outputs : dict[str, Value]
        Every discipline output at ``x``, unscaled.
    g, h : numpy.ndarray
        Scaled inequality rows (``<= 0``) and equality rows, in ``Problem.row_labels`` order.
    active : tuple[str, ...]
        Labels of the active inequality rows and bounds (``"<dv>:lb"``, ``"<dv>[<i>]:ub"``...).
    multipliers : dict[str, float]
        Lagrange multiplier of every g row, h row and bound label of the scaled problem
        (``>= 0`` for inequalities and bounds, ``0.0`` when inactive); empty after an MDA failure.
    kkt_residual : float
        Infinity norm of the scaled Lagrangian gradient (``inf`` after an MDA failure).
    converged : bool
        Optimiser success, ``kkt_residual <= KKT_TOL`` and feasible scaled rows.
    message : str
        Optimiser message, with the diagnostics of the driver appended.
    n_evaluations : dict[str, int]
        Evaluations per discipline over the whole run.
    n_mda_iterations : int
        MDA iterations over the whole run (MDF; ``0`` for IDF).
    wall_time_s : float
        Wall time of the run.
    fd_step : float
        Finite-difference step used, as a fraction of each design-variable range; ``nan`` if the
        MDA failed during the step study of the run.
    """

    formulation: Literal["MDF", "IDF"]
    x: dict[str, Value]
    objective: float
    outputs: dict[str, Value]
    g: numpy.ndarray
    h: numpy.ndarray
    active: tuple[str, ...]
    multipliers: dict[str, float]
    kkt_residual: float
    converged: bool
    message: str
    n_evaluations: dict[str, int]
    n_mda_iterations: int
    wall_time_s: float
    fd_step: float
