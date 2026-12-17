"""Constraint registry against the table of step spec #26 *Interfaces* (SPECIFICATIONS §2.9)."""

import math
from pathlib import Path

import numpy
import pytest

from mdo.aircraft import constraints as constraints_module
from mdo.aircraft.constraints import CONSTRAINT_SPECS, constraints
from mdo.aircraft.performance import PerformanceDiscipline, SpeedsDiscipline
from mdo.common.data import load
from mdo.core.errors import ProblemDefinitionError
from mdo.core.problem import Constraint, Objective, Problem

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "config" / "reference"

# key -> (output, kind, limit, ref, source); None limits are given by the caller.
TABLE = {
    "second_segment": ("gradient_second_segment", "lower", 0.024, 0.01, "CS 25.121(b)"),
    "approach_climb": ("gradient_approach_climb", "lower", 0.021, 0.01, "CS 25.121(d)"),
    "landing_climb": ("gradient_landing_climb", "lower", 0.032, 0.01, "CS 25.119"),
    "takeoff_field_length": (
        "takeoff_field_length_m",
        "upper",
        None,
        2000.0,
        "CS 25.113; AAF tema 7",
    ),
    "landing_field_length": (
        "landing_field_length_m",
        "upper",
        None,
        1500.0,
        "CS 25.125; AAF tema 7",
    ),
    "approach_speed": (
        "approach_speed_mps",
        "upper",
        72.536,
        70.0,
        "ICAO Doc 8168 Vol. I, category C (121 <= V_at < 141 kt IAS)",
    ),
    "thrust_ceiling": (
        "thrust_ceiling_ratio",
        "lower",
        1.0,
        1.0,
        "Airbus GtG §G.2.1.3 (300 ft/min)",
    ),
    "buffet_margin": (
        "buffet_margin_ratio",
        "lower",
        1.0,
        1.0,
        "1.3 g margin, primer Table tab:crucero; Airbus GtG §F.3.3.2.3",
    ),
    "fuel_volume": ("fuel_volume_ratio", "upper", 1.0, 1.0, "primer §7 fuel volume"),
    "landing_weight": ("landing_weight_ratio", "upper", 1.0, 1.0, "MLW, AAF tema 8 (MLW >= LW)"),
    "span": ("span_total_m", "upper", 36.0, 36.0, "ICAO Annex 14 code C"),
    "nacelle_clearance": ("nacelle_clearance_m", "lower", None, 0.5, "primer §7 clearance"),
    "mtow_band": ("mtow_kg", "band", (73500.0, 79000.0), 7.5e4, "SPECIFICATIONS §1.5 class A"),
    "block_time": (
        "block_time_s",
        "upper",
        None,
        2.0e4,
        "primer §7 cruise, decision of the project",
    ),
}
CALLER_LIMITS = {
    "takeoff_field_length": 2100.0,
    "landing_field_length": 1600.0,
    "nacelle_clearance": 0.45,
    "block_time": 1.8e4,
}


def test_registry_table():
    """Every key of the table returns one Constraint: name, side of the bound, ref and source."""
    assert list(CONSTRAINT_SPECS) == list(TABLE)
    for key, (output, kind, limit, ref, source) in TABLE.items():
        spec = CONSTRAINT_SPECS[key]
        assert (spec.key, spec.output, spec.kind, spec.ref, spec.source) == (
            key,
            output,
            kind,
            ref,
            source,
        )
        if limit is None:
            assert spec.limit is None, key
            given = {key: CALLER_LIMITS[key]}
            limit = CALLER_LIMITS[key]
        else:
            given = None
            assert spec.limit == pytest.approx(limit, rel=1e-5), key
        (constraint,) = constraints([key], given)
        assert isinstance(constraint, Constraint)
        assert (constraint.name, constraint.ref, constraint.source) == (output, ref, source)
        assert constraint.equals is None
        if kind == "lower":
            assert constraint.upper is None
            assert constraint.lower == pytest.approx(limit, rel=1e-5), key
        elif kind == "upper":
            assert constraint.lower is None
            assert constraint.upper == pytest.approx(limit, rel=1e-5), key
        else:
            assert (constraint.lower, constraint.upper) == limit
    # 141 kt = 72.536 m/s (1 kt = 1852/3600 m/s).
    assert CONSTRAINT_SPECS["approach_speed"].limit == pytest.approx(141.0 * 1852.0 / 3600.0)
    # The registry is read-only.
    with pytest.raises(TypeError):
        CONSTRAINT_SPECS["span"] = CONSTRAINT_SPECS["span"]  # type: ignore[index]


def test_identity_limits_from_file():
    """Span and MTOW band come from a320_identity.yaml, not from literals."""
    class_a = load(REFERENCE_DIR / "a320_identity.yaml").class_a
    assert CONSTRAINT_SPECS["span"].limit == class_a.airport.span_max_m
    assert CONSTRAINT_SPECS["mtow_band"].limit == tuple(class_a.weight_class.mtow_range_kg)
    assert (
        constraints_module._IDENTITY_FILE.resolve()
        == (REFERENCE_DIR / "a320_identity.yaml").resolve()
    )


def test_caller_limits():
    """Caller limits fill the None entries and replace the registry's; order follows `names`."""
    names = ["block_time", "second_segment", "nacelle_clearance", "mtow_band"]
    limits = {"block_time": 1.8e4, "nacelle_clearance": 0.45, "second_segment": 0.03}
    result = constraints(names, limits)
    assert [c.name for c in result] == [
        "block_time_s",
        "gradient_second_segment",
        "nacelle_clearance_m",
        "mtow_kg",
    ]
    assert result[0].upper == 1.8e4
    assert result[1].lower == 0.03
    assert result[2].lower == 0.45
    assert (result[3].lower, result[3].upper) == (73500.0, 79000.0)
    narrow = constraints(["mtow_band"], {"mtow_band": (74000.0, 78000.0)})
    assert (narrow[0].lower, narrow[0].upper) == (74000.0, 78000.0)
    assert constraints([]) == []


def test_errors():
    """Negative controls of *Validation* and *Interfaces*."""
    with pytest.raises(KeyError):
        constraints(["no_such"])
    with pytest.raises(KeyError):
        constraints(["nacelle_clearance"])
    with pytest.raises(ValueError):
        constraints(["span"], {"nacelle_clearance": 0.5})
    with pytest.raises(ValueError):
        constraints(["mtow_band"], {"mtow_band": (79000.0, 73500.0)})
    with pytest.raises(ValueError):
        constraints(["mtow_band"], {"mtow_band": (75000.0, 75000.0)})
    with pytest.raises(ValueError):
        constraints(["mtow_band"], {"mtow_band": 75000.0})
    with pytest.raises(ValueError):
        constraints(["span"], {"span": "wide"})
    # A NaN or infinite bound would give a row the optimiser can neither satisfy nor report.
    for bad in (math.nan, math.inf):
        with pytest.raises(ValueError):
            constraints(["span"], {"span": bad})
        with pytest.raises(ValueError):
            constraints(["mtow_band"], {"mtow_band": (73500.0, bad)})
    with pytest.raises(ValueError):
        constraints(["span", "second_segment", "span"])


def test_problem_with_performance_constraints():
    """A Problem of the two disciplines with every constraint on their outputs evaluates its rows.

    ``span``, ``nacelle_clearance``, ``mtow_band`` and ``block_time`` bound outputs of #29 or
    inputs here; the Problem refuses a constraint on a name that is no discipline output.
    """
    speeds = SpeedsDiscipline()
    performance = PerformanceDiscipline(k_takeoff=0.260, k_landing=0.953006)
    produced = {v.name for d in (speeds, performance) for v in d.outputs}
    names = [key for key, spec in CONSTRAINT_SPECS.items() if spec.output in produced]
    assert set(CONSTRAINT_SPECS) - set(names) == {
        "span",
        "nacelle_clearance",
        "mtow_band",
        "block_time",
    }
    caller = {k: v for k, v in CALLER_LIMITS.items() if k in names}
    rows = constraints(names, caller)
    parameters = {
        "mtow_kg": 78000.0,
        "mlw_kg": 66000.0,
        "wing_area_m2": 122.4,
        "cl_max_takeoff": 2.084361,
        "cl_max_approach": 2.467350,
        "cl_max_landing": 2.677246,
        "aspect_ratio": 9.4,
        "cd0_low_speed": 0.0151919,
        "thrust_v2_n": 97731.66,
        "thrust_takeoff_static_n": 120100.0,
        "thrust_max_climb_cruise_n": 25041.15,
        "lift_to_drag": 16.0196,
        "toc_weight_kg": 76058.1,
        "mach_cruise": 0.78,
        "altitude_cruise_m": 10668.0,
        "cl_cruise": 0.600134,
        "cl_buffet": 0.832,
        "trip_fuel_kg": 14160.718,
        "reserve_fuel_kg": 4843.347,
        "fuel_capacity_kg": 19004.065,
        "landing_weight_kg": 67395.903,
    }
    problem = Problem(
        [speeds, performance],
        [],
        Objective("takeoff_field_length_m", ref=2000.0),
        rows,
        parameters,
    )
    values = {**parameters, **speeds.evaluate(parameters)}
    values.update(performance.evaluate(values))
    f, g, h = problem.evaluate_functions(values)
    assert f == pytest.approx(values["takeoff_field_length_m"] / 2000.0)
    assert g.shape == (len(rows),) and h.shape == (0,)
    labels, _ = problem.row_labels()
    expected = []
    for constraint in rows:
        y = values[constraint.name]
        if constraint.upper is not None:
            expected.append((y - constraint.upper) / constraint.ref)
        else:
            expected.append((constraint.lower - y) / constraint.ref)
    numpy.testing.assert_allclose(g, expected, rtol=1e-14)
    assert labels[0] == "gradient_second_segment:lower"
    # Second segment below 2.4 % at V2 = 1.13 VS1g: a violated row (positive), reported.
    assert g[0] == pytest.approx((0.024 - 0.023188) / 0.01, abs=1e-3)
    # Negative control: a constraint on a name no discipline produces is refused.
    with pytest.raises(ProblemDefinitionError):
        Problem(
            [speeds, performance],
            [],
            Objective("takeoff_field_length_m", ref=2000.0),
            [*rows, *constraints(["span"])],
            parameters,
        )
