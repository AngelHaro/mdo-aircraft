"""One engine sized from its TOC thrust against the reference values of its design.

Reference values: the design-session prototype (16 Dec 2026) and the certificate data of
``config/reference/engines.yaml``; each tolerance is the one of *Validation*. The LEAP-1A26 cases
are predictions: the tests print their error against the real engine (run with ``-s``).
"""

import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from mdo.aircraft.propulsion import engine as eng
from mdo.aircraft.propulsion.cycle import CycleTechnology, design_point
from mdo.aircraft.propulsion.engine import (
    FPR_TOL,
    STATIC_MACH,
    EngineData,
    SizingCondition,
    calibrate_propulsion,
)
from mdo.aircraft.propulsion.sizing import fan_diameter_raw_m
from mdo.common.data import load
from mdo.common.units import M_PER_IN, N_PER_LBF

REFERENCE_DIR = Path(__file__).resolve().parents[3] / "config" / "reference"
CFM_TOC_N = 25043.49  # 5,630 lbf rounded as in the spec; the calibration point is read from YAML
CFM_TO_N = 120100.0  # 12,010 daN, engines.yaml cfm56_5b4.takeoff_thrust_dan
LEAP_TO_LBF = 27120.0  # FAA TCDS E00089EN; validation data only, never read by the model
REAL_LEAP_FAN_IN = 78.0


@pytest.fixture(scope="module")
def engines():
    return load(REFERENCE_DIR / "engines.yaml")


@pytest.fixture(scope="module")
def cfm_toc_n(engines):
    """5,630 lbf exactly (25,043.4893 N): the by-construction cases need the calibration point."""
    return engines.cfm56_5b4.max_climb.thrust_n


@pytest.fixture(scope="module")
def sizing(engines):
    return SizingCondition.from_reference(engines)


@pytest.fixture(scope="module")
def calibration(engines):
    return calibrate_propulsion(engines)


@pytest.fixture(scope="module")
def cfm(engines):
    return EngineData.from_reference(engines, "cfm56_5b4")


@pytest.fixture(scope="module")
def leap(engines):
    return EngineData.from_reference(engines, "leap_1a26")


def _diameter_in(thrust_n, bpr, engine, sizing, calibration):
    point = design_point(
        sizing.mach,
        sizing.altitude_m,
        bpr,
        engine.opr,
        engine.tt4_climb_K,
        engine.tech,
        fpr_tol=FPR_TOL,
    )
    raw_m = fan_diameter_raw_m(
        thrust_n,
        point.specific_thrust_m_s,
        sizing.mach,
        sizing.altitude_m,
        sizing.fan_face_mach,
        sizing.hub_tip_ratio,
        sizing.inlet_recovery,
    )
    return calibration.fan_diameter_factor * raw_m / M_PER_IN


def test_engine_data_from_reference(engines, cfm, leap, sizing):
    """Fields read from engines.yaml (spec *Data contracts*); an unknown name raises."""
    assert cfm.name == "cfm56_5b4"
    assert (cfm.opr, cfm.tt4_climb_K) == (32.0, 1450.0)
    assert (cfm.tech.eta_is_fan, cfm.tech.eta_is_comp, cfm.tech.eta_is_turb) == (0.90, 0.88, 0.90)
    assert cfm.fan_diameter_m == pytest.approx(68.3 * M_PER_IN, rel=1e-12)
    assert cfm.certificate_weight_kg == 2454.8
    assert (leap.opr, leap.tt4_climb_K) == (40.0, 1550.0)
    assert leap.tech == CycleTechnology(
        eta_is_fan=0.92,
        eta_is_comp=0.90,
        eta_is_turb=0.92,
        pi_inlet=0.99,
        pi_burner=0.96,
        eta_mech=0.99,
        eta_burner=0.995,
    )
    assert leap.fan_diameter_m == pytest.approx(78.0 * M_PER_IN, rel=1e-12)
    assert leap.certificate_weight_kg == 2990.0
    assert sizing == SizingCondition(0.80, 10668.0, 0.62, 0.30, 0.99)
    assert (FPR_TOL, STATIC_MACH) == (1e-10, 1e-4)
    with pytest.raises(ValueError, match="engine must be one of"):
        EngineData.from_reference(engines, "cfm56_7b")


def test_cfm56_fan_diameter_by_calibration(cfm, cfm_toc_n, sizing, calibration):
    """CFM56-5B4 at its TOC thrust gives 68.3 in by construction; k_D = 1.08373 ± 1e-4."""
    assert _diameter_in(cfm_toc_n, 5.7, cfm, sizing, calibration) == pytest.approx(68.3, rel=1e-9)
    assert calibration.fan_diameter_factor == pytest.approx(1.08373, abs=1e-4)


def test_leap_fan_diameter_at_cfm56_toc_thrust(leap, sizing, calibration):
    """LEAP-1A26 at 5,630 lbf: prediction 81.31 in ± 0.3 (2.5-propulsion decision 5)."""
    d_in = _diameter_in(CFM_TOC_N, 11.0, leap, sizing, calibration)
    print(
        f"\nLEAP-1A26 D_fan at 5,630 lbf: {d_in:.2f} in, "
        f"{d_in / REAL_LEAP_FAN_IN - 1:+.1%} vs 78 in"
    )
    assert d_in == pytest.approx(81.31, abs=0.3)


def test_weight_factors(calibration):
    """k_W = certificate weight / Drela model at the real diameter (2.5-propulsion decision 7)."""
    assert calibration.weight_factors["cfm56_5b4"] == pytest.approx(1.081, abs=0.005)
    assert calibration.weight_factors["leap_1a26"] == pytest.approx(1.102, abs=0.005)


def test_takeoff_increment_reproduces_cfm56_ratio(cfm, cfm_toc_n, sizing, calibration):
    """Delta Tt4 = 160.9 ± 0.5 K; the CFM56 TOC/take-off pair is reproduced to 1e-9."""
    assert calibration.takeoff_tt4_increment_K == pytest.approx(160.9, abs=0.5)
    sized = eng.size_engine(5.7, cfm_toc_n, 0.80, 10668.0, 0.22, cfm, sizing, calibration)
    assert sized.thrust_toc_n / sized.thrust_takeoff_static_n == pytest.approx(
        cfm_toc_n / CFM_TO_N, rel=1e-9
    )
    assert sized.thrust_takeoff_static_n == pytest.approx(CFM_TO_N, rel=1e-9)


def _leap_predicted_toc_n(leap, sizing, calibration):
    # Every rated thrust is linear in the sizing flow, so TOC/TO does not depend on the thrust.
    sized = eng.size_engine(11.0, CFM_TOC_N, 0.78, 10668.0, 0.22, leap, sizing, calibration)
    return LEAP_TO_LBF * N_PER_LBF * sized.thrust_toc_n / sized.thrust_takeoff_static_n


def test_leap_toc_prediction(leap, sizing, calibration):
    """LEAP-1A26 TOC thrust predicted from its 27,120 lbf take-off: 4,930 ± 25 lbf."""
    toc_lbf = _leap_predicted_toc_n(leap, sizing, calibration) / N_PER_LBF
    print(
        f"\nLEAP-1A26 predicted TOC thrust: {toc_lbf:.0f} lbf ({toc_lbf / 5630 - 1:+.1%} vs CFM56)"
    )
    assert toc_lbf == pytest.approx(4930.0, abs=25.0)


def test_leap_fan_diameter_at_predicted_toc_thrust(leap, sizing, calibration):
    """LEAP-1A26 D_fan at its own predicted TOC thrust: 76.1 ± 0.3 in."""
    toc_n = _leap_predicted_toc_n(leap, sizing, calibration)
    sized = eng.size_engine(11.0, toc_n, 0.78, 10668.0, 0.22, leap, sizing, calibration)
    d_in = sized.fan_diameter_m / M_PER_IN
    print(
        f"\nLEAP-1A26 D_fan at predicted TOC: {d_in:.2f} in, "
        f"{d_in / REAL_LEAP_FAN_IN - 1:+.1%} vs 78 in"
    )
    assert d_in == pytest.approx(76.1, abs=0.3)


@pytest.mark.parametrize(("name", "bpr"), [("cfm56_5b4", 5.7), ("leap_1a26", 8.0)])
def test_rated_thrust_consistent_at_sizing_point(engines, sizing, name, bpr):
    """At the sizing condition with the climb rating the rated thrust is the TOC thrust."""
    engine = EngineData.from_reference(engines, name)
    point = design_point(
        sizing.mach,
        sizing.altitude_m,
        bpr,
        engine.opr,
        engine.tt4_climb_K,
        engine.tech,
        fpr_tol=FPR_TOL,
    )
    mass_flow_kg_s = CFM_TOC_N / point.specific_thrust_m_s
    rated_n = eng.rated_thrust_n(
        mass_flow_kg_s, sizing.mach, sizing.altitude_m, bpr, engine.tt4_climb_K, engine, sizing
    )
    assert rated_n == pytest.approx(CFM_TOC_N, rel=1e-9)


def test_trends_with_bpr(leap, sizing, calibration):
    """LEAP technology, 5,630 lbf, BPR 5.7...12 (14 points): physical trends (spec *Validation*)."""
    sized = [
        eng.size_engine(bpr, CFM_TOC_N, 0.78, 10668.0, 0.22, leap, sizing, calibration)
        for bpr in np.linspace(5.7, 12.0, 14)
    ]
    for field in (
        "fan_diameter_m",
        "engine_weight_kg",
        "nacelle_weight_kg",
        "pylon_weight_kg",
        "thrust_takeoff_static_n",
    ):
        values = [getattr(s, field) for s in sized]
        assert all(b > a for a, b in zip(values, values[1:], strict=False)), field
    tsfc = [s.tsfc_cruise_kg_Ns for s in sized]
    assert all(b < a for a, b in zip(tsfc, tsfc[1:], strict=False))
    assert all(s.thrust_v2_n < s.thrust_takeoff_static_n for s in sized)
    # Design-session sweep: D 63.6 -> 84.2 in, take-off 25,805 -> 31,837 lbf.
    assert sized[0].fan_diameter_m / M_PER_IN == pytest.approx(63.6, abs=0.3)
    assert sized[-1].fan_diameter_m / M_PER_IN == pytest.approx(84.2, abs=0.3)
    assert sized[0].thrust_takeoff_static_n / N_PER_LBF == pytest.approx(25805.0, rel=5e-3)
    assert sized[-1].thrust_takeoff_static_n / N_PER_LBF == pytest.approx(31837.0, rel=5e-3)


# TUM Flight Propulsion 1, lecture 4, slide 4-25, "Thrust Map of a Turbofan Engine" (Rick,
# Gasturbinen und Flugantriebe; GasTurb 10), digitised 16 Dec 2026: F_N / F_N,SL in percent.
THRUST_MAP_PCT = {
    0.4: {0: 76.5, 2000: 63.9, 4000: 52.1, 6000: 41.8, 8000: 33.5, 10000: 26.6, 12000: 20.0},
    0.6: {0: 72.3, 2000: 61.6, 4000: 51.2, 6000: 40.9, 8000: 32.7, 10000: 25.8, 12000: 20.0},
    0.8: {6000: 42.1, 10000: 25.9, 12000: 20.1},
}


def test_thrust_map_flight_propulsion_lecture_4():
    """Equal corrected flow lapse, BPR 4.3, OPR 30, Tt4 1650 K: within 3.5 percentage points.

    3.5 pp = the design-session model's 2.9 pp maximum deviation plus about 0.5 pp of
    digitising uncertainty. A law without the ram-drag term or the density ratio would miss
    the M 0.8 or the 12,000 m points by far more.
    """
    deviations = []
    for mach, row in THRUST_MAP_PCT.items():
        for altitude_m, expected_pct in row.items():
            ratio = eng.corrected_flow_thrust_ratio(
                mach, float(altitude_m), STATIC_MACH, 0.0, 4.3, 30.0, 1650.0, 1650.0
            )
            deviations.append(abs(100.0 * ratio - expected_pct))
            assert 100.0 * ratio == pytest.approx(expected_pct, abs=3.5), (mach, altitude_m)
    print(f"\nThrust map: max deviation {max(deviations):.2f} pp over {len(deviations)} points")


def _tree_with_cfm_toc(engines, toc_thrust_n):
    """Copy of the engines tree with another CFM56 TOC thrust (negative control)."""
    cfm = engines.cfm56_5b4
    return SimpleNamespace(
        cfm56_5b4=SimpleNamespace(
            bpr_nd=cfm.bpr_nd,
            fan_diameter_m=cfm.fan_diameter_m,
            dry_weight_kg=cfm.dry_weight_kg,
            takeoff_thrust_n=cfm.takeoff_thrust_n,
            max_climb=SimpleNamespace(thrust_n=toc_thrust_n),
            cycle=cfm.cycle,
        ),
        leap_1a26=engines.leap_1a26,
        common_cycle=engines.common_cycle,
        sizing=engines.sizing,
    )


def test_takeoff_increment_not_bracketed_raises(engines):
    """A TOC/TO ratio no Delta Tt4 in [0, 400] K reaches raises ValueError (spec *Interfaces*)."""
    calibrate_propulsion(_tree_with_cfm_toc(engines, CFM_TOC_N))  # the copy itself is valid
    with pytest.raises(ValueError, match="not bracketed"):
        calibrate_propulsion(_tree_with_cfm_toc(engines, 0.9 * CFM_TO_N))


@pytest.mark.parametrize(
    ("args", "match"),
    [
        ((0.0, CFM_TOC_N, 0.78, 10668.0, 0.22), "bpr"),
        ((math.nan, CFM_TOC_N, 0.78, 10668.0, 0.22), "bpr"),
        ((11.0, 0.0, 0.78, 10668.0, 0.22), "thrust_toc_n"),
        ((11.0, CFM_TOC_N, 1.0, 10668.0, 0.22), "mach_cruise"),
        ((11.0, CFM_TOC_N, 0.0, 10668.0, 0.22), "mach_cruise"),
        ((11.0, CFM_TOC_N, 0.78, 10668.0, 0.0), "mach_v2"),
        ((11.0, CFM_TOC_N, 0.78, 25000.0, 0.22), "altitude"),
        ((11.0, CFM_TOC_N, 0.78, -10.0, 0.22), "altitude"),
    ],
)
def test_size_engine_invalid_inputs_raise(leap, sizing, calibration, args, match):
    """size_engine rejects each input outside its domain (spec *Interfaces*)."""
    with pytest.raises(ValueError, match=match):
        eng.size_engine(*args, leap, sizing, calibration)
