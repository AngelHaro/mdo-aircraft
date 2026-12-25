"""Margin check of question 3 against the reference values of its design.

Oracles: the prototype gains of the design session (``2.11-question3.md``, *Margin check*), the
limit case of the wing-weight factor (zero change at the A320 wing) and synthetic results for the
rule of the verdict.
"""

import dataclasses
from pathlib import Path

import numpy
import pytest
from scipy.stats import qmc

from mdo.aircraft import question3
from mdo.aircraft import question3_margin as margin
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft.model import RemodelSettings

REPO_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_DIR / "config"
REFERENCE_DIR = CONFIG_DIR / "reference"
POINTS = 0.0005  # +/- 0.05 points of gain, the tolerance of the prototype
ONE_AT_A_TIME = (
    "kappa_plus",
    "kappa_minus",
    "wing_weight_low",
    "wing_weight_high",
    "climb_thrust_low",
    "climb_thrust_high",
)


@pytest.fixture(scope="module")
def knobs():
    calibration = CONFIG_DIR / "calibration"
    return load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml")


@pytest.fixture(scope="module")
def mix():
    return load_mission_mix(REFERENCE_DIR)


@pytest.fixture(scope="module")
def nominal(knobs):
    return question3.default_settings(knobs, REFERENCE_DIR)


@pytest.fixture(scope="module")
def cases(nominal):
    return {case.name: case for case in margin.margin_cases(nominal)}


def test_cases(nominal):
    """48 cases in the order of the spec, each with the settings its name says."""
    cases = margin.margin_cases(nominal)
    corners = [
        f"corner_{k}_{w}_{t}" for k in ("lo", "hi") for w in ("lo", "hi") for t in ("lo", "hi")
    ]
    lhs = [f"lhs_{i:02d}" for i in range(32)]
    assert [case.name for case in cases] == ["nominal", *ONE_AT_A_TIME, *corners, "torenbeek", *lhs]
    by_name = {case.name: case.settings for case in cases}
    kappa = nominal.kappa
    k_lo, k_hi = kappa - 0.01, kappa + 0.01

    def settings(k, wing, thrust):
        return dataclasses.replace(nominal, kappa=k, k_wing_weight=wing, k_climb_thrust=thrust)

    assert by_name["nominal"] == nominal
    assert by_name["kappa_plus"] == settings(k_hi, 1.0, 1.0)
    assert by_name["kappa_minus"] == settings(k_lo, 1.0, 1.0)
    assert by_name["wing_weight_low"] == settings(kappa, 0.8, 1.0)
    assert by_name["wing_weight_high"] == settings(kappa, 1.2, 1.0)
    assert by_name["climb_thrust_low"] == settings(kappa, 1.0, 0.95)
    assert by_name["climb_thrust_high"] == settings(kappa, 1.0, 1.05)
    assert by_name["corner_hi_hi_lo"] == settings(k_hi, 1.2, 0.95)
    assert by_name["corner_lo_lo_hi"] == settings(k_lo, 0.8, 1.05)
    assert by_name["torenbeek"] == settings(None, 1.0, 1.0)
    assert all(s.k_cl_max_landing == nominal.k_cl_max_landing for s in by_name.values()), (
        "the landing C_L,max is not perturbed"
    )

    # The hypercube is the generator of multistart, scaled to the box.
    unit = qmc.LatinHypercube(d=3, rng=numpy.random.default_rng(0)).random(32)
    expected = qmc.scale(unit, [k_lo, 0.8, 0.95], [k_hi, 1.2, 1.05])
    got = [
        (by_name[name].kappa, by_name[name].k_wing_weight, by_name[name].k_climb_thrust)
        for name in lhs
    ]
    assert numpy.allclose(got, expected, rtol=0, atol=1e-15)
    # Latin: one point in each of the 32 strata of every axis.
    strata = numpy.floor(unit * 32).astype(int)
    assert all(sorted(strata[:, j]) == list(range(32)) for j in range(3))
    assert margin.margin_cases(nominal, seed=1)[-1] != cases[-1]
    assert len(margin.margin_cases(nominal, n_combined=0)) == 16
    with pytest.raises(ValueError, match="kappa"):
        margin.margin_cases(RemodelSettings())
    with pytest.raises(ValueError, match="n_combined"):
        margin.margin_cases(nominal, n_combined=-1)


def _point(fuel_kg, converged=True):
    return question3.Q3Point({}, fuel_kg, converged, 0.0, (), {}, "")


def _result(name, gain, converged=True):
    engine = _point(1000.0)
    full = _point(1000.0 * (1.0 + gain), converged)
    neo = question3.NeoLimits(0.0, 0.0, 0.0, 0.0)
    case = margin.MarginCase(name, RemodelSettings())
    return margin.MarginResult(case, neo, engine, full, full, gain, gain)


def test_verdict():
    """Negative controls of the spec: the 1 % line, its edge, and torenbeek left out."""
    names = ("nominal", "kappa_plus", "lhs_00")
    assert margin.verdict([_result(n, -0.015) for n in names]) == "simultaneous_design"
    one_short = [_result("nominal", -0.015), _result("kappa_plus", -0.0099)]
    assert margin.verdict(one_short) == "distance_to_optimum"
    edge = [_result("nominal", -0.015), _result("kappa_plus", -0.01)]
    assert margin.verdict(edge) == "simultaneous_design"
    torenbeek = [_result(n, -0.015) for n in names] + [_result("torenbeek", -0.005)]
    assert margin.verdict(torenbeek) == "simultaneous_design"
    assert margin.smallest_gain(torenbeek) == (pytest.approx(-0.015), "nominal")
    assert margin.smallest_gain(one_short) == (-0.0099, "kappa_plus")
    with pytest.raises(ValueError, match="other than torenbeek"):
        margin.verdict([_result("torenbeek", -0.02)])


def test_verdict_unconverged_raises():
    """A non-converged optimum stops the verdict; one of torenbeek does not."""
    with pytest.raises(ValueError, match="kappa_plus/full"):
        margin.verdict([_result("nominal", -0.015), _result("kappa_plus", -0.015, False)])
    results = [_result("nominal", -0.015), _result("torenbeek", -0.015, False)]
    assert margin.verdict(results) == "simultaneous_design"
    assert margin.unconverged(results) == []


def test_neo_limits_ignore_wing_weight(knobs, mix, cases):
    """The wing-weight factor acts on a zero change at the A320 wing."""
    limits = [
        question3.neo_limits(knobs, mix, cases[name].settings, REFERENCE_DIR)
        for name in ("nominal", "wing_weight_low", "wing_weight_high")
    ]
    reference = dataclasses.astuple(limits[0])
    for other in limits[1:]:
        assert dataclasses.astuple(other) == pytest.approx(reference, rel=1e-9)
    # Negative control: kappa does move the neo (its cruise drag, so its fuel).
    moved = question3.neo_limits(knobs, mix, cases["kappa_plus"].settings, REFERENCE_DIR)
    assert dataclasses.astuple(moved) != pytest.approx(reference, rel=1e-9)


def test_solve_case_arguments(knobs, mix, cases):
    with pytest.raises(ValueError, match="n_starts"):
        margin.solve_case(knobs, mix, cases["nominal"], n_starts=0, reference_dir=REFERENCE_DIR)


@pytest.fixture(scope="module")
def nominal_result(knobs, mix, cases):
    return margin.solve_case(knobs, mix, cases["nominal"], reference_dir=REFERENCE_DIR)


@pytest.mark.slow
def test_nominal_case(nominal_result):
    """Prototype: -1.22 % full, -0.56 % with t/c fixed (+/- 0.05 points)."""
    result = nominal_result
    print(f"\nnominal: gain {result.gain!r}, t/c fixed {result.gain_fixed_thickness!r}")
    for label in ("engine_only", "full", "fixed_thickness"):
        point = getattr(result, label)
        assert point.converged, label
        assert point.kkt_residual <= 1e-6, label
    assert result.fixed_thickness.design["thickness_mean"] == 0.119
    assert (
        result.engine_only.design["wing_area_m2"]
        == question3._neo_design(REFERENCE_DIR)["wing_area_m2"]
    )
    assert result.gain == pytest.approx(-0.0122, abs=POINTS)
    assert result.gain_fixed_thickness == pytest.approx(-0.0056, abs=POINTS)
    assert result.gain == pytest.approx(
        result.full.weighted_trip_fuel_kg / result.engine_only.weighted_trip_fuel_kg - 1.0,
        rel=1e-12,
    )


@pytest.mark.slow
def test_three_starts_agree(knobs, mix, cases, nominal_result):
    """Premise of the spec: one start is enough (three starts agree within 1e-5 in fuel)."""
    three = margin.solve_case(knobs, mix, cases["nominal"], n_starts=3, reference_dir=REFERENCE_DIR)
    for label in ("engine_only", "full", "fixed_thickness"):
        one_kg = getattr(nominal_result, label).weighted_trip_fuel_kg
        three_kg = getattr(three, label).weighted_trip_fuel_kg
        print(f"\n{label}: one start {one_kg!r} kg, three starts {three_kg!r} kg")
        assert three_kg == pytest.approx(one_kg, rel=1e-5), label


class _Run:
    """Stand-in for an OptResult: what ``solve_starts`` reads and ``_point`` is faked to read."""

    def __init__(self, fuel_kg, converged, altitude_m=10_800.0):
        self.fuel_kg, self.converged = fuel_kg, converged
        self.x = {"altitude_cruise_m": altitude_m}


def _fake_driver(monkeypatch, neo, others):
    """Make ``_optimum`` run a fake driver inside ``solve_starts``: ``neo``, then ``others``."""
    calls = []
    monkeypatch.setattr(margin, "question3_problem", lambda *args: "problem")
    monkeypatch.setattr(question3, "GaussSeidel", lambda *args, **kw: None)

    class Driver:
        def __init__(self, *args):
            pass

        def run(self):
            return neo

    def fake_multistart(driver, n, seed):
        calls.append((n, seed))
        return list(others[:n])

    monkeypatch.setattr(question3, "MDF", Driver)
    monkeypatch.setattr(question3, "multistart", fake_multistart)
    monkeypatch.setattr(
        question3, "_point", lambda run, problem: _point(run.fuel_kg, run.converged)
    )
    return calls


def _optimum(n_starts):
    return margin._optimum(None, None, None, (), None, n_starts, REFERENCE_DIR)


def test_optimum_retry(monkeypatch):
    """A neo start that converges is kept alone; one that does not gets two hypercube starts."""
    calls = _fake_driver(monkeypatch, _Run(3300.0, True), [_Run(3200.0, True)] * 2)
    assert _optimum(1).weighted_trip_fuel_kg == 3300.0
    assert calls == []
    calls = _fake_driver(
        monkeypatch, _Run(3300.0, False), [_Run(3290.0, False), _Run(3250.0, True)]
    )
    best = _optimum(1)
    assert calls == [(2, 0)]
    assert (best.weighted_trip_fuel_kg, best.converged) == (3250.0, True)
    # None converges: the neo start is returned unconverged, for the gate and the verdict.
    calls = _fake_driver(monkeypatch, _Run(3300.0, False), [_Run(3200.0, False)] * 2)
    best = _optimum(1)
    assert calls == [(2, 0)]
    assert (best.weighted_trip_fuel_kg, best.converged) == (3300.0, False)
    # Asked for three starts, the neo converging: three starts, the best kept.
    calls = _fake_driver(monkeypatch, _Run(3300.0, True), [_Run(3280.0, True)] * 2)
    assert _optimum(3).weighted_trip_fuel_kg == 3280.0
    assert calls == [(2, 0)]


def test_optimum_at_the_tropopause(monkeypatch):
    """Only an unconverged start at the tropopause is judged from both sides."""
    judged = []

    def fake(answer):
        def tropopause_optimum(problem, start, fd_step=None):
            judged.append(start["altitude_cruise_m"])
            return answer

        judged.clear()
        monkeypatch.setattr(question3, "tropopause_optimum", tropopause_optimum)

    stuck = [_Run(3237.2, False, 10_999.99), *[_Run(3237.1, False, 10_999.999)] * 2]
    _fake_driver(monkeypatch, stuck[0], stuck[1:])
    fake(_Run(3237.1, True, 11_000.0))
    best = _optimum(1)
    assert judged == [10_999.99]
    assert (best.weighted_trip_fuel_kg, best.converged) == (3237.1, True)
    # The two sides do not settle it: still unconverged, for the gate to see.
    fake(None)
    assert not _optimum(1).converged
    assert judged == [10_999.99]
    # Away from the tropopause, or converged at it: not used.
    fake(_Run(1.0, True))
    _fake_driver(monkeypatch, _Run(3300.0, False, 10_998.0), [_Run(3300.0, False)] * 2)
    assert not _optimum(1).converged
    _fake_driver(monkeypatch, _Run(3300.0, True, 11_000.0), [])
    assert _optimum(1).weighted_trip_fuel_kg == 3300.0
    assert judged == []


@pytest.mark.parametrize(
    ("gain", "solved_again"),
    [(-0.0098, True), (-0.0104, True), (-0.0094, False), (-0.0106, False), (-0.015, False)],
)
def test_near_limit_rule(monkeypatch, gain, solved_again):
    """A gain within 0.05 points of -1 %: engine-only and full problems solved from 3 starts."""
    calls = []

    def fake_optimum(knobs, mix, settings, free, fixed, n_starts, reference_dir):
        calls.append((tuple(free), n_starts))
        if tuple(free) == question3.ENGINE_VARIABLES:
            return _point(1000.0)
        return _point(1000.0 * (1.0 + gain) - (0.5 if n_starts == 3 else 0.0))

    monkeypatch.setattr(margin, "_optimum", fake_optimum)
    monkeypatch.setattr(margin, "neo_limits", lambda *args: question3.NeoLimits(0.0, 0.0, 0.0, 0.0))
    case = margin.MarginCase("nominal", RemodelSettings())
    result = margin.solve_case(None, None, case, reference_dir=REFERENCE_DIR)
    starts = [n for _, n in calls]  # engine, full, [engine, full again,] t/c fixed
    if solved_again:
        assert starts == [1, 1, 3, 3, 1]
        assert result.gain == pytest.approx(gain - 0.0005, abs=1e-12)  # the three-start optimum
    else:
        assert starts == [1, 1, 1]
        assert result.gain == pytest.approx(gain, abs=1e-12)
    assert calls[-1][0] == tuple(n for n in question3.Q3_VARIABLES if n != "thickness_mean")
