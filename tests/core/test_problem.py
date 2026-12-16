"""Problem construction rules, couplings, row labels and scaled functions (2.2 §Problem)."""

import re
from collections.abc import Callable, Mapping
from pathlib import Path

import numpy
import pytest

from mdo.core import (
    Constraint,
    DesignVariable,
    Discipline,
    GaussSeidel,
    Objective,
    Problem,
    ProblemDefinitionError,
    UnitMismatchError,
    Value,
    Variable,
)
from mdo.core.examples.sellar import SELLAR_YAML, SellarDis1, SellarDis2, SellarObjective
from mdo.core.examples.toys import Affine


class ArrayOut(Discipline):
    """Test discipline: ``w = s * ones(shape)`` from a scalar ``s``, array output."""

    def __init__(self, shape: tuple[int, ...] = (2, 2), name: str | None = None) -> None:
        super().__init__(name)
        self._shape = shape

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Scalar ``s``."""
        return (Variable("s", "1"),)

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """Array ``w``."""
        return (Variable("w", "1", shape=self._shape),)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{"w": s * ones}``."""
        return {"w": inputs["s"] * numpy.ones(self._shape)}


class ArrayIn(Discipline):
    """Test discipline: scalar ``total`` = sum of ``w`` (shape ``(2, 2)``)."""

    @property
    def inputs(self) -> tuple[Variable, ...]:
        """Array ``w``."""
        return (Variable("w", "1", shape=(2, 2)),)

    @property
    def outputs(self) -> tuple[Variable, ...]:
        """Scalar ``total``."""
        return (Variable("total", "1"),)

    def compute(self, inputs: Mapping[str, Value]) -> dict[str, Value]:
        """Return ``{"total": sum(w)}``."""
        return {"total": float(numpy.sum(inputs["w"]))}


def sellar_disciplines() -> list[Discipline]:
    return [SellarDis1(name="dis1"), SellarDis2(), SellarObjective()]


def sellar_dvs() -> list[DesignVariable]:
    return [
        DesignVariable("z", [-10.0, 0.0], [10.0, 10.0], [5.0, 2.0]),
        DesignVariable("x", 0.0, 10.0, 1.0),
    ]


def chain(**overrides: object) -> Problem:
    """Build the valid chain x -> a -> b (objective b); overrides replace one argument."""
    arguments: dict[str, object] = {
        "disciplines": [Affine("a", {"x": 1.0}, name="da"), Affine("b", {"a": 2.0}, name="db")],
        "design_variables": [DesignVariable("x", 0.0, 1.0, 0.5)],
        "objective": Objective("b"),
        "constraints": [Constraint("a", upper=1.0)],
    }
    arguments.update(overrides)
    return Problem(**arguments)


def array_problem(**overrides: object) -> Problem:
    """Build the valid problem s -> w (2, 2) -> total; keyword overrides replace one argument."""
    arguments: dict[str, object] = {
        "disciplines": [ArrayOut(), ArrayIn()],
        "design_variables": [DesignVariable("s", 0.0, 1.0, 0.5)],
        "objective": Objective("total"),
        "constraints": [Constraint("w", upper=numpy.full((2, 2), 3.0), ref=2.0)],
    }
    arguments.update(overrides)
    return Problem(**arguments)


CONSTRUCTION_ERRORS: dict[str, tuple[Callable[[], object], type[Exception], str]] = {
    "unit mismatch": (
        lambda: chain(
            disciplines=[Affine("a", {"x": 1.0}, name="da", unit="m"), Affine("b", {"a": 2.0})]
        ),
        UnitMismatchError,
        "'a'",
    ),
    "array vs scalar": (
        lambda: array_problem(disciplines=[ArrayOut(), ArrayIn(), Affine("y", {"w": 1.0})]),
        UnitMismatchError,
        "'w'",
    ),
    "two producers": (
        lambda: chain(
            disciplines=[
                Affine("a", {"x": 1.0}, name="da"),
                Affine("b", {"a": 2.0}, name="db"),
                Affine("b", {"x": 1.0}, name="db2"),
            ]
        ),
        ProblemDefinitionError,
        "'b'",
    ),
    "duplicate discipline name": (
        lambda: chain(
            disciplines=[Affine("a", {"x": 1.0}, name="d"), Affine("b", {"a": 2.0}, name="d")]
        ),
        ProblemDefinitionError,
        "'d'",
    ),
    "duplicate design variable": (
        lambda: chain(
            design_variables=[
                DesignVariable("x", 0.0, 1.0, 0.5),
                DesignVariable("x", 0.0, 2.0, 1.0),
            ]
        ),
        ProblemDefinitionError,
        "'x'",
    ),
    "unconnected input": (
        lambda: chain(design_variables=[]),
        ProblemDefinitionError,
        "'x'",
    ),
    "self loop": (
        lambda: chain(
            disciplines=[
                Affine("a", {"x": 1.0, "a": 0.5}, name="da"),
                Affine("b", {"a": 2.0}, name="db"),
            ]
        ),
        ProblemDefinitionError,
        "'da'",
    ),
    "objective not an output": (
        lambda: chain(objective=Objective("x")),
        ProblemDefinitionError,
        "'x'",
    ),
    "array objective": (
        lambda: array_problem(objective=Objective("w")),
        ProblemDefinitionError,
        "'w'",
    ),
    "constraint without bound": (
        lambda: chain(constraints=[Constraint("a")]),
        ProblemDefinitionError,
        "'a'",
    ),
    "constraint equals and upper": (
        lambda: chain(constraints=[Constraint("a", upper=1.0, equals=0.5)]),
        ProblemDefinitionError,
        "'a'",
    ),
    "design bounds wrong shape": (
        lambda: Problem(
            sellar_disciplines(),
            [DesignVariable("z", [-10.0, 0.0, 1.0], [10.0, 10.0], [5.0, 2.0]), sellar_dvs()[1]],
            Objective("f"),
        ),
        ProblemDefinitionError,
        "'z'",
    ),
    "lower not below upper in one element": (
        lambda: Problem(
            sellar_disciplines(),
            [DesignVariable("z", [-10.0, 10.0], [10.0, 10.0], [5.0, 2.0]), sellar_dvs()[1]],
            Objective("f"),
        ),
        ProblemDefinitionError,
        "'z'",
    ),
    "design variable also a parameter": (
        lambda: chain(parameters={"x": 0.5}),
        ProblemDefinitionError,
        "'x'",
    ),
    "design variable is an output": (
        lambda: chain(
            design_variables=[
                DesignVariable("x", 0.0, 1.0, 0.5),
                DesignVariable("a", 0.0, 1.0, 0.5),
            ]
        ),
        ProblemDefinitionError,
        "'a'",
    ),
    "constraint not an output": (
        lambda: chain(constraints=[Constraint("x", upper=1.0)]),
        ProblemDefinitionError,
        "'x'",
    ),
    "design variable not an input": (
        lambda: chain(
            design_variables=[
                DesignVariable("x", 0.0, 1.0, 0.5),
                DesignVariable("q", 0.0, 1.0, 0.5),
            ]
        ),
        ProblemDefinitionError,
        "'q'",
    ),
    "design variable ref zero": (
        lambda: chain(design_variables=[DesignVariable("x", 0.0, 1.0, 0.5, ref=0.0)]),
        ProblemDefinitionError,
        "'x'",
    ),
    "design variable ref not a number": (
        lambda: chain(design_variables=[DesignVariable("x", 0.0, 1.0, 0.5, ref="abc")]),
        ProblemDefinitionError,
        "'x'",
    ),
    "objective sense": (
        lambda: chain(objective=Objective("b", sense="maximise")),
        ProblemDefinitionError,
        "'b'",
    ),
    "objective ref negative": (
        lambda: chain(objective=Objective("b", ref=-1.0)),
        ProblemDefinitionError,
        "'b'",
    ),
    "objective ref infinite": (
        lambda: chain(objective=Objective("b", ref=float("inf"))),
        ProblemDefinitionError,
        "'b'",
    ),
    "constraint ref zero": (
        lambda: chain(constraints=[Constraint("a", upper=1.0, ref=0.0)]),
        ProblemDefinitionError,
        "'a'",
    ),
    "constraint bound wrong shape": (
        lambda: array_problem(constraints=[Constraint("w", upper=[1.0, 2.0])]),
        UnitMismatchError,
        "'w'",
    ),
    "parameter not an input": (
        lambda: chain(parameters={"b": 1.0}),
        ProblemDefinitionError,
        "'b'",
    ),
    "parameter not a variable": (
        lambda: chain(parameters={"q": 1.0}),
        ProblemDefinitionError,
        "'q'",
    ),
}


@pytest.mark.parametrize("case", list(CONSTRUCTION_ERRORS))
def test_construction_errors(case: str) -> None:
    build, error, name = CONSTRUCTION_ERRORS[case]
    with pytest.raises(error, match=name):
        build()


def test_construction_valid_controls() -> None:
    """The unaltered problems of the negative controls build (each control changes one thing)."""
    assert chain().couplings == ("a",)
    assert array_problem().couplings == ("w",)
    # A unit string differing only by spaces is the same unit.
    chain(
        disciplines=[
            Affine("a", {"x": 1.0}, name="da", unit="kg / m"),
            Affine("b", {"a": 2.0}, name="db", unit="kg/m"),
        ]
    )


def test_couplings_and_labels() -> None:
    problem = Problem(
        sellar_disciplines(),
        sellar_dvs(),
        Objective("f"),
        [Constraint("g1", upper=0.0), Constraint("g2", upper=0.0)],
    )
    assert problem.couplings == ("y1", "y2")
    assert problem.row_labels() == (("g1:upper", "g2:upper"), ())
    # Order of first appearance as an output, walking the disciplines in the given order.
    reversed_order = Problem(
        list(reversed(sellar_disciplines())),
        sellar_dvs(),
        Objective("f"),
    )
    assert reversed_order.couplings == ("y2", "y1")
    assert set(problem.variables) == {"z", "x", "y1", "y2", "f", "g1", "g2"}
    # Values become floats and float64 arrays of the declared shape.
    z = problem.design_variables[0]
    assert isinstance(z.lower, numpy.ndarray) and z.lower.dtype == float
    assert isinstance(problem.design_variables[1].initial, float)

    labelled = array_problem(
        constraints=[
            Constraint("w", upper=numpy.full((2, 2), 3.0), lower=0.0 * numpy.ones((2, 2))),
            Constraint("total", equals=4.0),
        ]
    )
    g_labels, h_labels = labelled.row_labels()
    assert g_labels == (
        "w[0]:upper",
        "w[1]:upper",
        "w[2]:upper",
        "w[3]:upper",
        "w[0]:lower",
        "w[1]:lower",
        "w[2]:lower",
        "w[3]:lower",
    )
    assert h_labels == ("total:eq",)


def test_evaluate_functions_scaling() -> None:
    problem = array_problem(
        objective=Objective("total", ref=4.0, sense="max"),
        constraints=[
            Constraint(
                "w", upper=numpy.array([[3.0, 3.0], [3.0, 5.0]]), lower=numpy.zeros((2, 2)), ref=2.0
            ),
            Constraint("total", equals=10.0, ref=5.0),
        ],
    )
    values = {"s": 1.0, "w": numpy.array([[1.0, 2.0], [3.0, 4.0]]), "total": 10.0 + 6.0}
    f, g, h = problem.evaluate_functions(values)
    # Hand-computed from 2.2 §Scaling: -f/ref for max, (y - upper)/ref, (lower - y)/ref,
    # (y - equals)/ref; C order.
    assert f == pytest.approx(-16.0 / 4.0, rel=1e-15)
    expected_g = numpy.array([-2.0, -1.0, 0.0, -1.0, -1.0, -2.0, -3.0, -4.0]) / 2.0
    numpy.testing.assert_allclose(g, expected_g, rtol=1e-15)
    numpy.testing.assert_allclose(h, [6.0 / 5.0], rtol=1e-15)
    assert len(g) == len(problem.row_labels()[0])
    minimised = array_problem(objective=Objective("total", ref=4.0))
    assert minimised.evaluate_functions(values)[0] == pytest.approx(4.0, rel=1e-15)
    with pytest.raises(KeyError, match="total"):
        problem.evaluate_functions({"w": values["w"]})
    with pytest.raises(KeyError, match="'w'"):
        problem.evaluate_functions({"total": 1.0})


DATA = Path(__file__).with_name("data")

# Each bad fixture changes one thing in valid_minimal.yaml; the fragment the message must hold.
YAML_ERRORS = {
    "bad_unknown_top_key.yaml": "solver",
    "bad_unknown_dv_key.yaml": "scale",
    "bad_class_no_colon.yaml": "mdo.core.examples.sellar.SellarDis1",
    "bad_class_missing.yaml": "mdo.core.examples.sellar:Nope",
    "bad_module_missing.yaml": "mdo.core.nope:SellarDis1",
    "bad_class_not_discipline.yaml": "mdo.core.variables:Variable",
    "bad_duplicate_design_variable.yaml": "'x'",
    "bad_duplicate_key.yaml": "'objective' at line 9",
    "bad_duplicate_key_in_design_variable.yaml": "'lower' at line 6",
    "bad_missing_objective.yaml": "['objective']",
    "bad_disciplines_not_list.yaml": "disciplines must be a list",
    "bad_kwargs_not_mapping.yaml": "kwargs",
    "bad_kwargs_unknown.yaml": "cannot construct 'mdo.core.examples.sellar:SellarDis1'",
    "bad_syntax.yaml": "bad_syntax.yaml",
    "bad_parameters_not_mapping.yaml": "parameters must be a mapping",
    "bad_objective_ref.yaml": "'abc'",
    "bad_unhashable_key.yaml": "unhashable key at line 9",
    "bad_objective_not_mapping.yaml": "objective must be a mapping",
}


def test_yaml_fixtures_listed() -> None:
    assert {path.name for path in DATA.glob("bad_*.yaml")} == set(YAML_ERRORS)


@pytest.mark.parametrize("filename", sorted(YAML_ERRORS))
def test_yaml_errors(filename: str) -> None:
    with pytest.raises(ProblemDefinitionError, match=re.escape(YAML_ERRORS[filename])):
        Problem.from_yaml(DATA / filename)


def test_from_yaml_sellar() -> None:
    from_file = Problem.from_yaml(SELLAR_YAML)
    in_code = Problem(
        sellar_disciplines(),
        sellar_dvs(),
        Objective("f"),
        [Constraint("g1", upper=0.0), Constraint("g2", upper=0.0, source="Sellar et al. 1996")],
        name="sellar",
    )
    assert from_file.name == "sellar"
    assert [d.name for d in from_file.disciplines] == ["dis1", "SellarDis2", "SellarObjective"]
    assert from_file.couplings == in_code.couplings
    assert from_file.constraints == in_code.constraints
    assert from_file.objective == in_code.objective
    x = {"z": [5.0, 2.0], "x": 1.0}
    values_file = GaussSeidel(from_file).solve(x).values
    values_code = GaussSeidel(in_code).solve(x).values
    assert values_file.keys() == values_code.keys()
    for name, value in values_code.items():
        assert type(values_file[name]) is type(value)
        numpy.testing.assert_array_equal(values_file[name], value)
    # Positive control of the bad fixtures; default name is the file stem.
    assert Problem.from_yaml(DATA / "valid_minimal.yaml").name == "valid_minimal"
    # YAML 1.1 reads 1e3 (no dot) as a string; a ref written so is still a number.
    exponent = Problem.from_yaml(DATA / "valid_ref_exponent.yaml")
    assert exponent.objective.ref == 1000.0
    assert exponent.constraints[0].ref == 10.0
