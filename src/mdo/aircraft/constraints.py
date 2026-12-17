"""Constraint set of the remodelled A320 (SPECIFICATIONS §2.9, §1.5 class C).

Every constraint of the project is an entry of :data:`CONSTRAINT_SPECS`: the discipline output it
bounds, the side of the bound, the limit, the scaling reference and its source. A study switches
constraints on by name with :func:`constraints`, which returns core
:class:`~mdo.core.problem.Constraint` objects. Limits that only a study knows (field lengths,
nacelle clearance, reference block time) are given by the caller; the identity limits (span, MTOW
band) are read from ``config/reference/a320_identity.yaml`` when the module is imported, never
written as literals (SPECIFICATIONS §4).

``M <= M_MO - 0.02`` is not here: ``mach_cruise`` is a design variable whose class-B upper bound
is already 0.80 = M_MO - 0.02, and core constraints apply only to discipline outputs.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from mdo.common.data import load
from mdo.common.units import MPS_PER_KT
from mdo.core.problem import Constraint

_IDENTITY_FILE = Path(__file__).resolve().parents[3] / "config" / "reference" / "a320_identity.yaml"

# ICAO Doc 8168 Vol. I, aircraft category C: 121 <= V_at < 141 kt IAS.
APPROACH_SPEED_CATEGORY_C_KT: float = 141.0

Limit = float | tuple[float, float]


@dataclass(frozen=True)
class ConstraintSpec:
    """One entry of the constraint registry.

    Parameters
    ----------
    key : str
        Registry name.
    output : str
        Discipline output it bounds (the name of the core constraint).
    kind : {"lower", "upper", "band"}
        ``output >= limit``, ``output <= limit`` or ``lower <= output <= upper``.
    limit : float, (float, float) or None
        The bound; ``None`` when the caller must give it in ``limits``.
    ref : float
        Scaling reference of the rows.
    source : str
        Regulation or reason.
    """

    key: str
    output: str
    kind: Literal["lower", "upper", "band"]
    limit: Limit | None
    ref: float
    source: str


def _registry() -> Mapping[str, ConstraintSpec]:
    """Build the registry, reading the identity limits from ``a320_identity.yaml``."""
    class_a = load(_IDENTITY_FILE).class_a
    span_max_m = float(class_a.airport.span_max_m)
    mtow_low_kg, mtow_high_kg = (float(v) for v in class_a.weight_class.mtow_range_kg)
    specs = (
        ConstraintSpec(
            "second_segment", "gradient_second_segment", "lower", 0.024, 0.01, "CS 25.121(b)"
        ),
        ConstraintSpec(
            "approach_climb", "gradient_approach_climb", "lower", 0.021, 0.01, "CS 25.121(d)"
        ),
        ConstraintSpec(
            "landing_climb", "gradient_landing_climb", "lower", 0.032, 0.01, "CS 25.119"
        ),
        ConstraintSpec(
            "takeoff_field_length",
            "takeoff_field_length_m",
            "upper",
            None,
            2000.0,
            "CS 25.113; AAF tema 7",
        ),
        ConstraintSpec(
            "landing_field_length",
            "landing_field_length_m",
            "upper",
            None,
            1500.0,
            "CS 25.125; AAF tema 7",
        ),
        ConstraintSpec(
            "approach_speed",
            "approach_speed_mps",
            "upper",
            APPROACH_SPEED_CATEGORY_C_KT * MPS_PER_KT,
            70.0,
            "ICAO Doc 8168 Vol. I, category C (121 <= V_at < 141 kt IAS)",
        ),
        ConstraintSpec(
            "thrust_ceiling",
            "thrust_ceiling_ratio",
            "lower",
            1.0,
            1.0,
            "Airbus GtG §G.2.1.3 (300 ft/min)",
        ),
        ConstraintSpec(
            "buffet_margin",
            "buffet_margin_ratio",
            "lower",
            1.0,
            1.0,
            "1.3 g margin, primer Table tab:crucero; Airbus GtG §F.3.3.2.3",
        ),
        ConstraintSpec(
            "fuel_volume", "fuel_volume_ratio", "upper", 1.0, 1.0, "primer §7 fuel volume"
        ),
        ConstraintSpec(
            "landing_weight",
            "landing_weight_ratio",
            "upper",
            1.0,
            1.0,
            "MLW, AAF tema 8 (MLW >= LW)",
        ),
        ConstraintSpec("span", "span_total_m", "upper", span_max_m, 36.0, "ICAO Annex 14 code C"),
        ConstraintSpec(
            "nacelle_clearance",
            "nacelle_clearance_m",
            "lower",
            None,
            0.5,
            "primer §7 clearance",
        ),
        ConstraintSpec(
            "mtow_band",
            "mtow_kg",
            "band",
            (mtow_low_kg, mtow_high_kg),
            7.5e4,
            "SPECIFICATIONS §1.5 class A",
        ),
        ConstraintSpec(
            "block_time",
            "block_time_s",
            "upper",
            None,
            2.0e4,
            "primer §7 cruise, decision of the project",
        ),
    )
    return MappingProxyType({spec.key: spec for spec in specs})


CONSTRAINT_SPECS: Mapping[str, ConstraintSpec] = _registry()
"""The registry, in the order of step spec #26 *Interfaces*."""


def _check_limit(key: str, kind: str, limit: object) -> Limit:
    """Return ``limit`` as a float or an ordered pair of floats for ``kind``."""
    if kind == "band":
        try:
            lower, upper = (float(value) for value in limit)  # type: ignore[union-attr]
        except (TypeError, ValueError) as error:
            raise ValueError(
                f"{key}: a band limit is a (lower, upper) pair, got {limit!r}"
            ) from error
        if not (math.isfinite(lower) and math.isfinite(upper)):
            raise ValueError(f"{key}: band limits must be finite, got {limit!r}")
        if not lower < upper:
            raise ValueError(f"{key}: band lower {lower!r} is not below upper {upper!r}")
        return (lower, upper)
    try:
        value = float(limit)  # type: ignore[arg-type]
    except (TypeError, ValueError) as error:
        raise ValueError(f"{key}: limit must be a number, got {limit!r}") from error
    if not math.isfinite(value):
        raise ValueError(f"{key}: limit must be finite, got {limit!r}")
    return value


def constraints(
    names: Sequence[str], limits: Mapping[str, Limit] | None = None
) -> list[Constraint]:
    """Core constraints for ``names``, in the given order.

    Each constraint is named after the output it bounds and carries the ``ref`` and ``source``
    of its registry entry. A limit in ``limits`` replaces the registry's one.

    Parameters
    ----------
    names : Sequence[str]
        Keys of :data:`CONSTRAINT_SPECS`.
    limits : Mapping[str, float or (float, float)] or None
        Limits by key; required for the entries whose registry limit is ``None``.

    Returns
    -------
    list[Constraint]

    Raises
    ------
    KeyError
        Unknown name, or a ``None``-limit entry without its key in ``limits``.
    ValueError
        A limit key not in ``names``, a name repeated, a band with lower >= upper, or a
        non-numeric or non-finite limit.

    Examples
    --------
    >>> [c.lower for c in constraints(["second_segment"])]
    [0.024]
    """
    limits = dict(limits or {})
    unknown = [name for name in names if name not in CONSTRAINT_SPECS]
    if unknown:
        raise KeyError(f"unknown constraints {unknown}; known: {list(CONSTRAINT_SPECS)}")
    repeated = sorted({name for name in names if list(names).count(name) > 1})
    if repeated:
        raise ValueError(f"constraints requested more than once: {repeated}")
    extra = sorted(key for key in limits if key not in names)
    if extra:
        raise ValueError(f"limits given for constraints not requested: {extra}")
    result: list[Constraint] = []
    for name in names:
        spec = CONSTRAINT_SPECS[name]
        raw = limits.get(name, spec.limit)
        if raw is None:
            raise KeyError(f"constraint {name!r} needs its limit in `limits`")
        limit = _check_limit(name, spec.kind, raw)
        if spec.kind == "band":
            lower, upper = limit  # type: ignore[misc]
            bounds = {"lower": lower, "upper": upper}
        else:
            bounds = {spec.kind: limit}
        result.append(Constraint(name=spec.output, ref=spec.ref, source=spec.source, **bounds))
    return result
