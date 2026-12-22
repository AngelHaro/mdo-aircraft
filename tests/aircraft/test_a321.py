"""A321 cross-check against step spec #46 *Validation*.

Weights come from the Airbus AC (Rev. Jul 2026) by hand; the A320 oracle is the committed
prediction of question 1. The A321 ranges and fuels are those of the design-session prototype,
printed to 1e-3 NM or kg: they check the implementation, not the physics.
"""

import dataclasses
import json
from pathlib import Path

import pytest

from mdo.aircraft import a321
from mdo.aircraft.calibration import chart_weights, load_knobs
from mdo.common.data import load

REPO_DIR = Path(__file__).resolve().parents[2]
REFERENCE_DIR = REPO_DIR / "config" / "reference"
CALIBRATION_DIR = REPO_DIR / "config" / "calibration"
STAGE2_JSON = REPO_DIR / "results" / "q1_validation" / "prediction_stage2.json"
M_PER_NM = 1852.0
M_PER_FL = 30.48
A320_LENGTH_M = 37.57
REL_PROTOTYPE = 1e-5  # step spec #46, Validation; the prototype is printed to about 3e-7


@pytest.fixture(scope="module")
def data():
    """Return the A321 data."""
    return load(REPO_DIR / "config" / "a321" / "a321.yaml")


@pytest.fixture(scope="module")
def knobs():
    """Return the knobs of stage 2, as fitted on the A320."""
    return load_knobs(CALIBRATION_DIR / "ceo.yaml", neo_path=CALIBRATION_DIR / "neo.yaml")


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
