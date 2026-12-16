"""Base class of every discipline (contract 2.2 §Disciplines)."""

from __future__ import annotations

import abc
from collections.abc import Mapping
from typing import final

import numpy

from mdo.core.errors import DisciplineEvaluationError
from mdo.core.variables import Value, Variable, _coerce


class Discipline(abc.ABC):
    """A model that maps declared input variables to declared output variables.

    Subclasses declare ``inputs`` and ``outputs`` and implement ``compute``. The core only calls
    :meth:`evaluate`, which checks the outputs. Disciplines never import or call each other.

    Parameters
    ----------
    name : str or None
        Discipline name, unique in a problem; default: the class name.
    """

    def __init__(self, name: str | None = None) -> None:
        self.name: str = type(self).__name__ if name is None else name
        self.n_evaluations: int = 0

    @property
    @abc.abstractmethod
    def inputs(self) -> tuple[Variable, ...]:
        """Declared input variables."""

    @property
    @abc.abstractmethod
    def outputs(self) -> tuple[Variable, ...]:
        """Declared output variables."""

    @abc.abstractmethod
    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Compute the outputs from exactly the declared inputs.

        Parameters
        ----------
        inputs : Mapping[str, Value]
            One value per declared input name.

        Returns
        -------
        dict[str, Value]
            One value per declared output name.
        """

    def compute_partials(
        self, inputs: Mapping[str, Value]
    ) -> dict[tuple[str, str], numpy.ndarray] | None:
        """Analytic partial derivatives, or ``None`` for finite differences in the core.

        Parameters
        ----------
        inputs : Mapping[str, Value]
            One value per declared input name.

        Returns
        -------
        dict[tuple[str, str], numpy.ndarray] or None
            Key ``(output_name, input_name)``, value of shape ``(output.size, input.size)``.
        """
        return None

    @final
    def evaluate(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Call ``compute`` with exactly the declared inputs and check its outputs.

        Parameters
        ----------
        inputs : Mapping[str, Value]
            Values by name; it may hold more names than the declared inputs.

        Returns
        -------
        dict[str, Value]
            The outputs: ``float`` for scalars, new ``float64`` arrays otherwise.

        Raises
        ------
        KeyError
            If a declared input is missing from ``inputs``.
        DisciplineEvaluationError
            If the returned keys differ from the declared outputs, a shape differs, or a value
            is not finite.
        """
        local: dict[str, Value] = {}
        for variable in self.inputs:
            if variable.name not in inputs:
                raise KeyError(f"discipline {self.name!r}: missing input {variable.name!r}")
            value = inputs[variable.name]
            # A copy of every array: a discipline that edits its input in place must not
            # change the MDA state, the driver's cached points or the problem's parameters.
            local[variable.name] = value.copy() if isinstance(value, numpy.ndarray) else value
        raw = self.compute(local)
        self.n_evaluations += 1
        if not isinstance(raw, Mapping):
            raise DisciplineEvaluationError(self.name, f"compute returned {type(raw).__name__}")
        declared = {variable.name: variable for variable in self.outputs}
        missing = [name for name in declared if name not in raw]
        if missing:
            raise DisciplineEvaluationError(self.name, f"missing outputs {missing}")
        extra = [name for name in raw if name not in declared]
        if extra:
            raise DisciplineEvaluationError(self.name, f"undeclared outputs {extra}")
        outputs: dict[str, Value] = {}
        for name, variable in declared.items():
            try:
                value = _coerce(raw[name], variable.shape)
            except (TypeError, ValueError) as error:
                raise DisciplineEvaluationError(self.name, f"output {name!r}: {error}") from error
            if not numpy.all(numpy.isfinite(value)):
                raise DisciplineEvaluationError(
                    self.name, f"output {name!r} is not finite: {value}"
                )
            outputs[name] = value
        return outputs
