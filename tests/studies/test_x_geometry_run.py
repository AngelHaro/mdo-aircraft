"""Study of the geometry figures (step spec #142). Not marked slow: the study takes seconds."""

import copy
import importlib.util
import json
import math
import re
import struct
import time
from pathlib import Path

import pytest
import yaml

REPO_DIR = Path(__file__).resolve().parents[2]
COMMITTED = REPO_DIR / "results" / "x_geometry" / "geometry.json"
FIGURES = ("planform.png", "sections.png", "nacelles.png")
# Step spec #142, P3: closed-form geometry at 1e-9 relative; the neo fan comes from an MDA solved to
# 1e-8, and the width, length and clearance of its nacelle derive from it.
REL_GEOMETRY = 1e-9
REL_NEO = {
    "/aircraft/neo/fan_diameter_m": 1e-6,
    "/aircraft/neo/nacelle_width_m": 1e-5,
    "/aircraft/neo/nacelle_length_m": 1e-5,
    "/aircraft/neo/nacelle_clearance_m": 1e-5,
}
ABS_ROUND_OFF_M = 1e-12  # a difference that is zero but for round-off (tip chord against Airbus)
AIRCRAFT_KEYS = {
    "wing",
    "section_thickness",
    "fan_diameter_m",
    "nacelle_width_m",
    "nacelle_axis_height_m",
    "nacelle_clearance_m",
    "nacelle_length_m",
    "inlet_x_m",
}
WING_KEYS = {
    "area_m2",
    "span_m",
    "y_m",
    "leading_edge_x_m",
    "chord_m",
    "mac_m",
    "sweep_le_rad",
    "sweep_c4_rad",
}


@pytest.fixture(scope="module")
def study():
    """``run.py`` as a module (studies is not a package)."""
    path = REPO_DIR / "studies" / "x_geometry" / "run.py"
    spec = importlib.util.spec_from_file_location("x_geometry_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def out_dir(study, tmp_path_factory):
    """One run of the study for the whole module, under the minute of the spec."""
    out = tmp_path_factory.mktemp("x_geometry") / "new" / "folder"
    start_s = time.perf_counter()
    study.main(["--out", str(out)])
    assert time.perf_counter() - start_s < 60.0
    return out


def _tree(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_outputs(out_dir):
    """The run writes exactly the four files; the figures are at 150 dpi."""
    assert {path.name for path in out_dir.iterdir()} == {"geometry.json", *FIGURES}
    for name in FIGURES:
        png = (out_dir / name).read_bytes()
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        start = png.index(b"pHYs") + 4  # pixels per metre (PNG specification, 11.3.5.3)
        assert struct.unpack(">II", png[start : start + 8]) == (round(150 / 0.0254),) * 2


def test_keys(out_dir):
    """The keys of the spec, and the numbers of its *Validation* in the right place."""
    tree = _tree(out_dir / "geometry.json")
    assert set(tree) == {
        "commit",
        "config_hash",
        "aircraft",
        "differences",
        "airbus_check",
        "real_neo_fan_m",
    }
    assert len(tree["config_hash"]) == 64
    aircraft = tree["aircraft"]
    assert set(aircraft) == {"ceo", "neo", "remodelled"}
    for values in aircraft.values():
        assert set(values) == AIRCRAFT_KEYS and set(values["wing"]) == WING_KEYS
    assert aircraft["ceo"]["wing"] == aircraft["neo"]["wing"]

    # Fan, width, axis height, clearance: tables of Interfaces and Validation, given to 1e-6 m.
    nacelles = {
        "ceo": (1.73482, 2.10, 1.630, 0.580),
        "neo": (1.932794, 1.932794 * 1.31234, 1.765, 0.496763),
        "remodelled": (1.918539, 2.517768, 1.765, 0.506116),
    }
    names = (
        "fan_diameter_m",
        "nacelle_width_m",
        "nacelle_axis_height_m",
        "nacelle_clearance_m",
    )
    for key, expected in nacelles.items():
        actual = [aircraft[key][name] for name in names]
        assert actual == pytest.approx(expected, abs=1e-5), key
    optimum = _tree(REPO_DIR / "results" / "q3_remodelled" / "optimum.json")["best"]["outputs"]
    assert aircraft["remodelled"]["nacelle_clearance_m"] == pytest.approx(
        optimum["nacelle_clearance_m"], rel=1e-9
    )
    # Drawing length times fan over real fan (1.7348 m, 1.9812 m), and the inlets of the decision.
    lengths = [aircraft[key]["nacelle_length_m"] for key in nacelles]
    assert lengths == pytest.approx(
        (3.42, 3.65 * 1.932794 / 1.9812, 3.65 * 1.918539 / 1.9812), abs=1e-5
    )
    assert [aircraft[key]["inlet_x_m"] for key in nacelles] == [11.19, 11.14, 11.14]
    assert tree["real_neo_fan_m"] == pytest.approx(1.9812, rel=1e-12)  # 78 in

    # Remodelled minus A320 of the Validation table.
    expected = {
        "side": (12.680831 - 12.804230, 18.790503 - 18.874230, 0.039672, -0.071773),
        "kink": (14.996163 - 15.031158, 18.780737 - 18.791158, 0.024574, -0.034481),
        "tip": (20.809869 - 20.571041, 22.319673 - 22.071041, 0.009804, -0.012690),
    }
    fields = ("leading_edge_m", "trailing_edge_m", "chord_m", "thickness_m")
    assert set(tree["differences"]) == set(expected)
    for station, values in expected.items():
        assert set(tree["differences"][station]) == set(fields)
        actual = [tree["differences"][station][name] for name in fields]
        assert actual == pytest.approx(values, abs=1e-4), station
    check = tree["airbus_check"]
    assert set(check) == {"outer_chord", "outer_leading_edge", "tip_chord", "tip_leading_edge"}
    assert [row["printed_m"] for row in check.values()] == [1.64, 20.23, 1.5, 20.58]
    for row in check.values():
        assert set(row) == {"drawn_m", "printed_m", "difference_m"}
        assert row["difference_m"] == pytest.approx(row["drawn_m"] - row["printed_m"], abs=1e-12)
        assert abs(row["difference_m"]) <= 0.02


def _differences(expected, actual, path=""):
    """Paths where two JSON trees differ beyond the tolerances of the spec."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected) != set(actual):
            return [f"{path}: keys"]
        return [d for k in expected for d in _differences(expected[k], actual[k], f"{path}/{k}")]
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: length"]
        pairs = enumerate(zip(expected, actual, strict=True))
        return [d for i, (a, b) in pairs for d in _differences(a, b, f"{path}/{i}")]
    if isinstance(expected, float) and isinstance(actual, float):
        rel_tol = REL_NEO.get(path, REL_GEOMETRY)
        same = math.isclose(expected, actual, rel_tol=rel_tol, abs_tol=ABS_ROUND_OFF_M)
        return [] if same else [path]
    return [] if type(expected) is type(actual) and expected == actual else [path]


def test_committed_reproducible(out_dir):
    """The committed file equals a fresh run, the commit apart; altered trees are refused."""
    committed, fresh = _tree(COMMITTED), _tree(out_dir / "geometry.json")
    assert len(committed.pop("commit")) == 40, "the results must come from a clean tree"
    fresh.pop("commit")
    assert _differences(committed, fresh) == []

    def altered(change):
        tree = copy.deepcopy(committed)
        change(tree)
        return _differences(committed, tree)

    # Negative controls: each change is reported, and only it.
    def move_chord(tree):
        tree["aircraft"]["remodelled"]["wing"]["chord_m"][2] *= 1.0 + 1e-6

    def move_neo_fan(tree):
        tree["aircraft"]["neo"]["fan_diameter_m"] *= 1.0 + 2e-6

    def move_neo_width(tree):
        tree["aircraft"]["neo"]["nacelle_width_m"] *= 1.0 + 2e-5

    def drop_key(tree):
        tree["aircraft"]["ceo"].pop("inlet_x_m")

    def drop_station(tree):
        tree["aircraft"]["neo"]["wing"]["y_m"].pop()

    def change_hash(tree):
        tree["config_hash"] = "0" * 64

    assert altered(move_chord) == ["/aircraft/remodelled/wing/chord_m/2"]
    assert altered(move_neo_fan) == ["/aircraft/neo/fan_diameter_m"]
    assert altered(move_neo_width) == ["/aircraft/neo/nacelle_width_m"]
    assert altered(drop_key) == ["/aircraft/ceo: keys"]
    assert altered(drop_station) == ["/aircraft/neo/wing/y_m: length"]
    assert altered(change_hash) == ["/config_hash"]


@pytest.fixture(scope="module")
def scene(study):
    return study.build_scene(yaml.safe_load(study.STUDY_FILE.read_text(encoding="utf-8")))


def test_tail_outline(study, scene):
    """The drawn tail ends where the Airbus drawing puts it: a wrong sign or arm would move it.

    Trailing edge of the tip 36.71 m from the nose (``tail_position`` of ``a320_balance.yaml``) and
    span 12.45 m (Jenkinson, Data A); 1 mm absorbs the rounding of the tabulated aspect ratio 5.0.
    """
    y_m, x_m = study._tail_outline(scene)
    assert max(y_m) - min(y_m) == pytest.approx(12.45, abs=1e-3)
    tip_m = [x for y, x in zip(y_m, x_m, strict=True) if y == max(y_m)]
    assert max(tip_m) == pytest.approx(36.71, abs=1e-3)


def test_equal_axes(study, scene):
    """Every panel is to scale (one metre is the same in both directions), sections at one scale."""
    figures = {
        "planform": (study.planform_figure(scene), 3),
        "sections": (study.sections_figure(scene), 3),
        "nacelles": (study.nacelles_figure(scene), 1),
    }
    for name, (figure, panels) in figures.items():
        assert len(figure.axes) == panels, name
        figure.draw_without_rendering()  # the aspect is applied when the figure is drawn
        for axes in figure.axes:
            origin, unit = axes.transData.transform([(0.0, 0.0), (1.0, 1.0)])
            across, up = abs(unit - origin)
            assert across == pytest.approx(up, rel=1e-6), name
    scales = [
        axes.transData.transform((1.0, 0.0))[0] - axes.transData.transform((0.0, 0.0))[0]
        for axes in figures["sections"][0].axes
    ]
    assert scales == pytest.approx([scales[0]] * 3, rel=1e-6)


def test_page_figures():
    """Page 2.4 shows the three committed figures (and those of other studies, #143)."""
    page = REPO_DIR / "docs" / "knowledge" / "spec" / "2.4-geometry.md"
    links = re.findall(r"!\[[^\]]+\]\(([^)]+)\)", page.read_text(encoding="utf-8"))
    shown = [(page.parent / link).resolve() for link in links]
    own = [path for path in shown if path.parent == COMMITTED.parent]
    assert own == [COMMITTED.parent / name for name in FIGURES]
    assert all(path.is_file() for path in shown)
