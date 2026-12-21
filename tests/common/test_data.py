"""Sourced YAML loader: unit conversion, renaming, source inheritance and refusals."""

import dataclasses
import datetime
import math
import os
from pathlib import Path

import pytest

from mdo.common import data
from mdo.common.data import ReferenceDataError, Source, UnsourcedValueError, load, to_si

DATA = Path(__file__).parent / "data"
# Expected values are written by hand from the exact unit definitions (1 ft = 0.3048 m,
# 1 lb = 0.45359237 kg, 1 NM = 1852 m, g0 = 9.80665 m/s^2); only round-off is tolerated.
REL_ROUND_OFF = 1e-12


@pytest.mark.parametrize(
    ("key", "value", "si_key", "si_value"),
    [
        ("bpr_nd", 11, "bpr_nd", 11.0),
        ("thickness_pct", 12.0, "thickness_nd", 0.12),
        ("span_m", 34.1, "span_m", 34.1),
        ("area_m2", 122.4, "area_m2", 122.4),
        ("volume_m3", 2.0, "volume_m3", 2.0),
        ("mass_kg", 1.0, "mass_kg", 1.0),
        ("time_s", 1.0, "time_s", 1.0),
        ("tt4_K", 1600.0, "tt4_K", 1600.0),
        ("thrust_n", 1.0, "thrust_n", 1.0),
        ("pressure_pa", 1.0, "pressure_pa", 1.0),
        ("speed_mps", 1.0, "speed_mps", 1.0),
        ("angle_rad", 1.0, "angle_rad", 1.0),
        ("density_kg_m3", 1.0, "density_kg_m3", 1.0),
        ("flow_kg_s", 1.0, "flow_kg_s", 1.0),
        ("tsfc_kg_ns", 1.0, "tsfc_kg_ns", 1.0),
        ("lhv_j_kg", 1.0, "lhv_j_kg", 1.0),
        ("cp_j_kgk", 1.0, "cp_j_kgk", 1.0),
        ("span_ft", 100.0, "span_m", 30.48),
        ("chord_in", 10.0, "chord_m", 0.254),
        ("range_nm", 1.5, "range_m", 2778.0),
        ("range_km", 2.5, "range_m", 2500.0),
        ("ceiling_fl", 390, "ceiling_m", 11887.2),
        ("span_ft2", 1000.0, "span_m2", 92.90304),  # _ft2, not _ft
        ("fuel_l", 20.0, "fuel_m3", 0.02),
        ("mtow_t", 73.5, "mtow_kg", 73500.0),
        ("spare_lb", 2.0, "spare_kg", 0.90718474),
        ("thrust_lbf", 1.0, "thrust_n", 4.4482216152605),  # _lbf, not _lb
        ("thrust_dan", 12000, "thrust_n", 120000.0),
        ("thrust_kn", 120.0, "thrust_n", 120000.0),
        ("vapp_kt", 136.0, "vapp_mps", 136.0 * 1852.0 / 3600.0),
        ("sweep_deg", 180.0, "sweep_rad", math.pi),
        ("climb_min", 20.0, "climb_s", 1200.0),
        ("endurance_h", 5.5, "endurance_s", 19800.0),
        ("flow_lb_s", 2.0, "flow_kg_s", 0.90718474),  # _lb_s, not _s
        ("tsfc_g_kns", 15.0, "tsfc_kg_ns", 15.0e-6),
    ],
)
def test_to_si_conversions(key: str, value: float, si_key: str, si_value: float) -> None:
    new_key, new_value = to_si(key, value)
    assert new_key == si_key
    assert isinstance(new_value, float)
    assert pytest.approx(si_value, rel=REL_ROUND_OFF) == new_value


def test_to_si_tuple_and_refusals() -> None:
    assert to_si("x_ft", (0.0, 1000.0)) == ("x_m", (0.0, 304.8))
    # Case-sensitive suffixes; an unknown or missing suffix would pass silently as SI otherwise.
    for bad_key in ("span_FT", "span_furlong", "span", "tt4_k"):
        with pytest.raises(ReferenceDataError, match="suffix"):
            to_si(bad_key, 1.0)
    for bad_value in (math.nan, math.inf, True):
        with pytest.raises(ReferenceDataError, match="finite"):
            to_si("span_m", bad_value)


def test_load_converts_and_renames() -> None:
    tree = load(DATA / "good.yaml")
    # Text, booleans and dates kept; an int becomes a float.
    assert tree.name == "fixture aircraft"
    assert tree.in_service is True
    assert tree.first_flight == datetime.date(1987, 2, 22)
    assert tree.mlw_kg == 66000.0 and isinstance(tree.mlw_kg, float)

    wing = tree.wing
    assert wing.note == "reference wing"
    assert pytest.approx(30.48, rel=REL_ROUND_OFF) == wing.span_m
    assert pytest.approx(92.90304, rel=REL_ROUND_OFF) == wing.area_m2
    assert pytest.approx(25.0 * math.pi / 180.0, rel=REL_ROUND_OFF) == wing.sweep_rad
    assert pytest.approx(0.12, rel=REL_ROUND_OFF) == wing.thickness_nd
    assert pytest.approx(0.254, rel=REL_ROUND_OFF) == wing.chord_m
    # Fields in file order, plus source last; original keys are gone.
    assert [f.name for f in dataclasses.fields(wing)] == [
        "note",
        "span_m",
        "area_m2",
        "sweep_rad",
        "thickness_nd",
        "chord_m",
        "source",
    ]
    assert not hasattr(wing, "span_ft")

    assert pytest.approx(136.0 * 1852.0 / 3600.0, rel=REL_ROUND_OFF) == tree.approach.vapp_mps
    assert pytest.approx(2778.0, rel=REL_ROUND_OFF) == tree.approach.landing.distance_m
    assert tree.approach.landing.tt4_K == 1600.0

    engine = tree.engine
    expected_engine = {
        "thrust_n": 27000.0 * 0.45359237 * 9.80665,
        "max_thrust_n": 120000.0,
        "min_thrust_n": 10000.0,
        "fuel_flow_kg_s": 2.0 * 0.45359237,
        "tsfc_kg_ns": 15.0e-6,
        "mass_kg": 2400.0,
        "spare_kg": 5000.0 * 0.45359237,
        "oil_m3": 0.02,
        "climb_s": 1200.0,
        "endurance_s": 19800.0,
        "bpr_nd": 11.0,
        "ceiling_m": 11887.2,
        "range_m": 100000.0,
        "density_kg_m3": 0.4,
        "lhv_j_kg": 43.0e6,
    }
    for field, expected in expected_engine.items():
        assert pytest.approx(expected, rel=REL_ROUND_OFF) == getattr(engine, field), field


def test_source_and_status_are_inherited() -> None:
    tree = load(DATA / "good.yaml")
    top = Source(
        document="Test document",
        read_on=datetime.date(2026, 12, 14),
        url="https://example.org/doc",
        locator="Table 1",
    )
    assert tree.source == top
    assert tree.source.status == "verified"  # default without any status
    assert tree.wing.source == top  # inherited from the file level
    assert tree.lists.source == top
    assert tree.approach.source == dataclasses.replace(top, status="to_check")
    assert tree.engine.source == dataclasses.replace(top, status="estimate")
    # The nearest source wins, and the status of an enclosing mapping still applies to it.
    assert tree.approach.landing.source == Source(
        document="Second document", read_on=datetime.date(2026, 12, 1), status="to_check"
    )
    # Reserved keys do not become data fields.
    assert not hasattr(tree.approach, "status")


def test_nodes_are_frozen() -> None:
    tree = load(DATA / "good.yaml")
    with pytest.raises(dataclasses.FrozenInstanceError):
        tree.wing.span_m = 1.0
    with pytest.raises(dataclasses.FrozenInstanceError):
        tree.source = None
    with pytest.raises(dataclasses.FrozenInstanceError):
        tree.source.document = "other"


def test_lists_become_tuples() -> None:
    lists = load(DATA / "good.yaml").lists
    assert lists.breakpoints_m == pytest.approx((0.0, 304.8, 609.6), rel=REL_ROUND_OFF)
    assert isinstance(lists.breakpoints_m, tuple)
    assert all(isinstance(value, float) for value in lists.breakpoints_m)
    assert lists.labels == ("a", "b", "c")


@pytest.mark.parametrize(
    ("fixture", "error", "message"),
    [
        ("unsourced.yaml", UnsourcedValueError, r"wing\.span_m"),
        ("source_without_read_on.yaml", UnsourcedValueError, "read_on"),
        ("unknown_suffix.yaml", ReferenceDataError, "span_furlong"),
        ("no_suffix.yaml", ReferenceDataError, "'span'"),
        ("rename_clash.yaml", ReferenceDataError, "span_m"),
        ("bad_status.yaml", ReferenceDataError, "maybe"),
        ("list_of_mappings.yaml", ReferenceDataError, "cases"),
        ("duplicate_key.yaml", ReferenceDataError, "duplicate key 'span_m'"),
        ("status_without_source.yaml", ReferenceDataError, r"wing\.status"),
        ("number_as_string.yaml", ReferenceDataError, "span_m"),
        ("not_finite.yaml", ReferenceDataError, "finite"),
        ("quoted_read_on.yaml", ReferenceDataError, "read_on"),
        ("source_without_document.yaml", UnsourcedValueError, "document"),
        ("keyword_key.yaml", ReferenceDataError, "'class'"),
        ("not_identifier.yaml", ReferenceDataError, "2nd_m"),
        ("null_value.yaml", ReferenceDataError, "null"),
        ("nested_list.yaml", ReferenceDataError, "nested"),
        ("mixed_list.yaml", ReferenceDataError, "mixed"),
        ("empty_list.yaml", ReferenceDataError, "empty"),
        ("unknown_source_key.yaml", ReferenceDataError, "edition"),
        ("top_level_list.yaml", ReferenceDataError, "top level"),
        # Refusals beyond the spec list: each guards one branch of the loader.
        ("source_not_mapping.yaml", ReferenceDataError, "source must be a mapping"),
        ("non_text_document.yaml", ReferenceDataError, r"source\.document"),
        ("non_text_url.yaml", ReferenceDataError, r"source\.url"),
        ("unsourced_list.yaml", UnsourcedValueError, r"wing\.spans_m"),
        ("text_list_under_unit.yaml", ReferenceDataError, "spans_m: text under a unit key"),
        ("non_text_key.yaml", ReferenceDataError, "not text"),
        ("non_text_note.yaml", ReferenceDataError, "note must be text"),
        ("unsupported_value.yaml", ReferenceDataError, "unsupported"),
        ("invalid_yaml.yaml", ReferenceDataError, "invalid YAML"),
        ("sexagesimal.yaml", ReferenceDataError, "'1:30'"),
        ("sexagesimal_float.yaml", ReferenceDataError, "base 60"),
        ("octal.yaml", ReferenceDataError, "'017'"),
        ("hexadecimal.yaml", ReferenceDataError, "'0x1f'"),
        # Review of queue A: YAML 1.1 reads on/off/yes/no as booleans.
        ("bool_under_unit.yaml", ReferenceDataError, "span_m: bool under a unit key"),
        ("date_under_unit.yaml", ReferenceDataError, "duration_s: date under a unit key"),
    ],
)
def test_negative_controls(fixture: str, error: type[Exception], message: str) -> None:
    with pytest.raises(error, match=message) as caught:
        load(DATA / fixture)
    if error is ReferenceDataError:
        # The structural refusals are not mistaken for a missing source.
        assert not isinstance(caught.value, UnsourcedValueError)


REFERENCE_FILES = sorted((Path(__file__).parents[2] / "config" / "reference").glob("*.yaml"))


def _leaves(node: object):
    if dataclasses.is_dataclass(node):
        assert type(node).__dataclass_params__.frozen
        for field in dataclasses.fields(node):
            yield from _leaves(getattr(node, field.name))
    elif isinstance(node, tuple):
        for item in node:
            yield from _leaves(item)
    else:
        yield node


@pytest.mark.parametrize("path", REFERENCE_FILES, ids=lambda path: path.stem)
def test_same_content_is_parsed_once(path: Path) -> None:
    """The shared tree equals a fresh parse, and no caller can alter it."""
    tree = load(path)
    assert load(path) is tree
    fresh = data._parse.__wrapped__(os.fspath(path), path.read_text(encoding="utf-8"))
    assert dataclasses.asdict(tree) == dataclasses.asdict(fresh)
    immutable = (str, int, float, bool, datetime.date, type(None))
    assert all(isinstance(leaf, immutable) for leaf in _leaves(tree))


def test_changed_file_is_parsed_again(tmp_path: Path) -> None:
    """New content gives new values even with the same size and modification time."""
    path = tmp_path / "wing.yaml"
    text = "source:\n  document: Test\n  read_on: 2026-12-21\nspan_m: 34.1\n"
    path.write_text(text, encoding="utf-8")
    before = path.stat()
    assert load(path).span_m == 34.1
    path.write_text(text.replace("34.1", "35.8"), encoding="utf-8")
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert path.stat().st_size == before.st_size
    assert load(path).span_m == 35.8
