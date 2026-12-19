"""Mission mix and ``MissionSet`` against step spec #105 *Validation*.

The expected mix is the hand calculation of the spec from slide 35 of Hornung; the outputs of
``MissionSet`` are compared with aircraft built and solved one by one (round-off: 1e-12).
"""

import dataclasses
import math
import shutil
from pathlib import Path

import pytest
import yaml

from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import (
    PER_MISSION_OUTPUTS,
    REFERENCE_FILE,
    SHARED_OUTPUTS,
    MissionSet,
    load_mission_mix,
)
from mdo.aircraft.model import build_aircraft, solve_aircraft, toc_thrust_n
from mdo.core.errors import MDANotConverged

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
REFERENCE_DIR = CONFIG_DIR / "reference"
LEAP_TOC_N = toc_thrust_n("leap_1a26", REFERENCE_DIR)
BOUNDS_N = (0.85 * LEAP_TOC_N, 1.25 * LEAP_TOC_N)
X = {"bpr": 11.0, "thrust_toc_n": LEAP_TOC_N}
M_PER_NM = 1852.0
PAYLOAD_KG = 35_343 * 0.45359237  # Lido A320-214, JFK-DEN
REL = 1e-12


@pytest.fixture(scope="module")
def knobs():
    calibration = CONFIG_DIR / "calibration"
    return load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml")


@pytest.fixture(scope="module")
def mix():
    return load_mission_mix(REFERENCE_DIR)


@pytest.fixture(scope="module")
def mission_set(mix, knobs):
    return MissionSet(mix, knobs, BOUNDS_N, REFERENCE_DIR)


@pytest.fixture(scope="module")
def outputs(mission_set):
    return mission_set.evaluate(X)


def _independent(knobs, payload_kg, range_m):
    """Solve the neo as built (BPR 11.0, LEAP thrust) on one mission, without ``MissionSet``."""
    problem = build_aircraft(
        "neo",
        "fixed",
        "design",
        reference_dir=REFERENCE_DIR,
        knobs=knobs,
        design_payload_kg=payload_kg,
        design_range_m=range_m,
    )
    return solve_aircraft(problem).values


def test_load_mission_mix_values(mix):
    """Hand calculation from slide 35; e.g. 900-1400: 13 % at 1 121.65 NM."""
    assert [m.name for m in mix.missions] == ["0-600", "600-900", "900-1400", "1400-1500", "1500+"]
    assert [m.weight for m in mix.missions] == pytest.approx(
        [0.59, 0.20, 0.13, 0.01, 0.07], rel=REL
    )
    ranges_nm = [350.07627118644064, 728.0, 1121.6538461538462, 1475.5, 2397.0]
    expected_m = [value * M_PER_NM for value in ranges_nm]
    assert [m.range_m for m in mix.missions] == pytest.approx(expected_m, rel=REL)
    assert [m.payload_kg for m in mix.missions] == pytest.approx([PAYLOAD_KG] * 5, rel=REL)
    assert mix.requirement_payload_kg == pytest.approx(PAYLOAD_KG, rel=REL)
    assert mix.requirement_range_m == pytest.approx(2_778_000.0, rel=REL)
    # Airbus AC, A320neo, MTOW 79 t, point A: 19.28 t over 2 450 NM.
    assert mix.design_payload_kg == pytest.approx(19_280.0, rel=REL)
    assert mix.design_range_m == pytest.approx(4_537_400.0, rel=REL)


def test_weights_sum_to_one(mix):
    assert math.fsum(m.weight for m in mix.missions) == pytest.approx(1.0, rel=REL)


def test_tail_and_coverage_overrides(mix):
    """The tail moves only the open bin; the coverage only the requirement mission."""
    tail = load_mission_mix(REFERENCE_DIR, tail_range_nm=1750.0)
    assert tail.missions[:-1] == mix.missions[:-1]
    assert tail.missions[-1] == dataclasses.replace(mix.missions[-1], range_m=1750.0 * M_PER_NM)
    assert dataclasses.replace(tail, missions=mix.missions) == mix
    for coverage_nm in (1400.0, 2397.0):  # the second is the range of the open bin itself
        covered = load_mission_mix(REFERENCE_DIR, ceiling_coverage_nm=coverage_nm)
        requirement_m = coverage_nm * M_PER_NM
        assert covered == dataclasses.replace(mix, requirement_range_m=requirement_m)


def _with_distribution(folder, edit):
    """Return a copy of the reference folder whose distribution file went through ``edit``."""
    shutil.copytree(REFERENCE_DIR, folder)
    path = folder / REFERENCE_FILE
    tree = yaml.safe_load(path.read_text(encoding="utf-8"))
    edit(tree)
    path.write_text(yaml.safe_dump(tree), encoding="utf-8")
    return folder


def _set(*keys, value):
    def edit(tree):
        for key in keys[:-1]:
            tree = tree[key]
        tree[keys[-1]] = value

    return edit


HORNUNG = "stage_length_distribution"


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (_set(HORNUNG, "cumulative_pct", 29, value=92), "up to 1500 NM has zero weight"),
        (_set(HORNUNG, "cumulative_pct", 5, value=15), "percentages decrease"),
        (_set(HORNUNG, "open_bin", "cumulative_pct", value=99), "not at 100"),
        (_set(HORNUNG, "cumulative_pct", 29, value=100), "open bin has zero weight"),
        (_set(HORNUNG, "bin_lower_edges_nm", 3, value=152), "not contiguous at 150 NM"),
        (_set(HORNUNG, "open_bin", "lower_nm", value=1502), "not contiguous at 1500 NM"),
        (_set(HORNUNG, "cumulative_pct", value=[50, 100]), "differ in number"),
        (_set("groups", "upper_edges_nm", 3, value=1450), "no group holds the bin up to 1500 NM"),
        (_set("groups", "upper_edges_nm", 1, value=600), "edges do not increase"),
        (_set("groups", "names", 1, value="0-600"), "different names"),
    ],
)
def test_bad_distribution_raises(tmp_path, edit, message):
    """Negative controls: each rejection fires on the real file with one value altered."""
    assert load_mission_mix(_with_distribution(tmp_path / "same", lambda tree: None))
    with pytest.raises(ValueError, match=message):
        load_mission_mix(_with_distribution(tmp_path / "altered", edit))


def test_bad_overrides_raise():
    for tail_nm in (1500.0, 800.0, math.nan, math.inf):
        with pytest.raises(ValueError, match="open bin needs a finite range above 1500 NM"):
            load_mission_mix(REFERENCE_DIR, tail_range_nm=tail_nm)
    for coverage_nm in (0.0, -1.0, math.nan, math.inf, 2397.5):
        with pytest.raises(ValueError, match="ceiling_coverage_nm must be in"):
            load_mission_mix(REFERENCE_DIR, ceiling_coverage_nm=coverage_nm)


def test_weighted_fuel_matches_independent_solves(mix, knobs, outputs):
    solved = [_independent(knobs, m.payload_kg, m.range_m) for m in mix.missions]
    weighted_kg = sum(
        m.weight * v["trip_fuel_kg"] for m, v in zip(mix.missions, solved, strict=True)
    )
    assert outputs["weighted_trip_fuel_kg"] == pytest.approx(weighted_kg, rel=REL)
    for name in PER_MISSION_OUTPUTS:
        expected = [values[name] for values in solved]
        assert outputs[f"{name}_missions"] == pytest.approx(expected, rel=REL), name


def test_shared_outputs_are_mission_independent(mission_set, outputs):
    """Premise 2 of the spec: the 14 names agree over the seven aircraft, the 7 others do not."""
    solved = [solve_aircraft(problem, X).values for problem in mission_set.problems]
    assert len(solved) == 7
    for name in SHARED_OUTPUTS:
        assert [v[name] for v in solved] == pytest.approx([outputs[name]] * 7, rel=REL), name
    for name in PER_MISSION_OUTPUTS:
        values = [v[name] for v in solved]
        assert max(values) - min(values) > 1e-3 * max(values), name


def test_requirement_mission(mix, knobs, outputs):
    edge = _independent(knobs, mix.requirement_payload_kg, mix.requirement_range_m)
    ratio = outputs["thrust_ceiling_ratio_requirement"]
    assert ratio == pytest.approx(edge["thrust_ceiling_ratio"], rel=REL)
    design = _independent(knobs, mix.design_payload_kg, mix.design_range_m)
    tow_ratio = design["takeoff_weight_kg"] / 79_000.0  # MTOW of the A320neo, EASA TCDS
    assert outputs["design_range_tow_ratio"] == pytest.approx(tow_ratio, rel=REL)


def test_variables_follow_the_aircraft(mission_set):
    """Units and refs are those of the aircraft's variables; the vectors have one value each."""
    variables = mission_set.problems[0].variables
    declared = {v.name: v for v in (*mission_set.inputs, *mission_set.outputs)}
    assert len(declared) == 2 + 1 + 7 + 2 + 14
    for name in ("bpr", "thrust_toc_n", *SHARED_OUTPUTS):
        assert declared[name] == variables[name]
    for name in PER_MISSION_OUTPUTS:
        vector, scalar = declared[f"{name}_missions"], variables[name]
        assert (vector.shape, vector.unit, vector.ref) == ((5,), scalar.unit, scalar.ref)
    weighted = declared["weighted_trip_fuel_kg"]
    assert (weighted.shape, weighted.unit, weighted.ref) == ((), "kg", 5.0e3)


def test_unreachable_mission_propagates(mix, knobs):
    """A mission of 1e8 m fails as the aircraft alone does on it: same type, same message."""
    far = dataclasses.replace(mix.missions[0], range_m=1e8)
    unreachable = MissionSet(
        dataclasses.replace(mix, missions=(far,)), knobs, BOUNDS_N, REFERENCE_DIR
    )
    with pytest.raises(Exception) as alone:  # noqa: PT011 - its type is what is compared
        solve_aircraft(unreachable.problems[0], X)
    with pytest.raises(type(alone.value)) as raised:
        unreachable.evaluate(X)
    assert type(raised.value) is type(alone.value)
    assert str(raised.value) == str(alone.value)


def test_inner_mda_failure_propagates(mix, knobs):
    """One iteration is not enough for the coupled aircraft: ``MDANotConverged`` comes out."""
    short = MissionSet(mix, knobs, BOUNDS_N, REFERENCE_DIR, inner_max_iter=1)
    with pytest.raises(MDANotConverged):
        short.evaluate(X)


def test_empty_mix_raises(mix, knobs):
    with pytest.raises(ValueError, match="no missions"):
        MissionSet(dataclasses.replace(mix, missions=()), knobs, BOUNDS_N, REFERENCE_DIR)
