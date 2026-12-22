"""Numbers, tables and figures of the report against the committed results (step spec #146).

The expected numbers are read here from the JSON and YAML files, never through the script.
"""

import importlib.util
import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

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
    """One row per study with results, with the 7 characters of its commit and of its hash."""
    text = (GENERATED_DIR / "tab_provenance.tex").read_text(encoding="utf-8")
    files = [Path(file) for file in text.splitlines()[0].split(" from ")[1].split(", ")]
    studies = {folder.name for folder in (REPO_DIR / "results").iterdir() if folder.is_dir()}
    assert {file.parts[1] for file in files} == studies
    rows = _table("tab_provenance")[1]
    for row, file in zip(rows, files, strict=True):
        tree = json.loads((REPO_DIR / file).read_text(encoding="utf-8"))
        cells = [re.sub(r"\\texttt\{(.*)\}", r"\1", cell).replace("\\_", "_") for cell in row]
        assert cells == [file.parts[1], tree["commit"][:7], tree["config_hash"][:7]]


def test_tables_read_the_root(script, root_copy):
    """An altered result of ``root`` changes its table and no other."""
    before = script.tables(root_copy)

    def change(tree):
        tree["cases"]["nominal"]["gain"] *= 1.1

    _alter(root_copy, "q3_margin/margin.json", change)
    after = script.tables(root_copy)
    assert {name for name in before if after[name] != before[name]} == {"tab_margin_cases"}
