"""Question 2 against the reference values of its design.

Reference numbers are those of the design-session prototype (18 Dec 2026, throw-away scripts on
``main`` at f33953d, ``docs/knowledge/spec/2.11-question2.md``), each with the tolerance the spec
gives; conversions and verdicts are checked against hand values.
"""

import dataclasses
import math
from pathlib import Path

import numpy
import pytest

from mdo.aircraft import question2
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.model import toc_thrust_n
from mdo.aircraft.question2 import (
    H_MIN_BASE_M,
    N_STARTS,
    Q2_CONSTRAINTS,
    REPORTED_OUTPUTS,
    SWEEP_BPRS,
    EnvelopeCheck,
    Q2Point,
    best_start,
    bpr_sweep,
    clearance_sweep,
    envelope_checks,
    fixed_thrust_sweep,
    gate_g4_failures,
    neo_clearance_m,
    neo_reference,
    optimise,
    point_from_result,
    question2_problem,
    resolve,
    takeoff_field_length_limit_m,
)
from mdo.core.result import OptResult

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
REFERENCE_DIR = CONFIG_DIR / "reference"
LEAP_TOC_N = toc_thrust_n("leap_1a26", REFERENCE_DIR)
CEILING = "thrust_ceiling_ratio:lower"
CLEARANCE = "nacelle_clearance_m:lower"
FD_STEP = 1e-6


@pytest.fixture(scope="module")
def knobs():
    calibration = CONFIG_DIR / "calibration"
    return load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml")


def test_takeoff_field_length_limit(knobs):
    """2 008.6 m: the modelled neo at 79 t (2.11-question2.md, *Constraints*; 1 decimal)."""
    assert takeoff_field_length_limit_m(knobs, REFERENCE_DIR) == pytest.approx(2008.6, abs=0.05)


def test_problem_structure(knobs):
    free = question2_problem(knobs, 0.52, reference_dir=REFERENCE_DIR)
    assert [dv.name for dv in free.design_variables] == ["bpr", "thrust_toc_n"]
    bpr, thrust = free.design_variables
    assert (bpr.lower, bpr.upper) == (5.7, 12.0)
    assert thrust.lower == pytest.approx(0.85 * LEAP_TOC_N, rel=1e-12)
    assert thrust.upper == pytest.approx(1.25 * LEAP_TOC_N, rel=1e-12)
    assert len(free.constraints) == len(Q2_CONSTRAINTS) == 9
    limits = {c.name: (c.lower, c.upper) for c in free.constraints}
    assert limits["nacelle_clearance_m"] == (0.52, None)
    assert limits["takeoff_field_length_m"][1] == pytest.approx(2008.6, abs=0.05)
    assert limits["thrust_ceiling_ratio"] == (1.0, None)
    assert (free.objective.name, free.objective.sense) == ("trip_fuel_kg", "min")
    # Lido JFK-DEN, A320-214 (spec *Data contracts*).
    assert free.parameters["design_range_m"] == pytest.approx(2_978_016.0, abs=1e-3)
    assert free.parameters["design_payload_kg"] == pytest.approx(16_031.31513291, abs=1e-6)

    fixed = question2_problem(knobs, math.nan, bpr=9.0, reference_dir=REFERENCE_DIR)
    assert [dv.name for dv in fixed.design_variables] == ["thrust_toc_n"]
    assert fixed.parameters["bpr"] == 9.0
    assert {c.name for c in fixed.constraints} == set(limits) - {"nacelle_clearance_m"}


def test_problem_errors(knobs):
    for h_min_m in (math.nan, math.inf, 0.0, -0.1):
        with pytest.raises(ValueError, match="h_min_m must be finite and positive"):
            question2_problem(knobs, h_min_m, reference_dir=REFERENCE_DIR)
    for bpr in (5.69, 12.01, math.nan):
        with pytest.raises(ValueError, match="bpr must be in"):
            question2_problem(knobs, bpr=bpr, reference_dir=REFERENCE_DIR)


def test_base_point_prototype(knobs):
    """Premise 1 of the spec: the base optimum of the prototype, from the LEAP point."""
    x0 = {"bpr": 11.0, "thrust_toc_n": LEAP_TOC_N}
    point = resolve(knobs, H_MIN_BASE_M, x0, FD_STEP, reference_dir=REFERENCE_DIR)
    print(f"\n{point}")
    assert point.converged
    assert point.bpr == pytest.approx(10.790, abs=0.01)
    assert point.thrust_toc_n / LEAP_TOC_N == pytest.approx(1.0078, abs=0.0005)
    assert point.trip_fuel_kg == pytest.approx(7380.35, abs=0.5)
    assert point.active == (CEILING,)
    # Prototype multiplier 0.0831 x 1.5e4 kg / 1.0: kg of trip fuel per unit of ceiling ratio.
    assert point.sensitivities == {CEILING: pytest.approx(1247.0, rel=0.01)}
    assert set(point.outputs) == set(REPORTED_OUTPUTS)
    # 2.4-geometry.md by hand: axis 0.465 + 2.60 / 2 m (Airbus AC), nacelle 2.60 m on a 78-in fan.
    nacelle_m = 2.60 / (78.0 * 0.0254) * point.outputs["fan_diameter_m"]
    clearance_m = 0.465 + 2.60 / 2.0 - nacelle_m / 2.0
    assert point.outputs["nacelle_clearance_m"] == pytest.approx(clearance_m, abs=5e-4)


def _result(active, multipliers):
    """Return a driver result with the given optimality report and dummy numbers."""
    return OptResult(
        formulation="MDF",
        x={"bpr": 5.7, "thrust_toc_n": 2.0e4},
        objective=7000.0,
        outputs=dict.fromkeys(REPORTED_OUTPUTS, 1.0),
        g=numpy.zeros(0),
        h=numpy.zeros(0),
        active=active,
        multipliers=multipliers,
        kkt_residual=0.0 if multipliers else math.inf,
        converged=bool(multipliers),
        message="",
        n_evaluations={},
        n_mda_iterations=0,
        wall_time_s=0.0,
        fd_step=FD_STEP,
    )


def test_sensitivity_conversion(knobs):
    """Hand values with ref_f 1.5e4 kg: sign by side, divided by the ref of the row or variable."""
    problem = question2_problem(knobs, reference_dir=REFERENCE_DIR)
    multipliers = {
        CLEARANCE: 0.05,
        "takeoff_field_length_m:upper": 0.1,
        "bpr:lb": 0.02,
        "thrust_toc_n:ub": 0.2,
    }
    result = _result(tuple(multipliers), multipliers | {CEILING: 0.0})
    point = point_from_result(result, problem, 0.457)
    assert point.sensitivities == pytest.approx(
        {
            CLEARANCE: 1500.0,  # 0.05 x 1.5e4 / 0.5 m
            "takeoff_field_length_m:upper": -0.75,  # 0.1 x 1.5e4 / 2000 m
            "bpr:lb": 30.0,  # 0.02 x 1.5e4 / 10
            "thrust_toc_n:ub": -0.12,  # 0.2 x 1.5e4 / 2.5e4 N
        },
        rel=1e-12,
    )
    failed = point_from_result(_result((CLEARANCE,), {}), problem, 0.457)
    assert failed.sensitivities == {}
    assert failed.active == (CLEARANCE,)
    assert not failed.converged


@pytest.fixture(scope="module")
def base(knobs):
    """Multistart of the base problem, shared by the module."""
    return optimise(knobs, reference_dir=REFERENCE_DIR)


def test_multistart_base(base):
    """Ten starts converge to the prototype optimum (premise 1), whatever the start."""
    assert len(base.starts) == N_STARTS == 10
    assert base.h_min_m == H_MIN_BASE_M
    assert 1e-7 <= base.fd_step <= 1e-4  # plateau seen in the design session
    for i, start in enumerate(base.starts):
        print(f"start {i}: {start.bpr:.6f} {start.trip_fuel_kg:.6f} {start.kkt_residual:.1e}")
        assert start.converged, i
        assert start.active == (CEILING,), i
        assert start.trip_fuel_kg == pytest.approx(7380.35, abs=0.5), i
        assert start.bpr == pytest.approx(10.790, abs=0.01), i
    assert base.best in base.starts
    assert base.best is best_start(base.starts)


def test_best_start_tie_break(base):
    """Starts tied in fuel (1e-9) are one optimum: the smallest KKT residual is kept.

    Not the lowest last digit of fuel, so the reported multipliers do not depend on the platform.
    """
    point = base.best
    noisy = dataclasses.replace(point, trip_fuel_kg=7000.0, kkt_residual=5e-7)
    clean = dataclasses.replace(point, trip_fuel_kg=7000.0 * (1 + 5e-10), kkt_residual=1e-9)
    worse = dataclasses.replace(point, trip_fuel_kg=7000.0 * (1 + 1e-6), kkt_residual=1e-12)
    assert best_start([noisy, clean, worse]) is clean  # tie: residual decides
    assert best_start([worse, noisy]) is noisy  # a real fuel difference still decides
    twin = dataclasses.replace(clean)
    assert best_start([clean, twin]) is clean  # equal residuals: the first
    with pytest.raises(ValueError, match="at least one"):
        best_start([])


def test_neo_reference(knobs, base):
    """Both neo points of the prototype (2.11-question2.md, table; spec P2)."""
    neo = neo_reference(knobs, base.fd_step, reference_dir=REFERENCE_DIR)
    assert neo.as_built.bpr == neo.required.bpr == 11.0
    assert neo.as_built.thrust_toc_n == LEAP_TOC_N
    assert neo.as_built.trip_fuel_kg == pytest.approx(7370.05, abs=0.5)
    assert neo.as_built.outputs["thrust_ceiling_ratio"] == pytest.approx(0.9916, abs=0.0005)
    assert math.isnan(neo.as_built.h_min_m)
    assert math.isnan(neo.as_built.kkt_residual)
    assert (neo.as_built.active, neo.as_built.sensitivities) == ((), {})
    assert neo.required.converged
    assert neo.required.h_min_m == H_MIN_BASE_M
    assert neo.required.trip_fuel_kg == pytest.approx(7380.68, abs=0.5)
    assert neo.required.thrust_toc_n / LEAP_TOC_N == pytest.approx(1.0099, abs=0.0005)
    assert neo.required.active == (CEILING,)


def _check(h_min_m, relative_error=0.0003):
    return EnvelopeCheck(h_min_m, 1700.0 * (1.0 + relative_error), 1700.0, relative_error)


def test_gate_negative_controls(base):
    """Every failure name of gate G4 fires on its altered input, and only that one."""
    checks = [_check(0.52), _check(0.53), _check(0.54)]
    assert gate_g4_failures(base, checks) == []

    def altered(i, **changes):
        starts = list(base.starts)
        starts[i] = dataclasses.replace(starts[i], **changes)
        return dataclasses.replace(base, starts=tuple(starts))

    differ = "Optimization terminated successfully; multipliers differ from SLSQP by 1.000e-02"
    start = base.starts[3]
    best = base.best
    low_fpr, high_fpr = (
        dataclasses.replace(best, outputs={**best.outputs, "fpr_cruise": fpr})
        for fpr in (1.40, 1.70)
    )
    cases = [
        (altered(2, converged=False), checks, "start_2_not_converged"),
        (altered(9, message=differ), checks, "start_9_multipliers_differ"),
        (dataclasses.replace(base, starts=base.starts[:9]), checks, "starts_missing"),
        (altered(3, trip_fuel_kg=1.01 * start.trip_fuel_kg), checks, "objective_spread"),
        (altered(3, bpr=start.bpr + 0.02), checks, "bpr_spread"),
        (base, [checks[0], _check(0.53, 0.02), checks[2]], "envelope_0.53"),
        (base, [checks[0], _check(0.53, -0.02), checks[2]], "envelope_0.53"),
        (base, [checks[0], _check(0.53, math.nan), checks[2]], "envelope_0.53"),
        (base, checks[:2], "envelope_points"),
        (dataclasses.replace(base, best=high_fpr), checks, "fpr_oracle"),
        (dataclasses.replace(base, best=low_fpr), checks, "fpr_oracle"),
    ]
    for run, run_checks, name in cases:
        assert gate_g4_failures(run, run_checks) == [name]
    # Several failures at once keep the documented order.
    worst = dataclasses.replace(altered(0, converged=False, message=differ), best=high_fpr)
    assert gate_g4_failures(worst, []) == [
        "start_0_not_converged",
        "start_0_multipliers_differ",
        "envelope_points",
        "fpr_oracle",
    ]


TOFL = "takeoff_field_length_m:upper"


@pytest.fixture(scope="module")
def sweep(knobs, base):
    """Return the clearance sweep of the study, shared by the module."""
    return clearance_sweep(knobs, base, reference_dir=REFERENCE_DIR)


def test_clearance_sweep_prototype(base, sweep):
    """Prototype table of 2.11-question2.md, and the limit case of an inactive clearance."""
    assert [point.h_min_m for point in sweep] == [round(0.44 + 0.01 * i, 2) for i in range(13)]
    for point in sweep:
        print(
            f"{point.h_min_m:.2f} {point.bpr:.4f} {point.thrust_toc_n / LEAP_TOC_N:.4f} "
            f"{point.trip_fuel_kg:.3f} {point.kkt_residual:.1e} {point.active} "
            f"{point.sensitivities.get(CLEARANCE)}"
        )
        assert point.converged
        # Premise 2 (active from 0.51 m, inactive up to 0.50 m) is report-only.
        print("  premise 2:", (CLEARANCE in point.active) == (point.h_min_m > 0.505))
        if CLEARANCE not in point.active:
            assert point.trip_fuel_kg == pytest.approx(base.best.trip_fuel_kg, rel=1e-6)
    by_limit = {point.h_min_m: point for point in sweep}
    at_52, at_56 = by_limit[0.52], by_limit[0.56]
    assert at_52.bpr == pytest.approx(10.192, abs=0.01)
    assert at_52.trip_fuel_kg == pytest.approx(7405.39, abs=0.5)
    assert set(at_52.active) == {TOFL, CLEARANCE}
    assert at_52.sensitivities[CLEARANCE] == pytest.approx(1659.0, abs=10.0)
    assert at_56.bpr == pytest.approx(8.895, abs=0.01)
    assert at_56.trip_fuel_kg == pytest.approx(7481.66, abs=0.5)
    assert at_56.sensitivities[CLEARANCE] == pytest.approx(2163.0, abs=10.0)


def test_envelope_checks(base, sweep):
    """Envelope theorem on the real sweep (1 %, at least 3 points), and gate G4 met."""
    checks = envelope_checks(sweep)
    for check in checks:
        print(check)
        assert abs(check.relative_error) <= 0.01
    assert len(checks) >= 3
    assert gate_g4_failures(base, checks) == []


def _synthetic_sweep(limits_m, active=(TOFL, CLEARANCE)):
    """Optima of f*(h) = 7000 + 1000 h + 5000 h**2 kg: slope 1000 + 10000 h kg/m."""
    return [
        Q2Point(
            h_min_m=h,
            bpr=10.0,
            thrust_toc_n=2.2e4,
            trip_fuel_kg=7000.0 + 1000.0 * h + 5000.0 * h**2,
            converged=True,
            kkt_residual=0.0,
            active=active,
            sensitivities={CLEARANCE: 1000.0 + 10000.0 * h},
            outputs={},
            message="",
        )
        for h in limits_m
    ]


def test_envelope_negative_control():
    """The central difference of a parabola is exact; altered sweeps are refused or fail."""
    limits_m = (0.50, 0.51, 0.52, 0.53, 0.54)
    points = _synthetic_sweep(limits_m)
    checks = envelope_checks(points[::-1])  # any order
    assert [check.h_min_m for check in checks] == [0.51, 0.52, 0.53]
    assert checks[1].multiplier_kg_per_m == pytest.approx(6200.0, rel=1e-12)
    assert checks[1].difference_kg_per_m == pytest.approx(6200.0, rel=1e-9)  # round-off of f
    assert all(abs(check.relative_error) < 1e-9 for check in checks)

    # One neighbour with another active set: the points beside it and itself are not checked.
    changed = list(points)
    changed[1] = dataclasses.replace(points[1], active=(CLEARANCE,))
    assert [check.h_min_m for check in envelope_checks(changed)] == [0.53]
    # Clearance inactive everywhere, or neighbours 0.02 m away: nothing to check.
    assert envelope_checks(_synthetic_sweep(limits_m, active=(CEILING,))) == ()
    assert envelope_checks(points[::2]) == ()
    # A multiplier 2 % off is seen; a point without multipliers gives nan.
    wrong = list(points)
    wrong[2] = dataclasses.replace(points[2], sensitivities={CLEARANCE: 1.02 * 6200.0})
    assert envelope_checks(wrong)[1].relative_error == pytest.approx(0.02, rel=1e-6)
    wrong[2] = dataclasses.replace(points[2], sensitivities={})
    assert math.isnan(envelope_checks(wrong)[1].relative_error)


def test_bpr_sweeps(knobs, base, monkeypatch):
    """The grid minimum is beside the optimum, and the LEAP thrust at BPR 11 is the neo."""
    assert (len(SWEEP_BPRS), SWEEP_BPRS[0], SWEEP_BPRS[-1]) == (22, 5.7, 12.0)
    # Both ends and the grid around the optimum; the whole grid is in test_q2_run.py.
    bprs = (SWEEP_BPRS[0], *(b for b in SWEEP_BPRS if 10.0 < b < 11.5), SWEEP_BPRS[-1])
    rubber = bpr_sweep(knobs, base.fd_step, bprs, reference_dir=REFERENCE_DIR)
    assert tuple(point.bpr for point in rubber) == bprs
    for point in rubber:
        print(
            f"{point.bpr:.1f} {point.thrust_toc_n / LEAP_TOC_N:.4f} {point.trip_fuel_kg:.2f} "
            f"{point.converged} {point.kkt_residual:.1e} {point.active} {point.message}"
        )
    converged = [point for point in rubber if point.converged]
    lowest = min(converged, key=lambda point: point.trip_fuel_kg)
    assert abs(lowest.bpr - base.best.bpr) <= 0.3  # one grid step
    # The optimum with the BPR free is no worse than any grid point (clearance inactive there).
    assert base.best.trip_fuel_kg <= lowest.trip_fuel_kg * (1.0 + 1e-9)
    assert all(math.isnan(point.h_min_m) and CLEARANCE not in point.active for point in rubber)

    neo = neo_reference(knobs, base.fd_step, reference_dir=REFERENCE_DIR).as_built
    (at_11,) = fixed_thrust_sweep(knobs, bprs=(11.0,), reference_dir=REFERENCE_DIR)
    assert at_11.trip_fuel_kg == pytest.approx(neo.trip_fuel_kg, rel=1e-6)
    low, high = fixed_thrust_sweep(knobs, bprs=(8.0, 12.0), reference_dir=REFERENCE_DIR)
    assert low.thrust_toc_n == high.thrust_toc_n == LEAP_TOC_N
    # Cycle physics (TUM Flight Propulsion): more bypass, larger fan and lower TSFC at the same
    # thrust.
    assert high.outputs["fan_diameter_m"] > low.outputs["fan_diameter_m"]
    assert high.outputs["tsfc_cruise_kg_ns"] < low.outputs["tsfc_cruise_kg_ns"]

    # A MDA that cannot converge is recorded, and the sweep goes on.
    monkeypatch.setattr(question2, "_MDA_MAX_ITER", 1)
    for failed in (
        *bpr_sweep(knobs, base.fd_step, (9.0, 10.0), reference_dir=REFERENCE_DIR),
        *fixed_thrust_sweep(knobs, (9.0, 10.0), reference_dir=REFERENCE_DIR),
    ):
        assert failed.bpr in (9.0, 10.0)
        assert not failed.converged
        assert math.isnan(failed.trip_fuel_kg)
        assert math.isnan(failed.thrust_toc_n)
        assert all(math.isnan(value) for value in failed.outputs.values())
        assert (failed.active, failed.sensitivities) == ((), {})
        assert "converge" in failed.message


def test_envelope_needs_converged_points(base):
    """Review R1: a sweep point that did not converge supports no check, so the gate fails."""
    points = _synthetic_sweep((0.50, 0.51, 0.52, 0.53, 0.54))
    assert gate_g4_failures(base, envelope_checks(points)) == []
    one_failed = list(points)
    one_failed[1] = dataclasses.replace(points[1], converged=False)  # itself and its neighbours
    checks = envelope_checks(one_failed)
    assert [check.h_min_m for check in checks] == [0.53]
    assert gate_g4_failures(base, checks) == ["envelope_points"]
    all_failed = [dataclasses.replace(point, converged=False) for point in points]
    assert envelope_checks(all_failed) == ()


@pytest.mark.parametrize("i", [0, 5, 9])
def test_gate_nan_in_any_start(base, i):
    """Review R2: a nan fails both spreads whatever the start that has it."""
    starts = list(base.starts)
    starts[i] = dataclasses.replace(starts[i], trip_fuel_kg=math.nan, bpr=math.nan)
    run = dataclasses.replace(base, starts=tuple(starts))
    checks = [_check(0.52), _check(0.53), _check(0.54)]
    assert gate_g4_failures(run, checks) == ["objective_spread", "bpr_spread"]


def test_neo_clearance():
    """Review R5: 0.465 m, the middle of the 0.46-0.47 m of Airbus AC §2-3-0 at MRW."""
    assert neo_clearance_m(REFERENCE_DIR) == pytest.approx(0.465, abs=1e-12)
