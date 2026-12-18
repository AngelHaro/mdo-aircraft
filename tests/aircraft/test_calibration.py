"""Calibration on the A320ceo against step spec #30 *Validation* and *Data contracts*.

Expected values are hand values of the design session (17 Dec 2026) from the Airbus AC charts, or
definitions recomputed here from the model outputs and ``config/reference``.
"""

import math
from pathlib import Path

import pytest

from mdo.aircraft import calibration as cal
from mdo.aircraft.aero.drag import drag_divergence_mach
from mdo.aircraft.model import ModelKnobs
from mdo.common.data import load
from mdo.common.units import M_PER_NM

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "config" / "reference"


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
