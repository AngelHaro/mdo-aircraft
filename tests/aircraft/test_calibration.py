"""Calibration on the A320ceo against step spec #30 *Validation* and *Data contracts*.

Expected values are hand values of the design session (17 Dec 2026) from the Airbus AC charts, or
definitions recomputed here from the model outputs and ``config/reference``.
"""

import dataclasses
import math
from pathlib import Path

import pytest

from mdo.aircraft import calibration as cal
from mdo.aircraft.aero.drag import drag_divergence_mach
from mdo.aircraft.model import ModelKnobs, build_aircraft, solve_aircraft
from mdo.common.constants import G0_M_S2
from mdo.common.data import load
from mdo.common.units import M_PER_NM

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "config" / "reference"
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
