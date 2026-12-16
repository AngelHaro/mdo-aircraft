"""Design variables, objective, constraints and the ``Problem`` (contract 2.2 §Problem).

Units and shapes are checked once, when the ``Problem`` is built; a mismatch is an error, never a
conversion.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy

from mdo.core.discipline import Discipline
from mdo.core.errors import ProblemDefinitionError, UnitMismatchError
from mdo.core.variables import Value, Variable, _coerce, _same_unit


@dataclass(frozen=True)
class DesignVariable:
    """A design variable of the optimiser.

    Parameters
    ----------
    name : str
        An input of at least one discipline, output of none.
    lower, upper, initial : Value
        Bounds and initial value, of the variable's shape; ``lower < upper`` everywhere.
    ref : float or None
        Scaling reference; ``None`` uses the :class:`~mdo.core.variables.Variable`'s ``ref``.
    """

    name: str
    lower: Value
    upper: Value
    initial: Value
    ref: float | None = None


@dataclass(frozen=True)
class Objective:
    """The scalar objective, a discipline output.

    Parameters
    ----------
    name : str
        A scalar discipline output.
    ref : float
        Scaling reference: the optimiser sees ``f / ref`` (``-f / ref`` for ``"max"``).
    sense : {"min", "max"}
        Minimise or maximise.
    """

    name: str
    ref: float = 1.0
    sense: Literal["min", "max"] = "min"


@dataclass(frozen=True)
class Constraint:
    """A constraint on a discipline output.

    Parameters
    ----------
    name : str
        A discipline output.
    upper, lower : Value or None
        Inequalities ``y <= upper`` and ``y >= lower``.
    equals : Value or None
        Equality ``y == equals``; excludes ``upper`` and ``lower``.
    ref : float
        Scaling reference of the rows.
    source : str
        Regulation or reason, e.g. ``"CS 25.121(b)"``.
    """

    name: str
    upper: Value | None = None
    lower: Value | None = None
    equals: Value | None = None
    ref: float = 1.0
    source: str = ""


class Problem:
    """Disciplines, design variables, objective, constraints and parameters, checked together.

    Parameters
    ----------
    disciplines : Sequence[Discipline]
        In execution order.
    design_variables : Sequence[DesignVariable]
        Unique names; bounds and initial values are converted to the variable's value type.
    objective : Objective
        Scalar discipline output.
    constraints : Sequence[Constraint]
        Constraints on discipline outputs.
    parameters : Mapping[str, Value] or None
        Fixed inputs, converted to the variable's value type.
    name : str
        Problem name.

    Raises
    ------
    ProblemDefinitionError
        If a construction rule of contract 2.2 §Problem is violated (also: duplicate
        design-variable names, a discipline consuming its own output).
    UnitMismatchError
        If a name is declared with different units or shapes, or a value has the wrong shape.
    """

    def __init__(
        self,
        disciplines: Sequence[Discipline],
        design_variables: Sequence[DesignVariable],
        objective: Objective,
        constraints: Sequence[Constraint] = (),
        parameters: Mapping[str, Value] | None = None,
        name: str = "problem",
    ) -> None:
        self.name = name
        self.disciplines: tuple[Discipline, ...] = tuple(disciplines)
        self.variables: dict[str, Variable] = {}
        self._producer: dict[str, str] = {}
        self._consumers: dict[str, list[str]] = {}
        self._collect_variables()
        self.design_variables: tuple[DesignVariable, ...] = tuple(
            self._check_design_variable(dv) for dv in _unique_names(design_variables)
        )
        self.parameters: dict[str, Value] = {
            key: self._convert(key, value, f"parameter {key!r}")
            for key, value in (parameters or {}).items()
        }
        self._check_inputs()
        self.objective = self._check_objective(objective)
        self.constraints: tuple[Constraint, ...] = tuple(
            self._check_constraint(constraint) for constraint in constraints
        )
        self.couplings: tuple[str, ...] = tuple(
            output
            for discipline in self.disciplines
            for output in (variable.name for variable in discipline.outputs)
            if self._consumers.get(output)
        )

    # -- construction rules ---------------------------------------------------------------

    def _collect_variables(self) -> None:
        """Collect every declared name, its unique producer and its consumers."""
        names: set[str] = set()
        for discipline in self.disciplines:
            if discipline.name in names:
                raise ProblemDefinitionError(f"duplicate discipline name {discipline.name!r}")
            names.add(discipline.name)
            own_outputs = {variable.name for variable in discipline.outputs}
            for variable in (*discipline.inputs, *discipline.outputs):
                self._declare(variable, discipline.name)
            for variable in discipline.inputs:
                if variable.name in own_outputs:
                    raise ProblemDefinitionError(
                        f"discipline {discipline.name!r} consumes its own output {variable.name!r}"
                    )
                self._consumers.setdefault(variable.name, []).append(discipline.name)
            for variable in discipline.outputs:
                producer = self._producer.get(variable.name)
                if producer is not None:
                    raise ProblemDefinitionError(
                        f"output {variable.name!r} is produced by {producer!r} "
                        f"and {discipline.name!r}"
                    )
                self._producer[variable.name] = discipline.name

    def _declare(self, variable: Variable, discipline: str) -> None:
        """Register ``variable`` or check it against the earlier declaration of its name."""
        known = self.variables.get(variable.name)
        if known is None:
            self.variables[variable.name] = variable
            return
        if not _same_unit(known.unit, variable.unit) or known.shape != variable.shape:
            raise UnitMismatchError(
                f"variable {variable.name!r}: unit {known.unit!r} shape {known.shape} elsewhere, "
                f"unit {variable.unit!r} shape {variable.shape} in discipline {discipline!r}"
            )

    def _convert(self, name: str, value: object, what: str) -> Value:
        """Convert ``value`` to the value type of the declared variable ``name``."""
        variable = self.variables.get(name)
        if variable is None:
            raise ProblemDefinitionError(f"{what}: {name!r} is not a variable of any discipline")
        try:
            return _coerce(value, variable.shape)
        except (TypeError, ValueError) as error:
            raise UnitMismatchError(f"{what} of variable {name!r}: {error}") from error

    def _check_design_variable(self, dv: DesignVariable) -> DesignVariable:
        """Check one design variable and return it with converted values."""
        what = f"design variable {dv.name!r}"
        if dv.name not in self._consumers:
            raise ProblemDefinitionError(f"{what} is not an input of any discipline")
        if dv.name in self._producer:
            raise ProblemDefinitionError(f"{what} is an output of {self._producer[dv.name]!r}")
        if dv.ref is not None and not (math.isfinite(dv.ref) and dv.ref > 0):
            raise ProblemDefinitionError(f"{what}: ref must be finite and > 0, got {dv.ref}")
        lower = self._convert(dv.name, dv.lower, "lower bound")
        upper = self._convert(dv.name, dv.upper, "upper bound")
        initial = self._convert(dv.name, dv.initial, "initial value")
        if not numpy.all(numpy.less(lower, upper)):
            raise ProblemDefinitionError(f"{what}: lower {lower} is not below upper {upper}")
        return dataclasses.replace(dv, lower=lower, upper=upper, initial=initial)

    def _check_inputs(self) -> None:
        """Every input is exactly one of: a discipline output, a design variable, a parameter."""
        dv_names = {dv.name for dv in self.design_variables}
        for name, consumers in self._consumers.items():
            sources = [
                kind
                for kind, present in (
                    ("a discipline output", name in self._producer),
                    ("a design variable", name in dv_names),
                    ("a parameter", name in self.parameters),
                )
                if present
            ]
            if not sources:
                raise ProblemDefinitionError(
                    f"input {name!r} of {consumers[0]!r} is neither a discipline output, "
                    "a design variable nor a parameter"
                )
            if len(sources) > 1:
                raise ProblemDefinitionError(f"input {name!r} is both {' and '.join(sources)}")
        for name in self.parameters:
            if name not in self._consumers:
                raise ProblemDefinitionError(
                    f"parameter {name!r} is not an input of any discipline"
                )

    def _check_objective(self, objective: Objective) -> Objective:
        """Check that the objective is a scalar discipline output with a valid ref and sense."""
        what = f"objective {objective.name!r}"
        if objective.name not in self._producer:
            raise ProblemDefinitionError(f"{what} is not a discipline output")
        if self.variables[objective.name].shape != ():
            raise ProblemDefinitionError(f"{what} is not scalar")
        if objective.sense not in ("min", "max"):
            raise ProblemDefinitionError(f"{what}: sense {objective.sense!r} is not min or max")
        if not (math.isfinite(objective.ref) and objective.ref > 0):
            raise ProblemDefinitionError(f"{what}: ref must be finite and > 0")
        return objective

    def _check_constraint(self, constraint: Constraint) -> Constraint:
        """Check that a constraint is on an output and has equals, or upper and/or lower."""
        what = f"constraint {constraint.name!r}"
        if constraint.name not in self._producer:
            raise ProblemDefinitionError(f"{what} is not a discipline output")
        has_bound = constraint.upper is not None or constraint.lower is not None
        if constraint.equals is not None and has_bound:
            raise ProblemDefinitionError(f"{what}: equals excludes upper and lower")
        if constraint.equals is None and not has_bound:
            raise ProblemDefinitionError(f"{what} has neither equals, upper nor lower")
        if not (math.isfinite(constraint.ref) and constraint.ref > 0):
            raise ProblemDefinitionError(f"{what}: ref must be finite and > 0")
        converted = {
            field: self._convert(constraint.name, getattr(constraint, field), f"{field} bound")
            for field in ("upper", "lower", "equals")
            if getattr(constraint, field) is not None
        }
        return dataclasses.replace(constraint, **converted)

    # -- functions seen by the optimiser --------------------------------------------------

    def evaluate_functions(
        self, values: Mapping[str, Value]
    ) -> tuple[float, numpy.ndarray, numpy.ndarray]:
        """Scaled objective, inequality rows (``<= 0``) and equality rows (``== 0``).

        Objective ``f / ref`` (``-f / ref`` for ``"max"``); per constraint, in order, the rows
        ``(y - upper) / ref`` then ``(lower - y) / ref``, one per element in C order; equality rows
        ``(y - equals) / ref``. The order matches :meth:`row_labels`.

        Parameters
        ----------
        values : Mapping[str, Value]
            A full state, e.g. ``MDAResult.values``.

        Returns
        -------
        tuple[float, numpy.ndarray, numpy.ndarray]
            ``(f, g, h)``, all scaled.

        Raises
        ------
        KeyError
            If the objective or a constraint name is missing from ``values``.
        """
        f = _lookup(values, self.objective.name) / self.objective.ref
        if self.objective.sense == "max":
            f = -f
        g_rows: list[numpy.ndarray] = []
        h_rows: list[numpy.ndarray] = []
        for constraint in self.constraints:
            y = numpy.ravel(_lookup(values, constraint.name))
            if constraint.upper is not None:
                g_rows.append((y - numpy.ravel(constraint.upper)) / constraint.ref)
            if constraint.lower is not None:
                g_rows.append((numpy.ravel(constraint.lower) - y) / constraint.ref)
            if constraint.equals is not None:
                h_rows.append((y - numpy.ravel(constraint.equals)) / constraint.ref)
        return float(f), _stack(g_rows), _stack(h_rows)

    def row_labels(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Labels of the g rows and the h rows, in the order of :meth:`evaluate_functions`.

        Returns
        -------
        tuple[tuple[str, ...], tuple[str, ...]]
            ``"<name>:upper"``, ``"<name>:lower"``, ``"<name>:eq"``; array elements
            ``"<name>[<i>]:upper"`` with ``i`` the C-order flat index.
        """
        g_labels: list[str] = []
        h_labels: list[str] = []
        for constraint in self.constraints:
            elements = self._element_names(constraint.name)
            if constraint.upper is not None:
                g_labels += [f"{element}:upper" for element in elements]
            if constraint.lower is not None:
                g_labels += [f"{element}:lower" for element in elements]
            if constraint.equals is not None:
                h_labels += [f"{element}:eq" for element in elements]
        return tuple(g_labels), tuple(h_labels)

    def _element_names(self, name: str) -> list[str]:
        """``[name]`` for a scalar, ``[name[0], name[1], ...]`` (C order) for an array."""
        shape = self.variables[name].shape
        if shape == ():
            return [name]
        return [f"{name}[{i}]" for i in range(math.prod(shape))]


def _unique_names(design_variables: Sequence[DesignVariable]) -> list[DesignVariable]:
    """Return the design variables, refusing a repeated name."""
    seen: set[str] = set()
    for dv in design_variables:
        if dv.name in seen:
            raise ProblemDefinitionError(f"design variable {dv.name!r} is declared twice")
        seen.add(dv.name)
    return list(design_variables)


def _lookup(values: Mapping[str, Value], name: str) -> Value:
    """``values[name]`` with a ``KeyError`` that names the missing variable."""
    if name not in values:
        raise KeyError(f"no value for {name!r}")
    return values[name]


def _stack(rows: list[numpy.ndarray]) -> numpy.ndarray:
    """Concatenate row blocks into one float64 vector (empty when there are none)."""
    if not rows:
        return numpy.zeros(0)
    return numpy.concatenate(rows).astype(float)
