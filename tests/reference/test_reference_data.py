"""Reference data of config/reference/: loading, values, statuses and the primer K values."""

import math
from pathlib import Path

import pytest

from mdo.common.data import load
from mdo.common.units import KG_PER_T, M_PER_NM

REFERENCE = Path(__file__).resolve().parents[2] / "config" / "reference"

# Primer values.tex (\ValKceo, \ValKneo, \ValOEWceo, \ValOEWneo), printed rounded to 1 NM and
# 0.01 t: the tolerances are that rounding.
K_CEO_NM = 12391.0
K_NEO_NM = 15017.0
OEW_CEO_T = 42.46
OEW_NEO_T = 45.08
K_TOL_NM = 1.0
OEW_TOL_T = 0.01
# MZFW of the basic weight variants WV000 (ceo) and WV050 (neo), Airbus AC 2-1-1 (primer Table 10).
MZFW_CEO_T = 60.5
MZFW_NEO_T = 62.8


def _ac():
    return load(REFERENCE / "a320_airbus_ac.yaml")


def k_from_ab(curve, mzfw_t: float) -> tuple[float, float]:
    """Implied OEW (t) and range parameter K (NM) from points A and B of a loaded curve.

    Primer eq. 38: OEW = MZFW - PL_A (point A MZFW-limited) and
    K = (R_B - R_A) / ln((OEW + PL_A) / (OEW + PL_B)).
    """
    pl_a_t = curve.A.payload_kg / KG_PER_T
    pl_b_t = curve.B.payload_kg / KG_PER_T
    r_a_nm = curve.A.range_m / M_PER_NM
    r_b_nm = curve.B.range_m / M_PER_NM
    oew_t = mzfw_t - pl_a_t
    return oew_t, (r_b_nm - r_a_nm) / math.log((oew_t + pl_a_t) / (oew_t + pl_b_t))


def test_airbus_ac_loads():
    ac = _ac()
    assert ac.source.document == "Airbus A320 AC, rev. May 01/23"
    assert ac.final_approach_speed.ceo.vapp_mps == pytest.approx(136.0 * 1852.0 / 3600.0)
    assert ac.final_approach_speed.neo.mlw_kg == 67400.0
    assert ac.nacelle_ground_clearance.ceo_cfm56_5b.mrw_range_m == (0.568, 0.592)
    assert ac.dimensions.span_sharklets_m == 35.80
    point = ac.payload_range.ceo_sharklet.mtow_73500.A
    assert point.payload_kg == pytest.approx(18040.0, rel=1e-12)
    assert point.range_m == pytest.approx(1738 * 1852.0, rel=1e-12)
    # Every curve the primer script reads exists, with points A and B.
    for variant, mtow in [
        ("ceo_sharklet", "mtow_73500"),
        ("ceo_sharklet", "mtow_78000"),
        ("neo", "mtow_73500"),
        ("neo", "mtow_79000"),
    ]:
        curve = getattr(getattr(ac.payload_range, variant), mtow)
        assert curve.A.range_m < curve.B.range_m


def test_airbus_ac_is_ascii():
    # make_artifacts.py reads the file with the platform encoding (cp1252 on Windows).
    (REFERENCE / "a320_airbus_ac.yaml").read_bytes().decode("ascii")


@pytest.mark.parametrize(
    ("variant", "mzfw_t", "oew_t", "k_nm"),
    [
        ("ceo_sharklet", MZFW_CEO_T, OEW_CEO_T, K_CEO_NM),
        ("neo", MZFW_NEO_T, OEW_NEO_T, K_NEO_NM),
    ],
)
def test_primer_k_values_reproduced(variant, mzfw_t, oew_t, k_nm):
    curve = getattr(_ac().payload_range, variant).mtow_73500
    oew, k = k_from_ab(curve, mzfw_t)
    assert oew == pytest.approx(oew_t, abs=OEW_TOL_T)
    assert k == pytest.approx(k_nm, abs=K_TOL_NM)
