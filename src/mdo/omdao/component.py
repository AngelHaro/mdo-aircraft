"""One core discipline as an OpenMDAO component (contract ``2.12-openmdao.md``)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy
import openmdao.api as om

from mdo.core.discipline import Discipline
from mdo.core.errors import DisciplineEvaluationError
from mdo.core.variables import Value, Variable

FD_STEP: float = 1e-6
"""Absolute step of the partials by central differences, as a fraction of ``Variable.ref``."""


def _start_value(variable: Variable) -> Value:
    """Return ``ref`` in every element: the cold start of our MDA solvers."""
    return variable.ref if variable.shape == () else numpy.full(variable.shape, variable.ref)


class DisciplineComponent(om.ExplicitComponent):
    """One core discipline, option ``discipline``, with its inputs and outputs by their core names.

    The start value of every variable and the ``ref`` of the outputs are ``Variable.ref``.
    ``compute`` calls ``discipline.evaluate``. The partials are those of ``compute_partials`` when
    it returns them at the start values (the pairs it omits are zero), else central differences
    with an absolute step ``FD_STEP * Variable.ref``. Units are not declared to OpenMDAO:
    :class:`~mdo.core.problem.Problem` has already checked that they are equal.
    """

    def initialize(self) -> None:
        """Declare the option ``discipline``."""
        self.options.declare("discipline", types=Discipline, desc="core discipline to wrap")

    def setup(self) -> None:
        """Add the declared inputs and outputs."""
        discipline = self.options["discipline"]
        for variable in discipline.inputs:
            self.add_input(variable.name, val=_start_value(variable))
        for variable in discipline.outputs:
            self.add_output(variable.name, val=_start_value(variable), ref=variable.ref)

    def setup_partials(self) -> None:
        """Declare the analytic partials, or central differences when there are none."""
        discipline = self.options["discipline"]
        start = {variable.name: _start_value(variable) for variable in discipline.inputs}
        given = discipline.compute_partials(start)
        self._analytic = () if given is None else tuple(given)
        for output, name in self._analytic:
            self.declare_partials(output, name)
        if given is None:
            for variable in discipline.inputs:
                self.declare_partials(
                    "*",
                    variable.name,
                    method="fd",
                    form="central",
                    step=FD_STEP * variable.ref,
                    step_calc="abs",
                )

    def _core_values(self, inputs: Mapping[str, Any]) -> dict[str, Value]:
        """Return the inputs as core values: OpenMDAO holds a scalar as an array of shape (1,)."""
        return {
            variable.name: (
                float(inputs[variable.name][0])
                if variable.shape == ()
                else numpy.array(inputs[variable.name], dtype=float)
            )
            for variable in self.options["discipline"].inputs
        }

    def compute(self, inputs: Mapping[str, Any], outputs: Any) -> None:
        """Evaluate the discipline."""
        for name, value in self.options["discipline"].evaluate(self._core_values(inputs)).items():
            outputs[name] = value

    def compute_partials(self, inputs: Mapping[str, Any], partials: Any) -> None:
        """Write the analytic partials; nothing to do for a discipline by finite differences.

        Raises
        ------
        DisciplineEvaluationError
            The discipline gives no partials here, or a pair it did not give at the start values.
        """
        if not self._analytic:
            return
        discipline = self.options["discipline"]
        given = discipline.compute_partials(self._core_values(inputs))
        if given is None or not set(given) <= set(self._analytic):
            raise DisciplineEvaluationError(
                discipline.name, "compute_partials does not return the pairs of the start values"
            )
        for pair in self._analytic:
            partials[pair] = given.get(pair, 0.0)
