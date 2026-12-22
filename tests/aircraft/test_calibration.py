"""Calibration on the A320ceo against step spec #30 *Validation* and *Data contracts*.

Expected values are hand values of the design session (17 Dec 2026) from the Airbus AC charts, or
definitions recomputed here from the model outputs and ``config/reference``.
"""

import collections
import dataclasses
import datetime
import math
import re
import subprocess
import sys
from pathlib import Path

import numpy
import pytest
import yaml

from mdo.aircraft import calibration as cal
from mdo.aircraft.aero.drag import drag_divergence_mach
from mdo.aircraft.model import (
    DesignBox,
    ModelKnobs,
    build_aircraft,
    grid_levels,
    solve_aircraft,
)
from mdo.common.constants import G0_M_S2
from mdo.common.data import load
from mdo.common.units import M_PER_NM

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "config" / "reference"
CEO_YAML = REFERENCE_DIR.parent / "calibration" / "ceo.yaml"
FL350_M, FL370_M, FL390_M = (fl * 30.48 for fl in (350, 370, 390))


@pytest.fixture(scope="module")
def result():
    """One calibration for the whole module: it takes minutes (spec *Decisions*)."""
    return cal.calibrate(REFERENCE_DIR)


@pytest.mark.parametrize(
    ("variant", "mtow_t", "oew_kg", "mzfw_kg", "points"),
    [
        ("ceo", 78.0, 42935.935, 62485.935, "ABC"),
        ("ceo", 73.5, 42875.935, 60915.935, "AB"),
        ("neo", 79.0, 45245.875, 64525.875, "ABC"),
        ("neo", 73.5, 45015.875, 62735.875, "AB"),
    ],
)
def test_chart_weights(variant, mtow_t, oew_kg, mzfw_kg, points):
    """OEW = MTOW - MFW - payload_B and MZFW = OEW + payload_A (hand values, 1e-6 kg)."""
    chart = cal.chart_weights(variant, mtow_t, REFERENCE_DIR)
    assert chart.mtow_kg == mtow_t * 1000.0
    assert chart.mfw_kg == pytest.approx({"ceo": 19004.065, "neo": 18624.125}[variant], abs=1e-6)
    assert chart.oew_kg == pytest.approx(oew_kg, abs=1e-6)
    assert chart.mzfw_kg == pytest.approx(mzfw_kg, abs=1e-6)
    assert "".join(chart.payload_kg) == "".join(chart.range_m) == points
    with pytest.raises(KeyError, match="unknown chart"):
        cal.chart_weights(variant, 77.0, REFERENCE_DIR)
    with pytest.raises(KeyError, match="unknown chart"):
        cal.chart_weights(variant, mtow_t, REFERENCE_DIR, chart_path="neo.mtow_77000")


@pytest.mark.parametrize(("variant", "k_nm"), [("ceo", 12481.0), ("neo", 15001.0)])
def test_chart_apparent_k_independent(variant, k_nm):
    """Hand values of eq. 38 on the 73.5 t charts, e.g. (3128 - 1738) / ln(60915.9 / 54495.9)."""
    chart = cal.chart_weights(variant, 73.5, REFERENCE_DIR)
    k_m = cal.chart_apparent_k_m(chart, chart.range_m["A"], chart.range_m["B"])
    assert k_m / M_PER_NM == pytest.approx(k_nm, abs=1.0)


def test_sharklet_ratio():
    """r_s 1.0465, terms 1.0489 (78 t) and 1.0440 (73.5 t); 5e-4 as the hand values' digits."""
    terms = []
    for mtow_t, path in cal.FENCE_CHARTS.items():
        k = [
            cal.chart_apparent_k_m(chart, chart.range_m["A"], chart.range_m["B"])
            for chart in (
                cal.chart_weights("ceo", mtow_t, REFERENCE_DIR),
                cal.chart_weights("ceo", mtow_t, REFERENCE_DIR, chart_path=path),
            )
        ]
        terms.append(k[0] / k[1])
    assert terms == pytest.approx([1.0489, 1.0440], abs=5e-4)
    assert cal.sharklet_ratio(REFERENCE_DIR) == pytest.approx(1.0465, abs=5e-4)


def test_m_star_for_mdd():
    """The returned M* gives Ciornei's M_DD 0.82 at C_L 0.46 (1e-10); hand value 1.24495."""
    m_star = cal.m_star_for_mdd(REFERENCE_DIR)
    wing = load(REFERENCE_DIR / "a320_identity.yaml").wing
    mach_dd = drag_divergence_mach(wing.thickness_mean_nd, 0.46, wing.sweep_c4_rad, m_star)
    assert mach_dd == pytest.approx(0.82, abs=1e-10)
    assert m_star == pytest.approx(1.24495, abs=1e-5)


def test_bisection_oracle():
    """Root of x**2 - 2 on [1, 2], rising and falling; no sign change raises."""
    assert cal._bisect(lambda x: x * x - 2.0, 1.0, 2.0, 1e-10, "x") == pytest.approx(
        math.sqrt(2.0), abs=1e-10
    )
    assert cal._bisect(lambda x: 2.0 - x * x, 1.0, 2.0, 1e-10, "x") == pytest.approx(
        math.sqrt(2.0), abs=1e-10
    )
    with pytest.raises(ValueError, match="x: root not bracketed"):
        cal._bisect(lambda x: x * x - 2.0, 1.5, 2.0, 1e-10, "x")


def test_chart_range_runs():
    """The MDA at the chart weights converges; more short-segment fuel gives less range."""
    base = cal.chart_range_m("ceo", 78.0, "A", ModelKnobs(), REFERENCE_DIR)
    assert math.isfinite(base) and base > 0.0
    lighter = cal.chart_range_m("ceo", 78.0, "A", ModelKnobs(k_short_segments=0.5), REFERENCE_DIR)
    assert lighter > base


def test_off_point_matches_mda():
    """Limit case: at the mission's own TOC weight and cruise point, the MDA outputs (1e-9)."""
    knobs = ModelKnobs(k_cd0=1.1, m_star=1.245, k_tsfc=1.14)
    v = solve_aircraft(build_aircraft("ceo", reference_dir=REFERENCE_DIR, knobs=knobs)).values
    point = cal.cruise_off_point(knobs, v["toc_weight_kg"], FL350_M, reference_dir=REFERENCE_DIR)
    assert point.cl == pytest.approx(v["cl_cruise"], rel=1e-9)
    assert point.lift_to_drag == pytest.approx(v["lift_to_drag"], rel=1e-9)
    assert point.tsfc_kg_ns == pytest.approx(v["tsfc_cruise_kg_ns"], rel=1e-9)
    assert point.thrust_ceiling_ratio == pytest.approx(v["thrust_ceiling_ratio"], rel=1e-9)
    assert point.buffet_margin_ratio == pytest.approx(v["buffet_margin_ratio"], rel=1e-9)


def test_off_point_fuel_flow_formula():
    """FF per engine = W g0 TSFC f / (2 E): the drag factor scales it and lowers the ceiling."""
    knobs = ModelKnobs()
    clean, fence = (
        cal.cruise_off_point(
            knobs, 7.0e4, FL370_M, 0.78, drag_factor=factor, reference_dir=REFERENCE_DIR
        )
        for factor in (1.0, 1.05)
    )
    expected = 7.0e4 * G0_M_S2 * fence.tsfc_kg_ns * 1.05 / (2.0 * fence.lift_to_drag)
    assert fence.fuel_flow_per_engine_kg_s == pytest.approx(expected, rel=1e-12)
    assert fence.lift_to_drag == clean.lift_to_drag  # the model's own L/D, not the fence one
    assert fence.thrust_ceiling_ratio < clean.thrust_ceiling_ratio


def test_off_point_edges_thrust_limited(result):
    """Premise 1: 1.3 g buffet does not limit the first missing weights of the FCOM table."""
    for weight_kg, altitude_m in ((6.4e4, FL390_M), (7.2e4, FL370_M)):
        point = cal.cruise_off_point(
            result.knobs, weight_kg, altitude_m, reference_dir=REFERENCE_DIR
        )
        print(f"\nbuffet margin ratio at {weight_kg:.0f} kg: {point.buffet_margin_ratio:.4f}")
        assert point.buffet_margin_ratio > 1.0


def _fcom(knobs, weight_kg, altitude_m, r_s):
    return cal.cruise_off_point(
        knobs, weight_kg, altitude_m, 0.78, drag_factor=r_s, reference_dir=REFERENCE_DIR
    )


def test_block_edges(result):
    """Each k_cd0 estimate puts the 300 ft/min ceiling at its edge (63 t FL390, 71 t FL370)."""
    estimates = result.estimates["k_cd0"]
    for k_cd0, weight_kg, altitude_m in zip(
        estimates, (6.3e4, 7.1e4), (FL390_M, FL370_M), strict=True
    ):
        knobs = dataclasses.replace(result.knobs, k_cd0=k_cd0)
        ratio = _fcom(knobs, weight_kg, altitude_m, result.sharklet_ratio).thrust_ceiling_ratio
        assert ratio == pytest.approx(1.0, abs=1e-8)  # k_cd0 is resolved to 1e-10
    assert min(estimates) < result.knobs.k_cd0 < max(estimates)
    assert result.knobs.k_cd0 == pytest.approx(sum(estimates) / 2.0, rel=1e-12)
    spread = max(estimates) / min(estimates) - 1.0
    print(f"\nk_cd0 {result.knobs.k_cd0:.6f}, estimates {estimates}, spread {spread:.2%}")
    assert spread < 0.05  # premise 3


def test_block_fuel_flow(result):
    """Each k_tsfc estimate gives its FCOM flow: 1400, 1298, 1153 kg/h per engine (1e-10)."""
    estimates = result.estimates["k_tsfc"]
    for k_tsfc, weight_kg, altitude_m, flow_kg_h in zip(
        estimates,
        (7.6e4, 7.0e4, 6.2e4),
        (FL350_M, FL370_M, FL390_M),
        (1400.0, 1298.0, 1153.0),
        strict=True,
    ):
        knobs = dataclasses.replace(result.knobs, k_tsfc=k_tsfc)
        point = _fcom(knobs, weight_kg, altitude_m, result.sharklet_ratio)
        assert point.fuel_flow_per_engine_kg_s * 3600.0 == pytest.approx(flow_kg_h, rel=1e-10)
    assert result.knobs.k_tsfc == pytest.approx(sum(estimates) / 3.0, rel=1e-12)
    spread = max(estimates) / min(estimates) - 1.0
    print(f"\nk_tsfc {result.knobs.k_tsfc:.6f}, estimates {estimates}, spread {spread:.2%}")
    assert spread < 0.02  # premise 3


def test_golden_section_oracle():
    """(x - 0.3)**2 on [0, 1]: 0.3 within 1e-8; the parabolic step is exact on a parabola."""

    def parabola(x):
        return (x - 0.3) ** 2

    assert cal._golden_section(parabola, 0.0, 1.0, 1e-8) == pytest.approx(0.3, abs=1e-8)
    # One step from 0.35: exact up to round-off in the second difference, eps x 0.06**2 / h**2.
    assert cal._parabolic_step(parabola, 0.35, 1e-2, 0.0, 1.0) == pytest.approx(0.3, abs=1e-11)
    assert cal._parabolic_step(parabola, 0.005, 1e-2, 0.0, 1.0) == 0.005  # at the bound: kept


def test_block_short_segments(result):
    """k_short_segments minimises the squared range residuals of the ceo 78 t chart."""
    chart = cal.chart_weights("ceo", 78.0, REFERENCE_DIR)

    def objective(k_short_segments):
        knobs = dataclasses.replace(result.knobs, k_short_segments=k_short_segments)
        return sum(
            (cal.chart_range_m("ceo", 78.0, point, knobs, REFERENCE_DIR) / range_m - 1.0) ** 2
            for point, range_m in chart.range_m.items()
        )

    k = result.knobs.k_short_segments
    assert 0.0 < k < 1.0
    best = objective(k)
    assert objective(k - 1e-4) >= best
    assert objective(k + 1e-4) >= best
    assert best == pytest.approx(
        sum(result.fit_residuals[f"chart_ceo_78_{point}"] ** 2 for point in "ABC"), rel=1e-9
    )


def test_w_rest_from_chart(result):
    """The model's OEW is the OEW of the 78 t chart, 42 935.935 kg; k_reserve stays 1."""
    v = solve_aircraft(
        build_aircraft("ceo", reference_dir=REFERENCE_DIR, knobs=result.knobs)
    ).values
    assert v["oew_kg"] == pytest.approx(42935.935, abs=1e-5)
    assert result.knobs.k_reserve == 1.0


def test_gate_g2_negative_controls():
    """Each altered target is named (spec *Validation*); a missing one raises."""
    zero = dict.fromkeys(cal.CHART_TARGETS_G2, 0.0)
    assert cal.gate_g2_failures(zero) == ()
    assert cal.gate_g2_failures({**zero, "chart_ceo_78_C": 0.031}) == ("chart_ceo_78_C",)
    assert cal.gate_g2_failures({**zero, "chart_ceo_73.5_A": -0.05}) == ("chart_ceo_73.5_A",)
    assert cal.gate_g2_failures({**zero, "chart_ceo_78_A": math.nan}) == ("chart_ceo_78_A",)
    assert cal.gate_g2_failures({**zero, "vapp_ceo": 0.5}) == ()  # reported, not gated
    del zero["chart_ceo_73.5_B"]
    with pytest.raises(KeyError, match="chart_ceo_73.5_B"):
        cal.gate_g2_failures(zero)


@pytest.fixture(scope="module")
def ceo_state(result):
    """Converged fixed ceo at point A with the calibrated knobs."""
    problem = build_aircraft("ceo", reference_dir=REFERENCE_DIR, knobs=result.knobs)
    return solve_aircraft(problem).values


def test_second_segment_gradient(result, ceo_state):
    """Limit case: at the MTOW and v2_factor of the MDA, its own gradient output (1e-9).

    With V2 = 1.40 VS1g, C_L = 2.084 / 1.96 = 1.06 < 1.1: outside Scholz eq. 5.21b.
    """
    knobs = result.knobs
    at_mtow = cal.second_segment_gradient(knobs, 7.8e4, knobs.v2_factor, REFERENCE_DIR)
    assert at_mtow == pytest.approx(ceo_state["gradient_second_segment"], rel=1e-9)
    heavier = cal.second_segment_gradient(knobs, 8.0e4, knobs.v2_factor, REFERENCE_DIR)
    assert heavier < at_mtow
    with pytest.raises(ValueError, match="C_L >= 1.1"):
        cal.second_segment_gradient(knobs, 7.8e4, 1.40, REFERENCE_DIR)


def test_second_segment_not_stationary(monkeypatch):
    """Negative control: one pass cannot settle V2 at a weight other than the MTOW."""
    monkeypatch.setattr(cal, "_V2_MAX_PASSES", 1)
    with pytest.raises(RuntimeError, match="mach_v2 not stationary after 1 passes"):
        cal.second_segment_gradient(ModelKnobs(), 8.0e4, 1.2, REFERENCE_DIR)


def _field_curve(table, altitude_kft):
    field = load(REFERENCE_DIR / "a320_airbus_ac.yaml").field_performance
    return getattr(getattr(field, f"{table}_isa_ceo_cfm56"), f"alt_{altitude_kft}kft")


def _normal_equation(k, estimates):
    """Return k/2 times the derivative of sum (k / k_i - 1)**2: zero at the least squares."""
    return sum((k / k_i - 1.0) * k / k_i for k_i in estimates)


def _takeoff_length_m(state, k, weight_kg, sigma=1.0):
    """AAF tema 7: K (W/S) / (sigma C_L (T/W)) with the static thrust of both engines."""
    weight_n = weight_kg * G0_M_S2
    thrust_n = 2.0 * state["thrust_takeoff_static_n"]
    return k * weight_n**2 / (state["wing_area_m2"] * sigma * state["cl_max_takeoff"] * thrust_n)


def test_block_field_takeoff(result, ceo_state):
    """k_takeoff: normal equation (1e-12); each weight residual gives back the AC runway."""
    knobs = result.knobs
    estimates = result.estimates["k_takeoff"]
    assert _normal_equation(knobs.k_takeoff, estimates) == pytest.approx(0.0, abs=1e-12)
    curve = _field_curve("takeoff", 0)  # first four runways: 4 000-7 000 ft
    for runway_m, weight_kg, feet, k_i in zip(
        curve.runway_length_m[:4],
        curve.takeoff_weight_kg[:4],
        (4000, 5000, 6000, 7000),
        estimates,
        strict=True,
    ):
        assert _takeoff_length_m(ceo_state, k_i, weight_kg) == pytest.approx(runway_m, rel=1e-9)
        model_kg = weight_kg * (1.0 + result.fit_residuals[f"takeoff_sl_{feet}ft"])
        length_m = _takeoff_length_m(ceo_state, knobs.k_takeoff, model_kg)
        assert length_m == pytest.approx(runway_m, rel=1e-9)


def test_block_field_landing(result, ceo_state):
    """k_landing: normal equation (1e-12); residual = K (W/S) / C_L over the AC length - 1."""
    knobs = result.knobs
    estimates = result.estimates["k_landing"]
    assert _normal_equation(knobs.k_landing, estimates) == pytest.approx(0.0, abs=1e-12)
    curve = _field_curve("landing", 0)
    lengths_m = dict(zip(curve.landing_weight_kg, curve.field_length_m, strict=True))
    for weight_t, k_i in zip((55, 60, 62.5, 65, 67.4, 70), estimates, strict=True):
        pressure_pa = weight_t * 1000.0 * G0_M_S2 / ceo_state["wing_area_m2"]
        unit_m = pressure_pa / ceo_state["cl_max_landing"]
        assert k_i * unit_m == pytest.approx(lengths_m[weight_t * 1000.0], rel=1e-9)
        assert result.fit_residuals[f"landing_sl_{weight_t}t"] == pytest.approx(
            knobs.k_landing * unit_m / lengths_m[weight_t * 1000.0] - 1.0, abs=1e-9
        )


def test_block_field_v2(result):
    """The calibrated V2 gives 2.4 % (CS 25.121(b)) at the 83.7 t of the AC curve (1e-9)."""
    v2_factor = result.knobs.v2_factor
    assert 1.13 < v2_factor < 1.37  # premise 2
    gradient = cal.second_segment_gradient(result.knobs, 8.37e4, v2_factor, REFERENCE_DIR)
    assert gradient == pytest.approx(0.024, abs=1e-9)


FIT_NAMES = (
    *(f"chart_ceo_78_{point}" for point in "ABC"),
    *("fcom_edge_fl390", "fcom_edge_fl370"),
    *("fcom_ff_76t_fl350", "fcom_ff_70t_fl370", "fcom_ff_62t_fl390"),
    *(f"takeoff_sl_{feet}ft" for feet in (4000, 5000, 6000, 7000)),
    "second_segment_10000ft",
    *(f"landing_sl_{weight}t" for weight in ("55", "60", "62.5", "65", "67.4", "70")),
)
VALIDATION_NAMES = {
    *("chart_ceo_73.5_A", "chart_ceo_73.5_B"),
    *("lido_ceo_JFK-MCI", "lido_ceo_JFK-DEN", "lido_ceo_JFK-LAX"),
    *("ceiling_ceo_point_A", "fcom_available_76t_fl350", "vapp_ceo"),
    *(f"takeoff_{kft}kft_{feet}ft" for kft in (2, 4, 6, 8) for feet in (5000, 6000)),
    *(f"landing_{kft}kft_{weight}t" for kft in (2, 4, 6, 8) for weight in (60, 65)),
}


def test_calibrate_names(result):
    """Every target and check of the spec, in its order, finite; one estimate per datum."""
    assert tuple(result.fit_residuals) == result.jacobian_targets == FIT_NAMES
    assert set(result.validation) == VALIDATION_NAMES
    values = [*result.fit_residuals.values(), *result.validation.values()]
    assert all(math.isfinite(value) for value in values)
    assert {name: len(values) for name, values in result.estimates.items()} == {
        "m_star": 1,
        "k_cd0": 2,
        "k_tsfc": 3,
        "k_short_segments": 1,
        "k_takeoff": 4,
        "v2_factor": 1,
        "k_landing": 6,
    }


def test_calibrate_validation_values(result, ceo_state):
    """Reported checks recomputed from the reference files and the model's own outputs."""
    checks = result.validation
    assert checks["vapp_ceo"] == pytest.approx(
        ceo_state["approach_speed_mps"] / (136.0 * 1852.0 / 3600.0) - 1.0, abs=1e-12
    )
    assert checks["ceiling_ceo_point_A"] == ceo_state["thrust_ceiling_ratio"] - 1.0
    available = _fcom(result.knobs, 7.6e4, FL350_M, result.sharklet_ratio)
    assert checks["fcom_available_76t_fl350"] == pytest.approx(
        available.thrust_ceiling_ratio - 1.0, abs=1e-12
    )
    # 8 000 ft: sigma 0.7860 (U.S. Standard Atmosphere 1976 tables, 4 digits).
    curve = _field_curve("takeoff", 8)
    model_kg = curve.takeoff_weight_kg[1] * (1.0 + checks["takeoff_8kft_5000ft"])
    length_m = _takeoff_length_m(ceo_state, result.knobs.k_takeoff, model_kg, sigma=0.7860)
    assert length_m == pytest.approx(5000.0 * 0.3048, rel=2e-4)
    unit_m = 6.5e4 * G0_M_S2 / (ceo_state["wing_area_m2"] * 0.7860 * ceo_state["cl_max_landing"])
    ac_m = _field_curve("landing", 8).field_length_m[6]
    assert checks["landing_8kft_65t"] == pytest.approx(
        result.knobs.k_landing * unit_m / ac_m - 1.0, abs=2e-4
    )
    # Lido, JFK-LAX against JFK-ORD: zero-fuel weight = 99 000 lb + payload, over the ESAD.
    lido = load(REFERENCE_DIR / "a320_design_data.yaml").lido_flight_plans.a320_214
    fuel_kg = []
    for i in (0, 3):
        problem = build_aircraft(
            "ceo",
            point="design",
            reference_dir=REFERENCE_DIR,
            knobs=result.knobs,
            design_payload_kg=99000.0 * 0.45359237 + lido.payload_kg[i] - ceo_state["oew_kg"],
            design_range_m=lido.esad_m[i],
        )
        fuel_kg.append(solve_aircraft(problem).values["trip_fuel_kg"])
    lido_kg = lido.block_fuel_kg[3] - lido.block_fuel_kg[0]
    assert checks["lido_ceo_JFK-LAX"] == pytest.approx(
        (fuel_kg[1] - fuel_kg[0]) / lido_kg - 1.0, abs=1e-9
    )


def test_calibrate_jacobian_structure(result):
    """Block structure and the entries with a hand derivative (central step 1e-3: O(h**2)).

    Take-off residual sqrt(k_i/k) - 1: derivative -(1 + r) / 2 in ln k. Landing k/k_i - 1 and
    fuel flow proportional to k_tsfc: 1 + r.
    """
    jacobian = result.jacobian
    assert jacobian.shape == (len(FIT_NAMES), 7)
    residual = numpy.array(list(result.fit_residuals.values()))
    for knob, rows, expected in (
        ("k_takeoff", "takeoff_sl_", -0.5 * (1.0 + residual)),
        ("k_landing", "landing_sl_", 1.0 + residual),
    ):
        column = jacobian[:, result.jacobian_knobs.index(knob)]
        block = numpy.array([name.startswith(rows) for name in FIT_NAMES])
        assert column[block] == pytest.approx(expected[block], rel=1e-6)
        assert numpy.abs(column[~block]).max() < 1e-9
    tsfc = jacobian[:, result.jacobian_knobs.index("k_tsfc")]
    flow = numpy.array([name.startswith("fcom_ff_") for name in FIT_NAMES])
    assert tsfc[flow] == pytest.approx(1.0 + residual[flow], rel=1e-6)
    v2 = jacobian[:, result.jacobian_knobs.index("v2_factor")]
    climb = FIT_NAMES.index("second_segment_10000ft")
    assert abs(v2[climb]) > 1e-3
    assert numpy.abs(numpy.delete(v2, climb)).max() < 1e-9
    sigma = result.singular_values
    assert list(sigma) == sorted(sigma, reverse=True)
    assert len(sigma) == 7 and sigma[-1] > 0.0
    assert result.condition_number == sigma[0] / sigma[-1]
    # Frobenius norm = root of the sum of squared singular values.
    assert math.hypot(*sigma) == pytest.approx(numpy.linalg.norm(jacobian), rel=1e-12)


def _any_result():
    """Build a small result, to test the file without a calibration."""
    return cal.CalibrationResult(
        knobs=ModelKnobs(k_cd0=1.1, k_landing=1e-5),
        estimates={"k_cd0": (1.0, 1.2)},
        fit_residuals={"chart_ceo_78_A": 0.01},
        validation={"vapp_ceo": -0.02},
        sharklet_ratio=1.05,
        jacobian_targets=("chart_ceo_78_A",),
        jacobian_knobs=("k_cd0",),
        jacobian=numpy.array([[0.5]]),
        singular_values=(0.5,),
        condition_number=1.0,
        gate_g2=True,
    )


def test_load_knobs_errors(tmp_path):
    """Round trip is exact; a bad knob name or value, or no knobs at all, raises."""
    path = tmp_path / "new" / "ceo.yaml"
    cal.write_calibration(_any_result(), path, commit="abc")
    assert cal.load_knobs(path) == _any_result().knobs
    text = path.read_text(encoding="utf-8")
    assert "  k_reserve: 1.0\n" in text
    bad = tmp_path / "bad.yaml"
    for new, message in (
        ("", "missing .'k_reserve'"),
        ("  k_reserve: 1.0\n  k_drag: 1.0\n", "unknown .'k_drag'"),
        ("  k_reserve: 1.0\n  k_reserve: 2.0\n", "repeated .'k_reserve'"),
        ("  k_reserve: .nan\n", "knob k_reserve must be a finite number"),
        ("  k_reserve: .inf\n", "knob k_reserve must be a finite number"),
        ("  k_reserve: -1.0\n", "knob k_reserve must be a finite number"),
        ("  k_reserve: null\n", "knob k_reserve must be a finite number"),
        ("  k_reserve: abc\n", "knob k_reserve must be a finite number"),
        ("  k_reserve: true\n", "knob k_reserve must be a finite number"),
    ):
        bad.write_text(text.replace("  k_reserve: 1.0\n", new), encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            cal.load_knobs(bad)
    bad.write_text("gate_g2: true\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no 'knobs' mapping"):
        cal.load_knobs(bad)


def test_written_calibration_matches(result):
    """config/calibration/ceo.yaml is a fresh calibrate(): 1e-9 relative on every knob."""
    committed = dataclasses.asdict(cal.load_knobs(CEO_YAML))
    for name, value in dataclasses.asdict(result.knobs).items():
        assert committed[name] == pytest.approx(value, rel=1e-9), name


def test_written_calibration_format(result):
    """Every key of the format, with the report of the same calibration.

    1e-8 absolute: the knobs are resolved to 1e-10 and the central differences divide by 2e-3.
    """
    tree = yaml.safe_load(CEO_YAML.read_text(encoding="utf-8"))
    assert list(tree) == [
        "source",
        "knobs",
        "estimates",
        "sharklet_ratio",
        "fit_residuals",
        "validation",
        "gate_g2",
        "sensitivity",
    ]
    assert list(tree["source"]) == ["document", "commit", "read_on"]
    assert re.fullmatch(r"[0-9a-f]{40}", tree["source"]["commit"])
    assert isinstance(tree["source"]["read_on"], datetime.date)
    assert list(tree["knobs"]) == [
        field.name for field in dataclasses.fields(ModelKnobs) if field.name not in cal.NEO_KNOBS
    ]
    assert tree["gate_g2"] is True
    assert tree["sharklet_ratio"] == pytest.approx(result.sharklet_ratio, rel=1e-12)
    for section in ("estimates", "fit_residuals", "validation"):
        fresh = getattr(result, section)
        assert list(tree[section]) == list(fresh)
        for name, value in fresh.items():
            assert tree[section][name] == pytest.approx(value, abs=1e-8), name
    report = tree["sensitivity"]
    assert tuple(report["targets"]) == result.jacobian_targets
    assert tuple(report["knobs"]) == result.jacobian_knobs
    assert numpy.array(report["jacobian"]) == pytest.approx(result.jacobian, abs=1e-8)
    assert report["singular_values"] == pytest.approx(result.singular_values, abs=1e-8)
    assert report["condition_number"] == pytest.approx(result.condition_number, rel=1e-6)


def test_calibrate_gate_g2(result):
    """Gate G2, first half: the five ceo chart points within 3 % at the chart weights."""
    residuals = {**result.fit_residuals, **result.validation}
    for name in cal.CHART_TARGETS_G2:
        print(f"\n{name}: {residuals[name]:+.2%}", end="")
        assert abs(residuals[name]) <= 0.03, name
    assert cal.gate_g2_failures(residuals) == ()
    assert result.gate_g2 is True


def test_grid_calibrated():
    """Gate G2, second half: the 282 remodelled-neo MDAs converge with the committed knobs.

    Grid, design mission (17 205 kg, 5 431 916 m) and solver settings of #29.
    """
    problem = build_aircraft(
        "neo",
        "remodelled",
        "design",
        REFERENCE_DIR,
        knobs=cal.load_knobs(CEO_YAML),
        design_payload_kg=17205.0,
        design_range_m=5431916.0,
    )
    box = DesignBox.from_reference(load(REFERENCE_DIR / "a320_identity.yaml"))
    iterations, failures = [], []
    for u in grid_levels(seed=0):
        try:
            solved = solve_aircraft(problem, box.point(u), tol=1e-8, max_iter=100)
        except Exception as error:  # reported with its point, never silenced
            failures.append(f"{u}: {type(error).__name__}: {error}")
        else:
            iterations.append(solved.iterations)
    histogram = dict(sorted(collections.Counter(iterations).items()))
    print(f"\ngrid: {len(iterations)} converged; iterations: points {histogram}")
    assert failures == [], "\n".join(failures)
    assert len(iterations) == 282


def test_load_knobs_neo(tmp_path):
    """#97 P1: the ceo file gives k_tsfc_leap = 1; the neo file sets it and nothing else."""
    ceo = cal.load_knobs()
    assert ceo.k_tsfc_leap == 1.0
    assert "k_tsfc_leap" not in Path("config/calibration/ceo.yaml").read_text(encoding="utf-8")
    neo = tmp_path / "neo.yaml"
    neo.write_text("knobs:\n  k_tsfc_leap: 0.96\n", encoding="utf-8")
    assert cal.load_knobs(neo_path=neo) == dataclasses.replace(ceo, k_tsfc_leap=0.96)
    # The ceo writer never writes the neo knob, so its round trip still holds.
    path = tmp_path / "ceo.yaml"
    cal.write_calibration(_any_result(), path, commit="abc")
    assert "k_tsfc_leap" not in path.read_text(encoding="utf-8")


def test_load_knobs_neo_errors(tmp_path):
    """#97 P1: the neo file must hold exactly {k_tsfc_leap: finite number > 0}."""
    neo = tmp_path / "neo.yaml"
    for text in (
        "knobs:\n  k_tsfc_leap: 0.0\n",
        "knobs:\n  k_tsfc_leap: -0.9\n",
        "knobs:\n  k_tsfc_leap: .nan\n",
        "knobs:\n  k_tsfc_leap: true\n",
        "knobs:\n  k_tsfc_leap: 0.96\n  k_cd0: 1.0\n",
        "knobs: {}\n",
        "k_tsfc_leap: 0.96\n",
    ):
        neo.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match="must be exactly"):
            cal.load_knobs(neo_path=neo)


def test_command_reproduces(tmp_path):
    """#129: the command itself, from another folder, reproduces the committed file."""
    before = CEO_YAML.read_bytes()
    done = subprocess.run(
        [sys.executable, "-m", "mdo.aircraft.calibration"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    lines = done.stdout.splitlines()
    assert done.returncode == 0, done.stdout + done.stderr
    assert lines[-1] == f"Reproduced: {CEO_YAML}"
    committed = yaml.safe_load(CEO_YAML.read_text(encoding="utf-8"))["knobs"]
    assert [line.split(":")[0] for line in lines[:-1]] == list(committed)
    assert all(str(value) in line for value, line in zip(committed.values(), lines, strict=False))
    assert CEO_YAML.read_bytes() == before and not list(tmp_path.iterdir())


def _edited_copy(tmp_path, old, new):
    text = CEO_YAML.read_text(encoding="utf-8")
    assert text.count(old) == 1
    path = tmp_path / "edited.yaml"
    path.write_text(text.replace(old, new), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("old", "new", "names"),
    [
        ("  k_reserve: 1.0\n", "  k_reserve: 1.0000000001\n", []),  # 1e-10, inside 1e-9
        ("  k_reserve: 1.0\n", "  k_reserve: 1.00000001\n", ["k_reserve"]),  # 1e-8
        ("  k_reserve: 1.0\n", "  k_reserve: .nan\n", ["k_reserve"]),
        ("  k_reserve: 1.0\n", "  k_reserve: true\n", ["k_reserve"]),
        ("  k_reserve: 1.0\n", "", ["k_reserve"]),
        ("  k_reserve: 1.0\n", "  k_reserve: 2.0\n  k_reserve: 1.0\n", ["k_reserve"]),
        ("  k_reserve: 1.0\n", "  k_reserve: 1.0\n  k_drag: 1.0\n", ["k_drag"]),
        ("gate_g2: true\n", "gate_g2: false\n", ["gate_g2"]),
        ("gate_g2: true\n", "", ["gate_g2"]),
        ("  read_on: 2026-12-18\n", "  read_on: 2020-01-01\n", []),  # source: not compared
    ],
)
def test_command_reports_a_difference(monkeypatch, capsys, tmp_path, result, old, new, names):
    """#129: each kind of difference is named with exit 1, and the file is left as it was."""
    monkeypatch.setattr(cal, "calibrate", lambda reference_dir: result)
    path = _edited_copy(tmp_path, old, new)
    before = path.read_bytes()
    assert cal.calibration_differences(result, path) == names
    assert cal._main(["--out", str(path)]) == (1 if names else 0)
    last = capsys.readouterr().out.splitlines()[-1]
    assert last == (f"Differs: {', '.join(names)}" if names else f"Reproduced: {path}")
    assert path.read_bytes() == before


def test_command_writes_only_on_request(monkeypatch, capsys, tmp_path, result):
    """#129: a missing file is an error without --write, and is written with it."""
    monkeypatch.setattr(cal, "calibrate", lambda reference_dir: result)
    monkeypatch.setattr(cal, "git_commit", lambda repo_dir: "abc-dirty")
    path = tmp_path / "new" / "ceo.yaml"
    with pytest.raises(FileNotFoundError):
        cal.calibration_differences(result, path)
    with pytest.raises(SystemExit) as error:
        cal._main(["--out", str(path)])
    assert error.value.code == 2 and not path.parent.exists()
    capsys.readouterr()
    assert cal._main(["--write", "--out", str(path)]) == 0
    assert str(path) in capsys.readouterr().out
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["source"]["commit"] == "abc-dirty"
    assert cal.load_knobs(path) == result.knobs
    assert cal._main(["--out", str(path)]) == 0


@pytest.mark.parametrize("text", ["gate_g2: true\n", "knobs: [\n"])
def test_command_refuses_an_unreadable_file(monkeypatch, tmp_path, text):
    """#129: not a calibration file: a usage error (exit 2, not 1 = differs) before calibrating."""
    monkeypatch.setattr(cal, "calibrate", lambda reference_dir: pytest.fail("calibrated"))
    path = tmp_path / "bad.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SystemExit) as error:
        cal._main(["--out", str(path)])
    assert error.value.code == 2


def test_command_reference_folder(monkeypatch, tmp_path, result):
    """#129: --reference reaches calibrate; a folder missing or without the data is exit 2."""
    received = []

    def fake_calibrate(reference_dir):
        received.append(reference_dir)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(cal, "calibrate", fake_calibrate)
        assert cal._main(["--reference", str(tmp_path)]) == 0
        assert cal._main([]) == 0
    assert received == [tmp_path, REFERENCE_DIR]
    for folder in (tmp_path / "missing", tmp_path):
        with pytest.raises(SystemExit) as error:
            cal._main(["--reference", str(folder)])
        assert error.value.code == 2
