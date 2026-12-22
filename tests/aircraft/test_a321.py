"""A321 cross-check against step spec #46 *Validation*.

Weights come from the Airbus AC (Rev. Jul 2026) by hand; the A320 oracle is the committed
prediction of question 1. The A321 ranges and fuels are those of the design-session prototype,
printed to 1e-3 NM or kg: they check the implementation, not the physics.
"""

import dataclasses
import json
import shutil
from pathlib import Path

import pytest

from mdo.aircraft import a321
from mdo.aircraft.calibration import chart_weights, load_knobs
from mdo.common.data import ReferenceDataError, load

REPO_DIR = Path(__file__).resolve().parents[2]
REFERENCE_DIR = REPO_DIR / "config" / "reference"
CALIBRATION_DIR = REPO_DIR / "config" / "calibration"
STAGE2_JSON = REPO_DIR / "results" / "q1_validation" / "prediction_stage2.json"
M_PER_NM = 1852.0
M_PER_FL = 30.48
A320_LENGTH_M = 37.57
REL_PROTOTYPE = 1e-5  # step spec #46, Validation; the prototype is printed to about 3e-7
ABS_ERROR = 2e-5  # +-0.002 points (same section)


@pytest.fixture(scope="module")
def data():
    """Return the A321 data."""
    return load(REPO_DIR / "config" / "a321" / "a321.yaml")


@pytest.fixture(scope="module")
def knobs():
    """Return the knobs of stage 2, as fitted on the A320."""
    return load_knobs(CALIBRATION_DIR / "ceo.yaml", neo_path=CALIBRATION_DIR / "neo.yaml")


@pytest.fixture(scope="module")
def baseline(data, knobs):
    """Return the cross-check with the A320 wing area."""
    return a321.cross_check(data, knobs, data.wing_area.baseline.area_m2, REFERENCE_DIR)


@pytest.fixture(scope="module")
def extended(data, knobs):
    """Return the cross-check with the 128 m2 wing."""
    return a321.cross_check(data, knobs, data.wing_area.extended.area_m2, REFERENCE_DIR)


def test_a320_through_overlay(knobs):
    """The A320 charts keep their committed ranges, and the altitude rule keeps them at FL350."""
    committed = json.loads(STAGE2_JSON.read_text(encoding="utf-8"))["chart_ranges_nm"]
    with a321.a321_reference_dir(A320_LENGTH_M, REFERENCE_DIR) as folder:
        for variant, mtow_t in (("ceo", 78.0), ("ceo", 73.5), ("neo", 79.0), ("neo", 73.5)):
            chart = chart_weights(variant, mtow_t, REFERENCE_DIR)
            zfw_kg = {"A": chart.mzfw_kg, "B": chart.mtow_kg - chart.mfw_kg}
            for point, zfw in zfw_kg.items():
                altitude_m, state = a321.highest_feasible(
                    lambda h, v=variant, tow=chart.mtow_kg, z=zfw: a321.chart_state(
                        v, tow, z, h, knobs, folder
                    )
                )
                name = f"chart_{variant}_{mtow_t:g}_{point}"
                assert altitude_m == 350 * M_PER_FL, name
                range_nm = state["range_m"] / M_PER_NM
                assert range_nm == pytest.approx(committed[name][0], rel=1e-6), name


def _leaves(node, path=""):
    """Every value of a loaded tree by its path."""
    if dataclasses.is_dataclass(node):
        return {
            key: value
            for field in dataclasses.fields(node)
            for key, value in _leaves(getattr(node, field.name), f"{path}.{field.name}").items()
        }
    return {path: node}


def test_overlay_one_value():
    """Every file loads equal to the base one, except the fuselage length."""
    with a321.a321_reference_dir(44.51, REFERENCE_DIR) as folder:
        names = {file.name for file in REFERENCE_DIR.glob("*.yaml")}
        assert names
        assert {file.name for file in folder.iterdir()} == names
        changed = {}
        for name in names:
            base, copy = _leaves(load(REFERENCE_DIR / name)), _leaves(load(folder / name))
            assert set(base) == set(copy)
            changed.update({(name, key): copy[key] for key in base if copy[key] != base[key]})
    assert changed == {("a320_identity.yaml", ".class_a.fuselage.length_m"): 44.51}


def test_overlay_removed():
    """The folder is unique per call and is deleted on exit, also after an exception."""
    with (
        a321.a321_reference_dir(44.51, REFERENCE_DIR) as first,
        a321.a321_reference_dir(44.51, REFERENCE_DIR) as second,
    ):
        assert first != second
        assert first.is_dir()
    assert not first.exists()
    assert not second.exists()

    kept = []
    with (
        pytest.raises(RuntimeError, match="inside"),
        a321.a321_reference_dir(44.51, REFERENCE_DIR) as folder,
    ):
        kept.append(folder)
        raise RuntimeError("inside")
    assert not kept[0].exists()


@pytest.mark.parametrize("length_m", [0.0, -1.0, float("nan"), float("inf")])
def test_overlay_bad_length(length_m):
    """A length that is not positive and finite is refused."""
    with (
        pytest.raises(ValueError, match="fuselage_length_m"),
        a321.a321_reference_dir(length_m, REFERENCE_DIR),
    ):
        pass


def test_overlay_malformed_base(tmp_path):
    """A repeated key in the base identity file is refused, not resolved silently."""
    base = tmp_path / "reference"
    shutil.copytree(REFERENCE_DIR, base)
    with open(base / "a320_identity.yaml", "a", encoding="utf-8") as stream:
        stream.write("\nclass_a:\n  fuselage:\n    length_m: 1.0\n")
    with (
        pytest.raises(ReferenceDataError, match="duplicate key"),
        a321.a321_reference_dir(44.51, base),
    ):
        pass


def test_chart_points(data):
    """The nine points in file order, with the weights computed by hand in the step spec."""
    points = a321.chart_points(data)
    expected = {  # TOW, ZFW, payload (kg), Airbus range (NM)
        "ceo_89_A": (89000.0, 71500.75, 22720.0, 2126.0),
        "ceo_89_B": (89000.0, 70120.75, 21340.0, 2371.0),
        "ceo_93.5_A": (92660.0, 73780.75, 25000.0, 2252.0),
        "ceo_93.5_C": (67660.0, 48780.75, 0.0, 3259.0),
        "neo_89_A": (89000.0, 73740.35, 23000.0, 2246.0),
        "neo_89_B": (88930.0, 70490.35, 19750.0, 2815.0),
        "neo_93.5_A": (93500.0, 75750.35, 25010.0, 2498.0),
        "neo_93.5_B": (93500.0, 75060.35, 24320.0, 2688.0),
        "neo_93.5_C": (69180.0, 50740.35, 0.0, 3747.0),
    }
    assert [point.name for point in points] == list(expected)
    for point in points:
        assert point.variant == point.name[:3]
        actual = (point.tow_kg, point.zfw_kg, point.payload_kg, point.range_m / M_PER_NM)
        assert actual == pytest.approx(expected[point.name], rel=1e-12), point.name  # round-off


def test_chart_mzfw_against_certificate(data):
    """ZFW at A against the certified MZFW (AC 2-1-1: WV000, WV011, WV053).

    160 kg: payloads are read to 10 kg and the charts name no weight variant; the largest
    difference is the neo's 150 kg. A wrong tank volume or density moves it by hundreds of kg.
    """
    zfw_kg = {point.name: point.zfw_kg for point in a321.chart_points(data)}
    certified_kg = {"ceo_89_A": 71500.0, "ceo_93.5_A": 73800.0, "neo_93.5_A": 75600.0}
    for name, mzfw_kg in certified_kg.items():
        assert zfw_kg[name] == pytest.approx(mzfw_kg, abs=160.0), name


def test_highest_feasible():
    """First level with a ratio >= 1, exactly 1 included; ValueError when none has it."""
    levels = [fl * M_PER_FL for fl in (350, 330, 310, 290)]
    assert list(a321.FLIGHT_LEVELS_M) == levels

    def rule(ratios):
        by_level = dict(zip(levels, ratios, strict=True))
        return a321.highest_feasible(lambda h: {"buffet_margin_ratio": by_level[h], "h": h})

    assert rule((1.2, 1.3, 1.4, 1.5))[0] == levels[0]
    assert rule((0.9, 1.0, 1.1, 1.2)) == (levels[1], {"buffet_margin_ratio": 1.0, "h": levels[1]})
    assert rule((0.7, 0.8, 0.999999, 1.1))[0] == levels[3]
    with pytest.raises(ValueError, match=r"0\.6000.*0\.7000.*0\.8000.*0\.9000"):
        rule((0.6, 0.7, 0.8, 0.9))


def test_one_point(data, knobs):
    """A321ceo 89 t A: 2 104.706 NM at FL330 (prototype)."""
    point = a321.chart_points(data)[0]
    with a321.a321_reference_dir(data.fuselage.length_m, REFERENCE_DIR) as folder:
        altitude_m, state = a321.highest_feasible(
            lambda h: a321.chart_state(point.variant, point.tow_kg, point.zfw_kg, h, knobs, folder)
        )
    assert altitude_m == 330 * M_PER_FL
    assert state["range_m"] / M_PER_NM == pytest.approx(2104.706, rel=REL_PROTOTYPE)


def test_cross_check_charts(baseline):
    """Nine chart points with the A320 wing: level, range, errors by the rule and at FL350."""
    expected = {  # FL, range (NM), error by the rule (%), error at FL350 (%)
        "ceo_89_A": (330, 2104.706, -1.0016, -2.7958),
        "ceo_89_B": (330, 2339.627, -1.3232, -3.0982),
        "ceo_93.5_A": (310, 2228.589, -1.0396, -4.4190),
        "ceo_93.5_C": (350, 3324.680, 2.0153, 2.0153),
        "neo_89_A": (330, 2158.367, -3.9017, -5.4706),
        "neo_89_B": (330, 2798.937, -0.5706, -2.1570),
        "neo_93.5_A": (310, 2499.297, 0.0519, -3.2636),
        "neo_93.5_B": (310, 2632.455, -2.0664, -5.3020),
        "neo_93.5_C": (350, 3836.551, 2.3899, 2.3899),
    }
    assert baseline.wing_area_m2 == 122.4
    assert list(baseline.charts) == list(baseline.charts_fl350) == list(expected)
    for name, (level, range_nm, error_pct, error_fl350_pct) in expected.items():
        rule, fl350 = baseline.charts[name], baseline.charts_fl350[name]
        assert rule.altitude_m == pytest.approx(level * M_PER_FL, rel=1e-12), name
        assert fl350.altitude_m == pytest.approx(350 * M_PER_FL, rel=1e-12), name
        assert rule.range_m / M_PER_NM == pytest.approx(range_nm, rel=REL_PROTOTYPE), name
        assert rule.error == pytest.approx(error_pct / 100, abs=ABS_ERROR), name
        assert fl350.error == pytest.approx(error_fl350_pct / 100, abs=ABS_ERROR), name
        assert rule.buffet_margin_ratio >= 1.0, name
        # The rule leaves FL350 only where the margin fails there.
        assert (fl350.buffet_margin_ratio >= 1.0) == (level == 350), name
    assert baseline.rms_error == pytest.approx(0.019273, abs=ABS_ERROR)
    assert baseline.rms_error_fl350 == pytest.approx(0.036524, abs=ABS_ERROR)


def test_cross_check_wing_area(baseline, extended):
    """The same points with 128 m2 at the same span."""
    levels = (330, 330, 330, 350, 330, 330, 310, 310, 350)
    errors_pct = (
        -1.2546,
        -1.5674,
        -2.1818,
        1.3639,
        -4.1420,
        -0.8040,
        -0.2997,
        -2.4069,
        1.7955,
    )
    assert extended.wing_area_m2 == 128.0
    for name, level, error_pct in zip(baseline.charts, levels, errors_pct, strict=True):
        result = extended.charts[name]
        assert result.altitude_m == pytest.approx(level * M_PER_FL, rel=1e-12), name
        assert result.error == pytest.approx(error_pct / 100, abs=ABS_ERROR), name
    assert extended.rms_error == pytest.approx(0.020429, abs=ABS_ERROR)


LIDO = {  # step spec #46, Validation: levels, trip fuel (kg), ratio and difference errors (%)
    "baseline": {
        "levels": {"ceo": (350, 350, 330, 330), "neo": (350, 330, 330, 330)},
        "fuel_kg": {
            "ceo": (5229.152, 7369.784, 10859.825, 15622.122),
            "neo": (4421.502, 6180.796, 9052.164, 13577.765),
        },
        "ratio_pct": (2.1240, 1.2210, 0.4576, 0.1838),
        "difference_pct": {"ceo": (-2.1058, 0.3278, 0.9845), "neo": (-3.0852, -0.7890, -0.1022)},
    },
    "extended": {
        "levels": {"ceo": (350, 350, 350, 350), "neo": (350, 350, 350, 330)},
        "fuel_kg": {
            "ceo": (5244.620, 7387.355, 10965.381, 15800.488),
            "neo": (4430.871, 6215.260, 9137.917, 13603.002),
        },
        "ratio_pct": (2.0386, 1.5433, 0.4331, -0.7630),
        "difference_pct": {"ceo": (-2.0096, 1.9330, 2.5673), "neo": (-1.7028, 0.8475, 0.0710)},
    },
}


@pytest.mark.parametrize("case", ["baseline", "extended"])
def test_cross_check_lido(case, request):
    """Trip fuels on the four routes, and their ratios and differences against Lido."""
    check, expected = request.getfixturevalue(case), LIDO[case]
    routes = ["JFK-ORD", "JFK-MCI", "JFK-DEN", "JFK-LAX"]
    for variant in ("ceo", "neo"):
        results = check.lido[variant]
        assert list(results) == routes
        for i, result in enumerate(results.values()):
            level = expected["levels"][variant][i]
            fuel_kg = expected["fuel_kg"][variant][i]
            assert result.altitude_m == pytest.approx(level * M_PER_FL, rel=1e-12)
            assert result.trip_fuel_kg == pytest.approx(fuel_kg, rel=REL_PROTOTYPE)
            assert result.buffet_margin_ratio >= 1.0
        errors = check.lido_difference_error[variant]
        assert list(errors) == routes[1:]
        expected_errors = [pct / 100 for pct in expected["difference_pct"][variant]]
        assert list(errors.values()) == pytest.approx(expected_errors, abs=ABS_ERROR)
    assert list(check.lido_ratio_error) == routes
    expected_errors = [pct / 100 for pct in expected["ratio_pct"]]
    assert list(check.lido_ratio_error.values()) == pytest.approx(expected_errors, abs=ABS_ERROR)
    # The article's own USG x 6.55 lb/USG, JFK-ORD: 2 017 USG (ceo), 1 670 USG (neo).
    for variant, gallons in (("ceo", 2017), ("neo", 1670)):
        block_kg = gallons * 6.55 * 0.45359237
        assert check.lido[variant]["JFK-ORD"].block_fuel_lido_kg == pytest.approx(block_kg)


def test_cross_check_fuselage_control(data, knobs):
    """Negative control: with the A320 fuselage length the errors move as the prototype's."""
    short = dataclasses.replace(
        data, fuselage=dataclasses.replace(data.fuselage, length_m=A320_LENGTH_M)
    )
    check = a321.cross_check(short, knobs, 122.4, REFERENCE_DIR)
    errors_pct = [100 * result.error for result in check.charts.values()]
    expected_pct = [2.14, 1.76, 2.23, 5.59, -0.90, 2.42, 3.24, 1.03, 5.82]
    assert errors_pct == pytest.approx(expected_pct, abs=0.01)
