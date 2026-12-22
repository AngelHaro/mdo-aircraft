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
