"""Weights against the hand values of step spec #23 *Validation* (SPECIFICATIONS §2.7).

Expected values: design session of 16 Dec 2026 (AH), recomputed by hand. Tolerance 1e-4 relative
unless stated; the remodelled cases are printed to 1e-3 kg.
"""

import dataclasses
import math
import pickle
from pathlib import Path

import pytest

from mdo.aircraft.geometry import AirframeIdentity, WingGeometry, wing
from mdo.aircraft.weights import (
    N_LIM_MAX,
    N_LIM_MIN,
    CertificateWeights,
    WeightsDiscipline,
    WingWeightReference,
    limit_load_factor,
    remodelled_wing,
    ultimate_load_factor,
    wing_weight_torenbeek_kg,
)
from mdo.common.data import load
from mdo.core.problem import Problem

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


def _fernandes_wing(area_m2, span_struct_m):
    """Return the unswept wing whose structural span and t_r / c_root = b_s / 40 are the table's."""
    return WingGeometry(
        area_m2=area_m2,
        aspect_ratio=span_struct_m**2 / area_m2,
        sweep_c4_rad=0.0,
        thickness_mean=0.12,
        taper_ratio=0.25,
        span_m=span_struct_m,
        span_total_m=span_struct_m,
        root_chord_m=1.0,
        tip_chord_m=0.25,
        mac_m=0.7,
        sweep_le_rad=0.0,
        sweep_c2_rad=0.0,
    )


@pytest.mark.parametrize(
    ("mzfw_kg", "area_m2", "span_struct_m", "published_kg"),
    [
        (180000.0, 361.6, 67.71, 32133.33),  # A340-300
        (61000.0, 122.5, 36.79, 7243.31),  # A320-200
        (57000.0, 122.5, 36.59, 6881.79),  # A320-100
    ],
)
def test_torenbeek_published(mzfw_kg, area_m2, span_struct_m, published_kg):
    """Wing weights computed by others with the same equation (step spec #129, Validation).

    E. Fernandes, FH Hamburg, 8 Jan 2000, Tabelle 2.1, p. 11: n_ult 3.75, b_s / t_r = 40. 5e-4
    relative: b_s is printed to 0.01 m, and the weight goes as about b_s**0.75.
    """
    weight_kg = wing_weight_torenbeek_kg(
        _fernandes_wing(area_m2, span_struct_m), span_struct_m / 40.0, mzfw_kg, 3.75
    )
    assert weight_kg == pytest.approx(published_kg, rel=5e-4)


def test_torenbeek_published_needs_the_mzfw():
    """Negative control: with the A320-200 MTOW the published weight is missed by over 10 %."""
    weight_kg = wing_weight_torenbeek_kg(_fernandes_wing(122.5, 36.79), 36.79 / 40.0, 77000.0, 3.75)
    assert weight_kg / 7243.31 - 1.0 > 0.10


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


W_REST_KG = 30000.0
# Spec *Interfaces*, discipline variables: name -> (unit, ref).
DISCIPLINE_INPUTS = {
    "wing_area_m2": ("m**2", 120.0),
    "aspect_ratio": ("1", 10.0),
    "sweep_c4_rad": ("rad", 0.4),
    "thickness_mean": ("1", 0.12),
    "engine_weight_kg": ("kg", 3.0e3),
    "nacelle_weight_kg": ("kg", 250.0),
    "pylon_weight_kg": ("kg", 300.0),
}
DISCIPLINE_OUTPUTS = {
    "wing_weight_kg": ("kg", 8.0e3),
    "propulsion_weight_kg": ("kg", 7.0e3),
    "oew_kg": ("kg", 4.5e4),
    "mzfw_kg": ("kg", 6.0e4),
    "mlw_kg": ("kg", 6.5e4),
}
MTOW_OUTPUT = {"mtow_kg": ("kg", 7.5e4)}


def _point(identity_tree, **changes):
    """Return the A320 wing with per-engine weights summing to 3 500 kg, plus ``changes``."""
    w = identity_tree.wing
    point = {
        "wing_area_m2": w.area_m2,
        "aspect_ratio": w.aspect_ratio_nd,
        "sweep_c4_rad": w.sweep_c4_rad,
        "thickness_mean": w.thickness_mean_nd,
        "engine_weight_kg": 2950.0,
        "nacelle_weight_kg": 250.0,
        "pylon_weight_kg": 300.0,
    }
    point.update(changes)
    return point


@pytest.fixture(scope="module")
def remodelled():
    return WeightsDiscipline(
        "remodelled", REFERENCE_DIR, W_REST_KG, prop_weight_ref_kg=2.0 * 3500.0
    )


def _check_fixed(identity_tree, variant, expected):
    discipline = WeightsDiscipline("fixed", REFERENCE_DIR, W_REST_KG, variant=variant)
    outputs = discipline.evaluate(_point(identity_tree))
    assert (outputs["mtow_kg"], outputs["mlw_kg"], outputs["mzfw_kg"]) == expected
    assert outputs["wing_weight_kg"] == pytest.approx(7432.43, rel=REL)
    assert outputs["propulsion_weight_kg"] == pytest.approx(7000.0, rel=1e-12)
    assert outputs["oew_kg"] == pytest.approx(
        W_REST_KG + outputs["wing_weight_kg"] + 7000.0, rel=1e-12
    )
    breakdown = discipline.breakdown(_point(identity_tree))
    assert breakdown.mtow_kg == expected[0]
    assert breakdown.rest_kg == W_REST_KG


def test_discipline_fixed_ceo(identity_tree):
    """Certificate weights of the ceo (78 000, 66 000, 62 500) kg and the A320 wing."""
    _check_fixed(identity_tree, "ceo", (78000.0, 66000.0, 62500.0))


def test_discipline_fixed_neo(identity_tree):
    """Certificate weights of the neo (79 000, 68 400, 65 300) kg; same wing as the ceo."""
    _check_fixed(identity_tree, "neo", (79000.0, 68400.0, 65300.0))


def test_discipline_fixed_ignores_wing(identity_tree, reference):
    """The fixed-mode wing is the reference wing whatever the wing inputs."""
    discipline = WeightsDiscipline("fixed", REFERENCE_DIR, W_REST_KG)
    base = discipline.evaluate(_point(identity_tree))
    changed = discipline.evaluate(
        _point(identity_tree, wing_area_m2=134.6, aspect_ratio=8.6, thickness_mean=0.129)
    )
    assert changed == base
    assert base["wing_weight_kg"] == reference.wing_weight_kg


def test_discipline_remodelled(identity_tree, identity, reference, remodelled):
    """Outputs equal remodelled_wing; MLW = MZFW + 3 500 kg; OEW is the sum; no MTOW."""
    point = _point(identity_tree, wing_area_m2=115.0, aspect_ratio=10.0, engine_weight_kg=3450.0)
    outputs = remodelled.evaluate(point)
    assert "mtow_kg" not in outputs
    prop_kg = 2.0 * (3450.0 + 250.0 + 300.0)
    planform = wing(115.0, 10.0, point["sweep_c4_rad"], point["thickness_mean"], identity)
    wing_kg, mzfw_kg = remodelled_wing(planform, prop_kg, 7000.0, reference)
    assert outputs["wing_weight_kg"] == wing_kg
    assert outputs["mzfw_kg"] == mzfw_kg
    assert outputs["propulsion_weight_kg"] == prop_kg
    assert outputs["mlw_kg"] == pytest.approx(mzfw_kg + 3500.0, rel=1e-12)
    assert outputs["oew_kg"] == pytest.approx(W_REST_KG + wing_kg + prop_kg, rel=1e-12)
    assert remodelled.breakdown(point).mtow_kg is None
    # The reference point returns the reference wing and the ceo MZFW.
    at_ref = remodelled.evaluate(_point(identity_tree))
    assert at_ref["wing_weight_kg"] == pytest.approx(reference.wing_weight_kg, abs=1e-6)
    assert at_ref["mzfw_kg"] == pytest.approx(62500.0, abs=1e-6)
    # variant is ignored in the remodelled mode.
    neo = WeightsDiscipline(
        "remodelled", REFERENCE_DIR, W_REST_KG, variant="neo", prop_weight_ref_kg=7000.0
    )
    assert neo.evaluate(point) == outputs


def test_discipline_variables_and_units(identity_tree, remodelled):
    """Names, units and refs of the spec table; MTOW only in the fixed mode."""
    fixed = WeightsDiscipline("fixed", REFERENCE_DIR, W_REST_KG)
    for discipline, outputs in (
        (fixed, {**DISCIPLINE_OUTPUTS, **MTOW_OUTPUT}),
        (remodelled, DISCIPLINE_OUTPUTS),
    ):
        assert {v.name: (v.unit, v.ref) for v in discipline.inputs} == DISCIPLINE_INPUTS
        assert {v.name: (v.unit, v.ref) for v in discipline.outputs} == outputs
        variables = discipline.inputs + discipline.outputs
        assert all(v.shape == () and v.lower is None and v.upper is None for v in variables)
        assert discipline.compute_partials(_point(identity_tree)) is None
        assert discipline.name == "WeightsDiscipline"


def test_discipline_from_problem_yaml(tmp_path, identity_tree, remodelled):
    """Built by the core from a problem YAML with ``class`` and ``kwargs``."""
    problem_yaml = tmp_path / "weights.yaml"
    parameters = ", ".join(
        f"{k}: {v!r}" for k, v in _point(identity_tree).items() if k != "wing_area_m2"
    )
    problem_yaml.write_text(
        "disciplines:\n"
        '  - class: "mdo.aircraft.weights:WeightsDiscipline"\n'
        "    name: weights\n"
        f"    kwargs: {{mode: remodelled, reference_dir: '{REFERENCE_DIR.as_posix()}',"
        f" w_rest_kg: {W_REST_KG}, prop_weight_ref_kg: 7000.0}}\n"
        "design_variables:\n"
        "  - {name: wing_area_m2, lower: 100.0, upper: 140.0, initial: 122.4, ref: 120.0}\n"
        "objective: {name: oew_kg, ref: 4.5e4, sense: min}\n"
        f"parameters: {{{parameters}}}\n",
        encoding="utf-8",
    )
    problem = Problem.from_yaml(problem_yaml)
    (discipline,) = problem.disciplines
    assert isinstance(discipline, WeightsDiscipline)
    assert discipline.name == "weights"
    assert discipline.mode == "remodelled"
    point = _point(identity_tree, wing_area_m2=130.0)
    assert discipline.evaluate(point) == remodelled.evaluate(point)


@pytest.mark.parametrize("variable", list(DISCIPLINE_INPUTS))
def test_discipline_finite_difference_plateau(identity_tree, remodelled, variable):
    """Central differences of oew_kg and mzfw_kg, steps 1e-3...1e-6 x ref, agree within 1e-6."""
    point = _point(identity_tree)
    ref = DISCIPLINE_INPUTS[variable][1]
    estimates: dict[str, list[float]] = {"oew_kg": [], "mzfw_kg": []}
    for step in (1e-3, 1e-4, 1e-5, 1e-6):
        h = step * ref
        plus = remodelled.evaluate({**point, variable: point[variable] + h})
        minus = remodelled.evaluate({**point, variable: point[variable] - h})
        for name, values in estimates.items():
            values.append((plus[name] - minus[name]) / (2.0 * h))
    for name, values in estimates.items():
        scale = max(abs(v) for v in values)
        assert scale > 0.0, (name, values)
        assert (max(values) - min(values)) / scale < 1e-6, (name, values)


def test_discipline_picklable(identity_tree, remodelled):
    """The instance keeps only numbers and frozen dataclasses, so it pickles."""
    point = _point(identity_tree)
    for discipline in (remodelled, WeightsDiscipline("fixed", REFERENCE_DIR, W_REST_KG)):
        clone = pickle.loads(pickle.dumps(discipline))
        assert clone.evaluate(point) == discipline.evaluate(point)
        assert all(
            value is None or isinstance(value, (str, int, float)) or dataclasses.is_dataclass(value)
            for value in vars(discipline).values()
        )


def test_discipline_invalid_construction_raises():
    """Unknown mode or variant, non-positive w_rest_kg, remodelled without the reference."""
    with pytest.raises(ValueError, match="mode must be one of"):
        WeightsDiscipline("sized", REFERENCE_DIR, W_REST_KG)
    with pytest.raises(ValueError, match="variant must be one of"):
        WeightsDiscipline("fixed", REFERENCE_DIR, W_REST_KG, variant="a321")
    for bad in (0.0, -1.0, math.nan):
        with pytest.raises(ValueError, match="w_rest_kg"):
            WeightsDiscipline("fixed", REFERENCE_DIR, bad)
    for bad in (None, 0.0, -1.0, math.nan):
        with pytest.raises(ValueError, match="prop_weight_ref_kg"):
            WeightsDiscipline("remodelled", REFERENCE_DIR, W_REST_KG, prop_weight_ref_kg=bad)
    # Controls: the same arguments with the one fault removed construct.
    WeightsDiscipline("fixed", REFERENCE_DIR, W_REST_KG, variant="neo")
    WeightsDiscipline("remodelled", REFERENCE_DIR, W_REST_KG, prop_weight_ref_kg=7000.0)


def test_certificate_override(identity_tree):
    """Given weights replace the certificate ones; OEW does not move; misuse is rejected."""
    given = CertificateWeights(mtow_kg=73500.0, mlw_kg=66000.0, mzfw_kg=60915.935)
    base = WeightsDiscipline("fixed", REFERENCE_DIR, W_REST_KG).evaluate(_point(identity_tree))
    out = WeightsDiscipline("fixed", REFERENCE_DIR, W_REST_KG, certificate=given).evaluate(
        _point(identity_tree)
    )
    assert (out["mtow_kg"], out["mlw_kg"], out["mzfw_kg"]) == (73500.0, 66000.0, 60915.935)
    assert out["oew_kg"] == base["oew_kg"]
    with pytest.raises(ValueError, match="only for the fixed mode"):
        WeightsDiscipline(
            "remodelled", REFERENCE_DIR, W_REST_KG, prop_weight_ref_kg=7000.0, certificate=given
        )
    for field in ("mtow_kg", "mlw_kg", "mzfw_kg"):
        bad = dataclasses.replace(given, **{field: 0.0})
        with pytest.raises(ValueError, match=f"certificate.{field}"):
            WeightsDiscipline("fixed", REFERENCE_DIR, W_REST_KG, certificate=bad)
