"""Numbers, tables and figures of the report against the committed results (step spec #146).

The expected numbers are read here from the JSON and YAML files, never through the script.
"""

import contextlib
import importlib.util
import inspect
import io
import json
import re
import shutil
import zlib
from pathlib import Path

import numpy
import pytest
import yaml
from matplotlib.backends.backend_agg import FigureCanvasAgg

REPO_DIR = Path(__file__).resolve().parents[1]
REPORT_DIR = REPO_DIR / "docs" / "report"
GENERATED_DIR = REPORT_DIR / "generated"
HALF_UNIT = 0.5 * (1.0 + 1e-6)  # rounding to the last decimal; 1e-6 absorbs the float round-off


@pytest.fixture(scope="module")
def script():
    """Return the module docs/report/scripts/make_artifacts.py (docs is not a package)."""
    path = REPORT_DIR / "scripts" / "make_artifacts.py"
    spec = importlib.util.spec_from_file_location("report_make_artifacts", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def fresh(script, tmp_path_factory):
    """Return the folder of a fresh run of the script."""
    out = tmp_path_factory.mktemp("report") / "new" / "folder"
    script.main(["--out", str(out)])
    return out


@pytest.fixture
def root_copy(tmp_path):
    """Return a root with a copy of the committed results and configuration, free to alter."""
    skip = shutil.ignore_patterns("raw", "*.png", "*.csv")
    shutil.copytree(REPO_DIR / "results", tmp_path / "results", ignore=skip)
    shutil.copytree(REPO_DIR / "config", tmp_path / "config")
    return tmp_path


def _tree(path):
    file = REPO_DIR / (path if path.startswith("config/") else f"results/{path}")
    text = file.read_text(encoding="utf-8")
    return json.loads(text) if file.suffix == ".json" else yaml.safe_load(text)


def _alter(root, path, change):
    """Apply ``change`` to the tree of a JSON result of ``root``."""
    file = root / "results" / path
    tree = json.loads(file.read_text(encoding="utf-8"))
    change(tree)
    file.write_text(json.dumps(tree), encoding="utf-8")


def _macros(text):
    pairs = re.findall(r"^\\newcommand\{\\Val([A-Za-z]+)\}\{(.*)\}$", text, flags=re.MULTILINE)
    assert len(pairs) == len(text.splitlines()) - 1  # every line but the first is one macro
    return dict(pairs)


def _declared():
    return yaml.safe_load((REPORT_DIR / "values.yaml").read_text(encoding="utf-8"))


def _is_rounding_of(text, exact):
    """Return whether ``text`` is ``exact`` within half a unit of its last printed decimal."""
    mantissa, _, exponent = text.partition("e")
    unit = 10.0 ** (int(exponent or 0) - len(mantissa.partition(".")[2]))
    return abs(float(text) - exact) <= HALF_UNIT * unit


# ----------------------------------------------------------------------------- values
def _branches(node, path, skip):
    """Follow one key of values.yaml down to its numbers; ``*`` opens every entry but ``skip``."""
    nodes = [node]
    for step in path:
        if step == "*":
            nodes = [child for n in nodes for name, child in n.items() if name != skip]
        else:
            nodes = [n[step] for n in nodes]
    return nodes


def _exact(entry):
    """Return the unrounded number of an entry, by the rules in the header of values.yaml."""
    paths = entry["key"] if isinstance(entry["key"][0], list) else [entry["key"]]
    tree = _tree(entry["file"])
    found = [x for path in paths for x in _branches(tree, path, entry.get("skip"))]
    match entry.get("reduce"):
        case None:
            assert len(found) == 1
            x = found[0]
        case "count":
            x = len(found)
        case "count_above":
            x = len([v for v in found if v > entry["limit"]])
        case "count_below":
            x = len([v for v in found if v < entry["limit"]])
        case "max":
            x = max(found)
        case "min":
            x = min(found)
        case "max_abs":
            x = max(max(found), min(found), key=abs)
        case other:
            raise AssertionError(f"unknown reduce {other}")
    if "minus" in entry:
        x -= _branches(_tree(entry["minus"]["file"]), entry["minus"]["key"], None)[0]
    over = entry.get("over", 1.0)
    if isinstance(over, dict):
        over = _branches(_tree(over["file"]), over["key"], None)[0]
    x = entry.get("scale", 1.0) * (x / over + entry.get("offset", 0.0))
    return abs(x) if entry.get("abs") else x


def test_macro_names():
    """values.yaml, values.tex and the text have the same macros; none is pending."""
    sections = sorted((REPORT_DIR / "sections").glob("*.tex"))
    used = {
        name
        for file in sections
        for name in re.findall(r"\\Val([A-Za-z]+)", file.read_text(encoding="utf-8"))
    }
    written = _macros((GENERATED_DIR / "values.tex").read_text(encoding="utf-8"))
    assert set(_declared()) == set(written) == used
    assert list(written) == sorted(written)
    assert [name for name, number in written.items() if number == "?"] == []


def test_values_committed(fresh):
    """The committed values.tex equals a fresh run, written with LF and naming its source."""
    raw = (fresh / "values.tex").read_bytes()
    assert b"\r" not in raw
    text = raw.decode("utf-8")
    assert text.splitlines()[0] == (
        "% generated by docs/report/scripts/make_artifacts.py from docs/report/values.yaml"
    )
    assert (GENERATED_DIR / "values.tex").read_text(encoding="utf-8") == text


def test_values_against_json():
    """Each number is the JSON value rounded to its declared decimals; a count is exact."""
    written = _macros((GENERATED_DIR / "values.tex").read_text(encoding="utf-8"))
    for name, entry in _declared().items():
        text, exact = written[name], _exact(entry)
        assert re.fullmatch(r"-?\d+(\.\d+)?(e[-+]\d+)?", text), name
        digits = len(text.partition("e")[0].partition(".")[2])
        assert digits == entry.get("sci", entry.get("decimals")), name
        assert ("e" in text) == ("sci" in entry), name
        if str(entry.get("reduce")).startswith("count"):
            assert int(text) == exact, name
        else:
            assert _is_rounding_of(text, exact), (name, text, exact)


def test_rounding_check_rejects():
    """Negative control of the comparison: one unit of the last decimal away is not a rounding."""
    assert _is_rounding_of("1.22", 1.2249)
    assert not _is_rounding_of("1.22", 1.2251)
    assert _is_rounding_of("5.5e-09", 5.549e-9)
    assert not _is_rounding_of("5.5e-09", 5.56e-9)


def test_known_values(script):
    """Values the step spec #146 (*Validation*) gives, unchanged by #141."""
    numbers = script.values(REPO_DIR)
    expected = {
        "QTwoBpr": "10.93",
        "GainMixAbs": "14.6",
        "StageOneWorst": "-5.74",
        "StageTwoWorst": "4.70",
        "AThreeTwoOneRms": "1.9",
        "AThreeTwoOneRmsFixed": "3.7",
    }
    assert {name: numbers[name] for name in expected} == expected


def test_changed_result_is_seen(script, root_copy):
    """A gain 10 % larger in the results changes its macros, and only those."""
    committed = _macros((GENERATED_DIR / "values.tex").read_text(encoding="utf-8"))
    assert script.values(root_copy) == committed

    def change(tree):
        tree["gains"]["best_vs_engine_only"] *= 1.1

    _alter(root_copy, "q3_remodelled/optimum.json", change)
    altered = script.values(root_copy)
    changed = {name for name in committed if altered[name] != committed[name]}
    assert changed == {"GainNominal", "GainNominalAbs"}


def test_missing_key_raises(script, root_copy):
    """A result without a declared key, or with a shorter list, is an error naming the macro."""
    _alter(root_copy, "q1_mission_mix/decomposition_mix.json", lambda t: t["by_mission"].pop())
    with pytest.raises(KeyError, match="LongFuelShare"):
        script.values(root_copy)
    shutil.copy(REPO_DIR / "results/q1_mission_mix/decomposition_mix.json",
                root_copy / "results/q1_mission_mix")  # fmt: skip
    _alter(root_copy, "q2_mission_mix/optimum.json", lambda t: t["best"].pop("bpr"))
    with pytest.raises(KeyError, match="QTwoBpr"):
        script.values(root_copy)


def test_missing_file_is_pending(script, root_copy):
    """Only the values of a study without results are pending."""
    (root_copy / "results/x_drag_law/drag_law.json").unlink()
    pending = {name for name, number in script.values(root_copy).items() if number == "?"}
    expected = {n for n, entry in _declared().items() if entry["file"].startswith("x_drag_law/")}
    assert pending == expected


def test_repeated_macro_raises(script):
    """A macro declared twice is an error, not the last value."""
    with pytest.raises(ValueError, match="Kappa"):
        script._declared("Kappa: {file: a}\nMix: {file: b}\nKappa: {file: c}\n")


# ----------------------------------------------------------------------------- tables
TABLE_NAMES = {
    "tab_drag_laws",
    "tab_calibration",
    "tab_designs",
    "tab_openmdao",
    "tab_margin_cases",
    "tab_ranking",
    "tab_provenance",
}


def _table(name):
    """Return header and rows of a committed table, each a list of cells."""
    text = (GENERATED_DIR / f"{name}.tex").read_text(encoding="utf-8")
    head, body = text.split("\\toprule\n")[1].split("\\midrule\n", 1)
    body = body.split("\\bottomrule")[0].replace("\\midrule", "")
    header = [cell.strip() for cell in head.removesuffix(" \\\\\n").split("&")]
    rows = [line.split("&") for line in body.split("\\\\\n") if line.strip()]
    return header, [[cell.strip() for cell in row] for row in rows]


def _assert_cells(cells, exact, where):
    r"""Each cell is ``\num`` with the exact number rounded to the decimals it prints."""
    assert len(cells) == len(exact), where
    for cell, x in zip(cells, exact, strict=True):
        number = re.fullmatch(r"\\num\{(-?\d+(?:\.\d+)?(?:e[-+]\d+)?)\}", cell)
        assert number, (where, cell)
        assert _is_rounding_of(number[1], x), (where, cell, x)


def test_tables_committed(script, fresh):
    """The committed tables equal a fresh run; the first line names the files of each one."""
    assert set(script.tables(REPO_DIR)) == TABLE_NAMES
    assert {file.stem for file in GENERATED_DIR.glob("tab_*.tex")} == TABLE_NAMES
    for name in TABLE_NAMES:
        raw = (fresh / f"{name}.tex").read_bytes()
        assert b"\r" not in raw
        text = raw.decode("utf-8")
        assert (GENERATED_DIR / f"{name}.tex").read_text(encoding="utf-8") == text, name
        start = "% generated by docs/report/scripts/make_artifacts.py from "
        assert text.startswith(start), name
        sources = text.splitlines()[0].removeprefix(start).split(", ")
        assert all((REPO_DIR / file).is_file() for file in sources), name


def test_table_columns():
    """Every row has the columns of the header, and the tabular declares as many."""
    for name in TABLE_NAMES:
        header, rows = _table(name)
        text = (GENERATED_DIR / f"{name}.tex").read_text(encoding="utf-8")
        columns = text.splitlines()[1].removeprefix("\\begin{tabular}")[1:-1]
        letters = re.sub(r"@\{(?:[^{}]|\{[^{}]*\})*\}", "", columns)
        assert re.fullmatch("[lr]+", letters), name
        assert rows, name
        assert {len(row) for row in rows} == {len(header)} == {len(letters)}, name


def test_table_calibration_against_yaml():
    ceo = _tree("config/calibration/ceo.yaml")
    expected = [  # knob and start of the name of its residuals, in the order of the calibration
        ("m_star", None),
        ("k_cd0", "fcom_edge"),
        ("k_tsfc", "fcom_ff"),
        ("k_short_segments", "chart_ceo_78"),
        ("k_takeoff", "takeoff_sl"),
        ("v2_factor", "second_segment"),
        ("k_landing", "landing_sl"),
    ]
    rows = _table("tab_calibration")[1]
    assert len(rows) == len(expected)
    for row, (knob, start) in zip(rows, expected, strict=True):
        _assert_cells([row[1]], [ceo["knobs"][knob]], knob)
        if start is None:
            assert row[3] == "0"  # one datum, one knob: solved exactly
            continue
        errors = [x for name, x in ceo["fit_residuals"].items() if name.startswith(start)]
        _assert_cells([row[3]], [100 * max(max(errors), min(errors), key=abs)], knob)


def test_tables_against_json():
    """The numbers of the other numeric tables are those of the JSON, row by row."""
    laws = _tree("x_drag_law/drag_law.json")["questions"]
    both = [laws["torenbeek"], laws["korn"]]

    def worst(law, stage):
        errors = law[stage]["chart_errors"]
        return 100 * max((x for name, x in errors.items() if "neo" in name), key=abs)

    header, rows = _table("tab_drag_laws")
    assert header[1:] == ["Torenbeek", "Korn"]
    expected = [
        [worst(law, "stage1") for law in both],
        [worst(law, "stage2") for law in both],
        [law["stage2"]["jfk_den_gain_percent"] for law in both],
        [law["question2"]["bpr"] for law in both],
        [law["question2"]["trip_fuel_kg"] for law in both],
    ]
    for row, exact in zip(rows, expected, strict=True):
        _assert_cells(row[1:], exact, row[0])

    optimum = _tree("q3_remodelled/optimum.json")
    points = [optimum[name] for name in ("engine_only", "best", "fixed_thickness")]
    factors = {  # in the units of each row
        "bpr": 1,
        "thrust_toc_n": 1e-3,
        "wing_area_m2": 1,
        "aspect_ratio": 1,
        "sweep_c4_rad": 57.29577951308232,
        "thickness_mean": 100,
        "mach_cruise": 1,
        "altitude_cruise_m": 1,
    }
    rows = _table("tab_designs")[1]
    assert len(rows) == len(factors) + 3
    for row, (variable, factor) in zip(rows, factors.items(), strict=False):
        _assert_cells(row[1:], [p["design"][variable] * factor for p in points], variable)
    _assert_cells(rows[-3][1:], [p["outputs"]["span_total_m"] for p in points], "span")
    _assert_cells(rows[-2][1:], [p["weighted_trip_fuel_kg"] for p in points], "fuel")
    assert rows[-1][1] == "reference"
    gains = optimum["gains"]
    exact = [gains["best_vs_engine_only"], gains["fixed_thickness_vs_engine_only"]]
    _assert_cells(rows[-1][2:], [100 * x for x in exact], "gain")

    problems = _tree("x_openmdao/comparison.json")["problems"]
    rows = _table("tab_openmdao")[1]
    for row, name in zip(rows, ("sellar", "open_mission", "question3"), strict=True):
        p = problems[name]
        exact = [p["objective_difference"]["SLSQP"], p["objective_difference"]["COBYLA"]]
        exact += [p["derivative_difference"], p["multiplier_difference"]]
        _assert_cells(row[1:], exact, name)

    seeds = _tree("q3_remodelled/exploration.json")["seeds"]
    samples = [seeds[name]["regression"]["coefficients"] for name in ("0", "1")]
    labels = {
        "Thrust at top of climb": "thrust_toc_n",
        "Aspect ratio": "aspect_ratio",
        "Wing area": "wing_area_m2",
        "Cruise Mach number": "mach_cruise",
        "Mean thickness ratio": "thickness_mean",
        "Sweep": "sweep_c4_rad",
        "Bypass ratio": "bpr",
        "Cruise altitude": "altitude_cruise_m",
    }
    rows = _table("tab_ranking")[1]
    assert {row[0] for row in rows} == set(labels) and len(rows) == len(samples[0])
    for row in rows:
        _assert_cells(row[1:], [sample[labels[row[0]]] for sample in samples], row[0])
    sizes = [abs(samples[0][labels[row[0]]]) for row in rows]
    assert sizes == sorted(sizes, reverse=True)


def test_table_margin_cases_against_json():
    """The 48 cases, down the left half and then down the right one."""
    cases = list(_tree("q3_margin/margin.json")["cases"].values())
    rows = _table("tab_margin_cases")[1]
    cells = [row[:5] for row in rows] + [row[5:] for row in rows]
    assert len(cells) == len(cases) == 48
    for row, case in zip(cells, cases, strict=True):
        settings = case["settings"]
        exact = [settings["k_wing_weight"], settings["k_climb_thrust"]]
        exact += [100 * case["gain"], 100 * case["gain_fixed_thickness"]]
        if settings["kappa"] is None:
            assert row[0] == "Torenbeek"
        else:
            _assert_cells(row[:1], [settings["kappa"]], "kappa")
        _assert_cells(row[1:], exact, "case")
    assert [row[0] for row in cells].count("Torenbeek") == 1


def test_table_provenance_against_json():
    """A row per study (two for question 1) with 7 characters of its commit and of its hash."""
    text = (GENERATED_DIR / "tab_provenance.tex").read_text(encoding="utf-8")
    files = [Path(file) for file in text.splitlines()[0].split(" from ")[1].split(", ")]
    studies = {folder.name for folder in (REPO_DIR / "results").iterdir() if folder.is_dir()}
    assert {file.parts[1] for file in files} == studies
    rows = _table("tab_provenance")[1]
    for row, file in zip(rows, files, strict=True):
        tree = json.loads((REPO_DIR / file).read_text(encoding="utf-8"))
        cells = [re.sub(r"\\texttt\{(.*)\}", r"\1", cell).replace("\\_", "_") for cell in row]
        stage = {"prediction": ", first stage", "prediction_stage2": ", second stage"}
        name = file.parts[1] + stage.get(file.stem, "")
        assert cells == [name, tree["commit"][:7], tree["config_hash"][:7]]


def test_tables_read_the_root(script, root_copy):
    """An altered result of ``root`` changes its table and no other."""
    before = script.tables(root_copy)

    def change(tree):
        tree["cases"]["nominal"]["gain"] *= 1.1

    _alter(root_copy, "q3_margin/margin.json", change)
    after = script.tables(root_copy)
    assert {name for name in before if after[name] != before[name]} == {"tab_margin_cases"}


# ----------------------------------------------------------------------------- figures
WIDTHS_IN = {
    "fig_drag_laws": 6.3,
    "fig_payload_range": 6.3,
    "fig_gain_source": 3.05,
    "fig_bpr": 3.05,
    "fig_planform": 6.3,
    "fig_margin": 3.05,
    "fig_gain_split": 3.05,
    "fig_front": 3.05,
    "fig_a321": 3.05,
    "fig_coupling": 4.2,
    "fig_clearance": 5.4,
    "fig_cost_index": 4.2,
}
DIMENSIONLESS = {  # axis labels that need no unit
    "Drag-divergence Mach",
    "Mach error, law $-$ data",
    "Bypass ratio",
    "Optimum bypass ratio",
    "Thrust / LEAP-1A26",
    "Cruise Mach number",
    "Coupling strength $k$",
    "Discipline calls",
    "Combination, sorted by gain",
}
NAMED_CATEGORIES = {("fig_gain_split", "y"), ("fig_a321", "y")}
PICTURES = {"fig_aircraft": "aircraft"}


@pytest.fixture(scope="module")
def drawn(script):
    """Return the figures of the committed results."""
    return script.figures(REPO_DIR)


def _points(line):
    return [list(map(float, line.get_xdata())), list(map(float, line.get_ydata()))]


def _line(axes, label):
    (line,) = [line for line in axes.get_lines() if line.get_label() == label]
    return line


def _pdf_objects(raw):
    """Return a PDF with its compressed streams inflated: the dictionaries are inside them."""
    assert raw.startswith(b"%PDF")
    parts = [raw]
    for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", raw, flags=re.DOTALL):
        with contextlib.suppress(zlib.error):  # a stream that is not compressed
            parts.append(zlib.decompressobj().decompress(stream))
    return b"\n".join(parts)


@pytest.mark.parametrize(
    ("font_type", "mark"), [(3, b"/Type3"), (42, b"/CIDFontType2"), (42, b"/CreationDate")]
)
def test_pdf_marks_are_seen(script, font_type, mark):
    """Negative control: a file with a Type 3 font or with a date shows it to the test."""
    file = io.BytesIO()
    with script.plt.rc_context({"pdf.fonttype": font_type}):
        figure = script.Figure()
        figure.text(0.5, 0.5, "text")
        figure.savefig(file, format="pdf")
    assert mark in _pdf_objects(file.getvalue())


def test_figures(drawn, fresh):
    """Twelve PDF files of the declared width, with units on the axes and legible text."""
    assert set(drawn) == set(WIDTHS_IN)
    for folder in (fresh, GENERATED_DIR):
        assert {file.stem for file in folder.glob("*.pdf")} == set(WIDTHS_IN)
        for file in folder.glob("*.pdf"):
            objects = _pdf_objects(file.read_bytes())
            assert b"/CreationDate" not in objects, file.name
            assert b"/CIDFontType2" in objects, file.name  # pdf.fonttype 42 embeds TrueType
            assert b"/Type3" not in objects, file.name
    for name, figure in drawn.items():
        assert figure.get_size_inches()[0] == pytest.approx(WIDTHS_IN[name]), name
        figure.draw_without_rendering()
        for axes in figure.axes:
            groups = {"x": axes.get_shared_x_axes(), "y": axes.get_shared_y_axes()}
            for which, axis in (("x", axes.xaxis), ("y", axes.yaxis)):
                shared = any(
                    getattr(other, f"get_{which}label")()
                    for other in groups[which].get_siblings(axes)
                )
                label = axis.get_label_text()
                if not label:
                    assert shared or (name, which) in NAMED_CATEGORIES, (name, which)
                    continue
                assert label in DIMENSIONLESS or re.search(r"\([^()]+\)$", label), (name, label)
                assert 7.0 <= axis.label.get_fontsize() <= 9.0, (name, label)
                ticks = axis.get_ticklabels()
                assert all(7.0 <= tick.get_fontsize() <= 9.0 for tick in ticks), (name, label)
            legend = axes.get_legend()
            small = [*axes.texts, *(legend.get_texts() if legend else [])]
            assert all(text.get_fontsize() >= 6.0 for text in small), name
            if axes.get_title():
                assert len(figure.axes) == 2, name


def test_pictures(fresh):
    """The 3D view is a copy of that of the study."""
    for name, source in PICTURES.items():
        original = (REPO_DIR / f"results/x_openvsp/{source}.png").read_bytes()
        assert (fresh / f"{name}.png").read_bytes() == original
        assert (GENERATED_DIR / f"{name}.png").read_bytes() == original


def test_plotted_data(drawn):
    """The points of four figures are those of the JSON, exact: plotting does not round."""
    study = _tree("x_drag_law/drag_law.json")
    sweep_deg = _tree("config/drag_law/ciornei_2005.yaml")["sweep_c4_deg"]
    trend, errors = drawn["fig_drag_laws"].axes
    for law, label in (("torenbeek", "Torenbeek"), ("korn", "Korn")):
        points = _points(_line(errors, label))
        assert points == [sweep_deg, study["fit"][law]["errors"]]
        assert len(points[0]) == 29
        points = _points(_line(trend, label))
        assert points == [study["trend"]["sweep_deg"], study["trend"][law]]

    rubber = _tree("q2_mission_mix/bpr_sweep.json")["rubber"]
    optimum = _tree("q2_mission_mix/optimum.json")
    leap_n = optimum["neo_as_built"]["thrust_toc_n"]
    fuel, thrust = drawn["fig_bpr"].axes
    limits = {
        "Sized by the take-off length": "takeoff_field_length_m:upper",
        "Sized by the climb ceiling": "thrust_ceiling_ratio_requirement:lower",
    }
    shown = 0
    for label, limit in limits.items():
        points = [p for p in rubber if p["active"] == [limit]]
        shown += len(points)
        bpr = [p["bpr"] for p in points]
        assert _points(_line(fuel, label)) == [bpr, [p["trip_fuel_kg"] for p in points]]
        ratio = [p["thrust_toc_n"] / leap_n for p in points]
        assert _points(_line(thrust, label)) == [bpr, pytest.approx(ratio, rel=1e-12)]
    assert shown == len(rubber)
    best = optimum["best"]
    assert _points(_line(fuel, "Optimum")) == [[best["bpr"]], [best["trip_fuel_kg"]]]

    front, nsga2 = _tree("q3_pareto/front.json"), _tree("q3_pareto/nsga2.json")
    (axes,) = drawn["fig_front"].axes
    for key, label in (("reference", "Reference aircraft"), ("front", "Redesigned aircraft")):
        time = [p["mean_time_min"] for p in front[key]]
        burnt = [p["point"]["weighted_trip_fuel_kg"] for p in front[key]]
        assert _points(_line(axes, label)) == [time, burnt]
    neo = front["neo"]
    expected = [[neo["mean_time_min"]], [neo["weighted_trip_fuel_kg"]]]
    assert _points(_line(axes, "A320neo")) == expected
    people = nsga2["individuals"]
    time = [p["time_factor"] * neo["mean_time_min"] for p in people]
    points = _points(_line(axes, "NSGA-II, last generation"))
    assert points == [pytest.approx(time, rel=1e-12), [p["weighted_trip_fuel_kg"] for p in people]]

    cases = _tree("q3_margin/margin.json")["cases"]
    ruled = [case for name, case in cases.items() if name != "torenbeek"]
    ruled.sort(key=lambda case: case["gain"])
    (axes,) = drawn["fig_margin"].axes
    order = list(range(1, 48))
    free = [100 * case["gain"] for case in ruled]
    fixed = [100 * case["gain_fixed_thickness"] for case in ruled]
    assert _points(_line(axes, "Thickness free")) == [order, pytest.approx(free, rel=1e-12)]
    assert _points(_line(axes, "Thickness fixed")) == [order, pytest.approx(fixed, rel=1e-12)]
    assert [-1.0, -1.0] in [_points(line)[1] for line in axes.get_lines()]
    marks = {text.get_text(): text.xy for text in axes.texts}
    assert set(marks) == {"nominal", "worst"}
    assert marks["nominal"][1] == pytest.approx(100 * cases["nominal"]["gain"], rel=1e-12)
    assert marks["worst"] == (47, pytest.approx(max(free), rel=1e-12))


def test_planform_panels(drawn):
    """The wing to scale is the outline of the JSON; the other panel moves it five times as much."""
    figure = drawn["fig_planform"]
    aircraft = _tree("x_geometry/geometry.json")["aircraft"]
    neo, new = (aircraft[name]["wing"] for name in ("neo", "remodelled"))
    scale, change = figure.axes
    assert [axes.get_title() for axes in (scale, change)] == [
        "To scale",
        "Change magnified 5 times",
    ]
    for axes, factor in ((scale, 1), (change, 5)):
        assert axes.get_aspect() == 1.0
        for label, times in (("A320neo", 0), ("Remodelled", factor)):
            y, x = _points(_line(axes, label))
            n = len(neo["y_m"])
            chord = [back - front for front, back in zip(x[:n], x[n : 2 * n][::-1], strict=True)]
            for drawn_m, key in ((y[:n], "y_m"), (x[:n], "leading_edge_x_m"), (chord, "chord_m")):
                expected = [a + times * (b - a) for a, b in zip(neo[key], new[key], strict=True)]
                assert drawn_m == pytest.approx(expected, rel=1e-12)


def test_planform_colours(drawn):
    """Every strip has the colour that the legend gives it, on the rendered figure."""
    figure = drawn["fig_planform"]
    (legend,) = figure.legends
    texts = [text.get_text() for text in legend.get_texts()]
    assert texts == ["Only A320neo", "Only remodelled A320", "Both", "Side of the fuselage"]
    key = {
        text: [round(255 * c) for c in patch.get_facecolor()[:3]]
        for text, patch in zip(texts, legend.get_patches(), strict=False)
    }
    canvas = FigureCanvasAgg(figure)
    canvas.draw()
    image = numpy.asarray(canvas.buffer_rgba())
    change = figure.axes[1]
    # Magnified by 5 (geometry.json): at 16 m the leading edge moves aft and so does the trailing
    # edge; at 3 m both move forward.
    for y_m, x_m, text in (
        (16.0, 20.4, "Only A320neo"),
        (16.0, 22.4, "Only remodelled A320"),
        (11.0, 18.5, "Both"),
        (3.0, 12.95, "Only remodelled A320"),
        (3.0, 18.72, "Only A320neo"),
    ):
        column, row = change.transData.transform((y_m, x_m))
        pixel = image[image.shape[0] - 1 - int(row), int(column), :3].tolist()
        assert pixel == pytest.approx(key[text], abs=1), (y_m, x_m)  # 8-bit rounding


def test_drag_laws_of_other_length(script, root_copy):
    """Errors and sweeps are joined by position: with different lengths there is no figure."""

    def change(tree):
        tree["fit"]["korn"]["errors"].pop()

    _alter(root_copy, "x_drag_law/drag_law.json", change)
    with pytest.raises(ValueError, match="korn: 28 errors, 29 sweeps"):
        script.fig_drag_laws(root_copy)


def test_figures_read_the_root(script, tmp_path):
    """No figure falls back on the committed results when ``root`` has none."""
    for name, build in script.FIGURES.items():
        with pytest.raises(FileNotFoundError):
            build(tmp_path)
        assert name == build.__name__


def test_plotted_data_of_the_other_figures(drawn):
    """The lines and bars of the remaining seven figures are those of the JSON."""
    charts = _tree("config/reference/a320_airbus_ac.yaml")["payload_range"]
    files = ("prediction.json", "prediction_stage2.json")
    for axes, file in zip(drawn["fig_payload_range"].axes, files, strict=True):
        ranges = _tree(f"q1_validation/{file}")["chart_ranges_nm"]
        lines = axes.get_lines()
        assert len(lines) == 4
        for i, (block, key) in enumerate((("ceo_sharklet", "ceo_78"), ("neo", "neo_79"))):
            chart = charts[block][f"mtow_{key[-2:]}000"]
            payload_t = [chart[corner]["payload_t"] for corner in "ABC"]
            model, airbus = zip(*(ranges[f"chart_{key}_{corner}"] for corner in "ABC"), strict=True)
            assert lines[2 * i].get_label() == f"A320{key[:3]}, {key[-2:]} t, Airbus"
            assert _points(lines[2 * i]) == [list(airbus), payload_t]
            assert lines[2 * i + 1].get_label() == "Model"
            assert _points(lines[2 * i + 1]) == [list(model), payload_t]

    mix = _tree("q1_mission_mix/decomposition_mix.json")
    columns = [*mix["by_mission"], mix]
    (axes,) = drawn["fig_gain_source"].axes
    bars = {box.get_label(): box.patches for box in axes.containers}
    causes = {
        "Consumption": [c["shapley_points"]["tsfc"] for c in columns],
        "Nacelle drag": [c["shapley_points"]["nacelle_drag"] for c in columns],
        "Weight": [c["shapley_points"]["propulsion_weight"] for c in columns],
        "Nacelle proportions": [c["nacelle_proportions_points"] for c in columns],
    }
    assert set(bars) == set(causes)
    floor = [0.0] * len(columns)  # the three penalties are stacked upwards from zero
    for label, heights in causes.items():
        assert [bar.get_height() for bar in bars[label]] == pytest.approx(heights, rel=1e-12)
        start = [0.0] * len(columns) if label == "Consumption" else floor
        assert [bar.get_y() for bar in bars[label]] == pytest.approx(start, rel=1e-12)
        if label != "Consumption":
            floor = [a + b for a, b in zip(floor, heights, strict=True)]
    totals = [c["total_points"] for c in columns]
    assert _points(_line(axes, "Total"))[1] == totals
    ticks = [tick.get_text() for tick in axes.get_xticklabels()]
    assert ticks == [f"{m['range_nm']:.0f}" for m in mix["by_mission"]] + ["Mean"]

    split = _tree("q3_remodelled/gain_split.json")
    (axes,) = drawn["fig_gain_split"].axes
    bars = {box.get_label(): box.patches for box in axes.containers}
    groups = [tick.get_text().lower() for tick in axes.get_yticklabels()]
    assert set(groups) == set(split["shapley"])
    for label, key in (("Alone", "first"), ("Shapley", "shapley"), ("Added last", "last")):
        widths = [100 * split[key][group] for group in groups]
        assert [bar.get_width() for bar in bars[label]] == pytest.approx(widths, rel=1e-12)
        assert [round(bar.get_y() + bar.get_height() / 2) for bar in bars[label]] == [0, 1, 2, 3]

    check = _tree("x_a321/cross_check.json")
    (axes,) = drawn["fig_a321"].axes
    for label, key in (("At FL350", "charts_fl350"), ("With margin", "charts")):
        errors = [100 * check["baseline"][key][name]["error"] for name in check["points"]]
        x, y = _points(_line(axes, label))
        assert x == pytest.approx(errors, rel=1e-9) and y == list(range(9))
    for tick, (name, point) in zip(axes.get_yticklabels(), check["points"].items(), strict=True):
        variant, mtow_t = name.split("_")[:2]
        assert tick.get_text() == f"{variant}, {mtow_t} t, {point['payload_kg'] / 1000:.1f} t"

    pair = _tree("q3_mdf_idf/comparison.json")["pair"]
    (axes,) = drawn["fig_coupling"].axes
    methods = {
        "MDF, Gauss-Seidel": "mdf_gauss_seidel",
        "MDF, Newton": "mdf_newton",
        "IDF": "idf",
    }
    for label, key in methods.items():
        calls = [case[key]["median"]["calls"] for case in pair.values()]
        assert _points(_line(axes, label)) == [[float(k) for k in pair], calls]

    points = _tree("q2_mission_mix/clearance_sweep.json")["points"]
    h_min_m = [p["h_min_m"] for p in points]
    left, right = drawn["fig_clearance"].axes
    assert _points(left.get_lines()[0]) == [h_min_m, [p["bpr"] for p in points]]
    kg_per_m = [p["sensitivities"].get("nacelle_clearance_m:lower", 0.0) for p in points]
    exact = [x / 100 for x in kg_per_m]
    assert _points(right.get_lines()[0]) == [h_min_m, pytest.approx(exact, rel=1e-12)]

    airline = _tree("q3_pareto/front.json")["airline"]
    airbus, model = airline["data"]["airbus_1998"]["econ_mach"], airline["mach_cost_index"]
    index = airbus["cost_index_kg_per_min"]
    (axes,) = drawn["fig_cost_index"].axes
    middle = airbus["gross_weight_kg"].index(65000)
    expected = [[row[middle] for row in airbus["mach"]], index]
    assert _points(_line(axes, "Airbus, 65 t")) == expected
    points = _points(_line(axes, "Model, reference aircraft"))
    assert points == [model["mach"], model["cost_index_kg_per_min"]]
    corners = {tuple(vertex) for vertex in axes.collections[0].get_paths()[0].vertices.tolist()}
    edges = {(row[i], ci) for row, ci in zip(airbus["mach"], index, strict=True) for i in (0, -1)}
    assert corners == edges


def test_missing_result_writes_nothing(script, root_copy, monkeypatch):
    """Without a result of a table or figure the run stops, names it and leaves the folder alone."""
    (root_copy / "results/x_drag_law/drag_law.json").unlink()
    monkeypatch.setattr(script, "ROOT", root_copy)
    out = root_copy / "out"
    with pytest.raises(SystemExit, match=r"nothing written.*drag_law\.json"):
        script.main(["--out", str(out)])
    assert not out.exists()


def test_root_is_never_implicit(script):
    """The readers have no default root: a forgotten one is an error, not the committed results."""
    for function in (script.read, script.evaluate, *script.FIGURES.values()):
        parameter = inspect.signature(function).parameters["root"]
        assert parameter.default is inspect.Parameter.empty, function.__name__
