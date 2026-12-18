"""Question 1, neo prediction, against step spec #32 *Validation*.

Expected values are hand values of the design session (17 Dec 2026) from the Airbus AC charts and
the Lido table, or definitions recomputed here from independent model runs. The predicted residuals
are a measurement (``results/q1_validation/``) and are not asserted.
"""

import math
from pathlib import Path

import pytest
import yaml

from mdo.aircraft import question1 as q1
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.model import build_aircraft, solve_aircraft
from mdo.aircraft.weights import CertificateWeights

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
