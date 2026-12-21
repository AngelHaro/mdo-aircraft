"""Optimum at the tropopause judged from both sides (review of #118, D-AH-20261221-1500-1).

Oracle: a two-variable problem with a kink at 11 000 m and a hand-worked solution. With
``z = (h - 11 000)/1000``, minimise ``f = (y - 1)**2 + s z`` (``s`` = ``below`` for z <= 0,
``above`` for z > 0) under ``y >= 2``: y = 2 and its multiplier 2 always; the altitude stays at the
tropopause only if ``below <= 0 <= above``, with multipliers ``-below`` and ``above`` per unit z.
"""

import dataclasses

import pytest

from mdo.aircraft import question3
from mdo.common.atmosphere import H_TROPOPAUSE_M
from mdo.core.discipline import Discipline
from mdo.core.drivers import MDF
from mdo.core.mda import GaussSeidel
from mdo.core.problem import Constraint, DesignVariable, Objective, Problem
from mdo.core.variables import Variable


class _Kink(Discipline):
    """``f = (y - 1)**2 + slope z + curvature z**2`` with a slope for each side of z = 0."""

    def __init__(self, below, above, curvature=0.0):
        super().__init__("kink")
        self.slopes, self.curvature = (below, above), curvature

    @property
    def inputs(self):
        return (Variable("altitude_cruise_m", "m", ref=1.0e4), Variable("y", "1"))

    @property
    def outputs(self):
        return (Variable("f", "1"), Variable("row", "1"))

    def compute(self, inputs):
        z = (float(inputs["altitude_cruise_m"]) - H_TROPOPAUSE_M) / 1000.0
        y = float(inputs["y"])
        slope = self.slopes[z > 0.0]
        return {"f": (y - 1.0) ** 2 + slope * z + self.curvature * z * z, "row": y}


def _problem(below, above, curvature=0.0, altitude=(10_000.0, 12_000.0)):
    return Problem(
        [_Kink(below, above, curvature)],
        [
            DesignVariable("altitude_cruise_m", *altitude, initial=0.5 * sum(altitude)),
            DesignVariable("y", 0.0, 5.0, initial=3.0),
        ],
        Objective("f"),
        [Constraint("row", lower=2.0)],
    )


# Forward differences of the curved f: the KKT residual is 1.7e-6 at 1e-7 and 7.8e-7 at 1e-8.
FD_STEP = 1e-8
START = {"altitude_cruise_m": 10_999.9, "y": 2.5}


def test_minimum_at_the_kink():
    """Slopes -0.3 and +0.2: the minimum is the kink, where the plain driver has no KKT point."""
    problem = _problem(-0.3, 0.2)
    result = question3.tropopause_optimum(problem, START)
    assert result.converged and result.kkt_residual <= 1e-6
    assert result.x["altitude_cruise_m"] == pytest.approx(H_TROPOPAUSE_M, abs=1e-6)
    assert result.x["y"] == pytest.approx(2.0, abs=1e-8)
    assert result.objective == pytest.approx(1.0, abs=1e-8)
    assert set(result.active) == {"row:lower", question3.TROPOPAUSE_LABEL}
    # Multipliers of the scaled altitude (ref 1e4 m: 10 units of z): 3.0 below, 2.0 above.
    assert "3.000e+00 (below) and 2.000e+00 (above)" in result.message
    plain = MDF(problem, GaussSeidel(problem)).run({"altitude_cruise_m": H_TROPOPAUSE_M, "y": 2.0})
    assert not plain.converged


@pytest.mark.parametrize(
    ("below", "above", "altitude_m"),
    [(-0.3, -0.2, 11_100.0), (0.3, 0.4, 10_850.0)],
)
def test_kink_that_is_not_a_minimum(below, above, altitude_m):
    """Slopes of one sign: the optimum goes on past the kink to ``z = -slope/2`` (curvature 1)."""
    result = question3.tropopause_optimum(_problem(below, above, 1.0), START, FD_STEP)
    assert result.converged
    assert question3.TROPOPAUSE_LABEL not in result.active
    assert result.x["altitude_cruise_m"] == pytest.approx(altitude_m, abs=0.1)


def test_kink_that_is_a_maximum():
    """Slopes +0.3 and -0.4: both sides leave; the lower of the two optima, z = 0.2, is kept."""
    result = question3.tropopause_optimum(_problem(0.3, -0.4, 1.0), START, FD_STEP)
    assert result.x["altitude_cruise_m"] == pytest.approx(11_200.0, abs=0.1)
    assert result.objective == pytest.approx(1.0 - 0.04, abs=1e-6)


def test_not_applicable():
    """No tropopause inside the box, or the altitude not free: None."""
    assert (
        question3.tropopause_optimum(_problem(-0.3, 0.2, 0.0, (10_000.0, 11_000.0)), START) is None
    )
    fixed = Problem(
        [_Kink(-0.3, 0.2)],
        [DesignVariable("y", 0.0, 5.0, initial=3.0)],
        Objective("f"),
        parameters={"altitude_cruise_m": H_TROPOPAUSE_M},
    )
    assert question3.tropopause_optimum(fixed, {"y": 3.0}) is None


def test_side_that_does_not_converge(monkeypatch):
    """A side the driver does not accept settles nothing: None."""
    run = MDF.run

    def loose(self, x0=None):
        return dataclasses.replace(run(self, x0), converged=False)

    monkeypatch.setattr(MDF, "run", loose)
    assert question3.tropopause_optimum(_problem(-0.3, 0.2), START) is None
