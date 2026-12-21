"""Question 3 problem against step spec #116 *Validation*.

Oracles: the committed neo of question 2 (``results/q2_mission_mix/optimum.json``) and question 2's
own code run here; the A320 drag-divergence datum and the Airbus AC approach speed and landing
lengths of the neo; the prototype optima of the design session (``2.11-question3.md``).
"""

import dataclasses
import json
import math
from pathlib import Path

import numpy
import pytest

from mdo.aircraft import question3
from mdo.aircraft.aero.discipline import AeroDiscipline
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.geometry import AirframeIdentity, wing
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft.model import (
    RemodelSettings,
    build_aircraft,
    propulsion_group_weight_kg,
    solve_aircraft,
)
from mdo.aircraft.performance import landing_field_length_m
from mdo.aircraft.question2_mix import neo_reference_mix
from mdo.aircraft.weights import (
    WeightsDiscipline,
    WingWeightReference,
    remodelled_wing,
    wing_weight_torenbeek_kg,
)
from mdo.common.data import load

REPO_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_DIR / "config"
REFERENCE_DIR = CONFIG_DIR / "reference"
FD_STEP = 1e-5  # the step the study of #36 chose
NEO_AS_BUILT_KG = 3305.3260553414743  # results/q2_mission_mix/optimum.json#neo_as_built


@pytest.fixture(scope="module")
def knobs():
    calibration = CONFIG_DIR / "calibration"
    return load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml")


@pytest.fixture(scope="module")
def mix():
    return load_mission_mix(REFERENCE_DIR)


@pytest.fixture(scope="module")
def neo_design():
    return question3._neo_design(REFERENCE_DIR)


def _neo_values(knobs, mix, settings, design):
    return question3._mission_set(knobs, mix, settings, REFERENCE_DIR).compute(design)


def test_neo_reproduces_question2(knobs, mix, neo_design):
    """The anchored mode with RemodelSettings() is the model of question 2 at the neo."""
    committed = json.loads(
        (REPO_DIR / "results" / "q2_mission_mix" / "optimum.json").read_text(encoding="utf-8")
    )["neo_as_built"]["trip_fuel_kg"]
    assert committed == NEO_AS_BUILT_KG
    values = _neo_values(knobs, mix, RemodelSettings(), neo_design)
    fuel_kg = float(values["weighted_trip_fuel_kg"])
    print(f"\nanchored neo: {fuel_kg!r} kg")
    assert fuel_kg == pytest.approx(committed, rel=1e-6)
    q2 = neo_reference_mix(knobs, mix, FD_STEP, REFERENCE_DIR).as_built
    assert fuel_kg == pytest.approx(q2.trip_fuel_kg, rel=1e-9)


def test_anchored_weights_at_neo(knobs, mix, neo_design):
    """At the A320 wing with the LEAP the anchored weights are the neo certificate."""
    certificate = load(REFERENCE_DIR / "a320neo.yaml").weights_max
    values = _neo_values(knobs, mix, RemodelSettings(), neo_design)
    assert float(values["mzfw_kg"]) == pytest.approx(certificate.mzfw_kg, abs=1e-6)
    assert float(values["mlw_kg"]) == pytest.approx(certificate.mlw_kg, abs=1e-6)
    design = solve_aircraft(
        build_aircraft("neo", "anchored", "A", reference_dir=REFERENCE_DIR, knobs=knobs)
    ).values
    assert float(design["mtow_kg"]) == pytest.approx(certificate.mtow_kg, abs=1e-6)
    assert float(design["mzfw_kg"]) == pytest.approx(certificate.mzfw_kg, abs=1e-6)
    assert float(design["mlw_kg"]) == pytest.approx(certificate.mlw_kg, abs=1e-6)


def test_anchored_weights_follow_the_wing(knobs):
    """A larger wing moves MZFW and MLW by the change of the wing weight; MTOW stays."""
    certificate = load(REFERENCE_DIR / "a320neo.yaml").weights_max
    discipline = WeightsDiscipline(
        "anchored",
        REFERENCE_DIR,
        w_rest_kg=knobs.w_rest_kg,
        variant="neo",
        prop_weight_ref_kg=propulsion_group_weight_kg("leap_1a26", REFERENCE_DIR),
    )
    prop_kg = propulsion_group_weight_kg("leap_1a26", REFERENCE_DIR) / 2.0
    inputs = {
        "wing_area_m2": 130.0,
        "aspect_ratio": 9.4,
        "sweep_c4_rad": math.radians(25.0),
        "thickness_mean": 0.119,
        "engine_weight_kg": prop_kg,
        "nacelle_weight_kg": 0.0,
        "pylon_weight_kg": 0.0,
    }
    out = discipline.compute(inputs)
    change_kg = out["wing_weight_kg"] - discipline.reference.wing_weight_kg
    assert change_kg > 100.0
    assert out["mzfw_kg"] == pytest.approx(certificate.mzfw_kg + change_kg, abs=1e-6)
    assert out["mlw_kg"] == pytest.approx(certificate.mlw_kg + change_kg, abs=1e-6)
    assert out["mtow_kg"] == certificate.mtow_kg


def _reference():
    identity = load(REFERENCE_DIR / "a320_identity.yaml")
    return identity, WingWeightReference.from_reference(
        identity, load(REFERENCE_DIR / "a320ceo.yaml")
    )


@pytest.mark.parametrize("k", [0.8, 1.2])
def test_wing_weight_factor(k):
    """The factor k scales the change of the wing weight; there is none at the A320 wing."""
    identity_tree, ref = _reference()
    identity = AirframeIdentity.from_reference(identity_tree)
    w = identity_tree.wing
    prop_kg = 7000.0
    a320 = wing(w.area_m2, w.aspect_ratio_nd, w.sweep_c4_rad, w.thickness_mean_nd, identity)
    for factor in (1.0, k):
        wing_kg, _ = remodelled_wing(a320, prop_kg, prop_kg, ref, factor)
        assert wing_kg == pytest.approx(ref.wing_weight_kg, abs=1e-6)
    larger = wing(130.0, 10.0, w.sweep_c4_rad, 0.112, identity)
    plain_kg, _ = remodelled_wing(larger, prop_kg, prop_kg, ref)
    wing_kg, mzfw_kg = remodelled_wing(larger, prop_kg, prop_kg, ref, k)
    # The defining equation, evaluated apart.
    root = ref.root_to_mean_thickness * larger.thickness_mean
    torenbeek_kg = wing_weight_torenbeek_kg(larger, root, mzfw_kg, ref.n_ult)
    assert wing_kg - ref.wing_weight_kg == pytest.approx(
        k * (torenbeek_kg - ref.wing_weight_kg), abs=1e-6
    )
    assert mzfw_kg == pytest.approx(ref.mzfw_kg + wing_kg - ref.wing_weight_kg, abs=1e-9)
    # The change scales with k to within the weak feedback of the MZFW (W_ref**0.7).
    ratio = (wing_kg - ref.wing_weight_kg) / (plain_kg - ref.wing_weight_kg)
    print(f"\nk {k}: change ratio {ratio}")
    assert ratio == pytest.approx(k, rel=0.05)
    assert (ratio - 1.0) * (k - 1.0) > 0.0


def test_wing_weight_factor_bad_arguments(knobs):
    identity_tree, ref = _reference()
    w = identity_tree.wing
    a320 = wing(
        w.area_m2,
        w.aspect_ratio_nd,
        w.sweep_c4_rad,
        w.thickness_mean_nd,
        AirframeIdentity.from_reference(identity_tree),
    )
    for bad in (0.0, -1.0, math.nan):
        with pytest.raises(ValueError, match="k_wing_weight"):
            remodelled_wing(a320, 7000.0, 7000.0, ref, bad)
    with pytest.raises(ValueError, match="k_wing_weight"):
        WeightsDiscipline("fixed", REFERENCE_DIR, knobs.w_rest_kg, k_wing_weight=1.1)
    with pytest.raises(ValueError, match="prop_weight_ref_kg"):
        WeightsDiscipline("anchored", REFERENCE_DIR, knobs.w_rest_kg, variant="neo")
    with pytest.raises(ValueError, match="only for the fixed mode"):
        build_aircraft(
            "neo",
            "anchored",
            reference_dir=REFERENCE_DIR,
            weights=load(REFERENCE_DIR / "a320neo.yaml").weights_max,
        )
    settings = dataclasses.replace(RemodelSettings(), k_wing_weight=1.1)
    with pytest.raises(ValueError, match="k_wing_weight"):
        build_aircraft("neo", "fixed", reference_dir=REFERENCE_DIR, settings=settings)


def test_mission_set_extra_outputs(knobs, mix):
    with pytest.raises(ValueError, match="extra output"):
        question3.MissionSet(mix, knobs, (1.0, 1e6), REFERENCE_DIR, extra_outputs=("nope",))
    with pytest.raises(ValueError, match="extra output"):
        question3.MissionSet(mix, knobs, (1.0, 1e6), REFERENCE_DIR, extra_outputs=("oew_kg",))


def test_default_settings(knobs):
    """Korn's kappa on the A320 datum and the landing-lift factor of the neo's V_REF."""
    settings = question3.default_settings(knobs, REFERENCE_DIR)
    assert settings.kappa == pytest.approx(0.9306121, abs=1e-6)
    assert settings.k_cl_max_landing == pytest.approx(1.088646, abs=1e-5)
    assert settings.k_cl_max_landing == pytest.approx((137.2 / 131.5) ** 2, rel=1e-3)
    assert (settings.k_wing_weight, settings.k_climb_thrust) == (1.0, 1.0)


def test_neo_korn(knobs, mix, neo_design):
    """The neo of question 3 under default_settings (prototype, 3 300.6668 kg)."""
    settings = question3.default_settings(knobs, REFERENCE_DIR)
    fuel_kg = float(_neo_values(knobs, mix, settings, neo_design)["weighted_trip_fuel_kg"])
    print(f"\nneo with Korn: {fuel_kg!r} kg")
    assert fuel_kg == pytest.approx(3300.6668, rel=1e-6)


def test_climb_thrust_factor(knobs, mix, neo_design):
    """k_climb_thrust scales the ceiling ratios and nothing else."""
    base = question3.default_settings(knobs, REFERENCE_DIR)
    plain = _neo_values(knobs, mix, base, neo_design)
    k = 1.05
    scaled = _neo_values(knobs, mix, dataclasses.replace(base, k_climb_thrust=k), neo_design)
    ceilings = ("thrust_ceiling_ratio_requirement", "thrust_ceiling_ratio_missions")
    for name in ceilings:
        assert numpy.asarray(scaled[name]) == pytest.approx(
            k * numpy.asarray(plain[name]), rel=1e-12
        )
    for name, value in plain.items():
        if name not in ceilings:
            assert numpy.array_equal(numpy.asarray(scaled[name]), numpy.asarray(value)), name


def test_landing_lengths_of_the_neo(knobs):
    """Outside the fit: the AC landing lengths of the neo at 62.5, 65 and 67.4 t within 1 %."""
    settings = question3.default_settings(knobs, REFERENCE_DIR)
    table = load(REFERENCE_DIR / "a320_airbus_ac.yaml").field_performance
    table = table.landing_isa_neo_leap1a.alt_0kft
    w = load(REFERENCE_DIR / "a320_identity.yaml").wing
    inputs = {
        "wing_area_m2": w.area_m2,
        "aspect_ratio": w.aspect_ratio_nd,
        "sweep_c4_rad": w.sweep_c4_rad,
        "thickness_mean": w.thickness_mean_nd,
        "fan_diameter_m": load(REFERENCE_DIR / "engines.yaml").leap_1a26.fan_diameter_m,
        "mach_cruise": 0.78,
        "altitude_cruise_m": 10668.0,
        "cl_cruise": 0.5,
    }

    def residuals(k_cl):
        aero = AeroDiscipline(
            "leap_1a26", REFERENCE_DIR, knobs.m_star, knobs.k_cd0, k_cl_max_landing=k_cl
        )
        cl_land = float(aero.compute(inputs)["cl_max_landing"])
        return [
            landing_field_length_m(weight_kg, w.area_m2, cl_land, knobs.k_landing) / length_m - 1.0
            for weight_kg, length_m in zip(
                table.landing_weight_kg, table.field_length_m, strict=True
            )
        ]

    plain = residuals(1.0)
    print(f"\nwithout the factor {plain}, with it {residuals(settings.k_cl_max_landing)}")
    # Negative control: question 1's checks.landing_neo_sl_* without the factor.
    assert plain == pytest.approx([0.0855, 0.0904, 0.0939], abs=1e-4)
    assert all(abs(r) <= 0.01 for r in residuals(settings.k_cl_max_landing))
