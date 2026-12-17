"""AeroDiscipline against the module functions and the core contract (step spec #22, P4).

Expected values: the outputs are the functions of ``drag.py`` and ``highlift.py`` at the A320
point (exact); finite differences check the smoothness the optimiser needs.
"""

import pickle
from pathlib import Path

import pytest

from mdo.aircraft import geometry
from mdo.aircraft.aero.buffet import BuffetSeed, BuffetWing, buffet_cl
from mdo.aircraft.aero.discipline import AeroDiscipline
from mdo.aircraft.aero.drag import (
    AirframeAero,
    DragFactorFits,
    drag_coefficient,
    drag_divergence_mach,
    oswald_factor,
    wave_drag,
    zero_lift_drag,
)
from mdo.aircraft.aero.highlift import HighLiftModel, calibrate_high_lift, cl_max
from mdo.common.data import load
from mdo.core.problem import Problem

REFERENCE_DIR = Path(__file__).resolve().parents[3] / "config" / "reference"
A320_POINT = {
    "wing_area_m2": 122.4,
    "aspect_ratio": 9.4,
    "sweep_c4_rad": 0.43575,
    "thickness_mean": 0.119,
    "fan_diameter_m": 1.73482,
    "mach_cruise": 0.78,
    "altitude_cruise_m": 10668.0,
    "cl_cruise": 0.5,
}
# Spec *Interfaces*, discipline variables: name -> (unit, ref).
INPUTS = {
    "wing_area_m2": ("m**2", 120.0),
    "aspect_ratio": ("1", 10.0),
    "sweep_c4_rad": ("rad", 0.4),
    "thickness_mean": ("1", 0.12),
    "fan_diameter_m": ("m", 2.0),
    "mach_cruise": ("1", 1.0),
    "altitude_cruise_m": ("m", 1.0e4),
    "cl_cruise": ("1", 0.5),
}
OUTPUTS = {
    "cd0": ("1", 0.02),
    "oswald": ("1", 1.0),
    "mach_dd": ("1", 1.0),
    "cd_wave": ("1", 1.0e-3),
    "cd": ("1", 0.03),
    "lift_to_drag": ("1", 18.0),
    "cl_max_clean": ("1", 1.3),
    "cl_max_takeoff": ("1", 2.0),
    "cl_max_landing": ("1", 2.7),
    "cl_buffet": ("1", 0.9),
    "cl_max_approach": ("1", 2.5),
    "cd0_low_speed": ("1", 0.02),
}
# (input, output) pairs whose 1e-3 x ref step carries an O(h**2) truncation error above 1e-5
# relative (measured 7.0e-5, 1.9e-5, 2.0e-5; the 1e-4 step gives 100 times less): their plateau
# is checked on 1e-4...1e-6 and the row is reported in the PR.
TRUNCATION_PAIRS = {
    ("mach_cruise", "cd"),
    ("mach_cruise", "lift_to_drag"),
    ("cl_cruise", "lift_to_drag"),
}
LANDING_INDEPENDENT = {
    "mach_cruise",
    "altitude_cruise_m",
    "cl_cruise",
    "fan_diameter_m",
    "thickness_mean",
}


@pytest.fixture(scope="module")
def cfm_discipline():
    return AeroDiscipline("cfm56_5b4", REFERENCE_DIR, m_star=1.15)


def _by_functions(engine: str, point: dict, m_star: float = 1.15) -> dict:
    """Return the outputs of the module functions, built from the reference files anew."""
    tree = load(REFERENCE_DIR / "a320_identity.yaml")
    design_data = load(REFERENCE_DIR / "a320_design_data.yaml")
    engines = load(REFERENCE_DIR / "engines.yaml")
    airbus_ac = load(REFERENCE_DIR / "a320_airbus_ac.yaml")
    identity = geometry.AirframeIdentity.from_reference(tree)
    w = geometry.wing(
        point["wing_area_m2"],
        point["aspect_ratio"],
        point["sweep_c4_rad"],
        point["thickness_mean"],
        identity,
    )
    installation = geometry.installation_from_reference(airbus_ac, engines, engine)
    calibration = geometry.calibrate_nacelle_length(identity, engines)
    nac = geometry.nacelle(point["fan_diameter_m"], installation, calibration)
    wetted = geometry.wetted_areas(w, nac, identity)
    airframe = AirframeAero.from_reference(tree, design_data, engines, wetted)
    fits = DragFactorFits.from_reference(load(REFERENCE_DIR / "datcom_drag_factors.yaml"))
    model = calibrate_high_lift(tree, design_data)
    mach, cl = point["mach_cruise"], point["cl_cruise"]
    cd0 = zero_lift_drag(w, nac, wetted, airframe, fits, mach, point["altitude_cruise_m"]).total
    cd0_low_speed = zero_lift_drag(w, nac, wetted, airframe, fits, 0.2, 0.0).total
    e = oswald_factor(w, 3.95)
    mdd = drag_divergence_mach(point["thickness_mean"], cl, point["sweep_c4_rad"], m_star)
    cdw = wave_drag(mach, mdd)
    cd = drag_coefficient(cl, cd0, e, point["aspect_ratio"], cdw)
    return {
        "cd0": cd0,
        "oswald": e,
        "mach_dd": mdd,
        "cd_wave": cdw,
        "cd": cd,
        "lift_to_drag": cl / cd,
        "cl_max_clean": cl_max(model, w, None),
        "cl_max_takeoff": cl_max(model, w, "1+F"),
        "cl_max_landing": cl_max(model, w, "FULL"),
        "cl_buffet": buffet_cl(
            BuffetSeed.from_reference(design_data, tree),
            BuffetWing.from_wing(w, tree.wing.thickness_tip_nd / tree.wing.thickness_mean_nd),
            mach,
        ),
        "cl_max_approach": cl_max(model, w, "3"),
        "cd0_low_speed": cd0_low_speed,
    }


def test_outputs_match_functions(cfm_discipline):
    """Every output equals the module function at the A320 point, field by field."""
    outputs = cfm_discipline.evaluate(A320_POINT)
    expected = _by_functions("cfm56_5b4", A320_POINT)
    assert set(outputs) == set(expected)
    for name, value in expected.items():
        assert outputs[name] == pytest.approx(value, rel=1e-14), name
    # *Validation* anchors: C_D0 0.0171347, e 0.832994, M_DD 0.761723 (C_L 0.5, M* 1.15).
    assert outputs["cd0"] == pytest.approx(0.0171347, rel=2e-3)
    assert outputs["oswald"] == pytest.approx(0.832994, rel=1e-4)
    assert outputs["mach_dd"] == pytest.approx(0.761723, abs=1e-5)


def test_variables_and_units(cfm_discipline):
    """Names, units and refs of the spec table; partials left to finite differences; errors."""
    assert {v.name: (v.unit, v.ref) for v in cfm_discipline.inputs} == INPUTS
    assert {v.name: (v.unit, v.ref) for v in cfm_discipline.outputs} == OUTPUTS
    assert all(v.shape == () for v in cfm_discipline.inputs + cfm_discipline.outputs)
    assert all(v.lower is None and v.upper is None for v in cfm_discipline.inputs)
    assert cfm_discipline.compute_partials(A320_POINT) is None
    assert cfm_discipline.name == "AeroDiscipline"
    bad_kwargs = (
        {"engine": "cfm56_7b"},
        {"takeoff_config": "4"},
        {"landing_config": "CONF FULL"},
        {"m_star": 0.0},
        {"k_cd0": -1.0},
    )
    for kwargs in bad_kwargs:
        args = {"engine": "cfm56_5b4", "reference_dir": REFERENCE_DIR, "m_star": 1.15, **kwargs}
        with pytest.raises(ValueError):
            AeroDiscipline(**args)


def test_built_from_problem_yaml(tmp_path, cfm_discipline):
    """Built by the core from a problem YAML with ``class`` and ``kwargs``."""
    problem_yaml = tmp_path / "aero.yaml"
    parameters = ", ".join(f"{k}: {v}" for k, v in A320_POINT.items() if k != "aspect_ratio")
    problem_yaml.write_text(
        "disciplines:\n"
        '  - class: "mdo.aircraft.aero.discipline:AeroDiscipline"\n'
        "    name: aero\n"
        "    kwargs: {engine: cfm56_5b4, reference_dir: "
        f"'{REFERENCE_DIR.as_posix()}', m_star: 1.15}}\n"
        "design_variables:\n"
        "  - {name: aspect_ratio, lower: 7.0, upper: 12.0, initial: 9.4, ref: 10.0}\n"
        "objective: {name: cd, ref: 0.03, sense: min}\n"
        f"parameters: {{{parameters}}}\n",
        encoding="utf-8",
    )
    problem = Problem.from_yaml(problem_yaml)
    (discipline,) = problem.disciplines
    assert isinstance(discipline, AeroDiscipline)
    assert discipline.name == "aero"
    assert discipline.m_star == 1.15
    assert discipline.evaluate(A320_POINT) == cfm_discipline.evaluate(A320_POINT)


@pytest.mark.parametrize("variable", list(INPUTS))
def test_finite_difference_plateau(cfm_discipline, variable):
    """Central differences with steps 1e-3...1e-6 x ref agree within 1e-5 relative.

    ``cl_max_landing`` does not depend on Mach, altitude, cruise C_L, fan diameter or t/c: its
    differences are zero within 1e-10. The pairs of ``TRUNCATION_PAIRS`` are checked on
    1e-4...1e-6 (see the constant).
    """
    ref = INPUTS[variable][1]
    estimates: dict[str, list[float]] = {}
    for step in (1e-3, 1e-4, 1e-5, 1e-6):
        h = step * ref
        plus = cfm_discipline.evaluate({**A320_POINT, variable: A320_POINT[variable] + h})
        minus = cfm_discipline.evaluate({**A320_POINT, variable: A320_POINT[variable] - h})
        for name in ("cd", "lift_to_drag", "cl_max_landing"):
            estimates.setdefault(name, []).append((plus[name] - minus[name]) / (2.0 * h))
    for name, values in estimates.items():
        if name == "cl_max_landing" and variable in LANDING_INDEPENDENT:
            assert max(abs(v) for v in values) < 1e-10, (name, values)
            continue
        if (variable, name) in TRUNCATION_PAIRS:
            values = values[1:]
        scale = max(abs(v) for v in values)
        assert scale > 0.0, (name, values)
        assert (max(values) - min(values)) / scale < 1e-5, (name, values)


def test_picklable(cfm_discipline):
    """The instance keeps only plain values and frozen dataclasses, so it pickles."""
    clone = pickle.loads(pickle.dumps(cfm_discipline))
    assert clone.evaluate(A320_POINT) == cfm_discipline.evaluate(A320_POINT)
    kept = (
        str,
        int,
        float,
        geometry.AirframeIdentity,
        geometry.EngineInstallation,
        geometry.NacelleCalibration,
        DragFactorFits,
        HighLiftModel,
        AirframeAero,
        BuffetSeed,
    )
    assert all(isinstance(value, kept) for value in vars(cfm_discipline).values())


def test_leap_point_standalone():
    """LEAP-1A26 at its 78 in fan: outputs equal the functions; only the nacelle term changes."""
    leap_point = {**A320_POINT, "fan_diameter_m": 1.9812}
    leap = AeroDiscipline("leap_1a26", REFERENCE_DIR, m_star=1.15).evaluate(leap_point)
    expected = _by_functions("leap_1a26", leap_point)
    for name, value in expected.items():
        assert leap[name] == pytest.approx(value, rel=1e-14), name
    cfm = AeroDiscipline("cfm56_5b4", REFERENCE_DIR, m_star=1.15).evaluate(A320_POINT)
    # Nacelle terms of *Validation*: LEAP 1.57141e-3, CFM56 1.11556e-3.
    assert leap["cd0"] - cfm["cd0"] == pytest.approx(1.57141e-3 - 1.11556e-3, rel=5e-3)
    for name in ("oswald", "mach_dd", "cd_wave", "cl_max_clean", "cl_max_landing"):
        assert leap[name] == cfm[name], name
    assert leap["lift_to_drag"] < cfm["lift_to_drag"]


def test_approach_config_and_low_speed_cd0(cfm_discipline):
    """CONF 3 C_L,max and the C_D0 at M 0.2, sea level (step spec #26 *Validation*).

    Hand values (design session 17 Dec 2026, 1e-5 relative): C_D0 0.0151919 at M 0.2 sea level
    against 0.0171347 in cruise; C_L,max 2.467350 (CONF 3), 2.084361 (1+F), 2.677246 (FULL).
    """
    outputs = cfm_discipline.evaluate(A320_POINT)
    assert outputs["cd0_low_speed"] == pytest.approx(0.0151919, rel=1e-5)
    assert outputs["cd0"] == pytest.approx(0.0171347, rel=1e-5)
    assert outputs["cl_max_approach"] == pytest.approx(2.467350, rel=1e-5)
    assert outputs["cl_max_takeoff"] == pytest.approx(2.084361, rel=1e-5)
    assert outputs["cl_max_landing"] == pytest.approx(2.677246, rel=1e-5)
    # The low-speed C_D0 does not depend on the cruise condition.
    moved = {**A320_POINT, "mach_cruise": 0.8, "altitude_cruise_m": 11000.0, "cl_cruise": 0.55}
    assert cfm_discipline.evaluate(moved)["cd0_low_speed"] == outputs["cd0_low_speed"]
    # approach_config selects the configuration; an unknown one is refused.
    conf_2 = AeroDiscipline("cfm56_5b4", REFERENCE_DIR, m_star=1.15, approach_config="2")
    assert conf_2.approach_config == "2"
    assert conf_2.evaluate(A320_POINT)["cl_max_approach"] < outputs["cl_max_approach"]
    with pytest.raises(ValueError):
        AeroDiscipline("cfm56_5b4", REFERENCE_DIR, m_star=1.15, approach_config="CONF 3")
