"""Small analytic disciplines for tests, documentation and solver studies."""

from __future__ import annotations

from collections.abc import Mapping

import numpy

from mdo.core.discipline import Discipline
from mdo.core.variables import Value, Variable


class Affine(Discipline):
    """``y = constant + sum(c_i * u_i)``: one scalar output, affine in scalar inputs.

    The inputs are named by the keys of ``coefficients`` (in key order); every variable has unit
    ``unit`` and ``ref = 1.0``.

    Parameters
    ----------
    output : str
        Output name.
    coefficients : Mapping[str, float]
        Coefficient ``c_i`` of each input ``u_i``.
    constant : float
        Constant term.
    name : str or None
        Discipline name; default ``"Affine"``.
    unit : str
        Unit of every input and of the output.

    Examples
    --------
    >>> Affine("y", {"a": 2.0, "b": -1.0}, constant=0.5).evaluate({"a": 3.0, "b": 1.0})
    {'y': 5.5}
    """

    def __init__(
        self,
        output: str,
        coefficients: Mapping[str, float],
        constant: float = 0.0,
        name: str | None = None,
        unit: str = "1",
    ) -> None:
        super().__init__(name)
        self._coefficients = {key: float(c) for key, c in coefficients.items()}
        self._constant = float(constant)
        self._inputs = tuple(Variable(key, unit) for key in self._coefficients)
        self._outputs = (Variable(output, unit),)

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """One scalar input per coefficient."""
        return self._inputs

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """The single scalar output."""
        return self._outputs

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{output: constant + sum(c_i * u_i)}``."""
        total = self._constant + sum(c * inputs[key] for key, c in self._coefficients.items())
        return {self._outputs[0].name: total}

    def compute_partials(self, inputs: Mapping[str, Value]) -> dict[tuple[str, str], numpy.ndarray]:
        """``dy/du_i = [[c_i]]`` for every input."""
        output = self._outputs[0].name
        return {(output, key): numpy.array([[c]]) for key, c in self._coefficients.items()}
