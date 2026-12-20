"""Question 1 against step specs #32 (neo prediction) and #33 (gain decomposition) *Validation*.

Expected values are hand values of the design session (17 Dec 2026) from the Airbus AC charts and
the Lido table, or definitions recomputed here from independent model runs. The predicted residuals
are a measurement (``results/q1_validation/``) and are not asserted.
"""

import itertools
import json
import math
from pathlib import Path

import pytest
import yaml

from mdo.aircraft import question1 as q1
from mdo.aircraft.aero.discipline import AeroDiscipline
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission import MissionDiscipline
from mdo.aircraft.mission_set import MissionMix, MixMission
from mdo.aircraft.model import ModelKnobs, build_aircraft, solve_aircraft
from mdo.aircraft.propulsion.discipline import PropulsionDiscipline
from mdo.aircraft.weights import CertificateWeights
from mdo.core.problem import Problem

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "config" / "reference"
CEO_YAML = REFERENCE_DIR.parent / "calibration" / "ceo.yaml"
REL_MDA = 1e-7  # two MDAs converged to 1e-8 on the coupling variables


@pytest.fixture(scope="module")
def prediction():
    """One prediction for the whole module (about 20 MDAs, spec *Decisions*)."""
    return q1.predict_neo(load_knobs(CEO_YAML), REFERENCE_DIR)


def test_single_point(prediction):
    """Neo 79 t A flown at the MZFW of its chart, 64 525.875 kg, against Airbus's 2 450 NM."""
    weights = CertificateWeights(mtow_kg=79000.0, mlw_kg=68400.0, mzfw_kg=64525.875)
    problem = build_aircraft(
        "neo", "fixed", "A", REFERENCE_DIR, knobs=load_knobs(CEO_YAML), weights=weights
    )
    range_nm = solve_aircraft(problem).values["range_m"] / 1852.0
    model_nm, airbus_nm = prediction.chart_ranges_nm["chart_neo_79_A"]
    assert model_nm == pytest.approx(range_nm, rel=REL_MDA)
    assert airbus_nm == pytest.approx(2450.0, rel=1e-12)
    residual = prediction.chart_residuals["chart_neo_79_A"]
    assert residual == pytest.approx(range_nm / 2450.0 - 1.0, abs=REL_MDA)


def test_knobs_untouched(prediction):
    """The neo flies with the knobs of the ceo calibration, which met gate G2 (premise 1)."""
    assert prediction.knobs == load_knobs(CEO_YAML)
    assert yaml.safe_load(CEO_YAML.read_text(encoding="utf-8"))["gate_g2"] is True


NEO_POINTS_NM = {  # Airbus AC, FIGURE-3-2-1-991-018
    "chart_neo_79_A": 2450.0,
    "chart_neo_79_B": 3416.0,
    "chart_neo_79_C": 4292.0,
    "chart_neo_73.5_A": 1709.0,
    "chart_neo_73.5_B": 3717.0,
}
CEO_NAMES = {f"chart_ceo_{p}" for p in ("78_A", "78_B", "78_C", "73.5_A", "73.5_B")}
KG_PER_LB = 0.45359237
# Lido table of Aircraft Commerce 123 (2019), p. 34, in lb and NM: ZFW = OEW + payload.
LIDO = {
    "ceo": {
        "oew_lb": 99000.0,
        "payload_lb": (35343.0, 35343.0, 35343.0, 34881.0),
        "esad_nm": (761.0, 1088.0, 1608.0, 2397.0),
        "block_fuel_lb": (11207.05, 15209.1, 21470.9, 31446.55),
    },
    "neo": {
        "oew_lb": 101400.0,
        "payload_lb": (37191.0,) * 4,
        "esad_nm": (764.0, 1089.0, 1608.0, 2398.0),
        "block_fuel_lb": (9628.5, 13060.7, 18425.15, 26972.9),
    },
}


def test_all_points(prediction):
    """Names of *Interfaces*; residual = model / Airbus - 1 at the published ranges."""
    assert tuple(prediction.chart_residuals) == tuple(NEO_POINTS_NM)
    assert set(prediction.chart_ranges_nm) == set(NEO_POINTS_NM) | CEO_NAMES
    for name, airbus_nm in NEO_POINTS_NM.items():
        model_nm, reference_nm = prediction.chart_ranges_nm[name]
        assert reference_nm == pytest.approx(airbus_nm, rel=1e-12)
        assert prediction.chart_residuals[name] == pytest.approx(
            model_nm / airbus_nm - 1.0, abs=1e-12
        )
    assert dict(prediction.oew_implied_kg) == pytest.approx(
        {73.5: 45015.875, 79.0: 45245.875}, abs=1e-6
    )


def test_k_ratio_airbus_oracle(prediction):
    """Hand values of the design session from the 73.5 t charts (rounded to 1 NM and 2e-4)."""
    ceo_nm = prediction.k_app_m["airbus_ceo"] / 1852.0
    neo_nm = prediction.k_app_m["airbus_neo"] / 1852.0
    assert ceo_nm == pytest.approx(12481.0, abs=1.0)
    assert neo_nm == pytest.approx(15001.0, abs=1.0)
    assert neo_nm / ceo_nm == pytest.approx(1.2020, abs=2e-4)


def test_k_ratio_definition(prediction):
    """K = (R_B - R_A) / ln(ZFW_A / ZFW_B) at the chart weights (TOW equal at A and B)."""
    k = prediction.k_app_m
    assert set(k) == {"model_ceo", "model_neo", "airbus_ceo", "airbus_neo"}
    # ZFW at A and B of the 73.5 t charts, kg: OEW + payload (hand values of *Validation*).
    zfw_kg = {"ceo": (60915.935, 73500.0 - 19004.065), "neo": (62735.875, 73500.0 - 18624.125)}
    for variant, (zfw_a_kg, zfw_b_kg) in zfw_kg.items():
        ranges = prediction.chart_ranges_nm
        difference_nm = ranges[f"chart_{variant}_73.5_B"][0] - ranges[f"chart_{variant}_73.5_A"][0]
        expected_m = 1852.0 * difference_nm / math.log(zfw_a_kg / zfw_b_kg)
        assert k[f"model_{variant}"] == pytest.approx(expected_m, rel=1e-9)
    expected = 100.0 * (k["model_neo"] / k["model_ceo"] - k["airbus_neo"] / k["airbus_ceo"])
    assert prediction.k_ratio_error_points == pytest.approx(expected, abs=1e-12)


def test_lido_names_and_definition(prediction):
    """Each residual against trip fuels of independent missions at Lido's ZFW and distance."""
    routes = ("JFK-ORD", "JFK-MCI", "JFK-DEN", "JFK-LAX")
    assert routes == q1.LIDO_ROUTES
    assert set(prediction.lido) == {f"lido_neo_{r}" for r in routes[1:]} | {
        f"lido_ratio_{r}" for r in routes
    }
    knobs = load_knobs(CEO_YAML)
    trip_kg = {}
    for variant, plan in LIDO.items():
        point_a = build_aircraft(variant, "fixed", "A", REFERENCE_DIR, knobs=knobs)
        oew_kg = solve_aircraft(point_a).values["oew_kg"]
        for i in (0, 3):
            zfw_kg = (plan["oew_lb"] + plan["payload_lb"][i]) * KG_PER_LB
            mission = build_aircraft(
                variant,
                "fixed",
                "design",
                REFERENCE_DIR,
                knobs=knobs,
                design_payload_kg=zfw_kg - oew_kg,
                design_range_m=plan["esad_nm"][i] * 1852.0,
            )
            trip_kg[variant, i] = solve_aircraft(mission).values["trip_fuel_kg"]
    # Observed neo/ceo block-fuel ratios, hand values of *Validation* (4 decimals).
    for i, observed in ((0, 0.8592), (3, 0.8577)):
        expected = trip_kg["neo", i] / trip_kg["ceo", i] / observed - 1.0
        assert prediction.lido[f"lido_ratio_{routes[i]}"] == pytest.approx(expected, abs=1e-4)
    block_lb = LIDO["neo"]["block_fuel_lb"]
    observed_kg = (block_lb[3] - block_lb[0]) * KG_PER_LB
    expected = (trip_kg["neo", 3] - trip_kg["neo", 0]) / observed_kg - 1.0
    assert prediction.lido["lido_neo_JFK-LAX"] == pytest.approx(expected, abs=1e-6)


def test_checks_names(prediction):
    """Names of *Interfaces*, and the checks that a hand formula on the state reproduces."""
    assert set(prediction.checks) == {
        "ceiling_neo_point_A",
        "buffet_neo_point_A",
        "takeoff_neo_sl_5000ft",
        "takeoff_neo_sl_6000ft",
        "takeoff_neo_sl_7000ft",
        "landing_neo_sl_62.5t",
        "landing_neo_sl_65t",
        "landing_neo_sl_67.4t",
        "vapp_neo",
        "oew_neo_vs_73.5t",
        "oew_neo_vs_79t",
    }
    knobs = load_knobs(CEO_YAML)
    state = solve_aircraft(
        build_aircraft("neo", "fixed", "A", REFERENCE_DIR, knobs=knobs)  # certificate weights
    ).values
    checks = prediction.checks
    assert checks["ceiling_neo_point_A"] == pytest.approx(
        state["thrust_ceiling_ratio"] - 1.0, abs=REL_MDA
    )
    assert checks["buffet_neo_point_A"] == pytest.approx(
        state["buffet_margin_ratio"] - 1.0, abs=REL_MDA
    )
    g0, area_m2 = 9.80665, state["wing_area_m2"]
    # Take-off at 6 000 ft (76.4 t): W_model = sqrt(s S C_L 2T / k) / g0.
    thrust_n = 2.0 * state["thrust_takeoff_static_n"]
    weight_n = math.sqrt(
        6000.0 * 0.3048 * area_m2 * state["cl_max_takeoff"] * thrust_n / knobs.k_takeoff
    )
    assert checks["takeoff_neo_sl_6000ft"] == pytest.approx(
        weight_n / g0 / 76400.0 - 1.0, abs=REL_MDA
    )
    # Landing at 65 t (4 429 ft): s = k W / (S C_L).
    length_m = knobs.k_landing * 65000.0 * g0 / (area_m2 * state["cl_max_landing"])
    assert checks["landing_neo_sl_65t"] == pytest.approx(
        length_m / (4429.0 * 0.3048) - 1.0, abs=REL_MDA
    )
    # Approach at 67.4 t, not at the certificate 68.4 t of the state: V goes with sqrt(W).
    vapp_mps = state["approach_speed_mps"] * math.sqrt(67400.0 / 68400.0)
    assert checks["vapp_neo"] == pytest.approx(
        vapp_mps / (131.5 * 1852.0 / 3600.0) - 1.0, abs=REL_MDA
    )
    assert prediction.oew_model_kg == pytest.approx(state["oew_kg"], rel=REL_MDA)
    assert checks["oew_neo_vs_79t"] == pytest.approx(state["oew_kg"] / 45245.875 - 1.0, abs=REL_MDA)


def test_gate_g3_negative_controls(prediction):
    """Each rejection fires alone and in order (*Validation*)."""
    good = dict.fromkeys(NEO_POINTS_NM, 0.0)
    short_a = {**good, "chart_neo_79_A": -0.051}
    assert q1.gate_g3_failures(good, 0.0) == ()
    assert q1.gate_g3_failures(short_a, 0.0) == ("chart_neo_79_A",)
    assert q1.gate_g3_failures(good, -3.01) == ("k_ratio",)
    assert q1.gate_g3_failures(short_a, -3.01) == ("chart_neo_79_A", "k_ratio")
    for name in NEO_POINTS_NM:
        assert q1.gate_g3_failures({**good, name: 0.051}, 0.0) == (name,)
        assert q1.gate_g3_failures({**good, name: math.nan}, 0.0) == (name,)
    del good["chart_neo_73.5_B"]
    with pytest.raises(KeyError, match="chart_neo_73.5_B"):
        q1.gate_g3_failures(good, 0.0)
    assert prediction.gate_g3_failures == q1.gate_g3_failures(
        prediction.chart_residuals, prediction.k_ratio_error_points
    )


# --- Decomposition of the gain (#33) ---

FACTOR_NAMES = ("tsfc", "nacelle_drag", "propulsion_weight")
# Lido JFK-DEN as the A320-214 flies it (Aircraft Commerce 123, p. 34): 35 343 lb over 1 608 NM.
DEN_PAYLOAD_KG = 35343.0 * KG_PER_LB
DEN_RANGE_M = 1608.0 * 1852.0


def _den_problem(variant):
    return build_aircraft(
        variant,
        "fixed",
        "design",
        REFERENCE_DIR,
        knobs=load_knobs(CEO_YAML),
        design_payload_kg=DEN_PAYLOAD_KG,
        design_range_m=DEN_RANGE_M,
    )


@pytest.fixture(scope="module")
def decomposition():
    """One decomposition for the whole module."""
    return q1.decompose_gain(load_knobs(CEO_YAML), REFERENCE_DIR)


@pytest.fixture(scope="module")
def den_values():
    """Converged outputs of both variants on JFK-DEN, solved here."""
    return {v: solve_aircraft(_den_problem(v)).values for v in ("ceo", "neo")}


def test_overridden_outputs(den_values):
    problem = _den_problem("ceo")
    propulsion = next(d for d in problem.disciplines if isinstance(d, PropulsionDiscipline))
    inputs = {v.name: den_values["ceo"][v.name] for v in propulsion.inputs}
    same = q1.OverriddenOutputs(propulsion, {})
    assert (same.name, same.inputs, same.outputs) == (
        propulsion.name,
        propulsion.inputs,
        propulsion.outputs,
    )
    plain = propulsion.evaluate(inputs)
    assert same.evaluate(inputs) == pytest.approx(plain, rel=1e-15)
    changed = q1.OverriddenOutputs(propulsion, {"fan_diameter_m": 2.0}).evaluate(inputs)
    assert changed == {**plain, "fan_diameter_m": 2.0}
    with pytest.raises(ValueError, match="fan_diameter"):
        q1.OverriddenOutputs(propulsion, {"fan_diameter": 2.0})

    # All 9 outputs swapped in the coupled model: the engine is the neo's, exactly.
    names = [v.name for v in propulsion.outputs]
    assert len(names) == 9
    overrides = {name: float(den_values["neo"][name]) for name in names}
    disciplines = [
        q1.OverriddenOutputs(d, overrides) if d is propulsion else d for d in problem.disciplines
    ]
    hybrid = Problem(
        disciplines, (), problem.objective, parameters=problem.parameters, name="all_outputs"
    )
    values = solve_aircraft(hybrid).values
    assert {name: values[name] for name in names} == overrides


def test_tsfc_only(den_values):
    """Only the TSFC moves: same empty weight, less fuel; trip fuel by Breguet (primer eq. 2)."""
    ceo, hybrid = (
        q1.hybrid_state(factors, load_knobs(CEO_YAML), REFERENCE_DIR) for factors in ((), ("tsfc",))
    )
    assert ceo["trip_fuel_kg"] == pytest.approx(den_values["ceo"]["trip_fuel_kg"], rel=REL_MDA)
    assert hybrid["tsfc_cruise_kg_ns"] == float(den_values["neo"]["tsfc_cruise_kg_ns"])
    assert hybrid["tsfc_cruise_kg_ns"] < ceo["tsfc_cruise_kg_ns"]
    assert hybrid["oew_kg"] == ceo["oew_kg"]
    # Trip fuel / LW + 1 = exp(R/K) / F at both states, with the same F.
    trip_fraction = [
        math.exp(DEN_RANGE_M / s["range_parameter_m"])
        / (1.0 + s["trip_fuel_kg"] / s["landing_weight_kg"])
        for s in (ceo, hybrid)
    ]
    assert trip_fraction[1] == pytest.approx(trip_fraction[0], rel=REL_MDA)
    assert hybrid["trip_fuel_kg"] < ceo["trip_fuel_kg"]
    with pytest.raises(ValueError, match="drag"):
        q1.hybrid_state(("tsfc", "drag"), load_knobs(CEO_YAML), REFERENCE_DIR)


def test_subset_keys(decomposition, den_values):
    assert tuple(q1.FACTORS) == FACTOR_NAMES
    assert decomposition.mission.payload_kg == pytest.approx(DEN_PAYLOAD_KG, rel=1e-12)
    assert decomposition.mission.range_m == pytest.approx(DEN_RANGE_M, rel=1e-12)
    trip_kg = decomposition.trip_fuel_kg
    subsets = {
        "+".join(sorted(subset))
        for size in range(4)
        for subset in itertools.combinations(FACTOR_NAMES, size)
    }
    assert len(subsets) == 8
    assert set(trip_kg) == subsets | {"ceo", "neo", "hybrid_all"}
    assert trip_kg[""] == trip_kg["ceo"]
    assert trip_kg["nacelle_drag+propulsion_weight+tsfc"] == trip_kg["hybrid_all"]
    for variant in ("ceo", "neo"):
        expected_kg = den_values[variant]["trip_fuel_kg"]
        assert trip_kg[variant] == pytest.approx(expected_kg, rel=REL_MDA)
    for factor in FACTOR_NAMES:
        expected = 100.0 * (trip_kg[factor] - trip_kg["ceo"]) / trip_kg["ceo"]
        assert decomposition.one_at_a_time_points[factor] == pytest.approx(expected, abs=1e-12)
    # Better TSFC saves fuel; a larger nacelle and a heavier engine cost fuel.
    assert trip_kg["tsfc"] < trip_kg["ceo"] < trip_kg["nacelle_drag"]
    assert trip_kg["ceo"] < trip_kg["propulsion_weight"]


def test_shapley_sums_to_total(decomposition):
    trip_kg = decomposition.trip_fuel_kg
    total = 100.0 * (trip_kg["neo"] / trip_kg["ceo"] - 1.0)
    assert decomposition.total_points == pytest.approx(total, abs=1e-12)
    assert set(decomposition.shapley_points) == set(FACTOR_NAMES)
    terms = sum(decomposition.shapley_points.values()) + decomposition.nacelle_proportions_points
    assert terms == pytest.approx(total, abs=1e-9)


def test_shapley_analytic_oracle():
    """Closed forms that follow from the axioms of Shapley (1953); no model involved."""
    added = {"a": -14.0, "b": 1.5, "c": 0.8}
    additive = {
        "+".join(sorted(subset)): 100.0 + sum(added[f] for f in subset)
        for size in range(4)
        for subset in itertools.combinations(added, size)
    }
    assert q1.shapley_points(additive, tuple(added)) == pytest.approx(added, abs=1e-12)
    x, y = -0.14, 0.015
    product = {
        "": 100.0,
        "tsfc": 100.0 * (1.0 + x),
        "weight": 100.0 * (1.0 + y),
        "tsfc+weight": 100.0 * (1.0 + x) * (1.0 + y),
    }
    expected = {"tsfc": 100.0 * (x + x * y / 2.0), "weight": 100.0 * (y + x * y / 2.0)}
    assert q1.shapley_points(product, ("tsfc", "weight")) == pytest.approx(expected, abs=1e-12)
    # Limit case: nothing swapped changes anything -> every term 0.
    flat = dict.fromkeys(product, 123.0)
    assert q1.shapley_points(flat, ("tsfc", "weight")) == {"tsfc": 0.0, "weight": 0.0}
    del product["weight"]
    with pytest.raises(KeyError, match="weight"):
        q1.shapley_points(product, ("tsfc", "weight"))


def _discipline(problem, kind):
    return next(d for d in problem.disciplines if isinstance(d, kind))


@pytest.fixture(scope="module")
def trip_fraction():
    """Return the trip fraction product F of the built problem, scaled by ``k_short_segments``."""
    return _discipline(_den_problem("ceo"), MissionDiscipline).fractions.trip


DEN_MISSION = q1.Mission(payload_kg=DEN_PAYLOAD_KG, range_m=DEN_RANGE_M)


@pytest.mark.parametrize("knobs", [ModelKnobs(), load_knobs(CEO_YAML)], ids=["default", "ceo"])
def test_breguet_limit_tsfc_only(knobs):
    """Between the ceo and the TSFC-only hybrid the TSFC term carries the gain.

    The L/D term is second order (spec: below 0.1 points) only where the ceo cruises at its maximum
    L/D. That holds with the default knobs. With the calibrated ones it cruises below that C_L, so
    the lighter hybrid loses L/D at first order; there the term is checked against the polar.
    """
    problem = build_aircraft(
        "ceo",
        "fixed",
        "design",
        REFERENCE_DIR,
        knobs=knobs,
        design_payload_kg=DEN_PAYLOAD_KG,
        design_range_m=DEN_RANGE_M,
    )
    trip_fraction = _discipline(problem, MissionDiscipline).fractions.trip
    ceo = q1.hybrid_state((), knobs, REFERENCE_DIR)
    hybrid = q1.hybrid_state(("tsfc",), knobs, REFERENCE_DIR)
    split = q1.breguet_split(ceo, hybrid, DEN_MISSION, trip_fraction)
    if knobs == ModelKnobs():
        assert abs(split["lift_to_drag"]) < 0.1
    # The whole L/D change is the ceo polar read at the C_L of the hybrid: no drag change leaks in.
    aero = _discipline(problem, AeroDiscipline)
    values = solve_aircraft(problem).values
    inputs = {v.name: values[v.name] for v in aero.inputs} | {"cl_cruise": hybrid["cl_cruise"]}
    polar = aero.evaluate(inputs)["lift_to_drag"]
    assert hybrid["lift_to_drag"] == pytest.approx(polar, rel=REL_MDA)
    assert abs(split["lift_to_drag"]) < 0.05 * abs(split["tsfc"])
    assert hybrid["oew_kg"] == ceo["oew_kg"]
    landing_kg = hybrid["landing_weight_kg"] - ceo["landing_weight_kg"]
    reserve_kg = hybrid["reserve_fuel_kg"] - ceo["reserve_fuel_kg"]
    assert landing_kg == pytest.approx(reserve_kg, abs=1e-9)
    assert reserve_kg < 0.0
    expected = 100.0 * math.log(hybrid["landing_weight_kg"] / ceo["landing_weight_kg"])
    assert split["weight"] == pytest.approx(expected, abs=1e-12)
    total = 100.0 * math.log(hybrid["trip_fuel_kg"] / ceo["trip_fuel_kg"])
    assert split["tsfc"] == pytest.approx(total, rel=0.1)  # the rest: reserves and curvature
    # s is d ln(trip fuel) / d ln(TSFC) at constant L/D and LW: central difference of the closed
    # form trip = LW (exp(R/K) / F - 1), K ~ 1/TSFC; truncation O(h^2) ~ 1e-8.
    h = 1e-4
    up, down = (
        math.log(math.exp(DEN_RANGE_M / ceo["range_parameter_m"] * f) / trip_fraction - 1.0)
        for f in (1.0 + h, 1.0 - h)
    )
    slope = (up - down) / (math.log(1.0 + h) - math.log(1.0 - h))
    tsfc_log = 100.0 * math.log(hybrid["tsfc_cruise_kg_ns"] / ceo["tsfc_cruise_kg_ns"])
    assert split["tsfc"] == pytest.approx(slope * tsfc_log, rel=1e-6)
    # Limit case: no change -> every term 0.
    zero = {"tsfc": 0.0, "lift_to_drag": 0.0, "weight": 0.0, "sum_error": 0.0}
    same = q1.breguet_split(ceo, ceo, DEN_MISSION, trip_fraction)
    assert same == pytest.approx(zero, abs=1e-12)


def test_breguet_sum_reported(decomposition, den_values):
    """Definitions of *Interfaces* on the converged states; the size of the error is a result."""
    assert set(decomposition.breguet_points) == {"tsfc", "lift_to_drag", "weight"}
    trip_kg = decomposition.trip_fuel_kg
    total_log = 100.0 * math.log(trip_kg["neo"] / trip_kg["ceo"])
    assert decomposition.total_log_points == pytest.approx(total_log, abs=1e-12)
    error = sum(decomposition.breguet_points.values()) - total_log
    assert decomposition.breguet_sum_error_points == pytest.approx(error, abs=1e-12)
    names = {
        "tsfc_cruise_kg_ns",
        "lift_to_drag",
        "range_parameter_m",
        "oew_kg",
        "takeoff_weight_kg",
        "landing_weight_kg",
        "cl_cruise",
    }
    assert set(decomposition.states) == {"ceo", "neo"}
    for variant, state in decomposition.states.items():
        assert set(state) == names
        for name in names:
            assert state[name] == pytest.approx(float(den_values[variant][name]), rel=REL_MDA)
    # K = V (L/D) / (g0 TSFC) at equal V (primer eq. 2).
    ceo, neo = decomposition.states["ceo"], decomposition.states["neo"]
    k_ratio = (neo["lift_to_drag"] / ceo["lift_to_drag"]) * (
        ceo["tsfc_cruise_kg_ns"] / neo["tsfc_cruise_kg_ns"]
    )
    assert neo["range_parameter_m"] / ceo["range_parameter_m"] == pytest.approx(k_ratio, rel=1e-9)


def test_breguet_negative_control(decomposition, trip_fraction):
    """A landing weight 1 % off moves the sum by 100 ln 1.01 and the gate sees it."""
    ceo, neo = (
        {**decomposition.states[v], "trip_fuel_kg": decomposition.trip_fuel_kg[v]}
        for v in ("ceo", "neo")
    )
    good = q1.breguet_split(ceo, neo, DEN_MISSION, trip_fraction)
    assert good["sum_error"] == pytest.approx(decomposition.breguet_sum_error_points, abs=1e-9)
    heavy = {**neo, "landing_weight_kg": 1.01 * neo["landing_weight_kg"]}
    moved = q1.breguet_split(ceo, heavy, DEN_MISSION, trip_fraction)["sum_error"]
    shift = 100.0 * math.log(1.01)
    assert moved - good["sum_error"] == pytest.approx(shift, abs=1e-9)
    # Gate: 0.4 passes, the same error with the shift (1.395) does not; each rejection alone.
    assert q1.BREGUET_GATE_POINTS == 0.5
    assert q1.decomposition_gate_failures(0.4, 0.0) == ()
    assert q1.decomposition_gate_failures(0.4 + shift, 0.0) == ("breguet_sum",)
    assert q1.decomposition_gate_failures(-0.51, 0.0) == ("breguet_sum",)
    assert q1.decomposition_gate_failures(0.4, 1e-8) == ("closure",)
    assert q1.decomposition_gate_failures(math.nan, math.nan) == ("breguet_sum", "closure")
    del heavy["lift_to_drag"]
    with pytest.raises(KeyError, match="lift_to_drag"):
        q1.breguet_split(ceo, heavy, DEN_MISSION, trip_fraction)


NEO_YAML = REFERENCE_DIR.parent / "calibration" / "neo.yaml"
# Diagnosis of decisions/D-AH-20261218-1400-1-g3-gap-location.md: f = 0.9599 from the Lido ratios.
DIAGNOSED_K_TSFC_LEAP = 0.9599
DIAGNOSIS_TOL = 5e-4  # the diagnosis was printed to 4 decimals (spec #97, Validation)


@pytest.fixture(scope="module")
def leap_fit():
    """One stage-2 fit for the module (about 70 s)."""
    return q1.fit_leap_tsfc(load_knobs(CEO_YAML), REFERENCE_DIR)


def test_fit_leap_tsfc(leap_fit):
    """#97 P2: the mean Lido residual vanishes and the value agrees with the diagnosis."""
    residuals = leap_fit.lido_ratio_residuals
    assert sorted(residuals) == sorted(f"lido_ratio_{route}" for route in q1.LIDO_ROUTES)
    assert abs(leap_fit.mean_residual) < 1e-8
    assert leap_fit.mean_residual == pytest.approx(sum(residuals.values()) / 4, abs=1e-15)
    assert leap_fit.k_tsfc_leap == pytest.approx(DIAGNOSED_K_TSFC_LEAP, abs=DIAGNOSIS_TOL)
    # The knob multiplies the neo TSFC only: the TSFC ratio moves by exactly the knob.
    assert leap_fit.cruise_tsfc_ratio == pytest.approx(0.85871 * leap_fit.k_tsfc_leap, rel=1e-4)


def test_fit_leap_tsfc_not_bracketed(monkeypatch):
    """#97 P2: a bracket that does not hold the root raises before any bisection."""
    monkeypatch.setattr(q1, "LEAP_FIT_BRACKET", (0.98, 1.02))
    with pytest.raises(ValueError, match="not bracketed"):
        q1.fit_leap_tsfc(load_knobs(CEO_YAML), REFERENCE_DIR)


def test_neo_calibration_matches(leap_fit, tmp_path):
    """#97 P2: the committed neo.yaml is what a fresh fit writes, and load_knobs reads it."""
    committed = yaml.safe_load(NEO_YAML.read_text(encoding="utf-8"))
    assert list(committed) == [
        "source",
        "knobs",
        "lido_ratio_residuals",
        "mean_residual",
        "cruise_tsfc_ratio",
    ]
    assert len(committed["source"]["commit"]) == 40, (
        "the committed file must come from a clean tree"
    )
    assert committed["knobs"]["k_tsfc_leap"] == pytest.approx(leap_fit.k_tsfc_leap, abs=1e-9)
    for name, value in leap_fit.lido_ratio_residuals.items():
        assert committed["lido_ratio_residuals"][name] == pytest.approx(value, abs=1e-9)
    assert committed["cruise_tsfc_ratio"] == pytest.approx(leap_fit.cruise_tsfc_ratio, abs=1e-9)
    knobs = load_knobs(CEO_YAML, neo_path=NEO_YAML)
    assert knobs.k_tsfc_leap == committed["knobs"]["k_tsfc_leap"]
    fresh = tmp_path / "neo.yaml"
    q1.write_neo_calibration(leap_fit, fresh, commit="abc")
    assert load_knobs(CEO_YAML, neo_path=fresh).k_tsfc_leap == leap_fit.k_tsfc_leap


def test_fit_cli_any_directory(tmp_path, monkeypatch, capsys):
    """#97 review R5: the fit command resolves its paths from the repository, not the cwd."""
    stub = q1.LeapTsfcFit(
        k_tsfc_leap=0.97,
        lido_ratio_residuals={f"lido_ratio_{route}": 0.0 for route in q1.LIDO_ROUTES},
        mean_residual=0.0,
        cruise_tsfc_ratio=0.83,
    )
    seen = {}

    def fake_fit(knobs, reference_dir):
        seen["knobs"], seen["reference_dir"] = knobs, Path(reference_dir)
        return stub

    monkeypatch.setattr(q1, "fit_leap_tsfc", fake_fit)
    monkeypatch.chdir(tmp_path)  # far from the repository root
    out = tmp_path / "neo.yaml"
    q1._main(["--fit-leap-tsfc", "--out", str(out)])
    assert seen["knobs"] == load_knobs(CEO_YAML)
    assert seen["reference_dir"] == REFERENCE_DIR
    assert load_knobs(CEO_YAML, neo_path=out).k_tsfc_leap == 0.97
    assert "k_tsfc_leap 0.9700000000" in capsys.readouterr().out


# --- Gain on a mission mix (#106) ---

STAGE2_JSON = REFERENCE_DIR.parents[1] / "results" / "q1_validation" / "decomposition_stage2.json"
ABS_POINTS = 1e-5  # two runs on two platforms, trip fuels converged to 1e-8 (tests/studies)


def _mix(*missions):
    """Mix of (range in m, weight) with the JFK-DEN payload; its requirement missions are unused."""
    return MissionMix(
        missions=tuple(
            MixMission(name=f"m{i}", range_m=range_m, payload_kg=DEN_PAYLOAD_KG, weight=weight)
            for i, (range_m, weight) in enumerate(missions)
        ),
        requirement_payload_kg=math.nan,
        requirement_range_m=math.nan,
        design_payload_kg=math.nan,
        design_range_m=math.nan,
    )


@pytest.fixture(scope="module")
def stage2_knobs():
    return load_knobs(CEO_YAML, neo_path=NEO_YAML)


@pytest.fixture(scope="module")
def stage2_decomposition(stage2_knobs):
    """JFK-DEN by default, with the stage-2 knobs."""
    return q1.decompose_gain(stage2_knobs, REFERENCE_DIR)


@pytest.fixture(scope="module")
def two_missions(stage2_knobs):
    """Return the gain on a short flight and JFK-DEN, with unequal weights."""
    mix = _mix((400.0 * 1852.0, 0.7), (DEN_RANGE_M, 0.3))
    return q1.weighted_gain(mix, stage2_knobs, REFERENCE_DIR)


def test_decompose_gain_mission_default(stage2_knobs, stage2_decomposition, two_missions):
    """#106 P1: None is JFK-DEN, equal to the committed result of #97; another mission is used."""
    committed = json.loads(STAGE2_JSON.read_text(encoding="utf-8"))
    explicit = q1.decompose_gain(
        stage2_knobs, REFERENCE_DIR, mission=q1.decomposition_mission(REFERENCE_DIR)
    )
    for result in (stage2_decomposition, explicit):
        assert result.mission == q1.decomposition_mission(REFERENCE_DIR)
        assert result.total_points == pytest.approx(committed["total_points"], abs=ABS_POINTS)
        assert dict(result.shapley_points) == pytest.approx(
            committed["shapley_points"], abs=ABS_POINTS
        )
    short = two_missions.by_mission[0]
    assert short.mission == q1.Mission(payload_kg=DEN_PAYLOAD_KG, range_m=400.0 * 1852.0)
    assert short.trip_fuel_kg["ceo"] < 0.5 * stage2_decomposition.trip_fuel_kg["ceo"]
    # The Lido totals do not follow the mission.
    assert dict(short.totals_by_route_points) == pytest.approx(
        dict(stage2_decomposition.totals_by_route_points), abs=ABS_POINTS
    )


def test_weighted_gain_single_mission(stage2_knobs, stage2_decomposition):
    """#106 P1: one mission of weight 1 gives its own decomposition (same run: round-off only)."""
    weighted = q1.weighted_gain(_mix((DEN_RANGE_M, 1.0)), stage2_knobs, REFERENCE_DIR)
    expected = stage2_decomposition
    assert weighted.total_points == pytest.approx(expected.total_points, abs=1e-12)
    assert dict(weighted.shapley_points) == pytest.approx(dict(expected.shapley_points), abs=1e-12)
    assert weighted.nacelle_proportions_points == pytest.approx(
        expected.nacelle_proportions_points, abs=1e-12
    )
    assert abs(weighted.closure_error_points) <= 1e-9


def test_weighted_gain_closure(two_missions):
    """#106 P1: the split closes, and is the mean of the splits by share of the ceo fuel."""
    assert abs(two_missions.closure_error_points) <= 1e-9
    terms = sum(two_missions.shapley_points.values()) + two_missions.nacelle_proportions_points
    assert terms == pytest.approx(two_missions.total_points, abs=1e-9)
    # Linearity (Shapley, 1953), by hand: a mission counts by its share of the weighted ceo fuel.
    short, den = two_missions.by_mission
    short_kg, den_kg = 0.7 * short.trip_fuel_kg["ceo"], 0.3 * den.trip_fuel_kg["ceo"]
    share = short_kg / (short_kg + den_kg)
    assert two_missions.trip_fuel_kg["ceo"] == pytest.approx(short_kg + den_kg, rel=1e-12)
    assert two_missions.total_points == pytest.approx(
        share * short.total_points + (1.0 - share) * den.total_points, abs=1e-9
    )
    for factor, points in two_missions.shapley_points.items():
        by_share = share * short.shapley_points[factor] + (1.0 - share) * den.shapley_points[factor]
        assert points == pytest.approx(by_share, abs=1e-9)
    # A mean by departures instead of by fuel would be seen.
    by_departures = 0.7 * short.total_points + 0.3 * den.total_points
    assert two_missions.total_points != pytest.approx(by_departures, abs=1e-2)


def test_weighted_gain_keys(two_missions):
    """#106 P1: every table has the ceo, the neo, the full hybrid and the 8 subsets."""
    subsets = {
        "+".join(sorted(subset))
        for size in range(4)
        for subset in itertools.combinations(FACTOR_NAMES, size)
    }
    expected = {"ceo", "neo", "hybrid_all"} | subsets
    assert len(expected) == 11
    for table in (two_missions, *two_missions.by_mission):
        assert set(table.trip_fuel_kg) == expected
    assert set(two_missions.shapley_points) == set(FACTOR_NAMES)


def test_weighted_gain_empty_mix(stage2_knobs):
    with pytest.raises(ValueError, match="no missions"):
        q1.weighted_gain(_mix(), stage2_knobs, REFERENCE_DIR)
