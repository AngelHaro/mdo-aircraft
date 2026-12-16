"""Exception hierarchy of the MDO core.

Every message names the offending variable or discipline (contract 2.2 §Errors).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mdo.core.mda import MDAResult


class MDOError(Exception):
    """Base class of every error raised by :mod:`mdo.core`."""


class ProblemDefinitionError(MDOError, ValueError):
    """Inconsistent :class:`~mdo.core.problem.Problem` or problem YAML file."""


class UnitMismatchError(ProblemDefinitionError):
    """The same variable name is declared with different units or shapes."""


class DisciplineEvaluationError(MDOError, RuntimeError):
    """A discipline's ``compute`` returned an invalid output.

    Parameters
    ----------
    discipline : str
        Name of the discipline whose output is invalid.
    message : str
        What is wrong with the output.
    """

    def __init__(self, discipline: str, message: str) -> None:
        super().__init__(f"discipline {discipline!r}: {message}")
        self.discipline = discipline


class MDANotConverged(MDOError, RuntimeError):  # noqa: N818 - name fixed by contract 2.2
    """A multidisciplinary analysis did not converge within its iteration limit.

    Parameters
    ----------
    message : str
        Diagnostic message (solver, block, iterations, residual, worst coupling).
    result : MDAResult
        The last state, with ``converged=False``, for diagnostics.
    """

    def __init__(self, message: str, result: MDAResult) -> None:
        super().__init__(message)
        self.result = result
