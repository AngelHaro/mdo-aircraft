"""Turbofan design-point cycle against primer Table 3 and the prototype (primer §3.4).

Expected values: step spec #18 *Validation*, recomputed in the design session from the primer
prototype ``docs/primer/scripts/make_artifacts.py`` (``turbofan``) with a golden-section FPR;
the looser Done-when tolerances are primer Table 3 as printed (3 significant digits).
"""

import math
import re

import numpy as np
import pytest

from mdo.aircraft.propulsion import cycle
from mdo.aircraft.propulsion.cycle import (
    CycleTechnology,
    InfeasibleCycleError,
    cycle_point,
)
from mdo.common.constants import LHV_KEROSENE_J_KG

MACH = 0.78
H_FL350_M = 10668.0  # 35000 ft
G_PER_KN_S = 1e6  # kg/(N s) -> g/(kN s)

BASE = CycleTechnology()
PLUS_2_PTS = CycleTechnology(eta_is_fan=0.92, eta_is_comp=0.90, eta_is_turb=0.92)

# name, (bpr, opr, tt4_K), tech, FPR*, TSFC g/(kN s), Fs m/s, eta_0, eta_p, Table 3 TSFC, FPR
VALIDATION = [
    ("cfm56", (5.7, 32.0, 1450.0), BASE, 1.8516, 15.179, 175.12, 0.3544, 0.7161, 15.2, 1.85),
    ("leap", (11.0, 40.0, 1550.0), BASE, 1.4890, 13.752, 115.65, 0.3912, 0.7887, 13.8, 1.49),
    (
        "leap+2",
        (11.0, 40.0, 1550.0),
        PLUS_2_PTS,
        1.5565,
        13.034,
        123.82,
        0.4127,
        0.7830,
        13.0,
        1.55,
    ),
]
IDS = [row[0] for row in VALIDATION]

# Tolerances of *Validation*: the design-session values are given to 4-5 digits and the ISA
# constants of mdo.common differ from the prototype's by < 1e-5 relative.
TOL_TSFC_G_KN_S = 0.01
TOL_FPR = 0.002
TOL_FS_M_S = 0.3
TOL_ETA = 0.002
# Done when (primer Table 3, 3 significant digits).
TOL_TABLE3_TSFC_G_KN_S = 0.1
TOL_TABLE3_FPR = 0.02


def _assert_validation_row(point, tsfc, fs, eta0, etap) -> None:
    assert point.tsfc_kg_Ns * G_PER_KN_S == pytest.approx(tsfc, abs=TOL_TSFC_G_KN_S)
    assert point.specific_thrust_m_s == pytest.approx(fs, abs=TOL_FS_M_S)
    assert point.eta_overall == pytest.approx(eta0, abs=TOL_ETA)
    assert point.eta_propulsive == pytest.approx(etap, abs=TOL_ETA)


@pytest.mark.parametrize(
    ("name", "engine", "tech", "fpr", "tsfc", "fs", "eta0", "etap", "t3_tsfc", "t3_fpr"),
    VALIDATION,
    ids=IDS,
)
def test_cycle_point_matches_prototype(
    name, engine, tech, fpr, tsfc, fs, eta0, etap, t3_tsfc, t3_fpr
) -> None:
    """At the fixed FPR* of *Validation* the cycle reproduces the prototype's numbers.

    Catches a wrong station equation, constant or efficiency default (each moves TSFC by more
    than 0.01 g/(kN s)).
    """
    bpr, opr, tt4_K = engine
    point = cycle_point(MACH, H_FL350_M, bpr, fpr, opr, tt4_K, tech)
    _assert_validation_row(point, tsfc, fs, eta0, etap)
    assert point.fpr_at_bound is False


@pytest.mark.parametrize(("name", "engine", "tech", "fpr"), [r[:4] for r in VALIDATION], ids=IDS)
def test_efficiency_identities(name, engine, tech, fpr) -> None:
    """eta_0 = c0 / (TSFC LHV) and eta_th eta_p = eta_0, to round-off (definitions, primer §3.4).

    Catches an eta_overall written with a different flow basis than TSFC (factor 1 + BPR).
    """
    bpr, opr, tt4_K = engine
    p = cycle_point(MACH, H_FL350_M, bpr, fpr, opr, tt4_K, tech)
    assert p.eta_overall == pytest.approx(p.c0_m_s / (p.tsfc_kg_Ns * LHV_KEROSENE_J_KG), rel=1e-12)
    assert p.eta_thermal * p.eta_propulsive == pytest.approx(p.eta_overall, rel=1e-12)
    # Physical bounds of the efficiencies and of the jets (propulsive efficiency < 1 needs jets
    # faster than flight).
    assert 0.0 < p.eta_overall < p.eta_propulsive < 1.0
    assert p.c9_m_s > p.c0_m_s and p.c19_m_s > p.c0_m_s


@pytest.mark.parametrize(
    ("args", "check"),
    [
        ((MACH, H_FL350_M, 5.7, 1.85, 32.0, 700.0), "Tt4 <= Tt3"),
        ((MACH, H_FL350_M, 11.0, 3.5, 40.0, 1550.0), "Tt5_is <= 0"),
        ((MACH, H_FL350_M, 12.0, 1.8, 40.0, 1550.0), "pt5 <= p0"),
        ((MACH, H_FL350_M, 5.7, 0.5, 32.0, 1450.0), "pt13 <= p0"),
        ((MACH, H_FL350_M, 5.7, 1.05, 10.0, 600.0), "Fs <= 0"),
    ],
    ids=["tt4_le_tt3", "tt5is_le_0", "pt5_le_p0", "pt13_le_p0", "fs_le_0"],
)
def test_infeasible_points_raise(args, check) -> None:
    """Each of the five feasibility checks fires on its own case (*Validation* controls)."""
    with pytest.raises(InfeasibleCycleError, match=re.escape(check)):
        cycle_point(*args)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mach": -0.1},
        {"mach": 0.0},
        {"altitude_m": math.nan},
        {"altitude_m": -1.0},
        {"altitude_m": 20001.0},
        {"bpr": -0.5},
        {"bpr": math.inf},
        {"fpr": 0.0},
        {"opr": math.nan},
        {"tt4_K": -1450.0},
    ],
)
def test_invalid_inputs_raise(kwargs) -> None:
    """Inputs outside the domain raise ValueError, not InfeasibleCycleError.

    Sea level and BPR 0 are inside the domain; design_point needs BPR > 0. The spec's sea-level
    point (BPR 5.7, FPR 1.85, OPR 32, Tt4 1450 K) passes the domain checks but is infeasible at
    Tt0 = 323 K (pt5 = 24.5 kPa < p0), so it must fail as InfeasibleCycleError on pt5; with
    Tt4 = 1700 K the same sea-level point evaluates.
    """
    base = {"mach": MACH, "altitude_m": H_FL350_M, "bpr": 5.7, "fpr": 1.85, "opr": 32.0}
    base["tt4_K"] = 1450.0
    base.update(kwargs)
    with pytest.raises(ValueError) as excinfo:
        cycle_point(**base)
    assert not isinstance(excinfo.value, InfeasibleCycleError)

    with pytest.raises(InfeasibleCycleError, match=re.escape("pt5 <= p0")):
        cycle_point(MACH, 0.0, 5.7, 1.85, 32.0, 1450.0)  # in the ISA domain, but infeasible
    assert cycle_point(MACH, 0.0, 5.7, 1.85, 32.0, 1700.0).tsfc_kg_Ns > 0.0
    cycle_point(MACH, H_FL350_M, 0.0, 1.85, 32.0, 1450.0)  # turbojet limit is allowed
    with pytest.raises(ValueError):
        cycle.design_point(MACH, H_FL350_M, 0.0, 32.0, 1450.0)


# --- design_point (P2) ---


@pytest.mark.parametrize(
    ("name", "engine", "tech", "fpr", "tsfc", "fs", "eta0", "etap", "t3_tsfc", "t3_fpr"),
    VALIDATION,
    ids=IDS,
)
def test_design_point_table3(name, engine, tech, fpr, tsfc, fs, eta0, etap, t3_tsfc, t3_fpr):
    """Primer Table 3: FPR* and TSFC of the three engines (Done when) and *Validation* values."""
    bpr, opr, tt4_K = engine
    point = cycle.design_point(MACH, H_FL350_M, bpr, opr, tt4_K, tech)
    assert point.tsfc_kg_Ns * G_PER_KN_S == pytest.approx(t3_tsfc, abs=TOL_TABLE3_TSFC_G_KN_S)
    assert point.fpr == pytest.approx(t3_fpr, abs=TOL_TABLE3_FPR)
    assert point.fpr == pytest.approx(fpr, abs=TOL_FPR)
    _assert_validation_row(point, tsfc, fs, eta0, etap)
    assert point.fpr_at_bound is False


@pytest.mark.parametrize(("name", "engine", "tech"), [r[:3] for r in VALIDATION], ids=IDS)
def test_fpr_is_a_minimum(name, engine, tech) -> None:
    """TSFC at FPR* +- 0.01 is larger than at FPR*: an interior minimum, not a bracket edge."""
    bpr, opr, tt4_K = engine
    best = cycle.design_point(MACH, H_FL350_M, bpr, opr, tt4_K, tech)
    for d_fpr in (-0.01, 0.01):
        other = cycle_point(MACH, H_FL350_M, bpr, best.fpr + d_fpr, opr, tt4_K, tech)
        assert other.tsfc_kg_Ns > best.tsfc_kg_Ns


def _tsfc_design(bpr: float) -> float:
    return cycle.design_point(MACH, H_FL350_M, bpr, 40.0, 1550.0).tsfc_kg_Ns


def _tsfc_grid_251(bpr: float) -> float:
    """Return the prototype's optimum: best of a 251-point FPR grid (``best_fpr``)."""
    best = math.inf
    for fpr in np.linspace(1.15, 2.4, 251):
        try:
            best = min(best, cycle_point(MACH, H_FL350_M, bpr, fpr, 40.0, 1550.0).tsfc_kg_Ns)
        except InfeasibleCycleError:
            continue
    return best


def test_tsfc_smooth_in_bpr() -> None:
    """TSFC(BPR) of design_point is smooth, so finite differences in BPR are usable.

    Envelope theorem: at the optimum dTSFC/dFPR = 0, so d TSFC*/d BPR equals the partial
    derivative of cycle_point at fixed FPR* (preflight: -0.13476 g/(kN s) per unit BPR). The
    negative control shows the check can fail: the prototype's quantised 251-point grid gives
    -0.13088 (2.9 % off).
    """
    bprs = np.round(np.arange(5.7, 12.0 + 1e-9, 0.1), 10)
    tsfc = np.array([_tsfc_design(b) for b in bprs])
    assert np.all(np.diff(tsfc) < 0.0)
    second = np.abs(tsfc[2:] - 2.0 * tsfc[1:-1] + tsfc[:-2])
    assert np.all(second < 1e-3 * tsfc[1:-1])

    bpr0 = 11.0
    derivs = [
        (_tsfc_design(bpr0 + h) - _tsfc_design(bpr0 - h)) / (2.0 * h) for h in (1e-2, 1e-3, 1e-4)
    ]
    for d in derivs[1:]:
        assert d == pytest.approx(derivs[0], rel=1e-5)

    fpr_star = cycle.design_point(MACH, H_FL350_M, bpr0, 40.0, 1550.0).fpr
    h = 1e-4

    def tsfc_fixed_fpr(bpr: float) -> float:
        return cycle_point(MACH, H_FL350_M, bpr, fpr_star, 40.0, 1550.0).tsfc_kg_Ns

    partial = (tsfc_fixed_fpr(bpr0 + h) - tsfc_fixed_fpr(bpr0 - h)) / (2.0 * h)
    for d in derivs:
        assert d == pytest.approx(partial, rel=1e-4)
    assert partial * G_PER_KN_S == pytest.approx(-0.13476, rel=1e-3)  # preflight value

    # Negative control: the 251-point grid misses the derivative by more than 1 %.
    h_grid = 1e-2
    d_grid = (_tsfc_grid_251(bpr0 + h_grid) - _tsfc_grid_251(bpr0 - h_grid)) / (2.0 * h_grid)
    assert abs(d_grid / partial - 1.0) > 0.01


def test_bound_flag() -> None:
    """CFM56-like with fpr_bounds (1.15, 1.30): optimum (1.85 unbounded) clipped to 1.30."""
    point = cycle.design_point(MACH, H_FL350_M, 5.7, 32.0, 1450.0, fpr_bounds=(1.15, 1.30))
    assert point.fpr_at_bound is True
    assert point.fpr == pytest.approx(1.30, abs=1e-5)


def test_no_feasible_fpr_raises() -> None:
    """With Tt4 below Tt3 every FPR of the sweep is infeasible: design_point raises."""
    with pytest.raises(InfeasibleCycleError, match="no feasible FPR"):
        cycle.design_point(MACH, H_FL350_M, 5.7, 32.0, 700.0)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"fpr_bounds": (1.5, 1.2)},
        {"fpr_bounds": (0.0, 2.0)},
        {"fpr_bounds": (1.15, math.nan)},
        {"fpr_tol": 0.0},
    ],
    ids=["reversed", "zero_lower", "nan_upper", "zero_tol"],
)
def test_design_point_invalid_search_args_raise(kwargs) -> None:
    """Each rejection of the FPR bounds and tolerance fires (negative controls)."""
    with pytest.raises(ValueError):
        cycle.design_point(MACH, H_FL350_M, 5.7, 32.0, 1450.0, **kwargs)


def test_bound_flag_lower() -> None:
    """CFM56-like with fpr_bounds (1.9, 2.4): optimum (1.85 unbounded) clipped to 1.9."""
    point = cycle.design_point(MACH, H_FL350_M, 5.7, 32.0, 1450.0, fpr_bounds=(1.9, 2.4))
    assert point.fpr_at_bound is True
    assert point.fpr == pytest.approx(1.9, abs=1e-5)


def test_infeasible_fpr_inside_bracket_counts_as_inf() -> None:
    """Bracket crossing the feasibility edge still converges to the feasible minimum.

    BPR 12, OPR 40, Tt4 1550 K is infeasible from FPR 1.60 (pt5 <= p0). With bounds
    (1.15, 11.15) the sweep step is 0.4, the bracket is [1.15, 1.95] and the first
    golden-section point 1.15 + 0.618 * 0.8 = 1.644 is infeasible; the optimum must equal the
    one found with the default bounds (bracket fully feasible) within the FPR tolerance.
    """
    x2_first = 1.15 + (math.sqrt(5.0) - 1.0) / 2.0 * 0.8
    with pytest.raises(InfeasibleCycleError, match=re.escape("pt5 <= p0")):
        cycle_point(MACH, H_FL350_M, 12.0, x2_first, 40.0, 1550.0)
    reference = cycle.design_point(MACH, H_FL350_M, 12.0, 40.0, 1550.0)
    wide = cycle.design_point(MACH, H_FL350_M, 12.0, 40.0, 1550.0, fpr_bounds=(1.15, 11.15))
    assert wide.fpr == pytest.approx(reference.fpr, abs=1e-5)
    assert wide.fpr_at_bound is False


# --- Independent oracles (review of queue A) ---------------------------------------------------
# The tests above compare with the primer prototype, which shares the equations of the module.
# These use analytical results of the ideal cycle instead (Mattingly, *Elements of Gas Turbine
# Propulsion*, ch. 5 ideal cycle analysis; Cumpsty, *Jet Propulsion*, ch. 5).

IDEAL = CycleTechnology(
    eta_is_fan=1.0,
    eta_is_comp=1.0,
    eta_is_turb=1.0,
    pi_inlet=1.0,
    pi_burner=1.0,
    eta_mech=1.0,
    eta_burner=1.0,
)


@pytest.mark.parametrize(("bpr", "fpr", "opr"), [(5.7, 1.6, 32.0), (11.0, 1.4, 40.0)])
def test_ideal_cycle_thermal_efficiency_is_brayton(bpr: float, fpr: float, opr: float) -> None:
    """Ideal components: eta_th = 1 - 1/(tau_r tau_c), up to the fuel mass in the jet.

    Brayton neglects the fuel mass added in the combustor; the module carries it, so the two
    differ by O(f) (f ~ 0.02 here): 6e-5 relative at these points, inside the 1e-3 tolerance.
    """
    p = cycle_point(MACH, H_FL350_M, bpr, fpr, opr, 1450.0, IDEAL)
    gx = (1.4 - 1.0) / 1.4
    tau_r = 1.0 + 0.2 * MACH**2
    assert p.eta_thermal == pytest.approx(1.0 - 1.0 / (tau_r * opr**gx), rel=1e-3)


def test_ideal_cycle_conserves_energy() -> None:
    """Ideal cycle: the jet kinetic-energy gain is eta_th times the fuel heat.

    eta_mech = eta_burner = 1, and the gain is computed from the velocities, not from
    eta_overall / eta_propulsive.
    """
    p = cycle_point(MACH, H_FL350_M, 5.7, 1.6, 32.0, 1450.0, IDEAL)
    f = p.fuel_air_ratio
    d_ke = 0.5 * ((1.0 + f) * p.c9_m_s**2 + 5.7 * p.c19_m_s**2 - 6.7 * p.c0_m_s**2)
    assert d_ke / (f * LHV_KEROSENE_J_KG) == pytest.approx(p.eta_thermal, rel=1e-12)


@pytest.mark.parametrize("bpr", [5.7, 11.0])
def test_ideal_optimum_fpr_equalises_jet_velocities(bpr: float) -> None:
    """Ideal turbofan: the TSFC optimum at fixed BPR has equal core and bypass jet velocities.

    Lagrange condition on thrust at fixed jet energy. The bounds are widened so that the optimum
    is interior; the golden-section search must find c9 = c19.
    """
    point = cycle.design_point(MACH, H_FL350_M, bpr, 32.0, 1450.0, IDEAL, fpr_bounds=(1.05, 6.0))
    assert not point.fpr_at_bound
    assert point.c9_m_s == pytest.approx(point.c19_m_s, rel=1e-6)


@pytest.mark.parametrize(
    "field", ["eta_is_fan", "eta_is_comp", "eta_is_turb", "pi_inlet", "pi_burner", "eta_mech"]
)
@pytest.mark.parametrize("value", [0.0, -0.9, 90.0, 1.0001, math.nan])
def test_cycle_technology_out_of_range_raises(field: str, value: float) -> None:
    with pytest.raises(ValueError, match=f"CycleTechnology.{field}"):
        CycleTechnology(**{field: value})


def test_cached_design_point_is_exact() -> None:
    """The point from memory equals the uncached search bit for bit; every input is in the key."""
    base = {
        "mach": MACH,
        "altitude_m": H_FL350_M,
        "bpr": 11.0,
        "opr": 40.0,
        "tt4_K": 1550.0,
        "tech": BASE,
        "fpr_bounds": (1.15, 2.4),
        "fpr_tol": 1e-6,
    }
    changes = [
        {},
        {"mach": 0.76},
        {"altitude_m": 11277.6},
        {"bpr": math.nextafter(11.0, 12.0)},  # the smallest change is another engine
        {"opr": 38.0},
        {"tt4_K": 1500.0},
        {"tech": PLUS_2_PTS},
        {"fpr_bounds": (1.2, 2.0)},
        {"fpr_tol": 1e-4},
    ]
    assert set().union(*changes) == set(base)
    cycle._design_point.cache_clear()
    for change in changes:
        kwargs = base | change
        direct = cycle._design_point.__wrapped__(**kwargs)
        assert cycle.design_point(**kwargs) == direct
        assert cycle.design_point(**kwargs) == direct
    info = cycle._design_point.cache_info()
    assert (info.misses, info.hits) == (len(changes), len(changes))
