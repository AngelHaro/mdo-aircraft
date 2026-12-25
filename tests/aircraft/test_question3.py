"""Question 3 problem against the reference values of its design.

Oracles: the committed neo of question 2 (``results/q2_mission_mix/optimum.json``) and question 2's
own code run here; the A320 drag-divergence datum and the Airbus AC approach speed and landing
lengths of the neo; the prototype optima of the design session (``2.11-question3.md``).
"""

import dataclasses
import json
import math
import time
from pathlib import Path

import numpy
import pytest

from mdo.aircraft import question3
from mdo.aircraft.aero.discipline import AeroDiscipline
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.geometry import AirframeIdentity, wing
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft.model import (
    RemodelSettings,
    build_aircraft,
    propulsion_group_weight_kg,
    solve_aircraft,
)
from mdo.aircraft.performance import PerformanceDiscipline, landing_field_length_m
from mdo.aircraft.question2_mix import neo_reference_mix
from mdo.aircraft.weights import (
    WeightsDiscipline,
    WingWeightReference,
    remodelled_wing,
    wing_weight_torenbeek_kg,
)
from mdo.common.atmosphere import H_TROPOPAUSE_M
from mdo.common.data import load
from mdo.core.drivers import MDF, DriverOptions
from mdo.core.mda import GaussSeidel

REPO_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_DIR / "config"
REFERENCE_DIR = CONFIG_DIR / "reference"
FD_STEP = 1e-5  # the step the step study chose
NEO_AS_BUILT_KG = 3305.3260553414743  # results/q2_mission_mix/optimum.json#neo_as_built


@pytest.fixture(scope="module")
def knobs():
    calibration = CONFIG_DIR / "calibration"
    return load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml")


@pytest.fixture(scope="module")
def mix():
    return load_mission_mix(REFERENCE_DIR)


@pytest.fixture(scope="module")
def neo_design():
    return question3._neo_design(REFERENCE_DIR)


def _neo_values(knobs, mix, settings, design):
    return question3._mission_set(knobs, mix, settings, REFERENCE_DIR).compute(design)


def test_neo_reproduces_question2(knobs, mix, neo_design):
    """The anchored mode with RemodelSettings() is the model of question 2 at the neo."""
    committed = json.loads(
        (REPO_DIR / "results" / "q2_mission_mix" / "optimum.json").read_text(encoding="utf-8")
    )["neo_as_built"]["trip_fuel_kg"]
    assert committed == pytest.approx(NEO_AS_BUILT_KG, rel=1e-12)  # round-off of the platform
    values = _neo_values(knobs, mix, RemodelSettings(), neo_design)
    fuel_kg = float(values["weighted_trip_fuel_kg"])
    print(f"\nanchored neo: {fuel_kg!r} kg")
    assert fuel_kg == pytest.approx(committed, rel=1e-6)
    q2 = neo_reference_mix(knobs, mix, FD_STEP, REFERENCE_DIR).as_built
    assert fuel_kg == pytest.approx(q2.trip_fuel_kg, rel=1e-9)


def test_neo_values_public(knobs, mix):
    """The neo of question 3 is public: fan and clearance of the design, limits."""
    settings = question3.default_settings(knobs, REFERENCE_DIR)
    values = question3.neo_values(knobs, mix, settings, REFERENCE_DIR)
    assert float(values["fan_diameter_m"]) == pytest.approx(1.932794, abs=1e-5)
    assert float(values["nacelle_clearance_m"]) == pytest.approx(0.496763, abs=1e-5)
    limits = question3.neo_limits(knobs, mix, settings, REFERENCE_DIR)
    for name in ("takeoff_field_length_m", "block_time_s", "weighted_trip_fuel_kg"):
        assert float(values[name]) == getattr(limits, name)  # same computation


def test_anchored_weights_at_neo(knobs, mix, neo_design):
    """At the A320 wing with the LEAP the anchored weights are the neo certificate."""
    certificate = load(REFERENCE_DIR / "a320neo.yaml").weights_max
    values = _neo_values(knobs, mix, RemodelSettings(), neo_design)
    assert float(values["mzfw_kg"]) == pytest.approx(certificate.mzfw_kg, abs=1e-6)
    assert float(values["mlw_kg"]) == pytest.approx(certificate.mlw_kg, abs=1e-6)
    design = solve_aircraft(
        build_aircraft("neo", "anchored", "A", reference_dir=REFERENCE_DIR, knobs=knobs)
    ).values
    assert float(design["mtow_kg"]) == pytest.approx(certificate.mtow_kg, abs=1e-6)
    assert float(design["mzfw_kg"]) == pytest.approx(certificate.mzfw_kg, abs=1e-6)
    assert float(design["mlw_kg"]) == pytest.approx(certificate.mlw_kg, abs=1e-6)


def test_anchored_weights_follow_the_wing(knobs):
    """A larger wing moves MZFW and MLW by the change of the wing weight; MTOW stays."""
    certificate = load(REFERENCE_DIR / "a320neo.yaml").weights_max
    discipline = WeightsDiscipline(
        "anchored",
        REFERENCE_DIR,
        w_rest_kg=knobs.w_rest_kg,
        variant="neo",
        prop_weight_ref_kg=propulsion_group_weight_kg("leap_1a26", REFERENCE_DIR),
    )
    prop_kg = propulsion_group_weight_kg("leap_1a26", REFERENCE_DIR) / 2.0
    inputs = {
        "wing_area_m2": 130.0,
        "aspect_ratio": 9.4,
        "sweep_c4_rad": math.radians(25.0),
        "thickness_mean": 0.119,
        "engine_weight_kg": prop_kg,
        "nacelle_weight_kg": 0.0,
        "pylon_weight_kg": 0.0,
    }
    out = discipline.compute(inputs)
    change_kg = out["wing_weight_kg"] - discipline.reference.wing_weight_kg
    assert change_kg > 100.0
    assert out["mzfw_kg"] == pytest.approx(certificate.mzfw_kg + change_kg, abs=1e-6)
    assert out["mlw_kg"] == pytest.approx(certificate.mlw_kg + change_kg, abs=1e-6)
    assert out["mtow_kg"] == certificate.mtow_kg


def _reference():
    identity = load(REFERENCE_DIR / "a320_identity.yaml")
    return identity, WingWeightReference.from_reference(
        identity, load(REFERENCE_DIR / "a320ceo.yaml")
    )


@pytest.mark.parametrize("k", [0.8, 1.2])
def test_wing_weight_factor(k):
    """The factor k scales the change of the wing weight; there is none at the A320 wing."""
    identity_tree, ref = _reference()
    identity = AirframeIdentity.from_reference(identity_tree)
    w = identity_tree.wing
    prop_kg = 7000.0
    a320 = wing(w.area_m2, w.aspect_ratio_nd, w.sweep_c4_rad, w.thickness_mean_nd, identity)
    for factor in (1.0, k):
        wing_kg, _ = remodelled_wing(a320, prop_kg, prop_kg, ref, factor)
        assert wing_kg == pytest.approx(ref.wing_weight_kg, abs=1e-6)
    larger = wing(130.0, 10.0, w.sweep_c4_rad, 0.112, identity)
    plain_kg, _ = remodelled_wing(larger, prop_kg, prop_kg, ref)
    wing_kg, mzfw_kg = remodelled_wing(larger, prop_kg, prop_kg, ref, k)
    # The defining equation, evaluated apart.
    root = ref.root_to_mean_thickness * larger.thickness_mean
    torenbeek_kg = wing_weight_torenbeek_kg(larger, root, mzfw_kg, ref.n_ult)
    assert wing_kg - ref.wing_weight_kg == pytest.approx(
        k * (torenbeek_kg - ref.wing_weight_kg), abs=1e-6
    )
    assert mzfw_kg == pytest.approx(ref.mzfw_kg + wing_kg - ref.wing_weight_kg, abs=1e-9)
    # The change scales with k to within the weak feedback of the MZFW (W_ref**0.7).
    ratio = (wing_kg - ref.wing_weight_kg) / (plain_kg - ref.wing_weight_kg)
    print(f"\nk {k}: change ratio {ratio}")
    assert ratio == pytest.approx(k, rel=0.05)
    assert (ratio - 1.0) * (k - 1.0) > 0.0


def test_wing_weight_factor_bad_arguments(knobs):
    identity_tree, ref = _reference()
    w = identity_tree.wing
    a320 = wing(
        w.area_m2,
        w.aspect_ratio_nd,
        w.sweep_c4_rad,
        w.thickness_mean_nd,
        AirframeIdentity.from_reference(identity_tree),
    )
    for bad in (0.0, -1.0, math.nan):
        with pytest.raises(ValueError, match="k_wing_weight"):
            remodelled_wing(a320, 7000.0, 7000.0, ref, bad)
    with pytest.raises(ValueError, match="k_wing_weight"):
        WeightsDiscipline("fixed", REFERENCE_DIR, knobs.w_rest_kg, k_wing_weight=1.1)
    with pytest.raises(ValueError, match="prop_weight_ref_kg"):
        WeightsDiscipline("anchored", REFERENCE_DIR, knobs.w_rest_kg, variant="neo")
    with pytest.raises(ValueError, match="only for the fixed mode"):
        build_aircraft(
            "neo",
            "anchored",
            reference_dir=REFERENCE_DIR,
            weights=load(REFERENCE_DIR / "a320neo.yaml").weights_max,
        )
    settings = dataclasses.replace(RemodelSettings(), k_wing_weight=1.1)
    with pytest.raises(ValueError, match="k_wing_weight"):
        build_aircraft("neo", "fixed", reference_dir=REFERENCE_DIR, settings=settings)


def test_mission_set_extra_outputs(knobs, mix):
    with pytest.raises(ValueError, match="extra output"):
        question3.MissionSet(mix, knobs, (1.0, 1e6), REFERENCE_DIR, extra_outputs=("nope",))
    with pytest.raises(ValueError, match="extra output"):
        question3.MissionSet(mix, knobs, (1.0, 1e6), REFERENCE_DIR, extra_outputs=("oew_kg",))


def test_default_settings(knobs):
    """Korn's kappa on the A320 datum and the landing-lift factor of the neo's V_REF."""
    settings = question3.default_settings(knobs, REFERENCE_DIR)
    assert settings.kappa == pytest.approx(0.9306121, abs=1e-6)
    assert settings.k_cl_max_landing == pytest.approx(1.088646, abs=1e-5)
    assert settings.k_cl_max_landing == pytest.approx((137.2 / 131.5) ** 2, rel=1e-3)
    assert (settings.k_wing_weight, settings.k_climb_thrust) == (1.0, 1.0)


def test_neo_korn(knobs, mix, neo_design):
    """The neo of question 3 under default_settings (prototype, 3 300.6668 kg)."""
    settings = question3.default_settings(knobs, REFERENCE_DIR)
    fuel_kg = float(_neo_values(knobs, mix, settings, neo_design)["weighted_trip_fuel_kg"])
    print(f"\nneo with Korn: {fuel_kg!r} kg")
    assert fuel_kg == pytest.approx(3300.6668, rel=1e-6)


def test_climb_thrust_factor(knobs, mix, neo_design):
    """k_climb_thrust scales the ceiling ratios and nothing else."""
    base = question3.default_settings(knobs, REFERENCE_DIR)
    plain = _neo_values(knobs, mix, base, neo_design)
    k = 1.05
    scaled = _neo_values(knobs, mix, dataclasses.replace(base, k_climb_thrust=k), neo_design)
    ceilings = ("thrust_ceiling_ratio_requirement", "thrust_ceiling_ratio_missions")
    for name in ceilings:
        assert numpy.asarray(scaled[name]) == pytest.approx(
            k * numpy.asarray(plain[name]), rel=1e-12
        )
    for name, value in plain.items():
        if name not in ceilings:
            assert numpy.array_equal(numpy.asarray(scaled[name]), numpy.asarray(value)), name


def test_landing_lengths_of_the_neo(knobs):
    """Outside the fit: the AC landing lengths of the neo at 62.5, 65 and 67.4 t within 1 %."""
    settings = question3.default_settings(knobs, REFERENCE_DIR)
    table = load(REFERENCE_DIR / "a320_airbus_ac.yaml").field_performance
    table = table.landing_isa_neo_leap1a.alt_0kft
    w = load(REFERENCE_DIR / "a320_identity.yaml").wing
    inputs = {
        "wing_area_m2": w.area_m2,
        "aspect_ratio": w.aspect_ratio_nd,
        "sweep_c4_rad": w.sweep_c4_rad,
        "thickness_mean": w.thickness_mean_nd,
        "fan_diameter_m": load(REFERENCE_DIR / "engines.yaml").leap_1a26.fan_diameter_m,
        "mach_cruise": 0.78,
        "altitude_cruise_m": 10668.0,
        "cl_cruise": 0.5,
    }

    def residuals(k_cl):
        aero = AeroDiscipline(
            "leap_1a26", REFERENCE_DIR, knobs.m_star, knobs.k_cd0, k_cl_max_landing=k_cl
        )
        cl_land = float(aero.compute(inputs)["cl_max_landing"])
        return [
            landing_field_length_m(weight_kg, w.area_m2, cl_land, knobs.k_landing) / length_m - 1.0
            for weight_kg, length_m in zip(
                table.landing_weight_kg, table.field_length_m, strict=True
            )
        ]

    plain = residuals(1.0)
    print(f"\nwithout the factor {plain}, with it {residuals(settings.k_cl_max_landing)}")
    # Negative control: question 1's checks.landing_neo_sl_* without the factor.
    assert plain == pytest.approx([0.0855, 0.0904, 0.0939], abs=1e-4)
    assert all(abs(r) <= 0.01 for r in residuals(settings.k_cl_max_landing))


def _violations(problem, values):
    """Return {label: amount} of the rows the state violates, in the units of each output."""
    violated = {}
    for row in problem.constraints:
        value = numpy.atleast_1d(numpy.asarray(values[row.name], dtype=float))
        for side, sign in (("lower", 1.0), ("upper", -1.0)):
            limit = getattr(row, side)
            if limit is None:
                continue
            limit = numpy.broadcast_to(numpy.asarray(limit, dtype=float), value.shape)
            for i, (v, lim) in enumerate(zip(value, limit, strict=True)):
                if sign * (v - lim) < 0.0:
                    label = row.name if value.size == 1 else f"{row.name}[{i}]"
                    violated[f"{label}:{side}"] = float(v - lim)
    return violated


@pytest.fixture(scope="module")
def settings(knobs):
    return question3.default_settings(knobs, REFERENCE_DIR)


def test_problem_arguments(knobs, mix, settings):
    for free, fixed, match in (
        (("bpr", "wing_span_m"), None, "not in"),
        (("bpr",), {"nope": 1.0}, "not in"),
        (("bpr", "bpr"), None, "repeated"),
        ((), None, "at least one"),
        (("bpr",), {"bpr": 11.0}, "free variables"),
        (("bpr",), {"mach_cruise": math.nan}, "finite"),
    ):
        with pytest.raises(ValueError, match=match):
            question3.question3_problem(knobs, mix, settings, free, fixed, REFERENCE_DIR)
    with pytest.raises(ValueError, match="n_starts"):
        question3.optimise_q3(knobs, mix, settings, n_starts=0, reference_dir=REFERENCE_DIR)
    with pytest.raises(ValueError, match="converged"):
        question3.best_q3(())


def test_best_q3():
    def point(fuel_kg, kkt, converged=True):
        return question3.Q3Point({}, fuel_kg, converged, kkt, (), {}, "")

    a, b, c, d = (
        point(3300.0, 1e-7),
        point(3300.0 * (1 + 1e-10), 1e-9),
        point(3200.0, 0.0, False),
        point(3301.0, 0.0),
    )
    assert question3.best_q3((a, b, c, d)) is b
    assert question3.best_q3((d, a)) is a
    with pytest.raises(ValueError, match="converged"):
        question3.best_q3((c,))


def test_constraint_rows(knobs, mix, settings):
    """Limits of 2.11-question3.md: the neo's lengths and block time, CS-25, span, clearance."""
    limits = question3.neo_limits(knobs, mix, settings, REFERENCE_DIR)
    print(f"\n{limits}")
    assert limits.takeoff_field_length_m == pytest.approx(2008.6, abs=0.05)
    assert limits.weighted_trip_fuel_kg == pytest.approx(3300.6668, rel=1e-6)
    problem = question3.question3_problem(
        knobs,
        mix,
        settings,
        question3.ENGINE_VARIABLES,
        {"mach_cruise": 0.79},
        REFERENCE_DIR,
        balance=False,
    )

    def plain(limit):
        return None if limit is None else numpy.asarray(limit, dtype=float).tolist()

    rows = {row.name: (plain(row.lower), plain(row.upper)) for row in problem.constraints}
    n = len(mix.missions)
    assert rows == {
        "gradient_second_segment": (0.024, None),
        "gradient_approach_climb": (0.021, None),
        "gradient_landing_climb": (0.032, None),
        "takeoff_field_length_m": (None, limits.takeoff_field_length_m),
        "landing_field_length_m": (None, limits.landing_field_length_m),
        "approach_speed_mps": (None, pytest.approx(141.0 * 1852.0 / 3600.0)),
        "nacelle_clearance_m": (0.457, None),
        "span_total_m": (None, 36.0),
        "block_time_s": (None, limits.block_time_s),
        "thrust_ceiling_ratio_requirement": (1.0, None),
        "buffet_margin_ratio_missions": ([1.0] * n, None),
        "fuel_volume_ratio_missions": (None, [1.0] * n),
        "landing_weight_ratio_missions": (None, [1.0] * n),
        "design_range_tow_ratio": (None, 1.0),
    }
    leap_n = question3._neo_design(REFERENCE_DIR)["thrust_toc_n"]
    assert [(dv.name, dv.lower, dv.upper, dv.initial) for dv in problem.design_variables] == [
        ("bpr", 5.7, 15.0, 11.0),
        ("thrust_toc_n", pytest.approx(0.85 * leap_n), pytest.approx(1.25 * leap_n), leap_n),
    ]
    neo = question3._neo_design(REFERENCE_DIR)
    assert problem.parameters == {
        **{name: neo[name] for name in question3.Q3_VARIABLES[1:-1]},
        "mach_cruise": 0.79,
    }
    full = question3.question3_problem(
        knobs, mix, settings, reference_dir=REFERENCE_DIR, balance=False
    )
    assert [dv.name for dv in full.design_variables] == list(question3.Q3_VARIABLES)
    assert full.parameters == {}
    assert full.design_variables[2].upper == pytest.approx(34.11**2 / 110.0)


def test_engine_only(knobs, mix, settings):
    """Reference problem: the engine alone on the A320 wing (prototype 3 300.88 kg, BPR 10.99)."""
    start = time.perf_counter()
    points = question3.optimise_q3(
        knobs, mix, settings, question3.ENGINE_VARIABLES, reference_dir=REFERENCE_DIR, balance=False
    )
    best = question3.best_q3(points)
    problem = question3.question3_problem(
        knobs, mix, settings, question3.ENGINE_VARIABLES, reference_dir=REFERENCE_DIR, balance=False
    )
    at_neo = _violations(problem, solve_aircraft(problem).values)
    print(
        f"\nengine only ({time.perf_counter() - start:.0f} s): {best.weighted_trip_fuel_kg!r} kg, "
        f"design {dict(best.design)}, active {best.active}, kkt {best.kkt_residual}, "
        f"{best.message}\nrows violated at the neo: {at_neo}"
    )
    assert len(points) == 1
    assert best.converged
    assert best.kkt_residual <= 1e-6
    assert best.weighted_trip_fuel_kg == pytest.approx(3300.88, rel=5e-4)
    assert best.design["bpr"] == pytest.approx(10.99, abs=0.05)
    final = _violations(problem, {**best.outputs, **_vectors(best.outputs)})
    assert all(abs(amount) <= 1e-6 * max(1.0, abs(amount)) for amount in final.values()), final


def _vectors(outputs):
    """Rebuild the per-mission vectors of a Q3Point's flat outputs."""
    vectors = {}
    for label, value in outputs.items():
        if "[" in label:
            vectors.setdefault(label.split("[", 1)[0], []).append(value)
    return vectors


@pytest.mark.slow
def test_full_optimum(knobs, mix, settings):
    """Wing and engine together, one start at the neo (prototype 3 260.57 kg, 2.11-question3.md)."""
    start = time.perf_counter()
    points = question3.optimise_q3(knobs, mix, settings, reference_dir=REFERENCE_DIR, balance=False)
    best = question3.best_q3(points)
    design = best.design
    print(
        f"\nfull ({time.perf_counter() - start:.0f} s): {best.weighted_trip_fuel_kg!r} kg, "
        f"design {dict(design)}, active {best.active}, kkt {best.kkt_residual}, {best.message}"
    )
    assert best.converged
    assert best.kkt_residual <= 1e-6
    assert best.weighted_trip_fuel_kg == pytest.approx(3260.57, rel=5e-4)
    assert design["bpr"] == pytest.approx(10.74, abs=0.1)
    assert design["wing_area_m2"] == pytest.approx(123.7, abs=0.5)
    assert math.degrees(design["sweep_c4_rad"]) == pytest.approx(25.9, abs=0.5)
    assert design["thickness_mean"] == pytest.approx(0.109, abs=1e-9)
    assert set(best.active) >= {
        "takeoff_field_length_m:upper",
        "thrust_ceiling_ratio_requirement:lower",
        "span_total_m:upper",
        "block_time_s:upper",
        "landing_field_length_m:upper",
        "thickness_mean:lb",
    }


class _Run:
    """Stand-in for an OptResult: what ``solve_starts`` reads and ``_point`` is faked to read."""

    def __init__(self, fuel_kg, converged, altitude_m=10_800.0):
        self.fuel_kg, self.converged = fuel_kg, converged
        self.x = {"altitude_cruise_m": altitude_m}


def _fake_driver(monkeypatch, first, others, answer=None):
    """Make ``solve_starts`` run a fake driver: ``first``, then ``others`` from multistart.

    Returns the calls to multistart and the starts given to ``tropopause_optimum``, which
    answers ``answer``.
    """
    calls, judged = [], []
    monkeypatch.setattr(question3, "GaussSeidel", lambda *args, **kw: None)

    class Driver:
        def __init__(self, *args):
            pass

        def run(self):
            return first

    def fake_multistart(driver, n, seed):
        calls.append((n, seed))
        return list(others[:n])

    def fake_tropopause(problem, start, fd_step=None):
        judged.append(start["altitude_cruise_m"])
        return answer

    monkeypatch.setattr(question3, "MDF", Driver)
    monkeypatch.setattr(question3, "multistart", fake_multistart)
    monkeypatch.setattr(question3, "tropopause_optimum", fake_tropopause)
    monkeypatch.setattr(
        question3,
        "_point",
        lambda run, problem: question3.Q3Point({}, run.fuel_kg, run.converged, 0.0, (), {}, ""),
    )
    return calls, judged


def _fuels(points):
    return [(point.weighted_trip_fuel_kg, point.converged) for point in points]


def test_solve_starts(monkeypatch):
    """Retry, tropopause, away from it and none converged, with a fake driver."""
    with pytest.raises(ValueError, match="n_starts"):
        question3.solve_starts("problem", n_starts=0)
    # Retry: a converged first run is kept alone; an unconverged one gets retry_starts starts.
    calls, judged = _fake_driver(monkeypatch, _Run(3300.0, True), [_Run(3200.0, True)] * 2)
    assert _fuels(question3.solve_starts("problem", retry_starts=3)) == [(3300.0, True)]
    assert calls == [] and judged == []
    others = [_Run(3290.0, False), _Run(3250.0, True)]
    calls, _ = _fake_driver(monkeypatch, _Run(3300.0, False), others)
    points = question3.solve_starts("problem", seed=7, retry_starts=3)
    assert calls == [(2, 7)]
    assert _fuels(points) == [(3300.0, False), (3290.0, False), (3250.0, True)]
    # Without retry_starts an unconverged first run stays alone; n_starts above it wins.
    calls, _ = _fake_driver(monkeypatch, _Run(3300.0, False), others)
    assert _fuels(question3.solve_starts("problem")) == [(3300.0, False)]
    assert calls == []
    calls, _ = _fake_driver(monkeypatch, _Run(3300.0, False), [_Run(3280.0, True)] * 4)
    assert len(question3.solve_starts("problem", n_starts=5, retry_starts=3)) == 5
    assert calls == [(4, 0)]
    # Tropopause: the first unconverged run within 1 m is judged, its result appended.
    stuck = [_Run(3237.1, False, 10_999.2), _Run(3237.0, False, 10_999.999)]
    calls, judged = _fake_driver(
        monkeypatch, _Run(3237.2, False, 10_998.0), stuck, _Run(3237.1, True, 11_000.0)
    )
    points = question3.solve_starts("problem", retry_starts=3)
    assert judged == [10_999.2]
    assert _fuels(points)[-1] == (3237.1, True) and len(points) == 4
    # The two sides do not settle it: nothing appended, every point unconverged.
    _, judged = _fake_driver(monkeypatch, _Run(3237.2, False, 10_999.99), [], None)
    points = question3.solve_starts("problem")
    assert judged == [10_999.99] and _fuels(points) == [(3237.2, False)]
    # Away from the tropopause (1.5 m below, or above), or converged at it: not judged.
    for altitude_m in (10_998.5, 11_001.5):
        _, judged = _fake_driver(monkeypatch, _Run(3300.0, False, altitude_m), [], _Run(1.0, True))
        assert _fuels(question3.solve_starts("problem")) == [(3300.0, False)]
        assert judged == []
    _, judged = _fake_driver(monkeypatch, _Run(3300.0, True, 11_000.0), [], _Run(1.0, True))
    assert _fuels(question3.solve_starts("problem")) == [(3300.0, True)]
    assert judged == []
    # optimise_q3 refuses a set with no converged point, as before.
    monkeypatch.setattr(question3, "question3_problem", lambda *args: "problem")
    _fake_driver(monkeypatch, _Run(3300.0, False), [_Run(3200.0, False)] * 2)
    with pytest.raises(ValueError, match="no start of 3 converged"):
        question3.optimise_q3(None, None, None, retry_starts=3)


@pytest.fixture(scope="module")
def lhs_01(settings):
    """Return the settings of ``lhs_01`` of the margin study (studies/q3_margin/study.yaml)."""
    import yaml

    from mdo.aircraft.question3_margin import margin_cases

    text = (REPO_DIR / "studies" / "q3_margin" / "study.yaml").read_text(encoding="utf-8")
    study = yaml.safe_load(text)
    cases = margin_cases(settings, int(study["n_combined"]), int(study["seed"]))
    return {case.name: case.settings for case in cases}["lhs_01"]


@pytest.mark.slow
def test_optimise_q3_at_the_tropopause(knobs, mix, settings, lhs_01):
    """lhs_01's full optimum converges at the tropopause; one start equals a plain MDF run."""
    best = question3.best_q3(
        question3.optimise_q3(knobs, mix, lhs_01, retry_starts=3, reference_dir=REFERENCE_DIR)
    )
    print(
        f"\nlhs_01: {best.weighted_trip_fuel_kg!r} kg, altitude "
        f"{best.design['altitude_cruise_m']!r} m, kkt {best.kkt_residual}, active {best.active}"
    )
    # Converged within 1 m of 11 000 m, by the two-sided rule or by an ordinary start.
    assert best.converged and best.kkt_residual <= 1e-6
    distance_m = abs(best.design["altitude_cruise_m"] - H_TROPOPAUSE_M)
    assert distance_m <= question3.NEAR_TROPOPAUSE_M
    # n_starts = 1 is the plain driver run from the neo.
    points = question3.optimise_q3(knobs, mix, settings, reference_dir=REFERENCE_DIR)
    problem = question3.question3_problem(knobs, mix, settings, reference_dir=REFERENCE_DIR)
    direct = MDF(
        problem,
        GaussSeidel(problem, tol=question3._MDA_TOL, max_iter=question3._MDA_MAX_ITER),
        DriverOptions(fd_step=None),
    ).run()
    print(f"\nnominal: {points[0].weighted_trip_fuel_kg!r} kg, direct {direct.objective!r} kg")
    assert len(points) == 1 and points[0].converged and direct.converged
    assert points[0].weighted_trip_fuel_kg == pytest.approx(direct.objective, rel=1e-9)


def test_new_arguments_refused(knobs, mix):
    """Each new option refuses the values it cannot take."""
    for bad in (0.0, -0.9, math.nan):
        with pytest.raises(ValueError, match="kappa"):
            AeroDiscipline("leap_1a26", REFERENCE_DIR, knobs.m_star, kappa=bad)
        with pytest.raises(ValueError, match="k_cl_max_landing"):
            AeroDiscipline("leap_1a26", REFERENCE_DIR, knobs.m_star, k_cl_max_landing=bad)
        with pytest.raises(ValueError, match="k_climb_thrust"):
            PerformanceDiscipline(knobs.k_takeoff, knobs.k_landing, k_climb_thrust=bad)
    with pytest.raises(ValueError, match="extra output"):
        question3.MissionSet(
            mix, knobs, (1.0, 1e6), REFERENCE_DIR, extra_outputs=("mzfw_kg", "mzfw_kg")
        )
    with pytest.raises(ValueError, match="anchored mode is the neo"):
        build_aircraft("ceo", "anchored", reference_dir=REFERENCE_DIR, knobs=knobs)
