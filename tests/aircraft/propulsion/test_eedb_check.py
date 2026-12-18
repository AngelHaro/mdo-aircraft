"""Independent check of the two cycles against the ICAO Engine Emissions Databank (issue 32B).

Decision D-AH-20261218-1330-1-eedb-engine-check: the hypothesis of #33 ("the LEAP TSFC of the
model is too high") is tested against official sea-level static (SLS) data of both engines. No
model input reads the ``icao_eedb`` blocks; these tests only fix the documented numbers of the
check, so that a later change of the cycle (question 2) shows its effect on them.

TSFC at a certification mode = fuel flow / thrust at that mode (definition of TSFC, primer §3.4;
the databank gives the fuel flow of each LTO mode and the rated thrust).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from mdo.aircraft.propulsion.cycle import CycleTechnology, design_point
from mdo.aircraft.propulsion.engine import (
    FPR_TOL,
    STATIC_MACH,
    EngineData,
    calibrate_propulsion,
)
from mdo.common.data import load

ENGINES_YAML = Path(__file__).resolve().parents[3] / "config" / "reference" / "engines.yaml"
NAMES = ("cfm56_5b4", "leap_1a26")
# Cruise point of the check: M 0.78 at FL350, the cruise of the FCOM table used in #28/#30.
CRUISE_MACH = 0.78
CRUISE_ALTITUDE_M = 10668.0
# Values documented in docs/knowledge/spec/2.11-question1.md, *Engine check against ICAO data*.
EEDB_RATIO = 0.75751
MODEL_SLS_RATIO = 0.74164
CRUISE_RATIO = 0.85871
ANCHORED_CRUISE_RATIO = {"eedb_opr_bpr": 0.87230, "model_opr_bpr": 0.89448}
REL_DOC = 5e-5  # documented values: 4 decimals in the docs, 5 significant figures here


@pytest.fixture(scope="module")
def engines():
    return load(ENGINES_YAML)


@pytest.fixture(scope="module")
def takeoff_increment_k(engines):
    return calibrate_propulsion(engines).takeoff_tt4_increment_K


def _eedb_tsfc_kg_ns(engines, name: str) -> float:
    data = getattr(engines, name).icao_eedb
    return data.fuel_flow_takeoff_kg_s / data.rated_thrust_n


def _shifted(tech: CycleTechnology, delta: float) -> CycleTechnology:
    """Shift the three isentropic efficiencies by the same amount (diagnostic construct)."""
    return replace(
        tech,
        eta_is_fan=tech.eta_is_fan + delta,
        eta_is_comp=tech.eta_is_comp + delta,
        eta_is_turb=tech.eta_is_turb + delta,
    )


def _sls_tsfc_kg_ns(engine: EngineData, tt4_K: float, bpr: float, opr: float, tech) -> float:
    return design_point(STATIC_MACH, 0.0, bpr, opr, tt4_K, tech, fpr_tol=FPR_TOL).tsfc_kg_Ns


def _anchor_delta(
    engines, name: str, tt4_K: float, bpr: float, opr: float, target_kg_ns: float | None = None
) -> float:
    """Efficiency shift whose SLS take-off TSFC equals the databank one; bisection to 1e-12.

    ``target_kg_ns`` defaults to the ``icao_eedb`` block of ``name``.
    """
    engine = EngineData.from_reference(engines, name)
    target = _eedb_tsfc_kg_ns(engines, name) if target_kg_ns is None else target_kg_ns

    def residual(delta: float) -> float:
        return _sls_tsfc_kg_ns(engine, tt4_K, bpr, opr, _shifted(engine.tech, delta)) - target

    lo, hi = -0.09, 0.06  # TSFC falls as the efficiencies rise; both ends feasible
    assert residual(lo) > 0.0 > residual(hi)
    while hi - lo > 1e-12:
        mid = 0.5 * (lo + hi)
        if residual(mid) > 0.0:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _cruise_tsfc_kg_ns(engines, name: str, tech: CycleTechnology) -> float:
    engine = EngineData.from_reference(engines, name)
    bpr = getattr(engines, name).bpr_nd
    return design_point(
        CRUISE_MACH,
        CRUISE_ALTITUDE_M,
        bpr,
        engine.opr,
        engine.tt4_climb_K,
        tech,
        fpr_tol=FPR_TOL,
    ).tsfc_kg_Ns


def test_eedb_blocks_loaded(engines):
    cfm, leap = (getattr(engines, name).icao_eedb for name in NAMES)
    assert (cfm.pressure_ratio_nd, cfm.bpr_nd) == (27.69, 5.9)
    assert (leap.pressure_ratio_nd, leap.bpr_nd) == (33.3, 11.1)
    assert cfm.rated_thrust_n == pytest.approx(120.11e3)
    assert leap.rated_thrust_n == pytest.approx(120.6e3)
    assert (cfm.fuel_flow_takeoff_kg_s, leap.fuel_flow_takeoff_kg_s) == (1.132, 0.861)
    assert (cfm.fuel_flow_climb_out_kg_s, leap.fuel_flow_climb_out_kg_s) == (0.935, 0.710)
    assert cfm.source.status == leap.source.status == "verified"


def test_model_does_not_undercredit_leap_at_sls(engines, takeoff_increment_k):
    """At SLS take-off the model already gives the LEAP a larger advantage than the databank."""
    eedb = _eedb_tsfc_kg_ns(engines, "leap_1a26") / _eedb_tsfc_kg_ns(engines, "cfm56_5b4")
    model = {}
    for name in NAMES:
        engine = EngineData.from_reference(engines, name)
        tt4_K = engine.tt4_climb_K + takeoff_increment_k
        model[name] = _sls_tsfc_kg_ns(
            engine, tt4_K, getattr(engines, name).bpr_nd, engine.opr, engine.tech
        )
    ratio = model["leap_1a26"] / model["cfm56_5b4"]
    assert eedb == pytest.approx(EEDB_RATIO, rel=REL_DOC)
    assert ratio == pytest.approx(MODEL_SLS_RATIO, rel=REL_DOC)
    assert ratio < eedb


@pytest.mark.parametrize("variant", sorted(ANCHORED_CRUISE_RATIO))
def test_anchoring_to_eedb_raises_cruise_ratio(engines, takeoff_increment_k, variant):
    """Anchored to official data the LEAP's cruise advantage shrinks: #33 hypothesis rejected."""
    current, anchored = {}, {}
    for name in NAMES:
        engine = EngineData.from_reference(engines, name)
        data = getattr(engines, name)
        bpr, opr = (
            (data.icao_eedb.bpr_nd, data.icao_eedb.pressure_ratio_nd)
            if variant == "eedb_opr_bpr"
            else (data.bpr_nd, engine.opr)
        )
        delta = _anchor_delta(engines, name, engine.tt4_climb_K + takeoff_increment_k, bpr, opr)
        current[name] = _cruise_tsfc_kg_ns(engines, name, engine.tech)
        anchored[name] = _cruise_tsfc_kg_ns(engines, name, _shifted(engine.tech, delta))
    ratio_now = current["leap_1a26"] / current["cfm56_5b4"]
    ratio_anchored = anchored["leap_1a26"] / anchored["cfm56_5b4"]
    assert ratio_now == pytest.approx(CRUISE_RATIO, rel=REL_DOC)
    assert ratio_anchored == pytest.approx(ANCHORED_CRUISE_RATIO[variant], rel=REL_DOC)
    assert ratio_anchored > ratio_now


# The other CFM56-5B4 standards of the databank (ICAO EEDB issue 32B, EASA xlsx, read 2026-12-18):
# UID: (rated thrust N, take-off fuel flow kg/s, pressure ratio, bypass ratio). Only the three
# rated at 120.1 kN match the take-off thrust of engines.yaml (12 010 daN, -5B4/P, since #20); the
# two original standards (2CM014 -5B4, 2CM018 -5B4/2) are rated at 117.9 kN.
CFM_STANDARDS_120KN = {
    "3CM021": (120.1e3, 1.14, 27.7, 5.9),  # CFM56-5B4/2P
    "3CM026": (120.11e3, 1.132, 27.69, 5.9),  # CFM56-5B4/P, the one in engines.yaml
    "01P08CM105": (120.1e3, 1.142, 27.3, 5.7),  # CFM56-5B4/3 (Tech Insertion)
}


@pytest.mark.parametrize("uid", sorted(CFM_STANDARDS_120KN))
@pytest.mark.parametrize("variant", sorted(ANCHORED_CRUISE_RATIO))
def test_verdict_holds_for_every_120kn_cfm_standard(engines, takeoff_increment_k, uid, variant):
    """The anchored cruise ratio rises for every CFM56-5B4 standard rated like engines.yaml."""
    thrust_n, fuel_kg_s, opr_eedb, bpr_eedb = CFM_STANDARDS_120KN[uid]
    tsfc = {}
    for name, target_kg_ns, eedb_opr_bpr in (
        ("leap_1a26", None, None),
        ("cfm56_5b4", fuel_kg_s / thrust_n, (bpr_eedb, opr_eedb)),
    ):
        engine = EngineData.from_reference(engines, name)
        data = getattr(engines, name)
        if variant == "eedb_opr_bpr":
            bpr, opr = eedb_opr_bpr or (data.icao_eedb.bpr_nd, data.icao_eedb.pressure_ratio_nd)
        else:
            bpr, opr = data.bpr_nd, engine.opr
        tt4_K = engine.tt4_climb_K + takeoff_increment_k
        delta = _anchor_delta(engines, name, tt4_K, bpr, opr, target_kg_ns)
        tsfc[name] = _cruise_tsfc_kg_ns(engines, name, _shifted(engine.tech, delta))
    assert tsfc["leap_1a26"] / tsfc["cfm56_5b4"] > CRUISE_RATIO
