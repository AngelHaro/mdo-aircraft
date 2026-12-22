"""Exploration, ranking and split of the gain of question 3 against step spec #40 *Validation*.

Oracles: functions whose regression is known in closed form, explicit refits for the
leave-one-out residuals, a toy problem with counted failures, and the prototype values of the
design session for the aircraft (slow).
"""

import itertools
import json
from pathlib import Path

import numpy
import pytest
from scipy.stats import qmc

from mdo.aircraft import question3
from mdo.aircraft import question3_study as q3s
from mdo.aircraft.model import DesignBox
from mdo.aircraft.question3 import Q3_VARIABLES
from mdo.common.data import load
from mdo.core.discipline import Discipline
from mdo.core.problem import Constraint, DesignVariable, Objective, Problem
from mdo.core.variables import Variable

REPO_DIR = Path(__file__).resolve().parents[2]
REFERENCE_DIR = REPO_DIR / "config" / "reference"
THRUST_BOUNDS_N = (18_000.0, 27_000.0)
COEFFICIENTS = {  # prototype of the design session, seeds 0 and 1
    "thrust_toc_n": (0.641, 0.652),
    "aspect_ratio": (-0.581, -0.547),
    "wing_area_m2": (-0.456, -0.461),
    "mach_cruise": (0.315, 0.356),
    "thickness_mean": (0.228, 0.264),
    "sweep_c4_rad": (-0.216, -0.207),
    "bpr": (-0.142, -0.141),
    "altitude_cruise_m": (-0.104, -0.120),
}
GAINS_PERCENT = {  # prototype of the design session, the free groups of each subset
    "": 0.0,
    "engine": 0.0,
    "planform": -0.484,
    "thickness": -0.021,
    "cruise": 0.0,
    "engine+planform": -0.567,
    "engine+thickness": -0.424,
    "engine+cruise": -0.003,
    "planform+thickness": -1.021,
    "planform+cruise": -0.566,
    "thickness+cruise": -0.023,
    "engine+planform+thickness": -1.180,
    "engine+planform+cruise": -0.580,
    "engine+thickness+cruise": -0.761,
    "planform+thickness+cruise": -1.194,
    "engine+planform+thickness+cruise": -1.221,
}
SHAPLEY_PERCENT = {"engine": -0.123, "planform": -0.623, "thickness": -0.414, "cruise": -0.061}


@pytest.fixture(scope="module")
def box():
    return DesignBox.from_reference(load(REFERENCE_DIR / "a320_identity.yaml"))


def _hypercube(n, seed=0):
    return qmc.LatinHypercube(d=8, rng=numpy.random.default_rng(seed)).random(n)


def _regression(coefficients, q2=0.99):
    return q3s.Regression(coefficients, 0.9, 0.9, q2)


def test_regress_oracles():
    """Closed-form regressions, explicit refits and the two rejections."""
    x = _hypercube(200)
    # y = 3 x1 - 2 x2: the standardised coefficients are 3 s1 / sy and -2 s2 / sy, the rest 0.
    y = 3.0 * x[:, 0] - 2.0 * x[:, 1]
    fit = q3s.regress(x, y)
    expected = numpy.zeros(8)
    expected[:2] = 3.0 * x[:, 0].std() / y.std(), -2.0 * x[:, 1].std() / y.std()
    assert list(fit.coefficients) == list(Q3_VARIABLES)
    assert list(fit.coefficients.values()) == pytest.approx(expected, abs=1e-9)
    assert (fit.r2_linear, fit.q2_linear, fit.q2_quadratic) == pytest.approx((1, 1, 1), abs=1e-9)

    # y = x1**2 on a sample symmetric about 0: no linear part, exact for the quadratic model.
    half = _hypercube(100) - 0.5
    symmetric = numpy.vstack([half, -half])
    fit = q3s.regress(symmetric, symmetric[:, 0] ** 2)
    assert fit.q2_quadratic == pytest.approx(1.0, abs=1e-9)
    assert fit.q2_linear < 0.1

    with pytest.raises(ValueError, match="45 points"):
        q3s.regress(x[:44], y[:44])
    constant = x.copy()
    constant[:, 3] = 0.1  # its standard deviation is round-off, not 0
    with pytest.raises(ValueError, match="constant"):
        q3s.regress(constant, y)
    with pytest.raises(ValueError, match="constant"):
        q3s.regress(x, numpy.full(200, 0.1))


def test_leave_one_out_is_the_refit():
    """The scaled residual r / (1 - h) is that of each of 60 fits without the point (1e-9)."""
    x = _hypercube(60, seed=3)
    y = numpy.exp(x[:, 0]) + x[:, 1] * x[:, 2] ** 3 + numpy.sin(5.0 * x[:, 4])
    z = (x - x.mean(axis=0)) / x.std(axis=0)
    y = (y - y.mean()) / y.std()
    products = [z[:, i] * z[:, j] for i in range(8) for j in range(i, 8)]
    models = {
        "q2_linear": numpy.column_stack([numpy.ones(60), z]),
        "q2_quadratic": numpy.column_stack([numpy.ones(60), z, *products]),
    }
    assert models["q2_quadratic"].shape == (60, 45)
    fit = q3s.regress(x, y)
    for name, terms in models.items():
        refits = []
        for i in range(60):
            others = numpy.arange(60) != i
            solution = numpy.linalg.lstsq(terms[others], y[others], rcond=None)[0]
            refits.append(y[i] - terms[i] @ solution)
        assert q3s._loo_residuals(terms, y) == pytest.approx(refits, rel=1e-9, abs=1e-9)
        q2 = 1.0 - numpy.mean(numpy.square(refits)) / numpy.var(y)
        assert getattr(fit, name) == pytest.approx(q2, rel=1e-9)


def test_saturated_model_has_no_q2():
    """45 points fix the 45 terms: nothing can be left out, and the ranking is refused."""
    x = _hypercube(45)
    fit = q3s.regress(x, numpy.sin(9.0 * x[:, 0]) + x[:, 1])
    assert numpy.isnan(fit.q2_quadratic)
    assert len(q3s.ranking_failures(fit, fit)) == 2


def test_ranking_failures():
    """A poor fit and a real swap are refused; a swap inside the tie is not."""
    good = _regression({"a": 0.60, "b": -0.30, "c": 0.20})
    assert q3s.ranking_failures(good, good) == []
    assert len(q3s.ranking_failures(good, _regression(good.coefficients, 0.94))) == 1
    assert len(q3s.ranking_failures(_regression(good.coefficients, 0.94), good)) == 1
    swapped = _regression({"a": 0.60, "b": -0.20, "c": 0.30})
    (reason,) = q3s.ranking_failures(good, swapped)
    assert "b and c" in reason
    near = _regression({"a": 0.60, "b": 0.23, "c": 0.21})
    assert q3s.ranking_failures(near, _regression({"a": 0.60, "b": 0.21, "c": 0.23})) == []
    # Close in one seed only is not a tie; the sign of a coefficient does not count.
    assert len(q3s.ranking_failures(near, swapped)) == 1
    assert q3s.ranking_failures(good, _regression({"a": -0.60, "b": 0.30, "c": -0.20})) == []


def test_sample_in_the_box(box):
    """Every point is in its bounds, one per stratum, with AR up to 34.11**2 / S of the point."""
    n = 500
    sample = q3s.sample_designs(box, THRUST_BOUNDS_N, n, seed=0)
    columns = dict(zip(Q3_VARIABLES, sample.T, strict=True))
    bounds = {name: getattr(box, name) for name in Q3_VARIABLES if hasattr(box, name)}
    bounds |= {"bpr": (5.7, 15.0), "thrust_toc_n": THRUST_BOUNDS_N}
    assert set(bounds) == set(Q3_VARIABLES) - {"aspect_ratio"}
    fractions = {name: (columns[name] - low) / (high - low) for name, (low, high) in bounds.items()}
    ar_max = 34.11**2 / columns["wing_area_m2"]
    fractions["aspect_ratio"] = (columns["aspect_ratio"] - 8.4) / (ar_max - 8.4)
    for name, u in fractions.items():
        assert sorted(numpy.floor(u * n)) == list(range(n)), name
    # Step spec #40, Data contracts: the area and the aspect ratio are correlated.
    correlation = numpy.corrcoef(columns["wing_area_m2"], columns["aspect_ratio"])[0, 1]
    assert correlation == pytest.approx(-0.61, abs=0.005)
    assert not numpy.allclose(sample, q3s.sample_designs(box, THRUST_BOUNDS_N, n, seed=1))
    with pytest.raises(ValueError, match="n must be"):
        q3s.sample_designs(box, THRUST_BOUNDS_N, 0)


class _Toy(Discipline):
    """Fuel = 1000 M, one row violated above M 0.78, no model below 22 000 N."""

    name = "toy"
    inputs = tuple(Variable(name, "-") for name in Q3_VARIABLES)
    outputs = (Variable("fuel", "kg"), Variable("row", "-"))

    def compute(self, inputs):
        if inputs["thrust_toc_n"] < 22_000.0:
            raise ValueError("outside the model")
        return {"fuel": 1000.0 * inputs["mach_cruise"], "row": inputs["mach_cruise"]}


def _toy_problem(names=Q3_VARIABLES):
    fixed = {name: 1.0 for name in Q3_VARIABLES if name not in names}
    return Problem(
        [_Toy()],
        [DesignVariable(name, 0.0, 1e5, initial=1.0) for name in names],
        Objective("fuel"),
        [Constraint("row", upper=0.78), Constraint("row", lower=0.0)],
        fixed or None,
    )


def test_explore_counts(box):
    """Failed points are counted and left out; the violated share is over the others."""
    result = q3s.explore(_toy_problem(), box, THRUST_BOUNDS_N, n=100, seed=2)
    sample = q3s.sample_designs(box, THRUST_BOUNDS_N, 100, seed=2)
    kept = sample[sample[:, Q3_VARIABLES.index("thrust_toc_n")] >= 22_000.0]
    mach = kept[:, Q3_VARIABLES.index("mach_cruise")]
    assert 0 < len(kept) < 100
    assert (result.seed, result.n_failed) == (2, 100 - len(kept))
    assert numpy.array_equal(result.designs, kept)  # the same rows, not a computation
    assert result.fuel_kg == pytest.approx(1000.0 * mach, rel=1e-12)
    n_over = int(numpy.sum(mach > 0.78 + 1e-6))
    assert result.n_feasible == len(kept) - n_over
    assert result.violated_share == pytest.approx(
        {"row:upper": n_over / len(kept), "row:lower": 0.0}, rel=1e-12
    )
    with pytest.raises(ValueError, match="design variables"):
        q3s.explore(_toy_problem(Q3_VARIABLES[:-1]), box, THRUST_BOUNDS_N, n=5)


@pytest.mark.slow
def test_exploration_prototype(q3_fresh):
    """The aircraft: coefficients (+/- 0.01) and Q2 of the prototype, no failed point."""
    tree = json.loads((q3_fresh("exploration") / "exploration.json").read_text(encoding="utf-8"))
    for i, (q2_linear, seed) in enumerate(((0.859, "0"), (0.854, "1"))):
        result = tree["seeds"][seed]
        fit = result["regression"]
        expected = {name: pair[i] for name, pair in COEFFICIENTS.items()}
        assert fit["coefficients"] == pytest.approx(expected, abs=0.01)
        assert fit["q2_linear"] == pytest.approx(q2_linear, abs=0.01)
        assert fit["q2_quadratic"] == pytest.approx(0.996, abs=0.002)
        assert (result["n_feasible"], result["n_failed"]) == (0, 0)
    assert (tree["ranking_valid"], tree["ranking_failures"]) == (True, [])


def test_shapley():
    """An additive function, efficiency, two players by hand and a missing subset."""

    def subsets(players):
        sizes = range(len(players) + 1)
        return [frozenset(s) for r in sizes for s in itertools.combinations(players, r)]

    terms = {"a": 1.5, "b": -0.3, "c": 0.0, "d": 7.0}
    additive = {s: 2.0 + sum(terms[p] for p in s) for s in subsets(terms)}
    assert q3s.shapley(additive) == pytest.approx(terms, abs=1e-12)

    draws = numpy.random.default_rng(0).random(16)
    anything = dict(zip(subsets("abcd"), draws, strict=True))
    total = anything[frozenset("abcd")] - anything[frozenset()]
    assert sum(q3s.shapley(anything).values()) == pytest.approx(total, abs=1e-12)

    one, two = frozenset({"1"}), frozenset({"2"})
    pair = {frozenset(): 0.0, one: 1.0, two: 2.0, one | two: 5.0}
    assert q3s.shapley(pair) == pytest.approx({"1": 2.0, "2": 3.0}, abs=1e-12)
    for subset in pair:
        fewer = {key: value for key, value in pair.items() if key != subset}
        with pytest.raises(ValueError, match="no value"):
            q3s.shapley(fewer)


def test_split_wiring(monkeypatch):
    """Free and fixed variables of the 15 problems; an unconverged subset is kept, not raised."""
    calls = []

    def problem(knobs, mix, settings, free, fixed, reference_dir):
        calls.append((frozenset(free), fixed))
        return frozenset(free)

    def optimum(free):
        design = {name: 7.0 if name in free else 1.0 for name in Q3_VARIABLES}
        converged = "mach_cruise" not in free
        return question3.Q3Point(design, 1000.0 - len(free), converged, 0.0, (), {}, "")

    monkeypatch.setattr(q3s, "question3_problem", problem)
    monkeypatch.setattr(q3s, "neo_start_optimum", optimum)
    split = q3s.split_gain(None, None, None)
    assert len(calls) == len({free for free, _ in calls}) == len(split.points) == 15
    for free, fixed in calls:
        held = None if "bpr" in free else {"bpr": 7.0, "thrust_toc_n": 7.0}  # engine-only optimum
        assert fixed == held
    assert set(split.gains) == set(GAINS_PERCENT) and set(split.points) == set(split.gains) - {""}
    assert split.gains["engine"] == split.gains[""] == 0.0
    assert split.gains["planform"] == pytest.approx(997.0 / 998.0 - 1.0, rel=1e-12)
    assert split.first["planform"] == split.gains["planform"]
    everything = split.gains["engine+planform+thickness+cruise"]
    without = split.gains["engine+thickness+cruise"]
    assert split.last["planform"] == pytest.approx(everything - without, rel=1e-12)
    assert not split.points["cruise"].converged and split.points["planform"].converged


def test_neo_start_optimum_unconverged(monkeypatch):
    """Without a converged start the first point is returned as it is."""

    def point(fuel_kg, converged):
        return question3.Q3Point({}, fuel_kg, converged, 0.0, (), {}, "")

    lost = (point(3.0, False), point(2.0, False))
    monkeypatch.setattr(q3s, "solve_starts", lambda problem, n, retry_starts: lost)
    assert q3s.neo_start_optimum(None) is lost[0]
    found = (*lost, point(4.0, True))
    monkeypatch.setattr(q3s, "solve_starts", lambda problem, n, retry_starts: found)
    assert q3s.neo_start_optimum(None) is found[2]


@pytest.mark.slow
def test_split_prototype(q3_fresh):
    """The aircraft: the 15 gains and the Shapley values of the prototype, +/- 0.01 points."""
    tree = json.loads((q3_fresh("split") / "gain_split.json").read_text(encoding="utf-8"))
    percent = {name: 100.0 * gain for name, gain in tree["gains"].items()}
    assert percent == pytest.approx(GAINS_PERCENT, abs=0.01)
    shares = {name: 100.0 * share for name, share in tree["shapley"].items()}
    assert shares == pytest.approx(SHAPLEY_PERCENT, abs=0.01)
    assert tree["gate"] == {"met": True, "failures": []}
