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
    form_factor_body,
    form_factor_lifting,
    skin_friction_turbulent,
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
