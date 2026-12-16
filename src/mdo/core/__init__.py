"""Generic MDO core: variables, disciplines, problems and multidisciplinary analysis.

It knows nothing about aircraft. Contract: ``docs/knowledge/spec/2.2-mdo-core.md``.
"""

from mdo.core.discipline import Discipline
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
from mdo.core.variables import Value, Variable

__all__ = [
    "MDA",
    "Broyden",
    "Constraint",
    "DesignVariable",
    "Discipline",
    "DisciplineEvaluationError",
    "GaussSeidel",
    "Jacobi",
    "MDAResult",
    "MDANotConverged",
    "MDOError",
    "N2Report",
    "Newton",
    "Objective",
    "Problem",
    "ProblemDefinitionError",
    "UnitMismatchError",
    "Value",
    "Variable",
    "n2_report",
]
