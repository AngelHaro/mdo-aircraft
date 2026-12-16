"""Generic MDO core: variables, disciplines, problems and multidisciplinary analysis.

It knows nothing about aircraft. Contract: ``docs/knowledge/spec/2.2-mdo-core.md``.
"""

from mdo.core.discipline import Discipline
from mdo.core.drivers import IDF, MDF, DriverOptions, StepStudy, fd_step_study, multistart
from mdo.core.errors import (
    DisciplineEvaluationError,
    MDANotConverged,
    MDOError,
    ProblemDefinitionError,
    UnitMismatchError,
)
from mdo.core.mda import (
    MDA,
    Broyden,
    GaussSeidel,
    Jacobi,
    MDAResult,
    N2Report,
    Newton,
    n2_report,
)
from mdo.core.problem import Constraint, DesignVariable, Objective, Problem
from mdo.core.result import OptResult
from mdo.core.variables import Value, Variable

__all__ = [
    "IDF",
    "MDA",
    "MDF",
    "Broyden",
    "Constraint",
    "DesignVariable",
    "Discipline",
    "DisciplineEvaluationError",
    "DriverOptions",
    "GaussSeidel",
    "Jacobi",
    "MDAResult",
    "MDANotConverged",
    "MDOError",
    "N2Report",
    "Newton",
    "Objective",
    "OptResult",
    "Problem",
    "ProblemDefinitionError",
    "StepStudy",
    "UnitMismatchError",
    "Value",
    "Variable",
    "fd_step_study",
    "multistart",
    "n2_report",
]
