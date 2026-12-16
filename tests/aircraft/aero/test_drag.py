"""Drag build-up, Oswald factor, drag divergence, wave drag and polar (step spec #22).

Expected values: step spec #22 *Validation* (design-session script of 16 Dec 2026 with the
formulas of *Interfaces*), A320 point at M 0.78, 10 668 m ISA. Tolerance 2e-3 relative unless
stated: the *Validation* values are printed to 5-6 significant digits.
"""

import dataclasses
import math
from pathlib import Path

import pytest

from mdo.aircraft import geometry
from mdo.aircraft.aero.drag import (
    X_TMAX_CHORD,
    AirframeAero,
    DragFactorFits,
    drag_coefficient,
    drag_divergence_mach,
    form_factor_body,
    form_factor_lifting,
    oswald_factor,
    skin_friction_turbulent,
    wave_drag,
    zero_lift_drag,
)
from mdo.common.atmosphere import dynamic_viscosity_pa_s, isa
from mdo.common.data import load

REFERENCE_DIR = Path(__file__).resolve().parents[3] / "config" / "reference"
REL = 2e-3
MACH = 0.78
ALTITUDE_M = 10668.0


@pytest.fixture(scope="module")
def trees():
    names = ("a320_identity", "a320_design_data", "engines", "a320_airbus_ac")
    return {name: load(REFERENCE_DIR / f"{name}.yaml") for name in names}


@pytest.fixture(scope="module")
def fits():
    return DragFactorFits.from_reference(load(REFERENCE_DIR / "datcom_drag_factors.yaml"))


@pytest.fixture(scope="module")
def a320(trees):
    """Wing, identity, and per engine (nacelle, wetted areas, airframe) at the A320 point."""
    tree = trees["a320_identity"]
    identity = geometry.AirframeIdentity.from_reference(tree)
    w = tree.wing
    wing = geometry.wing(
        w.area_m2, w.aspect_ratio_nd, w.sweep_c4_rad, w.thickness_mean_nd, identity
    )
    calibration = geometry.calibrate_nacelle_length(identity, trees["engines"])
    per_engine = {}
    for engine in ("cfm56_5b4", "leap_1a26"):
        installation = geometry.installation_from_reference(
            trees["a320_airbus_ac"], trees["engines"], engine
        )
        fan_m = getattr(trees["engines"], engine).fan_diameter_m
        nac = geometry.nacelle(fan_m, installation, calibration)
        wetted = geometry.wetted_areas(wing, nac, identity)
        airframe = AirframeAero.from_reference(
            tree, trees["a320_design_data"], trees["engines"], wetted
        )
        per_engine[engine] = (nac, wetted, airframe)
    return wing, per_engine


@pytest.fixture(scope="module")
def cfm_cd0(a320, fits):
    wing, per_engine = a320
    nac, wetted, airframe = per_engine["cfm56_5b4"]
    return zero_lift_drag(wing, nac, wetted, airframe, fits, MACH, ALTITUDE_M)


def _reynolds_per_m() -> float:
    state = isa(ALTITUDE_M)
    mu = dynamic_viscosity_pa_s(state.temperature_K)
    return state.density_kg_m3 * MACH * state.speed_of_sound_m_s / mu


def test_skin_friction_hand_value():
    """0.455/(log10 Re)**2.58 at the wing and fuselage Reynolds numbers of *Validation*."""
    assert skin_friction_turbulent(2.47546e7) == pytest.approx(2.60828e-3, rel=REL)
    assert skin_friction_turbulent(2.30119e8) == pytest.approx(1.89870e-3, rel=REL)
    assert skin_friction_turbulent(1.0e7) == pytest.approx(0.455 / 7.0**2.58, rel=1e-14)
    for bad in (1.0e3, 0.0, -5.0, math.nan):
        with pytest.raises(ValueError, match="reynolds"):
            skin_friction_turbulent(bad)


def test_form_factors_hand_values():
    """AAF slide 13 by hand: wing t/c 0.119, fuselage 37.57/3.95, CFM56 nacelle l/t 14.842."""
    assert form_factor_lifting(0.119) == pytest.approx(1.0 + 1.2 * 0.119 + 0.0200533921, rel=1e-14)
    assert form_factor_lifting(0.119, l_factor=2.0) == pytest.approx(1.2580533921, rel=1e-14)
    assert form_factor_body(37.57 / 3.95) == pytest.approx(1.0935084, rel=1e-7)
    assert form_factor_body(14.842335) == pytest.approx(1.0554562, rel=1e-7)
    for bad in (0.0, 0.3, -0.1, math.nan):
        with pytest.raises(ValueError, match="thickness_ratio"):
            form_factor_lifting(bad)
    for bad in (1.0, 0.5, math.inf):
        with pytest.raises(ValueError, match="fineness_ratio"):
            form_factor_body(bad)


def test_fit_residuals(fits):
    """Residual gates of the Decisions and the design-session values of *Validation*."""
    assert fits.r_ls_max_residual <= 0.010
    assert fits.r_wb_max_residual <= 0.025
    assert fits.r_ls_max_residual == pytest.approx(0.00686, rel=REL)
    assert fits.r_wb_max_residual == pytest.approx(0.01931, rel=REL)
    assert len(fits.r_ls_coeffs) == 10  # (i, j), i + j <= 3
    assert len(fits.r_wb_coeffs) == 4 * 7
    assert fits.re_clamp == pytest.approx((3.047e6, 5.927e8), rel=1e-3)
    assert fits.log10_re_bounds[0] < math.log10(fits.re_clamp[0])
    assert fits.log10_re_bounds[1] > math.log10(fits.re_clamp[1])


def test_fits_at_a320_points(fits):
    """R_LS at the wing's 0.35 c sweep (23.753 deg) and R_WB at the fuselage Re, M 0.78."""
    assert fits.r_ls(MACH, math.cos(math.radians(23.753))) == pytest.approx(1.23931, rel=REL)
    assert fits.r_wb(MACH, 2.30119e8) == pytest.approx(1.01458, rel=REL)
    # Trend of the chart: R_LS grows with Mach and with cos L at the A320 condition.
    assert fits.r_ls(0.80, 0.9) > fits.r_ls(0.60, 0.9) > fits.r_ls(0.25, 0.9)
    assert fits.r_ls(0.80, 0.95) > fits.r_ls(0.80, 0.6)


def test_fits_clamp_and_reject(fits):
    """Mach and Re are clamped to the data range; cos L_tmax outside [0.5, 1] raises."""
    assert fits.r_ls(0.10, 0.9) == fits.r_ls(0.25, 0.9)
    assert fits.r_ls(0.95, 0.9) == fits.r_ls(0.90, 0.9)
    assert fits.r_wb(0.10, 1e8) == fits.r_wb(0.25, 1e8)
    assert fits.r_wb(0.95, 1e8) == fits.r_wb(0.90, 1e8)
    lo, hi = fits.re_clamp
    assert fits.r_wb(0.78, lo / 10.0) == fits.r_wb(0.78, lo)
    assert fits.r_wb(0.78, hi * 10.0) == fits.r_wb(0.78, hi)
    for bad in (0.4, 0.499, 1.001):
        with pytest.raises(ValueError, match="cos_sweep_tmax"):
            fits.r_ls(0.78, bad)


def test_a320_cruise_cd0_components(a320, fits, cfm_cd0):
    """Every component of the *Validation* build-up, CFM56-5B4 nacelle."""
    wing, per_engine = a320
    _, _, airframe = per_engine["cfm56_5b4"]
    re_per_m = _reynolds_per_m()
    assert re_per_m * wing.mac_m == pytest.approx(2.47546e7, rel=REL)
    assert re_per_m * airframe.fuselage_length_m == pytest.approx(2.30119e8, rel=REL)
    sweep_tmax = geometry.sweep_at_chord(
        X_TMAX_CHORD, wing.sweep_c4_rad, wing.aspect_ratio, wing.taper_ratio
    )
    assert math.degrees(sweep_tmax) == pytest.approx(23.753, rel=REL)
    assert cfm_cd0.r_ls_wing == pytest.approx(1.23931, rel=REL)
    assert cfm_cd0.wing == pytest.approx(6.23974e-3, rel=REL)
    assert cfm_cd0.fuselage == pytest.approx(6.21876e-3, rel=REL)
    assert cfm_cd0.r_wb == pytest.approx(1.01458, rel=REL)
    assert airframe.horizontal_tail.mac_m == pytest.approx(2.78119, rel=REL)
    assert airframe.vertical_tail.mac_m == pytest.approx(3.76209, rel=REL)
    assert cfm_cd0.horizontal_tail == pytest.approx(1.86723e-3, rel=REL)
    assert cfm_cd0.vertical_tail == pytest.approx(1.51175e-3, rel=REL)
    assert cfm_cd0.lip_thickness_m == pytest.approx(0.25, rel=REL)
    assert cfm_cd0.nacelles == pytest.approx(1.11556e-3, rel=REL)
    assert cfm_cd0.total == pytest.approx(0.0171347, rel=REL)
    # Total is the documented combination of the fields.
    combined = (
        cfm_cd0.r_wb * (cfm_cd0.wing + cfm_cd0.fuselage)
        + cfm_cd0.horizontal_tail
        + cfm_cd0.vertical_tail
        + cfm_cd0.nacelles
    )
    assert cfm_cd0.total == pytest.approx(combined, rel=1e-14)


def test_a320_cd0_in_aaf_range(cfm_cd0):
    """AAF tema 5 typical C_D0 of transports, 0.014-0.020 (primer Table 4)."""
    assert 0.014 <= cfm_cd0.total <= 0.020


def test_leap_nacelle_term_reported(a320, fits, cfm_cd0):
    """LEAP-1A26 nacelle (D 2.6 m, L 4.2376 m): reported, not gated; printed with ``-s``."""
    wing, per_engine = a320
    nac, wetted, airframe = per_engine["leap_1a26"]
    leap = zero_lift_drag(wing, nac, wetted, airframe, fits, MACH, ALTITUDE_M)
    print(
        f"\nLEAP nacelles: t_lip {leap.lip_thickness_m:.5f} m, "
        f"l/t {nac.length_m / leap.lip_thickness_m:.3f}, term {leap.nacelles:.5e}, "
        f"C_D0 {leap.total:.6f} (CFM56 {cfm_cd0.total:.6f})"
    )
    assert nac.diameter_m == pytest.approx(2.6, rel=REL)
    assert nac.length_m == pytest.approx(4.2376, rel=REL)
    assert leap.lip_thickness_m == pytest.approx(0.38638, rel=REL)
    assert nac.length_m / leap.lip_thickness_m == pytest.approx(10.967, rel=REL)
    assert leap.nacelles == pytest.approx(1.57141e-3, rel=REL)
    assert leap.total - cfm_cd0.total == pytest.approx(leap.nacelles - cfm_cd0.nacelles, rel=1e-9)


def test_k_cd0_scales_total(a320, fits, cfm_cd0):
    """k_cd0 multiplies the total only; the components are before k_cd0."""
    wing, per_engine = a320
    nac, wetted, airframe = per_engine["cfm56_5b4"]
    scaled = zero_lift_drag(wing, nac, wetted, airframe, fits, MACH, ALTITUDE_M, k_cd0=1.1)
    assert scaled.total == pytest.approx(1.1 * cfm_cd0.total, rel=1e-14)
    assert scaled.k_cd0 == 1.1
    for name in ("wing", "fuselage", "horizontal_tail", "vertical_tail", "nacelles", "r_wb"):
        assert getattr(scaled, name) == getattr(cfm_cd0, name), name


def test_invalid_inputs_raise(a320, fits):
    """Mach outside (0, 1), k_cd0 <= 0, lip <= 0 and cos L_tmax < 0.5 raise (negative controls)."""
    wing, per_engine = a320
    nac, wetted, airframe = per_engine["cfm56_5b4"]
    for mach in (0.0, 1.0, -0.2, math.nan):
        with pytest.raises(ValueError, match="mach"):
            zero_lift_drag(wing, nac, wetted, airframe, fits, mach, ALTITUDE_M)
    for k in (0.0, -1.0):
        with pytest.raises(ValueError, match="k_cd0"):
            zero_lift_drag(wing, nac, wetted, airframe, fits, MACH, ALTITUDE_M, k_cd0=k)
    no_lip = dataclasses.replace(airframe, highlight_to_fan_ratio=1.25)
    with pytest.raises(ValueError, match="lip"):
        zero_lift_drag(wing, nac, wetted, no_lip, fits, MACH, ALTITUDE_M)
    with pytest.raises(ValueError, match="cos_sweep_tmax"):
        fits.r_ls(0.78, 0.4)


SWEEP_C4_RAD = math.radians(24.9667)


def test_oswald_a320(a320):
    """Nita-Scholz without k_e,M at the A320 wing: e 0.832994 (1e-4), inside AAF's 0.75-0.85."""
    wing, _ = a320
    e = oswald_factor(wing, 3.95)
    assert e == pytest.approx(0.832994, rel=1e-4)
    assert 0.75 <= e <= 0.85
    # Hand pieces of *Validation*: Dl -0.180557, f 2.08540e-3, k_e,F 1 - 2 (d_F/b)**2.
    delta = -0.357 + 0.45 * math.exp(-0.0375 * 24.9667)
    assert delta == pytest.approx(-0.180557, rel=1e-5)
    x = 0.25 - delta
    f = 0.0524 * x**4 - 0.15 * x**3 + 0.1659 * x**2 - 0.0706 * x + 0.0119
    assert f == pytest.approx(2.08540e-3, rel=1e-4)
    k_f = 1.0 - 2.0 * (3.95 / wing.span_m) ** 2
    assert e == pytest.approx(k_f * 0.873 / (1.0 + f * 9.4), rel=1e-12)
    # Trends: a wider fuselage and a larger AR lower e.
    assert oswald_factor(wing, 5.0) < e
    assert oswald_factor(dataclasses.replace(wing, aspect_ratio=12.0), 3.95) < e


def test_drag_divergence_hand_values():
    """Torenbeek 7-38 roots of *Validation* (1e-6 absolute); M_DD < 0.78 with the mean t/c."""
    cases = {
        (1.15, 0.4): 0.779063,
        (1.15, 0.5): 0.761723,
        (1.15, 0.6): 0.743791,
        (1.12, 0.5): 0.744042,
        (1.12, 0.6): 0.725548,
    }
    for (m_star, cl), expected in cases.items():
        mdd = drag_divergence_mach(0.119, cl, SWEEP_C4_RAD, m_star)
        assert mdd == pytest.approx(expected, abs=1e-6), (m_star, cl)
        assert mdd < 0.78
    # t/c 0.108742 is the section that diverges at M 0.78 (C_L 0.5, M* 1.15).
    assert drag_divergence_mach(0.108742, 0.5, SWEEP_C4_RAD, 1.15) == pytest.approx(0.78, abs=1e-5)
    # Trends: a thinner section diverges later; at zero lift so does a more swept wing (at
    # C_L 0.5 the -C_L/(4 cos**2 L) term of M' wins and M_DD falls with sweep: reported in the PR).
    base = drag_divergence_mach(0.119, 0.5, SWEEP_C4_RAD, 1.15)
    assert drag_divergence_mach(0.10, 0.5, SWEEP_C4_RAD, 1.15) > base
    zero_lift = drag_divergence_mach(0.119, 0.0, SWEEP_C4_RAD, 1.15)
    assert drag_divergence_mach(0.119, 0.0, SWEEP_C4_RAD + 0.05, 1.15) > zero_lift


def test_drag_divergence_no_root_raises():
    """Negative controls: M' <= 0.40 (C_L 3), C_L < 0, and a section too thick for M >= 0.40."""
    with pytest.raises(ValueError, match="M'"):
        drag_divergence_mach(0.119, 3.0, 0.43575, 1.15)
    with pytest.raises(ValueError, match="cl"):
        drag_divergence_mach(0.119, -0.1, 0.43575, 1.15)
    with pytest.raises(ValueError, match="too large"):
        drag_divergence_mach(0.7, 0.5, 0.43575, 1.15)


def test_wave_drag_values_and_continuity():
    """AAF/Lock wave drag values (1e-12 abs); value and slope continuous at M_DD - 0.1 and M_DD."""
    mdd = 0.761723
    assert wave_drag(mdd, mdd) == pytest.approx(0.002, abs=1e-12)
    assert wave_drag(mdd + 0.05, mdd) == pytest.approx(0.0101250, abs=1e-12)
    assert wave_drag(mdd - 0.1, mdd) == pytest.approx(0.0, abs=1e-12)
    assert wave_drag(mdd - 0.3, mdd) == 0.0
    h = 1e-6
    for m0 in (mdd - 0.1, mdd):
        left = (wave_drag(m0, mdd) - wave_drag(m0 - h, mdd)) / h
        right = (wave_drag(m0 + h, mdd) - wave_drag(m0, mdd)) / h
        assert wave_drag(m0 + 1e-12, mdd) == pytest.approx(wave_drag(m0 - 1e-12, mdd), abs=1e-12)
        assert right == pytest.approx(left, abs=1e-4 * max(1.0, abs(left)))
    # Slope at M_DD: d/dM 0.002 (1 + x/0.1)**4 = 0.08 at x = 0.
    assert (wave_drag(mdd + h, mdd) - wave_drag(mdd - h, mdd)) / (2 * h) == pytest.approx(
        0.08, rel=1e-6
    )


def test_polar_hand_value():
    """C_L 0.5, C_D0 0.0171347, e 0.832994, AR 9.4, C_DW 0: C_D 0.0272984."""
    cd = drag_coefficient(0.5, 0.0171347, 0.832994, 9.4, 0.0)
    assert cd - 0.0171347 == pytest.approx(0.0101637, rel=REL)
    assert cd == pytest.approx(0.0272984, rel=REL)
    assert drag_coefficient(0.5, 0.0171347, 0.832994, 9.4, 0.001) == pytest.approx(
        cd + 0.001, rel=1e-14
    )
