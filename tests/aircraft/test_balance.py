"""Balance of question 3 against step spec #117 *Validation*.

Oracles: Polhamus' formula at its unswept incompressible limit, the elliptic downwash 2a/(pi A),
the neutral point written out by hand, and the prototype values of the design session of #39
(``2.11-question3.md``, *Balance*).
"""

import dataclasses
import math
from pathlib import Path

import numpy
import pytest

from mdo.aircraft import balance, question3
from mdo.aircraft import question3_margin as margin
from mdo.aircraft.aero.highlift import DELTA_CL_FOWLER, calibrate_high_lift, flapped_area_ratios
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.geometry import AirframeIdentity, wing
from mdo.aircraft.mission_set import load_mission_mix
from mdo.common.data import load

REPO_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_DIR / "config"
REFERENCE_DIR = CONFIG_DIR / "reference"
BALANCE_PATH = REPO_DIR / balance.BALANCE_FILE
SM_TOL = 0.005  # 0.5 % MAC, the rows' tolerance


@pytest.fixture(scope="module")
def knobs():
    calibration = CONFIG_DIR / "calibration"
    return load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml")


@pytest.fixture(scope="module")
def mix():
    return load_mission_mix(REFERENCE_DIR)


@pytest.fixture(scope="module")
def settings(knobs):
    return question3.default_settings(knobs, REFERENCE_DIR)


@pytest.fixture(scope="module")
def neo_values(knobs, mix, settings):
    """Wing weight, propulsion weight and landing C_L,max of the neo of question 3."""
    values = question3._mission_set(knobs, mix, settings, REFERENCE_DIR).compute(
        question3._neo_design(REFERENCE_DIR)
    )
    return {
        "neo_wing_weight_kg": float(values["wing_weight_kg"]),
        "neo_propulsion_weight_kg": float(values["propulsion_weight_kg"]),
        "neo_cl_max_landing": float(values["cl_max_landing"]),
    }


@pytest.fixture(scope="module")
def ref(neo_values):
    return balance.BalanceReference.from_reference(BALANCE_PATH, REFERENCE_DIR, **neo_values)


def _weights(ref):
    return ref.neo_wing_weight_kg, ref.neo_propulsion_weight_kg


def _changes(ref, design, wing_kg, prop_kg, shift_m=0.0):
    """Return the static margin changes (low, cruise) of a design against the neo."""
    return [
        balance.static_margin(ref, design, wing_kg, prop_kg, mach, shift_m)
        - balance.static_margin(ref, ref.neo_wing, *_weights(ref), mach)
        for mach in balance.STABILITY_MACHS
    ]


def test_lift_slopes(ref):
    """A320 wing and tail by Polhamus; the unswept incompressible limit 2 pi A/(2 + sqrt(A^2+4))."""
    a320, tail = ref.neo_wing, ref.tail
    expected = {0.2: (4.8598, 4.0680), 0.78: (6.3707, 4.9822)}
    for mach, (wing_slope, tail_slope) in expected.items():
        got_wing = balance.lift_slope_polhamus(a320.aspect_ratio, a320.sweep_c2_rad, mach)
        got_tail = balance.lift_slope_polhamus(tail.aspect_ratio, tail.sweep_c2_rad, mach)
        assert got_wing == pytest.approx(wing_slope, abs=1e-3)
        assert got_tail == pytest.approx(tail_slope, abs=1e-3)
    for aspect in (1.0, 5.0, 9.4, 20.0):
        limit = 2.0 * math.pi * aspect / (2.0 + math.sqrt(aspect**2 + 4.0))
        assert balance.lift_slope_polhamus(aspect, 0.0, 0.0) == pytest.approx(limit, rel=1e-12)
    # Compressibility and sweep move the slope the known way.
    assert balance.lift_slope_polhamus(9.4, 0.0, 0.5) > balance.lift_slope_polhamus(9.4, 0.0, 0.0)
    assert balance.lift_slope_polhamus(9.4, 0.4, 0.0) < balance.lift_slope_polhamus(9.4, 0.0, 0.0)


def test_tail_arm(ref):
    """Tail arm from the tip trailing edge of the Airbus drawing (spec #141, *Interfaces*)."""
    station = balance.tail_quarter_chord_station_m
    assert ref.tail.arm_m == pytest.approx(17.562915, abs=1e-6)
    # Trapezoid by hand: S 30, b 10, taper 0.5 -> c_r 4, c_t 2, y_mac 10/6 x 2/1.5 = 20/9 m;
    # tan(L) = 0.9 -> 40 - 1.5 - 0.9 (5 - 20/9) = 36 m.
    assert station(40.0, 30.0, 10.0, 0.5, math.atan(0.9)) == pytest.approx(36.0, rel=1e-12)
    # Rectangular unswept tail, chord 31/12.45: x_TE - 0.75 c.
    rectangular = station(36.71, 31.0, 12.45, 1.0, 0.0)
    assert rectangular == pytest.approx(36.71 - 0.75 * 31.0 / 12.45, rel=1e-12)
    # Two points of the leading edge read on the same drawing and not used in the arm (y, x from
    # the nose): within 0.10 m, the reading error, of the trapezoid that has this arm.
    mac_x_m = ref.tail.arm_m + 17.8015 + 4.1935 / 4.0 - 2.53  # quarter chord of the MAC, from nose
    root_m = 2.0 * 31.0 / (12.45 * 1.256)
    mac_y_m = 12.45 / 6.0 * 1.512 / 1.256
    for y_m, read_m in ((4.41, 34.41), (1.56, 32.66)):
        chord_m = root_m * (1.0 - (1.0 - 0.256) * y_m / 6.225)
        leading_m = mac_x_m + math.tan(math.radians(29.0)) * (y_m - mac_y_m) - 0.25 * chord_m
        assert leading_m == pytest.approx(read_m, abs=0.105)  # 0.10 with the readings to 0.01
    good = (36.71, 31.0, 12.45, 0.256, 0.5)
    names = ("tip_trailing_edge_m", "area_m2", "span_m", "taper", "sweep_c4_rad")
    for i, name in enumerate(names):
        for bad in (math.nan, math.inf) if name == "sweep_c4_rad" else (0.0, -1.0, math.nan):
            with pytest.raises(ValueError, match=name):
                station(*good[:i], bad, *good[i + 1 :])
    with pytest.raises(ValueError, match="taper"):
        station(36.71, 31.0, 12.45, 1.01, 0.5)


def test_downwash(ref):
    """DATCOM de/da of the A320 wing; within 10 % of the elliptic 2a/(pi A)."""
    a320 = ref.neo_wing
    for mach, expected in zip(balance.STABILITY_MACHS, (0.30928, 0.40544), strict=True):
        got = balance.downwash_gradient(a320, ref.tail.arm_m, ref.tail_height_m, mach)
        slope = balance.lift_slope_polhamus(a320.aspect_ratio, a320.sweep_c2_rad, mach)
        elliptic = 2.0 * slope / (math.pi * a320.aspect_ratio)
        print(f"\nM {mach}: de/da {got}, elliptic {elliptic}")
        assert got == pytest.approx(expected, abs=1e-4)
        assert got == pytest.approx(elliptic, rel=0.10)
    # A longer arm and a higher tail see less downwash.
    base = balance.downwash_gradient(a320, ref.tail.arm_m, 0.0, 0.2)
    assert balance.downwash_gradient(a320, ref.tail.arm_m + 2.0, 0.0, 0.2) < base
    assert balance.downwash_gradient(a320, ref.tail.arm_m, 2.0, 0.2) < base


def test_neo_is_the_reference(ref):
    """At the neo the static margin changes are 0 and the tail load ratio is 1."""
    assert _changes(ref, ref.neo_wing, *_weights(ref)) == [0.0, 0.0]
    ratio = balance.tail_load_ratio(ref, ref.neo_wing, *_weights(ref), ref.neo_cl_max_landing)
    assert ratio == 1.0
    assert ref.engine_arm_m == pytest.approx(-2.84, abs=0.005)
    assert ref.neo_wing.mac_m == pytest.approx(4.0415, abs=1e-4)


@pytest.mark.parametrize(
    ("area_m2", "aspect_ratio", "low", "cruise", "load"),
    [(134.6, 8.644, -0.07666, -0.06521, 0.16210), (110.0, 10.5, 0.11022, 0.09494, -0.15837)],
)
def test_area_trend(ref, area_m2, aspect_ratio, low, cruise, load):
    """Prototype values at the neo weights; the larger wing breaks all three rows."""
    a320 = ref.neo_wing
    design = wing(area_m2, aspect_ratio, a320.sweep_c4_rad, a320.thickness_mean, ref.identity)
    changes = _changes(ref, design, *_weights(ref))
    ratio = balance.tail_load_ratio(ref, design, *_weights(ref), ref.neo_cl_max_landing)
    print(f"\nS {area_m2}: changes {changes}, tail load {ratio - 1.0:+.4f}")
    assert changes == pytest.approx([low, cruise], abs=1e-4)
    assert ratio - 1.0 == pytest.approx(load, abs=1e-4)
    # Negative control: the 134.6 m2 wing violates the two margin rows and the trim row.
    tolerance = balance.forward_tolerance(ref, ref.neo_cl_max_landing)
    broken = [change < -SM_TOL for change in changes] + [ratio > 1.0 + tolerance]
    assert broken == ([True] * 3 if area_m2 > a320.area_m2 else [False] * 3)


def test_hand_neutral_point(ref):
    """N0 = k (l_h - d)/(a_w + k) + d and the aft CG written out, 1e-9 relative."""
    a320, tail = ref.neo_wing, ref.tail
    wing_kg, prop_kg = 7000.0, 6500.0
    # The arm written out, 17.562915 m: tip trailing edge - 0.75 c_t - tan(29 deg) (b/2 - y_mac),
    # from the nose, less the quarter chord of the certified MAC.
    tip_chord_m = 0.256 * 2.0 * 31.0 / (12.45 * 1.256)
    to_tip_m = 12.45 / 2.0 - 12.45 / 6.0 * 1.512 / 1.256
    tail_m = 36.71 - 0.75 * tip_chord_m - math.tan(math.radians(29.0)) * to_tip_m
    tail_arm_m = tail_m + 2.53 - (17.8015 + 4.1935 / 4.0)
    assert tail_arm_m == pytest.approx(17.562915, abs=1e-6)
    for mach in balance.STABILITY_MACHS:
        for shift_m in (0.0, 0.1):
            arm_m = tail_arm_m - shift_m
            a_w = balance.lift_slope_polhamus(a320.aspect_ratio, a320.sweep_c2_rad, mach)
            a_h = balance.lift_slope_polhamus(tail.aspect_ratio, tail.sweep_c2_rad, mach)
            downwash = balance.downwash_gradient(a320, arm_m, 0.0, mach)
            k = a_h * (1.0 - downwash) * 0.9 * 31.0 / 122.4
            neutral_m = k * arm_m / (a_w + k) + shift_m
            aft_m = (
                (0.40 - 0.25) * 4.1935
                + (
                    (wing_kg - ref.neo_wing_weight_kg) * (0.40 - 0.25) * a320.mac_m
                    + (prop_kg - ref.neo_propulsion_weight_kg) * (-2.837875)
                )
                / 72900.0
                + shift_m * (wing_kg + prop_kg) / 72900.0
            )
            got = balance.static_margin(ref, a320, wing_kg, prop_kg, mach, shift_m)
            assert got == pytest.approx((neutral_m - aft_m) / a320.mac_m, rel=1e-9)


def test_forward_tolerance(ref, settings):
    """0.5 % MAC of forward CG on the neo's tail load: 0.01719 (C_L,max 2.6772 x 1.088646)."""
    hand = balance.forward_tolerance(ref, 2.6772 * 1.088646)
    model = balance.forward_tolerance(ref, ref.neo_cl_max_landing)
    print(f"\nforward tolerance: hand C_L,max {hand}, model {model}")
    assert hand == pytest.approx(0.01719, abs=1e-4)
    assert model == pytest.approx(0.01719, abs=1e-4)
    assert ref.neo_cl_max_landing == pytest.approx(2.6772 * settings.k_cl_max_landing, rel=1e-4)
    # Equal to the change of the neo's tail load, written out, when its forward CG moves
    # 0.5 % of c_ref forward (17 % -> 16.5 %).
    cl = ref.neo_cl_max_landing / 1.23**2
    mac_m = ref.neo_wing.mac_m
    neo_moment = abs(balance.wing_zero_lift_moment(ref.flapped_section_moment, ref.neo_wing))

    def load(forward):
        return neo_moment * mac_m + cl * (0.25 - forward) * 4.1935

    assert load(0.165) / load(0.17) - 1.0 == pytest.approx(model, rel=1e-12)
    # A design whose tail load grows by the tolerance sits exactly on the row's limit: the
    # landing C_L,max that adds it.
    bigger = ref.neo_cl_max_landing * (1.0 + model * load(0.17) / (cl * 0.08 * 4.1935))
    ratio = balance.tail_load_ratio(ref, ref.neo_wing, *_weights(ref), bigger)
    assert ratio == pytest.approx(1.0 + model, rel=1e-12)
    moved = dataclasses.replace(ref, forward_limit=0.165)
    assert balance.forward_tolerance(moved, ref.neo_cl_max_landing) != model


def _a320_flap():
    """Return (dc_l, c'/c) of the A320 landing flap, from the high-lift calibration (spec #126)."""
    identity = load(REFERENCE_DIR / "a320_identity.yaml")
    design_data = load(REFERENCE_DIR / "a320_design_data.yaml")
    model = calibrate_high_lift(identity, design_data)
    w = identity.wing
    a320 = wing(
        w.area_m2,
        w.aspect_ratio_nd,
        w.sweep_c4_rad,
        w.thickness_mean_nd,
        AirframeIdentity.from_reference(identity),
    )
    ratio = flapped_area_ratios(a320, model.fuselage_width_m, model.flap_span_ratio)[0]
    flap_m2 = design_data.jenkinson.high_lift.flap_area_m2
    return DELTA_CL_FOWLER * model.factors["FULL"], 1.0 + flap_m2 / (ratio * a320.area_m2)


def test_flapped_section_moment():
    """Scholz eqs. 11.30-11.31 by hand: -0.1 + 1.720416 (0.25 - 0.44 x 1.244597)."""
    increment, extension = _a320_flap()
    assert increment == pytest.approx(1.720416, abs=1e-6)
    assert extension == pytest.approx(1.244597, abs=1e-6)
    got = balance.flapped_section_moment(-0.1, increment, 0.44, extension)
    assert got == pytest.approx(-0.1 + 1.720416 * (0.25 - 0.44 * 1.244597), abs=1e-5)
    assert got == pytest.approx(-0.612035, abs=1e-5)
    # Unextended flap: c'/c = 1.
    assert balance.flapped_section_moment(-0.1, increment, 0.44, 1.0) == pytest.approx(
        -0.42688, abs=1e-4
    )
    # No flap lift: the airfoil's own moment.
    assert balance.flapped_section_moment(-0.1, 0.0, 0.44, 1.3) == -0.1
    # Negative controls.
    for args, match in (
        ((math.nan, 1.0, 0.44, 1.0), "airfoil_moment"),
        ((-0.1, math.nan, 0.44, 1.0), "flap_lift_increment"),
        ((-0.1, -0.1, 0.44, 1.0), "flap_lift_increment"),
        ((-0.1, 1.0, 0.0, 1.0), "centre_of_pressure"),
        ((-0.1, 1.0, 1.0, 1.0), "centre_of_pressure"),
        ((-0.1, 1.0, math.nan, 1.0), "centre_of_pressure"),
        ((-0.1, 1.0, 0.44, 0.99), "chord_extension"),
        ((-0.1, 1.0, 0.44, math.inf), "chord_extension"),
    ):
        with pytest.raises(ValueError, match=match):
            balance.flapped_section_moment(*args)


def test_wing_zero_lift_moment(ref):
    """Scholz eq. 11.33 without twist; its limits A/(A + 2) unswept and cos^2 L for A -> inf."""
    a320 = ref.neo_wing
    assert balance.wing_zero_lift_moment(1.0, a320) == pytest.approx(0.688951, abs=1e-5)
    for aspect in (6.0, 9.4, 12.0):
        unswept = wing(122.4, aspect, 0.0, 0.119, ref.identity)
        factor = balance.wing_zero_lift_moment(1.0, unswept)
        assert factor == pytest.approx(aspect / (aspect + 2.0), rel=1e-12)
    sweep_rad = math.radians(25.0)
    slender = wing(122.4, 1e6, sweep_rad, 0.119, ref.identity)
    assert balance.wing_zero_lift_moment(1.0, slender) == pytest.approx(
        math.cos(sweep_rad) ** 2, rel=1e-5
    )
    assert balance.wing_zero_lift_moment(-0.5, a320) == pytest.approx(-0.5 * 0.688951, abs=1e-5)
    with pytest.raises(ValueError, match="section_moment"):
        balance.wing_zero_lift_moment(math.nan, a320)


def test_flap_moment_of_the_a320(ref):
    """The A320 section and wing moments; each wing gets its own (spec #126 *Validation*)."""
    assert ref.flapped_section_moment == pytest.approx(-0.612035, abs=1e-5)
    neo_moment = balance.wing_zero_lift_moment(ref.flapped_section_moment, ref.neo_wing)
    assert neo_moment == pytest.approx(-0.42166, abs=1e-4)
    a320 = ref.neo_wing
    for sweep_deg, expected in ((22.0, 1.0306), (28.0, 0.9656)):
        design = wing(
            a320.area_m2,
            a320.aspect_ratio,
            math.radians(sweep_deg),
            a320.thickness_mean,
            ref.identity,
        )
        ratio = balance.tail_load_ratio(ref, design, *_weights(ref), ref.neo_cl_max_landing)
        assert ratio == pytest.approx(expected, abs=1e-3)
    # Negative control: the same tail load with the neo's moment on the swept wing differs.
    design = wing(a320.area_m2, a320.aspect_ratio, math.radians(28.0), 0.119, ref.identity)
    own = balance.wing_zero_lift_moment(ref.flapped_section_moment, design)
    assert abs(own - neo_moment) > 0.01


def _edited(tmp_path, old, new):
    text = BALANCE_PATH.read_text(encoding="utf-8")
    assert old in text, old
    path = tmp_path / "a320_balance.yaml"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("old", "new", "match"),
    [
        ("  wheelbase_m: 12.64\n", "", "missing key"),
        ("reference_chord_m: 4.1935", "reference_chord_m: 0.0", "reference_chord_m"),
        ("inlet_to_nose_m: 11.14", "inlet_to_nose_m: -11.14", "inlet_to_nose_m"),
        ("aft_weight_kg: 72900", "aft_weight_kg: 0", "aft_weight_kg"),
        ("aft_limit_pct: 40.0", "aft_limit_pct: 100.0", "aft_limit"),
        ("forward_limit_pct: 17.0", "forward_limit_pct: 0.0", "forward_limit"),
        ("  status: estimate\n", "  status: to_check\n", "status"),
        ("forward_limit_pct: 17.0", "forward_limit_pct: 45.0", "ahead of the aft"),
        ("document_tolerance_pct: 0.5", "document_tolerance_pct: 0.0", "document_tolerance"),
        ("wing_cg_chord_nd: 0.40", "wing_cg_chord_nd: 1.2", "wing_cg_chord"),
        ("tail_efficiency_nd: 0.9", "tail_efficiency_nd: 0.0", "tail_efficiency"),
        ("  airfoil_zero_lift_moment_nd: -0.1", "", "missing key"),
        ("  flap_centre_of_pressure_nd: 0.44", "", "missing key"),
        ("airfoil_zero_lift_moment_nd: -0.1", "airfoil_zero_lift_moment_nd: .nan", "airfoil_zero"),
        ("flap_centre_of_pressure_nd: 0.44", "flap_centre_of_pressure_nd: .nan", "centre_of"),
        ("flap_centre_of_pressure_nd: 0.44", "flap_centre_of_pressure_nd: 0.0", "centre_of"),
        ("flap_centre_of_pressure_nd: 0.44", "flap_centre_of_pressure_nd: 1.0", "centre_of"),
        ("  status: verified\n  airfoil", "  status: to_check\n  airfoil", "flap_moment"),
        ("tail_height_m: 0.0", "tail_height_m: .nan", "tail_height_m"),
        ("  tip_trailing_edge_to_nose_m: 36.71\n", "", "missing key"),
        ("to_nose_m: 36.71", "to_nose_m: 0.0", "tip_trailing_edge_to_nose_m"),
        ("to_nose_m: 36.71", "to_nose_m: -36.71", "tip_trailing_edge_to_nose_m"),
        ("  status: verified\n  tip", "  status: to_check\n  tip", "tail_position"),
    ],
)
def test_bad_data_raises(tmp_path, neo_values, old, new, match):
    path = _edited(tmp_path, old, new)
    with pytest.raises(ValueError, match=match):
        balance.BalanceReference.from_reference(path, REFERENCE_DIR, **neo_values)


def test_bad_arguments_raise(ref, neo_values):
    for name in neo_values:
        for bad in (0.0, -1.0, math.nan):
            with pytest.raises(ValueError, match=name):
                balance.BalanceReference.from_reference(
                    BALANCE_PATH, REFERENCE_DIR, **{**neo_values, name: bad}
                )
    a320 = ref.neo_wing
    wing_kg, prop_kg = _weights(ref)
    for mach in (-0.1, 1.0, math.nan):
        with pytest.raises(ValueError, match="mach"):
            balance.static_margin(ref, a320, wing_kg, prop_kg, mach)
    for bad in (0.0, -5.0, math.inf):
        with pytest.raises(ValueError, match="wing_weight_kg"):
            balance.static_margin(ref, a320, bad, prop_kg, 0.2)
        with pytest.raises(ValueError, match="propulsion_weight_kg"):
            balance.tail_load_ratio(ref, a320, wing_kg, bad, 2.9)
        with pytest.raises(ValueError, match="cl_max_landing"):
            balance.tail_load_ratio(ref, a320, wing_kg, prop_kg, bad)
        with pytest.raises(ValueError, match="cl_max_landing_neo"):
            balance.forward_tolerance(ref, bad)
    with pytest.raises(ValueError, match="wing_shift_m"):
        balance.static_margin(ref, a320, wing_kg, prop_kg, 0.2, math.nan)
    for bad in (0.0, -1.0):
        with pytest.raises(ValueError, match="tail_arm_m"):
            balance.downwash_gradient(a320, bad, 0.0, 0.2)
        with pytest.raises(ValueError, match="aspect_ratio"):
            balance.lift_slope_polhamus(bad, 0.0, 0.2)
    with pytest.raises(ValueError, match="sweep_c2_rad"):
        balance.lift_slope_polhamus(9.4, math.nan, 0.2)


def _neo_inputs(ref):
    a320 = ref.neo_wing
    return {
        "wing_area_m2": a320.area_m2,
        "aspect_ratio": a320.aspect_ratio,
        "sweep_c4_rad": a320.sweep_c4_rad,
        "thickness_mean": a320.thickness_mean,
        "wing_weight_kg": ref.neo_wing_weight_kg,
        "propulsion_weight_kg": ref.neo_propulsion_weight_kg,
        "cl_max_landing": ref.neo_cl_max_landing,
    }


def test_rows_in_question3(knobs, mix, settings, ref):
    """The balance discipline after the mission set and its three rows; none without balance."""
    problem = question3.question3_problem(
        knobs, mix, settings, question3.ENGINE_VARIABLES, reference_dir=REFERENCE_DIR
    )
    assert [type(d).__name__ for d in problem.disciplines] == ["MissionSet", "BalanceDiscipline"]
    tolerance = balance.forward_tolerance(ref, ref.neo_cl_max_landing)
    rows = {row.name: (row.lower, row.upper, row.ref) for row in problem.constraints[-3:]}
    assert rows == {
        "static_margin_change_low": (pytest.approx(-0.005), None, 0.01),
        "static_margin_change_cruise": (pytest.approx(-0.005), None, 0.01),
        "tail_load_ratio": (None, pytest.approx(1.0 + tolerance, rel=1e-12), 0.05),
    }
    discipline = problem.disciplines[1]
    assert discipline.reference == ref  # the neo point of the problem, same settings
    assert discipline.compute(_neo_inputs(ref)) == {
        "static_margin_change_low": 0.0,
        "static_margin_change_cruise": 0.0,
        "tail_load_ratio": 1.0,
    }
    # Negative control: the 134.6 m2 wing breaks the three rows.
    larger = discipline.compute({**_neo_inputs(ref), "wing_area_m2": 134.6, "aspect_ratio": 8.644})
    assert larger["static_margin_change_low"] < -0.005
    assert larger["static_margin_change_cruise"] < -0.005
    assert larger["tail_load_ratio"] > 1.0 + tolerance
    plain = question3.question3_problem(
        knobs,
        mix,
        settings,
        question3.ENGINE_VARIABLES,
        reference_dir=REFERENCE_DIR,
        balance=False,
    )
    assert [type(d).__name__ for d in plain.disciplines] == ["MissionSet"]
    assert [row.name for row in plain.constraints] == [row.name for row in problem.constraints[:-3]]


def test_wing_shift_range(ref):
    """At the neo -29.4 to +26.0 mm (prototype, +- 2 mm); the ends are the limits of the rows."""
    a320 = ref.neo_wing
    args = (ref, a320, *_weights(ref), ref.neo_cl_max_landing)
    forward_m, aft_m = balance.wing_shift_range_m(*args)
    print(f"\nrange at the neo: {forward_m * 1e3:.1f} to {aft_m * 1e3:.1f} mm")
    assert forward_m == pytest.approx(-0.0294, abs=0.002)
    assert aft_m == pytest.approx(0.026, abs=0.002)
    assert balance._rows_met(*args, forward_m) and balance._rows_met(*args, aft_m)
    assert not balance._rows_met(*args, forward_m - 2e-4)
    assert not balance._rows_met(*args, aft_m + 2e-4)
    # Forward end: the lower margin change (the cruise one) at its limit; aft end: the trim row.
    changes = _changes(ref, a320, *_weights(ref), forward_m)
    assert min(changes) == pytest.approx(-0.005, abs=1e-4 * 0.2)
    tolerance = balance.forward_tolerance(ref, ref.neo_cl_max_landing)
    ratio = balance.tail_load_ratio(*args, aft_m)
    assert ratio == pytest.approx(1.0 + tolerance, abs=1e-4)
    # Negative control: no shift in [-0.3, 0.3] m rescues the 134.6 m2 wing.
    larger = wing(134.6, 8.644, a320.sweep_c4_rad, a320.thickness_mean, ref.identity)
    with pytest.raises(ValueError, match="no wing shift"):
        balance.wing_shift_range_m(ref, larger, *_weights(ref), ref.neo_cl_max_landing)
    with pytest.raises(ValueError, match="cl_max_landing"):
        balance.wing_shift_range_m(ref, a320, *_weights(ref), math.nan)


def test_shift_slacks_are_monotone(ref):
    """Premise of wing_shift_range_m: an aft shift raises the margins and the tail load."""
    a320 = ref.neo_wing
    for area_m2, aspect_ratio in ((110.0, 10.5), (122.4, 9.4), (134.6, 8.644)):
        design = wing(area_m2, aspect_ratio, a320.sweep_c4_rad, a320.thickness_mean, ref.identity)
        slacks = [
            balance._slacks(ref, design, *_weights(ref), ref.neo_cl_max_landing, i / 100.0)
            for i in range(-30, 31)
        ]
        for (margin_a, trim_a), (margin_b, trim_b) in zip(slacks, slacks[1:], strict=False):
            assert margin_b > margin_a and trim_b < trim_a


def test_narrow_shift_range(ref):
    """A span narrower than 10 mm between two centimetre nodes is found, not refused."""
    wing_kg, prop_kg = _weights(ref)
    lighter_kg = prop_kg - 730.0  # lighter engines: the CG moves aft, the forward end aft
    cl_max = 1.018 * ref.neo_cl_max_landing  # more trim load: the aft end forward
    forward_m, aft_m = balance.wing_shift_range_m(ref, ref.neo_wing, wing_kg, lighter_kg, cl_max)
    print(f"\nnarrow range: {forward_m * 1e3:.2f} to {aft_m * 1e3:.2f} mm")
    assert 0.010 < forward_m < aft_m < 0.020
    args = (ref, ref.neo_wing, wing_kg, lighter_kg, cl_max)
    assert balance._rows_met(*args, forward_m) and balance._rows_met(*args, aft_m)
    assert not balance._rows_met(*args, 0.010) and not balance._rows_met(*args, 0.020)


def _violations(problem, outputs):
    """Return {label: amount} of the rows a Q3Point's flat outputs violate."""
    violated = {}
    for row in problem.constraints:
        if row.name in outputs:
            values = [outputs[row.name]]
        else:
            values = [v for k, v in outputs.items() if k.startswith(f"{row.name}[")]
        for side, sign in (("lower", 1.0), ("upper", -1.0)):
            limit = getattr(row, side)
            if limit is None:
                continue
            limits = numpy.broadcast_to(numpy.asarray(limit, dtype=float), (len(values),))
            for value, lim in zip(values, limits, strict=True):
                if sign * (value - lim) < 0.0:
                    violated[f"{row.name}:{side}"] = value - lim
    return violated


@pytest.mark.slow
def test_optimum_with_balance(knobs, mix, settings, ref):
    """Full optimum, one start at the neo: the balance costs < 0.02 % of fuel (spec #117 P2)."""
    plain = question3.best_q3(
        question3.optimise_q3(knobs, mix, settings, reference_dir=REFERENCE_DIR, balance=False)
    )
    best = question3.best_q3(
        question3.optimise_q3(knobs, mix, settings, reference_dir=REFERENCE_DIR)
    )
    design, outputs = best.design, best.outputs
    optimum = wing(
        design["wing_area_m2"],
        design["aspect_ratio"],
        design["sweep_c4_rad"],
        design["thickness_mean"],
        ref.identity,
    )
    shifts_m = balance.wing_shift_range_m(
        ref,
        optimum,
        outputs["wing_weight_kg"],
        outputs["propulsion_weight_kg"],
        outputs["cl_max_landing"],
    )
    problem = question3.question3_problem(knobs, mix, settings, reference_dir=REFERENCE_DIR)
    violated = _violations(problem, outputs)
    print(
        f"\nwithout balance {plain.weighted_trip_fuel_kg!r} kg, with {best.weighted_trip_fuel_kg!r}"
        f" kg; design {dict(design)}; balance "
        f"{ {name: outputs[name] for name in balance.BALANCE_OUTPUTS} }; active {best.active}; "
        f"kkt {best.kkt_residual}; range {shifts_m} m; violated {violated}"
    )
    assert plain.converged and best.converged
    assert best.weighted_trip_fuel_kg == pytest.approx(plain.weighted_trip_fuel_kg, rel=2e-4)
    assert best.kkt_residual <= 1e-6
    assert all(abs(amount) <= 1e-6 * max(1.0, abs(amount)) for amount in violated.values())
    assert outputs["static_margin_change_low"] == pytest.approx(-0.0049, abs=0.0025)
    assert shifts_m[0] <= 0.0 <= shifts_m[1]
    # The balance rows are inactive: the same optimum as without them.
    assert not any(label.split(":")[0] in balance.BALANCE_OUTPUTS for label in best.active)
    assert best.weighted_trip_fuel_kg == pytest.approx(plain.weighted_trip_fuel_kg, abs=1e-4)


@pytest.fixture(scope="module")
def plain(knobs, mix, settings):
    """Return the full optimum without balance, one start at the neo."""
    return question3.best_q3(
        question3.optimise_q3(knobs, mix, settings, reference_dir=REFERENCE_DIR, balance=False)
    )


def _variant_config(tmp_path, edits):
    """Return a config tree with the reference files and a balance file with ``edits`` applied."""
    reference = tmp_path / "reference"
    reference.mkdir()
    for path in REFERENCE_DIR.glob("*.yaml"):
        (reference / path.name).write_bytes(path.read_bytes())
    text = BALANCE_PATH.read_text(encoding="utf-8")
    for old, new in edits:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    (tmp_path / "question3").mkdir()
    (tmp_path / "question3" / BALANCE_PATH.name).write_text(text, encoding="utf-8")
    return reference


@pytest.mark.slow
@pytest.mark.parametrize(
    "edits",
    [
        [
            ("aft_limit_pct: 40.0", "aft_limit_pct: 36.1"),
            ("aft_weight_kg: 72900", "aft_weight_kg: 79400"),
        ],
        [
            ("aft_limit_pct: 40.0", "aft_limit_pct: 43.0"),
            ("aft_weight_kg: 72900", "aft_weight_kg: 66400"),
        ],
        # Engine arm -2 and -4 m (from -2.838 m) through the inlet station.
        [("inlet_to_nose_m: 11.14", "inlet_to_nose_m: 11.977875")],
        [("inlet_to_nose_m: 11.14", "inlet_to_nose_m: 9.977875")],
        [("flap_centre_of_pressure_nd: 0.44", "flap_centre_of_pressure_nd: 0.40")],
        [("flap_centre_of_pressure_nd: 0.44", "flap_centre_of_pressure_nd: 0.50")],
    ],
    ids=["aft-36.1", "aft-43", "arm-2", "arm-4", "xcp-0.40", "xcp-0.50"],
)
def test_optimum_independent_of_balance_data(tmp_path, knobs, mix, settings, plain, edits):
    """The optimum does not move with the aft limit, the engine arm or the flap x_cp (#117).

    With the engine arm at -4 m the static margin at Mach 0.2 reaches its limit and the fuel moves
    6e-7 relative (spec #141).
    """
    reference = _variant_config(tmp_path, edits)
    variant = question3.best_q3(
        question3.optimise_q3(knobs, mix, settings, reference_dir=reference)
    )
    balance_values = {name: variant.outputs[name] for name in balance.BALANCE_OUTPUTS}
    print(
        f"\n{edits}: {variant.weighted_trip_fuel_kg!r} kg "
        f"(no balance {plain.weighted_trip_fuel_kg!r}); balance {balance_values}; "
        f"active {variant.active}"
    )
    if "inlet_to_nose_m" in str(edits):
        arm_m = balance.BalanceReference.from_reference(
            tmp_path / "question3" / BALANCE_PATH.name,
            reference,
            neo_wing_weight_kg=1.0,
            neo_propulsion_weight_kg=1.0,
            neo_cl_max_landing=1.0,
        ).engine_arm_m
        assert arm_m in (pytest.approx(-2.0, abs=1e-9), pytest.approx(-4.0, abs=1e-9))
    assert variant.converged and variant.kkt_residual <= 1e-6
    active = [row for row in variant.active if row.split(":")[0] in balance.BALANCE_OUTPUTS]
    at_limit = ("inlet_to_nose_m: 11.14", "inlet_to_nose_m: 9.977875") in edits  # arm -4 m
    assert active == (["static_margin_change_low:lower"] if at_limit else [])
    assert variant.weighted_trip_fuel_kg == pytest.approx(plain.weighted_trip_fuel_kg, rel=2e-4)


@pytest.mark.slow
def test_chord_extension_does_not_matter(monkeypatch, knobs, mix, settings):
    """Nominal gain with t/c fixed -0.5445 +/- 0.002 % for c'/c 1.0 and 1.244597 (#126, #141).

    Every wing, the neo's included, scales by the same section moment, so the trim row moves
    little with c'/c, which Airbus does not publish.
    """
    increment, extension = _a320_flap()
    original = balance.BalanceReference.from_reference
    thin_free = tuple(name for name in question3.Q3_VARIABLES if name != "thickness_mean")
    gains = {}
    for chord in (1.0, extension):
        section = balance.flapped_section_moment(-0.1, increment, 0.44, chord)

        def with_section(cls, *args, section=section, **kwargs):
            return dataclasses.replace(original(*args, **kwargs), flapped_section_moment=section)

        monkeypatch.setattr(balance.BalanceReference, "from_reference", classmethod(with_section))
        engine = margin._optimum(
            knobs, mix, settings, question3.ENGINE_VARIABLES, None, 1, REFERENCE_DIR
        )
        fixed = margin._optimum(
            knobs, mix, settings, thin_free, {"thickness_mean": 0.119}, 1, REFERENCE_DIR
        )
        assert engine.converged and fixed.converged
        gains[chord] = fixed.weighted_trip_fuel_kg / engine.weighted_trip_fuel_kg - 1.0
        print(f"\nc'/c {chord}: section {section}, gain with t/c fixed {gains[chord]!r}")
    for gain in gains.values():
        assert gain == pytest.approx(-0.005445, abs=0.00002)


def _wing_cg_from_spars(design, front, rear):
    """x/MAC, from the leading edge of the MAC, of the wing CG by Torenbeek's rule.

    Swept wing: 70 % of the way from the front to the rear spar, at 35 % of the semi-span
    (Torenbeek, in the UPM notes of Aeronaves de Ala Fija, tema 14, table of component CGs).
    """
    taper = design.taper_ratio
    y_mac_m = design.span_m / 6.0 * (1.0 + 2.0 * taper) / (1.0 + taper)
    chord_m = design.root_chord_m * (1.0 - 0.35 * (1.0 - taper))
    sweep_m = (0.35 * design.span_m / 2.0 - y_mac_m) * math.tan(design.sweep_le_rad)
    return (sweep_m + (front + 0.7 * (rear - front)) * chord_m) / design.mac_m


def test_wing_cg_from_spars(ref):
    """The 40 % MAC of the balance file is inside the rule's range over usual spar positions.

    Hand values of step spec #129, *Validation*, to 1e-3; the A320 spars have no source. 40 % is
    also the value of NPTEL, *Airplane Design* (Tulapurkara), lecture 45, Table 8.1.
    """
    values = [
        _wing_cg_from_spars(ref.neo_wing, front, rear)
        for front, rear in ((0.10, 0.60), (0.15, 0.65), (0.20, 0.70))
    ]
    assert values == pytest.approx([0.363, 0.416, 0.468], abs=1e-3)
    assert values[0] < ref.wing_cg_chord < values[-1]
    assert ref.wing_cg_chord == 0.40


@pytest.mark.slow
def test_wing_cg_does_not_move_the_optimum(tmp_path, knobs, mix, settings):
    """The full optimum with the wing CG at 25 or 50 % MAC burns the fuel of 40 % (#129, #141).

    At 25 %, 1e-6 relative: the KKT limit of the driver; the margin change is the control that the
    value reaches the model: it moves by more than 2e-4. At 50 % the static margin at Mach 0.2
    reaches its limit, which is the control there, and the fuel moves 1.2e-6 relative: 1e-5.
    """
    best = {}
    for wing_cg in ("0.25", "0.40", "0.50"):
        folder = tmp_path / wing_cg
        folder.mkdir()
        edits = [("wing_cg_chord_nd: 0.40", f"wing_cg_chord_nd: {wing_cg}")]
        best[wing_cg] = question3.best_q3(
            question3.optimise_q3(
                knobs,
                mix,
                settings,
                fd_step=1e-6,
                reference_dir=_variant_config(folder, edits),
            )
        )
        assert best[wing_cg].converged
    nominal = best["0.40"]
    for wing_cg, point in best.items():
        margin_change = point.outputs["static_margin_change_low"]
        print(f"\n{wing_cg}: {point.weighted_trip_fuel_kg!r} kg, {margin_change!r}, {point.active}")
    nominal_kg = nominal.weighted_trip_fuel_kg
    ahead, behind = best["0.25"], best["0.50"]
    assert ahead.weighted_trip_fuel_kg == pytest.approx(nominal_kg, rel=1e-6)
    change = ahead.outputs["static_margin_change_low"] - nominal.outputs["static_margin_change_low"]
    assert abs(change) > 2e-4
    assert behind.weighted_trip_fuel_kg == pytest.approx(nominal_kg, rel=1e-5)
    assert "static_margin_change_low:lower" in behind.active
