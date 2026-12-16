"""Variables with units and the value types exchanged by disciplines.

A scalar value is a Python ``float``; an array value is a ``float64`` ndarray of exactly the
variable's shape (contract 2.2 §Values and variables). Units are plain strings compared for
exact equality after removing spaces; there is no unit conversion.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

import numpy

Value = float | numpy.ndarray
"""A variable value: ``float`` when ``shape == ()``, ``float64`` ndarray of ``shape`` otherwise."""

_NAME_PATTERN = re.compile(r"[a-z][a-z0-9_]*")


@dataclass(frozen=True)
class Variable:
    """A named quantity with a unit, a shape, informative bounds and a scaling reference.

    Parameters
    ----------
    name : str
        Identifier ``[a-z][a-z0-9_]*``, unique in a problem.
    unit : str
        Canonical unit string (``"m"``, ``"kg/m**3"``, ``"1"`` for dimensionless).
    shape : tuple of int
        ``()`` for a scalar.
    lower, upper : float or None
        Physical bounds, informative only.
    ref : float
        Scaling reference (> 0): the optimiser sees ``value / ref``.

    Raises
    ------
    ValueError
        If the name is not an identifier, ``ref <= 0`` or ``lower > upper``.

    Examples
    --------
    >>> Variable("z", "1", shape=(2,)).shape
    (2,)
    """

    name: str
    unit: str
    shape: tuple[int, ...] = ()
    lower: float | None = None
    upper: float | None = None
    ref: float = 1.0

    def __post_init__(self) -> None:
        """Validate the name, the reference and the bounds."""
        if not isinstance(self.name, str) or not _NAME_PATTERN.fullmatch(self.name):
            raise ValueError(f"variable name {self.name!r} is not an identifier [a-z][a-z0-9_]*")
        object.__setattr__(self, "shape", tuple(int(n) for n in self.shape))
        if not (math.isfinite(self.ref) and self.ref > 0):
            raise ValueError(f"variable {self.name!r}: ref must be finite and > 0, got {self.ref}")
        if self.lower is not None and self.upper is not None and self.lower > self.upper:
            raise ValueError(
                f"variable {self.name!r}: lower {self.lower} is greater than upper {self.upper}"
            )


def _same_unit(unit_a: str, unit_b: str) -> bool:
    """Whether two unit strings are equal after removing spaces."""
    return unit_a.replace(" ", "") == unit_b.replace(" ", "")


def _coerce(value: object, shape: tuple[int, ...]) -> Value:
    """Convert ``value`` to the value type of ``shape``.

    Returns a ``float`` for ``shape == ()`` and a new ``float64`` array otherwise. Raises
    ``ValueError`` (shape or type) or ``TypeError`` (not numeric); the caller words the error.
    """
    array = numpy.array(value, dtype=float)
    if array.shape != shape:
        raise ValueError(f"shape {array.shape} differs from the declared shape {shape}")
    if shape == ():
        return float(array)
    return array
