"""Coupled A320 model against step spec #29 *Validation*.

Reference values are hand values of the design session (17 Dec 2026) built from the reference
files, the #20 LEAP prediction (``tests/aircraft/propulsion/test_engine.py``) and the certificate
data of ``config/reference``; each tolerance is the one of *Validation* unless stated. The MDA
results of the uncalibrated model are printed (run with ``-s``), not asserted: the knobs are
provisional until #30.
"""

import collections
import math
from pathlib import Path

import pytest

from mdo.aircraft.constraints import CONSTRAINT_SPECS
from mdo.aircraft.mission import (
    MissionFractions,
    ReservesPolicy,
    hold_time_constant_s,
    max_lift_to_drag,
    mission_for_range,
    mission_range,
    range_parameter_m,
    reserve_ratio,
)
from mdo.aircraft.model import (
    AR_LOWER,
    DESIGN_VARIABLES,
    ENGINE_OF_VARIANT,
    DesignBox,
    GeometryDiscipline,
    ModelKnobs,
    build_aircraft,
    grid_levels,
    propulsion_group_weight_kg,
    solve_aircraft,
    toc_thrust_n,
)
from mdo.aircraft.weights import CertificateWeights, WingWeightReference
from mdo.common.data import load
from mdo.common.units import M_PER_IN, N_PER_LBF
from mdo.core.errors import MDANotConverged
from mdo.core.mda import n2_report

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "config" / "reference"
FIXED_POINT_TOL = 1e-7  # *Validation*: re-evaluated outputs; 10x the MDA tolerance 1e-8


def _identity():
    return load(REFERENCE_DIR / "a320_identity.yaml")


def _fixed_point_error(problem, values):
    """Largest change of any discipline output when re-evaluated at ``values``.

    Relative in the core's sense (``mdo.core.mda.MDA._residual``): ``|new - old| / max(|old|,
    ref)``, so an output near zero (``cd_wave``) is scaled by its declared ``ref``. A discipline
    whose inputs are not all in ``values`` (the state of an MDA stopped inside an earlier block)
    is skipped; the number of disciplines checked is returned with the error.
    """
    worst = 0.0
    checked = 0
    for discipline in problem.disciplines:
        if any(variable.name not in values for variable in discipline.inputs):
            continue
        checked += 1
        outputs = discipline.evaluate(values)
        for name, new in outputs.items():
            if name not in values:
                return math.inf, checked  # an output never written is not a fixed point
            old = float(values[name])
            scale = max(abs(old), problem.variables[name].ref)
            worst = max(worst, abs(float(new) - old) / scale)
    return worst, checked


def _feedback_names(problem, order):
    """Couplings produced by a discipline and consumed by one earlier in ``order``."""
    by_name = {d.name: d for d in problem.disciplines}
    position = {name: i for i, name in enumerate(order)}
    consumers: dict[str, list[str]] = {}
    for d in problem.disciplines:
        for variable in d.inputs:
            consumers.setdefault(variable.name, []).append(d.name)
    names = set()
    for producer in order:
        for variable in by_name[producer].outputs:
            for consumer in consumers.get(variable.name, []):
                if position[consumer] < position[producer]:
                    names.add(variable.name)
    return names


@pytest.mark.parametrize(
    ("variant", "fan_in", "clearance_m", "capacity_kg"),
    [("ceo", 68.3, 0.580, 19004.065), ("neo", 78.0, 0.465, 18624.125)],
)
def test_geometry_discipline_a320(variant, fan_in, clearance_m, capacity_kg):
    """A320 wing: span, nacelle clearance and fuel capacity.

    Span = sqrt(AR S); clearance of the real fan (#16, 3 digits); capacity = usable volume x
    785 kg/m**3 at the A320 wing (Torenbeek ratio 1 by construction, #26).
    """
    w = _identity().wing
    discipline = GeometryDiscipline(variant, REFERENCE_DIR)
    out = discipline.evaluate(
        {
            "wing_area_m2": w.area_m2,
            "aspect_ratio": w.aspect_ratio_nd,
            "sweep_c4_rad": w.sweep_c4_rad,
            "thickness_mean": w.thickness_mean_nd,
            "fan_diameter_m": fan_in * M_PER_IN,
        }
    )
    assert out["span_m"] == pytest.approx(math.sqrt(9.4 * 122.4), rel=1e-6)
    assert out["span_m"] == pytest.approx(33.919906, rel=1e-6)
    assert out["span_total_m"] == pytest.approx(35.809906, rel=1e-6)
    assert out["nacelle_clearance_m"] == pytest.approx(clearance_m, abs=5e-4)  # 3 digits
    assert out["fuel_capacity_kg"] == pytest.approx(capacity_kg, rel=1e-6)
    with pytest.raises(ValueError, match="variant must be one of"):
        GeometryDiscipline("a321neo", REFERENCE_DIR)


def test_toc_thrust():
    """CFM56: 5 630 lbf published (1e-9); LEAP: 4 930 +- 25 lbf, the #20 prediction."""
    assert toc_thrust_n("cfm56_5b4", REFERENCE_DIR) == pytest.approx(5630.0 * N_PER_LBF, rel=1e-9)
    assert toc_thrust_n("cfm56_5b4", REFERENCE_DIR) == pytest.approx(25043.49, abs=0.005)
    leap_lbf = toc_thrust_n("leap_1a26", REFERENCE_DIR) / N_PER_LBF
    print(f"\nLEAP-1A26 TOC thrust: {leap_lbf:.1f} lbf")
    assert leap_lbf == pytest.approx(4930.0, abs=25.0)
    assert ENGINE_OF_VARIANT == {"ceo": "cfm56_5b4", "neo": "leap_1a26"}
    with pytest.raises(ValueError, match="engine must be one of"):
        toc_thrust_n("cfm56_7b", REFERENCE_DIR)


def test_propulsion_group_weight():
    """2 (2 454.80 certificate engine + 189.80 nacelle + 264.46 pylon) = 5 818.11 +- 0.01 kg."""
    expected_kg = 2.0 * (2454.80 + 189.80 + 264.46)
    assert propulsion_group_weight_kg("cfm56_5b4", REFERENCE_DIR) == pytest.approx(
        expected_kg, abs=0.01
    )


def test_provisional_w_rest():
    """The provisional w_rest literal follows #20 and the reference files (0.01 kg).

    w_rest = chart-implied ceo OEW (MZFW - payload of A, 78 t sharklet chart) - reference wing -
    CFM56 propulsion group.
    """
    identity = _identity()
    ceo = load(REFERENCE_DIR / "a320ceo.yaml")
    chart = load(REFERENCE_DIR / "a320_airbus_ac.yaml").payload_range.ceo_sharklet.mtow_78000
    oew_kg = ceo.weights_max.mzfw_kg - chart.A.payload_kg
    assert oew_kg == pytest.approx(42950.0, abs=1e-6)
    wing_kg = WingWeightReference.from_reference(identity, ceo).wing_weight_kg
    expected_kg = oew_kg - wing_kg - propulsion_group_weight_kg("cfm56_5b4", REFERENCE_DIR)
    assert ModelKnobs().w_rest_kg == pytest.approx(expected_kg, abs=0.01)


def test_ceo_point_a_converges():
    """Fixed ceo at point A converges with Gauss-Seidel at tol 1e-8 (uncalibrated range printed)."""
    problem = build_aircraft("ceo", "fixed", "A", REFERENCE_DIR)
    assert problem.design_variables == ()
    assert set(problem.parameters) == {*DESIGN_VARIABLES, "thrust_toc_n"}
    result = solve_aircraft(problem)
    assert result.converged
    assert result.values["mtow_kg"] == 78000.0  # certificate weight, exact by construction
    airbus_nm = load(REFERENCE_DIR / "a320_airbus_ac.yaml").payload_range.ceo_sharklet
    airbus_nm = airbus_nm.mtow_78000.A.range_m / 1852.0
    range_nm = result.values["range_m"] / 1852.0
    print(
        f"\nceo A: {result.iterations} iterations, range {range_nm:.0f} NM "
        f"(Airbus {airbus_nm:.0f} NM, uncalibrated {range_nm / airbus_nm - 1:+.1%})"
    )


def test_fixed_point_property():
    """The converged state is a fixed point of every discipline (1e-7).

    Negative control: the state of a 1-iteration MDANotConverged fails the same check.
    """
    problem = build_aircraft("ceo", "fixed", "A", REFERENCE_DIR)
    result = solve_aircraft(problem)
    error, checked = _fixed_point_error(problem, result.values)
    assert checked == len(problem.disciplines)
    assert error <= FIXED_POINT_TOL
    with pytest.raises(MDANotConverged) as caught:
        solve_aircraft(problem, max_iter=1)
    assert not caught.value.result.converged
    error, checked = _fixed_point_error(problem, caught.value.result.values)
    assert checked >= 1
    assert error > FIXED_POINT_TOL


def test_fixed_mode_n2():
    """Fixed mode: 2 feedbacks after reordering, on mach_v2 and cl_cruise (spec *Traps*)."""
    problem = build_aircraft("ceo", "fixed", "A", REFERENCE_DIR)
    report = n2_report(problem)
    assert report.feedbacks_reordered == 2
    assert _feedback_names(problem, report.reordered) == {"mach_v2", "cl_cruise"}


def _design_mission():
    """Grid design mission: midpoint of A and B of the neo 79 t chart (17 205 kg, 2 933 NM)."""
    chart = load(REFERENCE_DIR / "a320_airbus_ac.yaml").payload_range.neo.mtow_79000
    return {
        "design_payload_kg": (chart.A.payload_kg + chart.B.payload_kg) / 2.0,
        "design_range_m": (chart.A.range_m + chart.B.range_m) / 2.0,
    }


def _build(variant, point, mode="fixed", **kwargs):
    mission = _design_mission() if point == "design" else {}
    return build_aircraft(variant, mode, point, REFERENCE_DIR, **mission, **kwargs)


def test_design_mission_values():
    """The midpoint is 17 205 kg and 2 933 NM = 5 431 916 m (spec *Data contracts*)."""
    mission = _design_mission()
    assert mission["design_payload_kg"] == pytest.approx(17205.0, abs=1e-6)
    assert mission["design_range_m"] == pytest.approx(5431916.0, abs=1e-3)


def _check_points(variant):
    for point in ("A", "B", "C", "design"):
        problem = _build(variant, point)
        result = solve_aircraft(problem)
        assert result.converged
        error, checked = _fixed_point_error(problem, result.values)
        assert checked == len(problem.disciplines)
        assert error <= FIXED_POINT_TOL, (variant, point, error)
        v = result.values
        tow_kg = v["takeoff_weight_kg"]
        print(
            f"\n{variant} {point}: {result.iterations} it, range {v['range_m'] / 1852:.0f} NM, "
            f"payload {v['payload_kg']:.0f} kg, TOW {tow_kg:.0f} kg, L/D {v['lift_to_drag']:.2f}"
        )


def test_points_and_design_ceo():
    """Fixed ceo converges at A, B, C and the grid design mission; each a fixed point (1e-7)."""
    _check_points("ceo")


def test_points_and_design_neo():
    """Fixed neo converges at A, B, C and the grid design mission; each a fixed point (1e-7)."""
    _check_points("neo")


@pytest.mark.parametrize("variant", ["ceo", "neo"])
def test_mission_consistency(variant):
    """Mission outputs = #25 closed forms at the converged K, r and weights (1e-9).

    At B and C the tanks are full by definition, so fuel_volume_ratio = 1 (1e-9).
    """
    mission_file = load(REFERENCE_DIR / "mission.yaml")
    fractions = MissionFractions.from_reference(mission_file).scaled(1.0)
    policy = ReservesPolicy.from_reference(mission_file)
    for point in ("A", "B", "C", "design"):
        v = solve_aircraft(_build(variant, point)).values
        k_m = range_parameter_m(
            v["mach_cruise"], v["altitude_cruise_m"], v["lift_to_drag"], v["tsfc_cruise_kg_ns"]
        )
        tau_s = hold_time_constant_s(
            max_lift_to_drag(v["cd0"], v["oswald"], v["aspect_ratio"]), v["tsfc_cruise_kg_ns"]
        )
        r = reserve_ratio(k_m, tau_s, fractions, policy)
        if point == "design":
            zfw_kg = v["oew_kg"] + v["design_payload_kg"]
            expected = mission_for_range(v["design_range_m"], zfw_kg, k_m, r, fractions, policy)
            assert v["takeoff_weight_kg"] == pytest.approx(expected.takeoff_weight_kg, rel=1e-9)
        else:
            tow_kg, zfw_kg = {
                "A": (v["mtow_kg"], v["mzfw_kg"]),
                "B": (v["mtow_kg"], v["mtow_kg"] - v["fuel_capacity_kg"]),
                "C": (v["oew_kg"] + v["fuel_capacity_kg"], v["oew_kg"]),
            }[point]
            expected = mission_range(tow_kg, zfw_kg, k_m, r, fractions, policy)
            assert v["range_m"] == pytest.approx(expected.range_m, rel=1e-9)
        assert v["trip_fuel_kg"] == pytest.approx(expected.trip_fuel_kg, rel=1e-9)
        assert v["range_parameter_m"] == pytest.approx(k_m, rel=1e-9)
        if point in ("B", "C"):
            assert v["fuel_volume_ratio"] == pytest.approx(1.0, rel=1e-9)


def test_remodelled_a320_point():
    """Remodelled neo at the A320 point and the grid design mission converges; MTOW = mission TOW.

    Prototype (simplified mission): ~7 iterations, MTOW ~80.8 t, C_L ~0.65, L/D ~17.2 (printed,
    not asserted).
    """
    problem = _build("neo", "design", mode="remodelled")
    assert [dv.name for dv in problem.design_variables] == list(DESIGN_VARIABLES)
    initial = {dv.name: dv.initial for dv in problem.design_variables}
    w = _identity().wing
    assert initial["bpr"] == 11.0
    assert initial["wing_area_m2"] == w.area_m2
    assert initial["aspect_ratio"] == w.aspect_ratio_nd
    ar = next(dv for dv in problem.design_variables if dv.name == "aspect_ratio")
    assert (ar.lower, ar.upper) == pytest.approx((8.4, 34.11**2 / 110.0), rel=1e-12)
    assert set(problem.parameters) == {"thrust_toc_n", "design_payload_kg", "design_range_m"}
    result = solve_aircraft(problem)
    assert result.converged
    v = result.values
    error, checked = _fixed_point_error(problem, v)
    assert checked == len(problem.disciplines)
    assert error <= FIXED_POINT_TOL
    assert "takeoff_weight_kg" not in v
    mission_file = load(REFERENCE_DIR / "mission.yaml")
    fractions = MissionFractions.from_reference(mission_file).scaled(1.0)
    policy = ReservesPolicy.from_reference(mission_file)
    k_m = range_parameter_m(
        v["mach_cruise"], v["altitude_cruise_m"], v["lift_to_drag"], v["tsfc_cruise_kg_ns"]
    )
    tau_s = hold_time_constant_s(
        max_lift_to_drag(v["cd0"], v["oswald"], v["aspect_ratio"]), v["tsfc_cruise_kg_ns"]
    )
    r = reserve_ratio(k_m, tau_s, fractions, policy)
    zfw_kg = v["oew_kg"] + v["design_payload_kg"]
    expected = mission_for_range(v["design_range_m"], zfw_kg, k_m, r, fractions, policy)
    assert v["mtow_kg"] == pytest.approx(expected.takeoff_weight_kg, rel=1e-9)
    print(
        f"\nremodelled neo, A320 point: {result.iterations} it, MTOW {v['mtow_kg']:.0f} kg, "
        f"C_L {v['cl_cruise']:.3f}, L/D {v['lift_to_drag']:.2f}"
    )


_CALLER_LIMITS = {
    "takeoff_field_length": 2100.0,
    "landing_field_length": 1500.0,
    "nacelle_clearance": 0.45,
    "block_time": 3.0e4,
}


@pytest.mark.parametrize(("variant", "mode"), [("ceo", "fixed"), ("neo", "remodelled")])
def test_constraints_wired(variant, mode):
    """Every CONSTRAINT_SPECS key evaluates: one row per bound (the MTOW band gives two)."""
    problem = _build(
        variant,
        "design",
        mode=mode,
        constraint_names=list(CONSTRAINT_SPECS),
        constraint_limits=_CALLER_LIMITS,
    )
    assert [c.name for c in problem.constraints] == [s.output for s in CONSTRAINT_SPECS.values()]
    result = solve_aircraft(problem)
    f, g, h = problem.evaluate_functions(result.values)
    assert math.isfinite(f)
    assert g.shape == (len(CONSTRAINT_SPECS) + 1,)
    assert all(math.isfinite(row) for row in g)
    assert h.shape == (0,)
    labels, _ = problem.row_labels()
    print("\n" + ", ".join(f"{name} {row:+.3f}" for name, row in zip(labels, g, strict=True)))


def test_build_errors():
    """Negative controls of build_aircraft and solve_aircraft (spec *Validation*)."""
    with pytest.raises(ValueError, match="remodelled mode needs point 'design'"):
        build_aircraft("neo", "remodelled", "A", REFERENCE_DIR)
    with pytest.raises(ValueError, match="needs design_payload_kg and design_range_m"):
        build_aircraft("ceo", point="design", reference_dir=REFERENCE_DIR)
    with pytest.raises(ValueError, match="needs design_payload_kg and design_range_m"):
        build_aircraft("ceo", point="design", reference_dir=REFERENCE_DIR, design_range_m=5e6)
    with pytest.raises(ValueError, match="only for 'design'"):
        build_aircraft("ceo", point="A", reference_dir=REFERENCE_DIR, design_payload_kg=1.5e4)
    with pytest.raises(ValueError, match="not in"):
        build_aircraft("ceo", reference_dir=REFERENCE_DIR, design_variables=["span_m"])
    with pytest.raises(ValueError, match="repeated"):
        build_aircraft("ceo", reference_dir=REFERENCE_DIR, design_variables=["bpr", "bpr"])
    with pytest.raises(ValueError, match="variant must be one of"):
        build_aircraft("a321neo", reference_dir=REFERENCE_DIR)
    with pytest.raises(ValueError, match="mode must be one of"):
        build_aircraft("ceo", "rubber", reference_dir=REFERENCE_DIR)
    problem = build_aircraft("ceo", reference_dir=REFERENCE_DIR)
    with pytest.raises(MDANotConverged):
        solve_aircraft(problem, max_iter=1)
    with pytest.raises(ValueError, match="solver must be one of"):
        solve_aircraft(problem, solver="jacobi")
    # A chosen design variable leaves the parameters and takes the box bounds.
    chosen = build_aircraft("ceo", reference_dir=REFERENCE_DIR, design_variables=["bpr"])
    assert "bpr" not in chosen.parameters
    assert (chosen.design_variables[0].lower, chosen.design_variables[0].upper) == (5.7, 12.0)
    assert solve_aircraft(chosen).converged


N_OAT = 29  # centre + 7 variables x 4 off-centre levels
N_CORNERS = 128
N_LHS = 125
SPAN_MAX_M = 34.11  # a320_identity.yaml class_a.airport.wing_span_max_m (spec Data contracts)


def test_design_box_from_reference():
    """Class-B bounds of a320_identity.yaml in SI (spec *Data contracts*)."""
    box = DesignBox.from_reference(_identity())
    assert box.bpr == (5.7, 12.0)
    assert box.wing_area_m2 == (110.0, 135.0)
    assert box.sweep_c4_rad == pytest.approx((math.radians(22.0), math.radians(28.0)), rel=1e-12)
    assert box.thickness_mean == pytest.approx((0.109, 0.129), rel=1e-12)
    assert box.mach_cruise == (0.76, 0.80)
    assert box.altitude_cruise_m == pytest.approx((10058.4, 11887.2), rel=1e-12)  # FL330-FL390
    assert box.wing_span_max_m == SPAN_MAX_M
    assert AR_LOWER == 8.4


def test_design_box_point_bounds():
    """Every grid point lies in the class-B box and AR <= 34.11**2 / S; u = 1.1 raises."""
    box = DesignBox.from_reference(_identity())
    for u in grid_levels():
        x = box.point(u)
        assert list(x) == list(DESIGN_VARIABLES)
        for name in DESIGN_VARIABLES:
            if name != "aspect_ratio":
                low, high = getattr(box, name)
                assert low <= x[name] <= high
        assert AR_LOWER <= x["aspect_ratio"] <= SPAN_MAX_M**2 / x["wing_area_m2"] * (1 + 1e-12)
    corner = box.point((1.0,) * 7)
    # u_AR = 1 puts the wing span exactly at the airport limit: b = sqrt(AR S) = 34.11 m.
    assert math.sqrt(corner["aspect_ratio"] * corner["wing_area_m2"]) == pytest.approx(
        SPAN_MAX_M, rel=1e-12
    )
    assert box.point((0.0,) * 7)["aspect_ratio"] == AR_LOWER
    with pytest.raises(ValueError, match=r"in \[0, 1\]"):
        box.point((0.5, 0.5, 1.1, 0.5, 0.5, 0.5, 0.5))
    with pytest.raises(ValueError, match="entries"):
        box.point((0.5,) * 6)


def test_grid_levels_structure():
    """282 tuples: centre, 28 OAT, 128 corners, 125 LHS with each level 25 times per variable."""
    grid = grid_levels()
    assert len(grid) == N_OAT + N_CORNERS + N_LHS == 282
    assert grid[0] == (0.5,) * 7
    oat = grid[:N_OAT]
    assert len(set(oat)) == N_OAT
    assert all(sum(v != 0.5 for v in u) <= 1 for u in oat)
    corners = grid[N_OAT : N_OAT + N_CORNERS]
    assert len(set(corners)) == N_CORNERS
    assert all(set(u) <= {0.0, 1.0} for u in corners)
    lhs = grid[N_OAT + N_CORNERS :]
    for j in range(7):
        counts = collections.Counter(u[j] for u in lhs)
        assert counts == dict.fromkeys((0.0, 0.25, 0.5, 0.75, 1.0), 25)
    assert grid_levels(0) == grid
    assert grid_levels(1)[N_OAT + N_CORNERS :] != lhs  # the seed drives the LHS permutations


@pytest.fixture(scope="module")
def grid_problem():
    """Remodelled neo at the grid design mission, provisional knobs (gate G2 conditions)."""
    return _build("neo", "design", mode="remodelled")


def _run_grid(problem, indices):
    """Gauss-Seidel (tol 1e-8, max_iter 100) at each grid index; (iterations, failures)."""
    box = DesignBox.from_reference(_identity())
    grid = grid_levels(seed=0)
    iterations: dict[int, int] = {}
    failures: list[str] = []
    for i in indices:
        try:
            result = solve_aircraft(problem, box.point(grid[i]), tol=1e-8, max_iter=100)
        except Exception as error:  # reported with its point, never silenced (spec *Traps*)
            failures.append(f"{i} u={grid[i]}: {type(error).__name__}: {error}")
        else:
            iterations[i] = result.iterations
    return iterations, failures


def _report(label, iterations):
    histogram = collections.Counter(iterations.values())
    near_limit = sorted(i for i, n in iterations.items() if n > 80)
    print(
        f"\n{label}: {len(iterations)} converged, iterations min {min(histogram)} "
        f"max {max(histogram)}; histogram {dict(sorted(histogram.items()))}; "
        f"> 80 iterations: {near_limit}"
    )


def test_grid_corners_converge(grid_problem):
    """The 128 corners converge (premise 1 of the spec: all in <= 19 iterations, prototype)."""
    iterations, failures = _run_grid(grid_problem, range(N_OAT, N_OAT + N_CORNERS))
    assert failures == []
    _report("corners", iterations)


def test_grid_converges(grid_problem):
    """Gate G2, second half: all 282 remodelled-neo MDAs converge; iteration histogram printed."""
    iterations, failures = _run_grid(grid_problem, range(len(grid_levels())))
    assert failures == [], "\n".join(failures)
    _report("grid", iterations)


def test_newton_and_more_rejections():
    """Newton reaches the Gauss-Seidel state (1e-7); unknown point, engine and box name raise."""
    problem = build_aircraft("ceo", reference_dir=REFERENCE_DIR)
    gauss_seidel = solve_aircraft(problem).values["range_m"]
    newton = solve_aircraft(problem, solver="newton")
    assert newton.converged
    assert newton.values["range_m"] == pytest.approx(gauss_seidel, rel=1e-7)
    with pytest.raises(ValueError, match="point must be one of"):
        build_aircraft("ceo", point="D", reference_dir=REFERENCE_DIR)
    with pytest.raises(ValueError, match="engine must be one of"):
        propulsion_group_weight_kg("cfm56_7b", REFERENCE_DIR)
    with pytest.raises(ValueError, match="is not one of"):
        DesignBox.from_reference(_identity()).bounds("span_m")


def test_build_with_chart_weights():
    """``weights`` reaches the mission (TOW and ZFW of point A); rejected when remodelled."""
    chart = CertificateWeights(mtow_kg=73500.0, mlw_kg=66000.0, mzfw_kg=60915.935)
    v = solve_aircraft(build_aircraft("ceo", reference_dir=REFERENCE_DIR, weights=chart)).values
    assert v["takeoff_weight_kg"] == 73500.0
    assert v["payload_kg"] + v["oew_kg"] == pytest.approx(60915.935, rel=1e-12)
    with pytest.raises(ValueError, match="only for the fixed mode"):
        _build("neo", "design", mode="remodelled", weights=chart)


def test_k_tsfc_leap_only_scales_leap():
    """#97 P1: the LEAP knob leaves the ceo unchanged and scales only the neo engine TSFC."""
    import dataclasses

    from mdo.aircraft.model import ModelKnobs, build_aircraft

    base, scaled = ModelKnobs(), dataclasses.replace(ModelKnobs(), k_tsfc_leap=0.96)
    for variant, factor in (("ceo", 1.0), ("neo", 0.96)):
        tsfc = []
        for knobs in (base, scaled):
            problem = build_aircraft(variant, knobs=knobs, reference_dir=REFERENCE_DIR)
            propulsion = next(
                d for d in problem.disciplines if type(d).__name__ == "PropulsionDiscipline"
            )
            tsfc.append(propulsion.calibration.k_tsfc)
        assert tsfc[1] == tsfc[0] * factor  # exact: one multiplication by the knob
    ceo = [
        solve_aircraft(build_aircraft("ceo", knobs=k, reference_dir=REFERENCE_DIR)).values
        for k in (base, scaled)
    ]
    assert ceo[0] == ceo[1]


def test_build_defaults_unchanged():
    """#36 P1: without the new arguments the neo problem is the one of #29.

    Range of the provisional neo at point A: 1 396 NM, recorded in ``2.10-model.md`` by #29.
    """
    problem = _build("neo", "A")
    assert problem.name == "a320neo_fixed_A"
    assert problem.design_variables == ()
    assert problem.constraints == ()
    assert set(problem.parameters) == {*DESIGN_VARIABLES, "thrust_toc_n"}
    assert problem.parameters["bpr"] == 11.0
    assert problem.parameters["thrust_toc_n"] == toc_thrust_n("leap_1a26", REFERENCE_DIR)
    assert len(problem.disciplines) == 7
    range_nm = solve_aircraft(problem).values["range_m"] / 1852.0
    assert range_nm == pytest.approx(1396.0, abs=0.5)


def test_thrust_toc_design_variable():
    """#36 P1: the TOC thrust is the last design variable, not a parameter, and it acts."""
    leap_n = toc_thrust_n("leap_1a26", REFERENCE_DIR)
    bounds_n = (0.85 * leap_n, 1.25 * leap_n)
    problem = _build("neo", "design", design_variables=["bpr"], thrust_toc_bounds_n=bounds_n)
    assert [dv.name for dv in problem.design_variables] == ["bpr", "thrust_toc_n"]
    thrust = problem.design_variables[-1]
    assert (thrust.lower, thrust.upper, thrust.initial) == (*bounds_n, leap_n)
    assert thrust.ref is None
    assert problem.variables["thrust_toc_n"].ref == 2.5e4
    assert "thrust_toc_n" not in problem.parameters
    # At the LEAP thrust: the state of the parameter problem. Rated thrusts are linear in the
    # sizing flow (#20), so +10 % TOC thrust gives +10 % static take-off thrust.
    fixed = solve_aircraft(_build("neo", "design")).values
    same = solve_aircraft(problem).values
    assert same["trip_fuel_kg"] == pytest.approx(fixed["trip_fuel_kg"], rel=1e-12)
    larger = solve_aircraft(problem, {"bpr": 11.0, "thrust_toc_n": 1.1 * leap_n}).values
    ratio = larger["thrust_takeoff_static_n"] / same["thrust_takeoff_static_n"]
    assert ratio == pytest.approx(1.1, rel=1e-6)


def test_fixed_values():
    """#36 P1: a fixed BPR gives the state of the same BPR as a design variable."""
    problem = _build("neo", "design", fixed_values={"bpr": 9.0})
    assert problem.design_variables == ()
    assert problem.parameters["bpr"] == 9.0
    free = _build("neo", "design", design_variables=["bpr"])
    expected = solve_aircraft(free, {"bpr": 9.0}).values["trip_fuel_kg"]
    actual = solve_aircraft(problem).values["trip_fuel_kg"]
    assert actual == pytest.approx(expected, rel=1e-12)
    at_11 = solve_aircraft(free).values["trip_fuel_kg"]
    assert actual != pytest.approx(at_11, rel=1e-4)


def test_new_argument_errors():
    """#36 P1: negative controls of ``thrust_toc_bounds_n`` and ``fixed_values``."""
    leap_n = toc_thrust_n("leap_1a26", REFERENCE_DIR)
    for bounds_n, match in (
        ((math.nan, 3e4), "must be finite"),
        ((2e4, math.inf), "must be finite"),
        ((0.0, 3e4), "0 < lower < upper"),
        ((3e4, 2e4), "0 < lower < upper"),
        ((2e4, 2e4), "0 < lower < upper"),
        ((1.01 * leap_n, 1.2 * leap_n), "outside"),
        ((0.8 * leap_n, 0.99 * leap_n), "outside"),
    ):
        with pytest.raises(ValueError, match=match):
            _build("neo", "A", thrust_toc_bounds_n=bounds_n)
    with pytest.raises(ValueError, match="not in"):
        _build("neo", "A", fixed_values={"thrust_toc_n": 2e4})
    with pytest.raises(ValueError, match="are design variables"):
        _build("neo", "A", design_variables=["bpr"], fixed_values={"bpr": 9.0})
    with pytest.raises(ValueError, match="must be finite"):
        _build("neo", "A", fixed_values={"bpr": math.inf})
