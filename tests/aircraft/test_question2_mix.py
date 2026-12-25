"""Question 2 on the stage-length mix against the reference values of its design.

The oracle is the committed optimum of JFK-DEN (``results/q2_bpr/optimum.json``): a mix of the
single mission JFK-DEN is the same problem, built and solved along another path.
"""

import json
import math
from pathlib import Path

import numpy
import pytest

from mdo.aircraft import mission_set, question2_mix
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import SHARED_OUTPUTS, MissionMix, MixMission, load_mission_mix
from mdo.aircraft.model import build_aircraft, solve_aircraft, toc_thrust_n
from mdo.aircraft.question1 import decomposition_mission
from mdo.aircraft.question2 import CLEARANCE_LABEL, H_MIN_BASE_M
from mdo.aircraft.question2_mix import (
    MIX_BPR_BOUNDS,
    REQUIREMENT_LABEL,
    SWEEP_BPRS_MIX,
    bpr_sweep_mix,
    mix_point_from_result,
    mix_problem,
    neo_reference_mix,
    optimise_mix,
    resolve_mix,
)
from mdo.core.errors import MDANotConverged
from mdo.core.result import OptResult

REPO_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_DIR / "config"
REFERENCE_DIR = CONFIG_DIR / "reference"
LEAP_TOC_N = toc_thrust_n("leap_1a26", REFERENCE_DIR)
FD_STEP = 1e-5  # the step the step study chose


@pytest.fixture(scope="module")
def knobs():
    calibration = CONFIG_DIR / "calibration"
    return load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml")


@pytest.fixture(scope="module")
def mix():
    return load_mission_mix(REFERENCE_DIR)


@pytest.fixture(scope="module")
def single(mix):
    """Return the one-mission mix: JFK-DEN as objective and as requirement."""
    route = decomposition_mission(REFERENCE_DIR)
    return MissionMix(
        missions=(MixMission("JFK-DEN", route.range_m, route.payload_kg, 1.0),),
        requirement_payload_kg=route.payload_kg,
        requirement_range_m=route.range_m,
        design_payload_kg=mix.design_payload_kg,
        design_range_m=mix.design_range_m,
    )


def test_single_mission_reproduces_q2(knobs, single):
    """Independent oracle: the committed optimum of JFK-DEN, 7 380.35192 kg at BPR 10.790117."""
    path = REPO_DIR / "results" / "q2_bpr" / "optimum.json"
    best = json.loads(path.read_text(encoding="utf-8"))["best"]
    assert best["bpr"] == pytest.approx(10.790117081998423, abs=1e-6)
    x0 = {name: best[name] for name in ("bpr", "thrust_toc_n")}
    point = resolve_mix(knobs, single, H_MIN_BASE_M, x0, FD_STEP, reference_dir=REFERENCE_DIR)
    print(f"\n{point}")
    assert point.converged
    assert point.bpr == pytest.approx(10.790117081998423, abs=1e-3)
    assert point.trip_fuel_kg == pytest.approx(7380.35192411852, rel=1e-6)
    assert point.active == (REQUIREMENT_LABEL,)
    # The same limit has the same value along both paths, whatever the objective ref (1.5e4, 5e3).
    ceiling_kg = best["sensitivities"]["thrust_ceiling_ratio:lower"]
    assert point.sensitivities == {REQUIREMENT_LABEL: pytest.approx(ceiling_kg, rel=1e-4)}
    for name in SHARED_OUTPUTS:
        assert point.outputs[name] == pytest.approx(best["outputs"][name], rel=1e-5), name


def test_single_ceiling_row(knobs, mix):
    """The ceiling has one row, the requirement; every other mission limit one row per mission."""
    problem = mix_problem(knobs, mix, 0.52, reference_dir=REFERENCE_DIR)
    per_mission = [
        f"{name}_missions[{i}]:{side}"
        for name, side in (
            ("buffet_margin_ratio", "lower"),
            ("fuel_volume_ratio", "upper"),
            ("landing_weight_ratio", "upper"),
        )
        for i in range(5)
    ]
    assert problem.row_labels() == (
        (
            "gradient_second_segment:lower",
            "gradient_approach_climb:lower",
            "gradient_landing_climb:lower",
            "takeoff_field_length_m:upper",
            CLEARANCE_LABEL,
            REQUIREMENT_LABEL,
            *per_mission,
            "design_range_tow_ratio:upper",
        ),
        (),
    )
    limits = {c.name: (c.lower, c.upper, c.ref) for c in problem.constraints}
    assert limits["nacelle_clearance_m"] == (0.52, None, 0.5)
    assert limits["takeoff_field_length_m"][1] == pytest.approx(2008.6, abs=0.05)
    assert limits["thrust_ceiling_ratio_requirement"] == (1.0, None, 1.0)
    assert limits["design_range_tow_ratio"] == (None, 1.0, 1.0)
    objective = problem.objective
    assert (objective.name, objective.sense, objective.ref) == ("weighted_trip_fuel_kg", "min", 5e3)


def test_fixed_bpr_problem(knobs, mix):
    """A given BPR is a parameter: thrust alone is free and the clearance is not a limit."""
    fixed = mix_problem(knobs, mix, math.nan, bpr=9.0, reference_dir=REFERENCE_DIR)
    assert [dv.name for dv in fixed.design_variables] == ["thrust_toc_n"]
    assert fixed.parameters == {"bpr": 9.0}
    free = mix_problem(knobs, mix, reference_dir=REFERENCE_DIR)
    names = [c.name for c in free.constraints if c.name != "nacelle_clearance_m"]
    assert [c.name for c in fixed.constraints] == names


def test_bpr_bounds_validity(knobs, mix):
    """BPR up to 15, where the model fan has FPR 1.40 (Guynn et al. 2013, p. 7)."""
    bpr, thrust = mix_problem(knobs, mix, reference_dir=REFERENCE_DIR).design_variables
    assert (bpr.name, bpr.lower, bpr.upper, bpr.initial, bpr.ref) == ("bpr", 5.7, 15.0, 11.0, None)
    assert (bpr.lower, bpr.upper) == MIX_BPR_BOUNDS
    expected_n = [0.85 * LEAP_TOC_N, 1.25 * LEAP_TOC_N, LEAP_TOC_N]
    assert [thrust.lower, thrust.upper, thrust.initial] == pytest.approx(expected_n, rel=1e-12)
    assert thrust.ref is None
    problem = mix_problem(knobs, mix, bpr=15.0, reference_dir=REFERENCE_DIR)
    values = solve_aircraft(problem, {"thrust_toc_n": LEAP_TOC_N}).values
    assert values["fpr_cruise"] == pytest.approx(1.40, abs=0.005)


def _result(problem, multipliers):
    """Return a driver result with the given multipliers, all active, and dummy numbers."""
    outputs = {v.name: numpy.ones(v.shape) for v in problem.disciplines[0].outputs}
    outputs["trip_fuel_kg_missions"] = numpy.arange(5.0)
    return OptResult(
        formulation="MDF",
        x={"bpr": 15.0, "thrust_toc_n": 2.0e4},
        objective=3300.0,
        outputs=outputs,
        g=numpy.zeros(0),
        h=numpy.zeros(0),
        active=tuple(multipliers),
        multipliers=multipliers,
        kkt_residual=0.0,
        converged=True,
        message="",
        n_evaluations={},
        n_mda_iterations=0,
        wall_time_s=0.0,
        fd_step=FD_STEP,
    )


def test_element_label_sensitivity(knobs, mix):
    """Hand values with ref_f 5e3 kg: an element label finds the ref of its vector constraint."""
    problem = mix_problem(knobs, mix, reference_dir=REFERENCE_DIR)
    multipliers = {
        "buffet_margin_ratio_missions[4]:lower": 0.02,
        "landing_weight_ratio_missions[0]:upper": 0.03,
        CLEARANCE_LABEL: 0.05,
        "takeoff_field_length_m:upper": 0.1,
        "bpr:ub": 0.02,
    }
    point = mix_point_from_result(_result(problem, multipliers), problem, 0.457)
    assert point.sensitivities == pytest.approx(
        {
            "buffet_margin_ratio_missions[4]:lower": 100.0,  # 0.02 x 5e3 / 1
            "landing_weight_ratio_missions[0]:upper": -150.0,  # 0.03 x 5e3 / 1
            CLEARANCE_LABEL: 500.0,  # 0.05 x 5e3 / 0.5 m
            "takeoff_field_length_m:upper": -0.25,  # 0.1 x 5e3 / 2000 m
            "bpr:ub": -10.0,  # 0.02 x 5e3 / 10
        },
        rel=1e-12,
    )
    assert point.trip_fuel_kg == 3300.0
    # Every output is kept, the vectors element by element.
    assert len(point.outputs) == 3 + 14 + 7 * 5
    assert [point.outputs[f"trip_fuel_kg_missions[{i}]"] for i in range(5)] == [0, 1, 2, 3, 4]


def test_bad_arguments_raise(knobs, mix):
    for h_min_m in (math.nan, math.inf, 0.0, -0.1):
        with pytest.raises(ValueError, match="h_min_m must be finite and positive"):
            mix_problem(knobs, mix, h_min_m, reference_dir=REFERENCE_DIR)
    for bpr in (5.69, 15.01, math.nan):
        with pytest.raises(ValueError, match="bpr must be in"):
            mix_problem(knobs, mix, bpr=bpr, reference_dir=REFERENCE_DIR)


def test_no_converged_start_raises(knobs, single, monkeypatch):
    """Starts that all fail leave no best point."""
    monkeypatch.setattr(question2_mix, "multistart", lambda *_: [])
    with pytest.raises(ValueError, match="no start of 2 converged"):
        optimise_mix(knobs, single, n_starts=2, reference_dir=REFERENCE_DIR)


def test_neo_as_built_cross_path(knobs, mix):
    """The neo of the mix is the plain fixed aircraft averaged by hand; 3 305.326 kg (design)."""
    neo = neo_reference_mix(knobs, mix, FD_STEP, REFERENCE_DIR)
    weighted_kg = 0.0
    for mission in mix.missions:
        aircraft = build_aircraft(
            "neo",
            "fixed",
            "design",
            reference_dir=REFERENCE_DIR,
            knobs=knobs,
            design_payload_kg=mission.payload_kg,
            design_range_m=mission.range_m,
        )
        weighted_kg += mission.weight * solve_aircraft(aircraft).values["trip_fuel_kg"]
    assert neo.as_built.trip_fuel_kg == pytest.approx(weighted_kg, rel=1e-9)
    assert neo.as_built.trip_fuel_kg == pytest.approx(3305.326, rel=1e-6)
    assert (neo.as_built.bpr, neo.as_built.thrust_toc_n) == (11.0, LEAP_TOC_N)
    assert math.isnan(neo.as_built.h_min_m)
    assert (neo.as_built.active, neo.as_built.sensitivities) == ((), {})
    assert neo.required.converged
    assert (neo.required.bpr, neo.required.h_min_m) == (11.0, H_MIN_BASE_M)
    assert neo.required.outputs["thrust_ceiling_ratio_requirement"] >= 1.0 - 1e-6


def test_bpr_sweep_records_failures(knobs, single, monkeypatch):
    """The grid of the spec, and an MDA that cannot converge is a point, not an abort."""
    assert (len(SWEEP_BPRS_MIX), SWEEP_BPRS_MIX[0], SWEEP_BPRS_MIX[-1]) == (17, 9.0, 13.0)
    (good,) = bpr_sweep_mix(knobs, single, FD_STEP, (11.0,), REFERENCE_DIR)
    assert good.converged
    assert math.isnan(good.h_min_m)
    monkeypatch.setattr(question2_mix, "_MDA_MAX_ITER", 1)
    failed = bpr_sweep_mix(knobs, single, FD_STEP, (9.0, 10.0), REFERENCE_DIR)
    assert [point.bpr for point in failed] == [9.0, 10.0]
    for point in failed:
        assert not point.converged
        assert math.isnan(point.trip_fuel_kg)
        assert set(point.outputs) == set(good.outputs)
        assert all(math.isnan(value) for value in point.outputs.values())
        assert "converge" in point.message


def test_failure_inside_a_run_is_a_result(knobs, single, monkeypatch):
    """A mission whose MDA fails after the start point gives a failed point, not an exception.

    At ``x0`` itself the error comes out of ``resolve_mix``, as in question 2.
    """
    calls = []

    def solve(problem, x, tol, max_iter):
        calls.append(x)
        return solve_aircraft(problem, x, tol=tol, max_iter=1 if len(calls) > allowed else max_iter)

    monkeypatch.setattr(mission_set, "solve_aircraft", solve)
    x0 = {"bpr": 11.0, "thrust_toc_n": LEAP_TOC_N}
    allowed = 3  # the three aircraft of the one-mission mix at x0
    point = resolve_mix(knobs, single, H_MIN_BASE_M, x0, FD_STEP, reference_dir=REFERENCE_DIR)
    assert not point.converged
    assert point.message.startswith("MDANotConverged at")
    assert (point.bpr, point.kkt_residual) == (pytest.approx(11.0, rel=1e-12), math.inf)
    assert point.sensitivities == {}
    calls.clear()
    allowed = 0
    with pytest.raises(MDANotConverged):
        resolve_mix(knobs, single, H_MIN_BASE_M, x0, FD_STEP, reference_dir=REFERENCE_DIR)
