"""The Sellar problem: the reference case of the MDO core.

Sellar, Batill and Renaud (1996), "Response surface based, concurrent subspace optimization for
multidisciplinary system design", AIAA 96-0714, in the form of the OpenMDAO documentation
(contract 2.2 §Sellar reference). Every variable is dimensionless (unit ``"1"``, ``ref = 1.0``);
the bounds live in the problem's design variables.
"""

from __future__ import annotations

import math
import pathlib
from collections.abc import Mapping

import numpy

from mdo.core.discipline import Discipline
from mdo.core.variables import Value, Variable

SELLAR_YAML: pathlib.Path = pathlib.Path(__file__).with_name("sellar.yaml")
"""The Sellar problem as a YAML file; disciplines ``dis1``, ``SellarDis2``, ``SellarObjective``."""

_Z = Variable("z", "1", shape=(2,))
_X = Variable("x", "1")
_Y1 = Variable("y1", "1")
_Y2 = Variable("y2", "1")
_F = Variable("f", "1")
_G1 = Variable("g1", "1")
_G2 = Variable("g2", "1")

# Lower limit of y1 in the constraint g1 = 3.16 - y1 <= 0 (Sellar et al. 1996).
_Y1_MIN = 3.16
# Upper limit of y2 in the constraint g2 = y2 - 24 <= 0 (Sellar et al. 1996).
_Y2_MAX = 24.0
# Coefficient of y2 in discipline 1 (Sellar et al. 1996).
_Y2_COEFFICIENT = 0.2


class SellarDis1(Discipline):
    """Discipline 1: ``y1 = z[0]**2 + z[1] + x - 0.2*y2``."""

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """``z`` (2,), ``x``, ``y2``."""
        return (_Z, _X, _Y2)

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """``y1``."""
        return (_Y1,)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{"y1": ...}``."""
        z = inputs["z"]
        return {"y1": z[0] ** 2 + z[1] + inputs["x"] - _Y2_COEFFICIENT * inputs["y2"]}

    def compute_partials(self, inputs: Mapping[str, Value]) -> dict[tuple[str, str], numpy.ndarray]:
        """``dy1/dz = [[2 z0, 1]]``, ``dy1/dx = [[1]]``, ``dy1/dy2 = [[-0.2]]``."""
        z = inputs["z"]
        return {
            ("y1", "z"): numpy.array([[2.0 * z[0], 1.0]]),
            ("y1", "x"): numpy.array([[1.0]]),
            ("y1", "y2"): numpy.array([[-_Y2_COEFFICIENT]]),
        }


class SellarDis2(Discipline):
    """Discipline 2: ``y2 = sqrt(abs(y1)) + z[0] + z[1]``.

    ``abs`` as in the OpenMDAO implementation: ``y1`` can be negative during early iterations and
    an MDA from a poor guess must not produce NaN.
    """

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """``z`` (2,), ``y1``."""
        return (_Z, _Y1)

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """``y2``."""
        return (_Y2,)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{"y2": ...}``."""
        z = inputs["z"]
        return {"y2": math.sqrt(abs(inputs["y1"])) + z[0] + z[1]}

    def compute_partials(
        self, inputs: Mapping[str, Value]
    ) -> dict[tuple[str, str], numpy.ndarray] | None:
        """``dy2/dz = [[1, 1]]``, ``dy2/dy1 = [[sign(y1) * 0.5 / sqrt(|y1|)]]``.

        ``None`` (finite differences) at ``y1 = 0``, where ``sqrt(|y1|)`` has no derivative.
        """
        y1 = inputs["y1"]
        if y1 == 0.0:
            return None
        return {
            ("y2", "z"): numpy.array([[1.0, 1.0]]),
            ("y2", "y1"): numpy.array([[math.copysign(0.5 / math.sqrt(abs(y1)), y1)]]),
        }


class SellarObjective(Discipline):
    """Objective and constraints: ``f = x**2 + z[1] + y1 + exp(-y2)``, ``g1``, ``g2``."""

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """``z`` (2,), ``x``, ``y1``, ``y2``."""
        return (_Z, _X, _Y1, _Y2)

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """``f``, ``g1 = 3.16 - y1``, ``g2 = y2 - 24``."""
        return (_F, _G1, _G2)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{"f": ..., "g1": ..., "g2": ...}``."""
        z, x, y1, y2 = inputs["z"], inputs["x"], inputs["y1"], inputs["y2"]
        return {
            "f": x**2 + z[1] + y1 + math.exp(-y2),
            "g1": _Y1_MIN - y1,
            "g2": y2 - _Y2_MAX,
        }

    def compute_partials(self, inputs: Mapping[str, Value]) -> dict[tuple[str, str], numpy.ndarray]:
        """Return the partials of ``f``, ``g1`` and ``g2``; the pairs omitted are zero."""
        x, y2 = inputs["x"], inputs["y2"]
        return {
            ("f", "z"): numpy.array([[0.0, 1.0]]),
            ("f", "x"): numpy.array([[2.0 * x]]),
            ("f", "y1"): numpy.array([[1.0]]),
            ("f", "y2"): numpy.array([[-math.exp(-y2)]]),
            ("g1", "y1"): numpy.array([[-1.0]]),
            ("g2", "y2"): numpy.array([[1.0]]),
        }
