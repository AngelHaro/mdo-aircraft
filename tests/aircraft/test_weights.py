"""Weights against the hand values of step spec #23 *Validation* (SPECIFICATIONS §2.7).

Expected values: design session of 16 Dec 2026 (AH), recomputed by hand. Tolerance 1e-4 relative
unless stated; the remodelled cases are printed to 1e-3 kg.
"""

import dataclasses
import math
from pathlib import Path

import pytest

from mdo.aircraft.geometry import AirframeIdentity, wing
from mdo.aircraft.weights import (
    N_LIM_MAX,
    N_LIM_MIN,
    WingWeightReference,
    limit_load_factor,
    remodelled_wing,
    ultimate_load_factor,
    wing_weight_torenbeek_kg,
)
from mdo.common.data import load

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "config" / "reference"
REL = 1e-4


@pytest.fixture(scope="module")
def identity_tree():
    return load(REFERENCE_DIR / "a320_identity.yaml")


@pytest.fixture(scope="module")
def ceo_tree():
    return load(REFERENCE_DIR / "a320ceo.yaml")


@pytest.fixture(scope="module")
def identity(identity_tree):
    return AirframeIdentity.from_reference(identity_tree)


@pytest.fixture(scope="module")
def a320_wing(identity_tree, identity):
    w = identity_tree.wing
    return wing(w.area_m2, w.aspect_ratio_nd, w.sweep_c4_rad, w.thickness_mean_nd, identity)


@pytest.fixture(scope="module")
def reference(identity_tree, ceo_tree):
    return WingWeightReference.from_reference(identity_tree, ceo_tree)


def _formula(mtow_kg):
    """CS 25.337(b) before the bounds, W in lb."""
    return 2.1 + 24000.0 / (mtow_kg / 0.45359237 + 10000.0)


@pytest.mark.parametrize(
    ("mtow_kg", "formula", "formula_abs", "expected"),
    [
        (73500.0, 2.2395, 5e-5, 2.5),
        (78000.0, 2.2319, 5e-5, 2.5),
        # Printed 2.2306; the formula gives 2.23032 (the printed value is 2.8e-4 off).
        (79000.0, 2.2306, 5e-4, 2.5),
        (30000.0, 2.415, 5e-4, 2.5),
        (1000.0, 4.07, 5e-3, 3.8),
        (17000.0, 2.605, 5e-4, 2.605),  # exam MCV 2023 Extraordinario
    ],
)
def test_limit_load_factor_cs25_337(mtow_kg, formula, formula_abs, expected):
    """Formula values (tolerance: half a unit of the last printed digit) and the bounded result."""
    assert _formula(mtow_kg) == pytest.approx(formula, abs=formula_abs)
    result = limit_load_factor(mtow_kg)
    if expected in (N_LIM_MIN, N_LIM_MAX):
        assert result == expected  # exact bound
    else:
        assert result == pytest.approx(expected, abs=5e-4)
        assert N_LIM_MIN < result < N_LIM_MAX


def test_ultimate_load_factor():
    """CS 25.303: 1.5 x 2.5 over the whole A320 MTOW band."""
    assert ultimate_load_factor(73500.0) == pytest.approx(3.75, rel=1e-12)
    assert ultimate_load_factor(79000.0) == pytest.approx(3.75, rel=1e-12)


def test_a320_wing_torenbeek(a320_wing):
    """Structural span, root thickness and the A320 wing weight at MZFW and at MTOW."""
    span_struct_m = a320_wing.span_m / math.cos(a320_wing.sweep_c2_rad)
    assert span_struct_m == pytest.approx(36.5552, rel=REL)
    assert math.degrees(a320_wing.sweep_c2_rad) == pytest.approx(21.889, rel=REL)
    root_ratio = 0.1515
    assert root_ratio * a320_wing.root_chord_m == pytest.approx(0.874701, rel=REL)
    w_mzfw = wing_weight_torenbeek_kg(a320_wing, root_ratio, 62500.0, 3.75)
    assert w_mzfw == pytest.approx(7432.43, rel=REL)
    assert w_mzfw / 62500.0 == pytest.approx(0.1189, abs=5e-5)
    # The slide's form with W_to: reported only, +16.8 %.
    w_mtow = wing_weight_torenbeek_kg(a320_wing, root_ratio, 78000.0, 3.75)
    assert w_mtow == pytest.approx(8679.0, abs=0.5)
    assert w_mtow / w_mzfw - 1.0 == pytest.approx(0.168, abs=5e-4)


def test_wing_reference_from_files(reference):
    """The reference is the identity wing at the ceo maximum MZFW with n_ult = 3.75."""
    assert reference.mzfw_kg == 62500.0
    assert reference.n_ult == pytest.approx(3.75, rel=1e-12)
    assert reference.root_to_mean_thickness == pytest.approx(15.15 / 11.9, rel=1e-12)
    assert reference.wing_weight_kg == pytest.approx(7432.43, rel=REL)


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf])
def test_invalid_inputs_raise(a320_wing, bad):
    """Non-positive or non-finite inputs raise ValueError."""
    with pytest.raises(ValueError, match="mtow_kg"):
        limit_load_factor(bad)
    with pytest.raises(ValueError, match="mtow_kg"):
        ultimate_load_factor(bad)
    with pytest.raises(ValueError, match="root_thickness_ratio"):
        wing_weight_torenbeek_kg(a320_wing, bad, 62500.0, 3.75)
    with pytest.raises(ValueError, match="reference_weight_kg"):
        wing_weight_torenbeek_kg(a320_wing, 0.1515, bad, 3.75)
    with pytest.raises(ValueError, match="n_ult"):
        wing_weight_torenbeek_kg(a320_wing, 0.1515, 62500.0, bad)


PROP_REF_KG = 7000.0  # any value: only prop_weight_kg - prop_weight_ref_kg enters


def test_remodelled_identity(a320_wing, reference):
    """The A320 wing with the reference propulsion returns the reference (1e-6 kg)."""
    wing_kg, mzfw_kg = remodelled_wing(a320_wing, PROP_REF_KG, PROP_REF_KG, reference)
    assert wing_kg == pytest.approx(reference.wing_weight_kg, abs=1e-6)
    assert mzfw_kg == pytest.approx(reference.mzfw_kg, abs=1e-6)


@pytest.mark.parametrize(
    ("area_m2", "aspect_ratio", "sweep_c4_deg", "thickness", "delta_prop_kg", "expected"),
    [
        (122.4, 9.4, 24.9667, 0.119, 0.0, (7432.426, 62500.000)),
        (122.4, 9.4, 24.9667, 0.119, 1000.0, (7522.971, 63590.545)),
        (115.0, 10.0, 24.9667, 0.119, 0.0, (7440.265, 62507.839)),
        (122.4, 9.4, 27.9667, 0.119, 0.0, (7620.261, 62687.835)),
        (122.4, 9.4, 24.9667, 0.109, 0.0, (7649.264, 62716.838)),
        (134.6, 8.6, 24.9667, 0.129, 0.0, (7253.594, 62321.167)),
    ],
)
def test_remodelled_cases(
    identity, reference, area_m2, aspect_ratio, sweep_c4_deg, thickness, delta_prop_kg, expected
):
    """Validation cases (W_w, MZFW), 1e-3 kg; MZFW - W_w moves only with the propulsion."""
    planform = wing(area_m2, aspect_ratio, math.radians(sweep_c4_deg), thickness, identity)
    wing_kg, mzfw_kg = remodelled_wing(
        planform, PROP_REF_KG + delta_prop_kg, PROP_REF_KG, reference
    )
    assert wing_kg == pytest.approx(expected[0], abs=1e-3)
    assert mzfw_kg == pytest.approx(expected[1], abs=1e-3)
    payload_kg = mzfw_kg - wing_kg - delta_prop_kg
    assert payload_kg == pytest.approx(reference.mzfw_kg - reference.wing_weight_kg, abs=1e-6)


def test_remodelled_snowball_derivative(a320_wing, reference):
    """Secant of the wing weight over +1 000 kg of propulsion: 0.090545 kg/kg (1e-4 relative)."""
    base_kg, _ = remodelled_wing(a320_wing, PROP_REF_KG, PROP_REF_KG, reference)
    heavy_kg, _ = remodelled_wing(a320_wing, PROP_REF_KG + 1000.0, PROP_REF_KG, reference)
    assert (heavy_kg - base_kg) / 1000.0 == pytest.approx(0.090545, rel=REL)


def test_remodelled_not_bracketed_raises(a320_wing, reference):
    """No positive MZFW in the bracket: ValueError (negative control)."""
    with pytest.raises(ValueError, match="not bracketed"):
        remodelled_wing(a320_wing, PROP_REF_KG - 1e6, PROP_REF_KG, reference)
    # Control: a moderate change of propulsion is bracketed.
    remodelled_wing(a320_wing, PROP_REF_KG - 1e3, PROP_REF_KG, reference)
    # A reference whose wing weight puts the root outside [0.3, 3] x W_ref also raises.
    far = dataclasses.replace(reference, wing_weight_kg=reference.wing_weight_kg / 10.0)
    with pytest.raises(ValueError, match="not bracketed"):
        remodelled_wing(a320_wing, PROP_REF_KG, PROP_REF_KG, far)
