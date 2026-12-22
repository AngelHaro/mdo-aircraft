"""Study of the margin check of question 3 (step spec #118).

The committed ``results/q3_margin/margin.json`` against a fresh run of three cases, its keys, its
verdict against its own cases and the prototype gains of *Validation*.
"""

import importlib.util
import json
import math
import re
import struct
from pathlib import Path

import pytest

from mdo.aircraft.question3 import NEAR_TROPOPAUSE_M
from mdo.common.atmosphere import H_TROPOPAUSE_M

REPO_DIR = Path(__file__).resolve().parents[2]
COMMITTED_DIR = REPO_DIR / "results" / "q3_margin"
FRESH_CASES = ("nominal", "kappa_plus", "kappa_minus")
PROBLEMS = ("engine_only", "full", "fixed_thickness")
# Step spec #118, Measurement: 1e-5 relative in fuel, 2e-5 absolute in each gain; the design
# position is judged by its fuel, not compared (numerical-tests §13).
REL_FUEL = 1e-5
ABS_GAIN = 2e-5
TOP_KEYS = {
    "commit",
    "config_hash",
    "nominal",
    "cases",
    "verdict",
    "smallest_gain",
    "smallest_gain_case",
}
CASE_KEYS = {"settings", "neo", *PROBLEMS, "gain", "gain_fixed_thickness"}
POINT_KEYS = {
    "design",
    "weighted_trip_fuel_kg",
    "converged",
    "kkt_residual",
    "active",
    "outputs",
    "message",
}
SETTINGS_KEYS = {"kappa", "k_cl_max_landing", "k_wing_weight", "k_climb_thrust"}
CORNERS = [f"corner_{k}_{w}_{t}" for k in ("lo", "hi") for w in ("lo", "hi") for t in ("lo", "hi")]
ALL_CASES = [
    "nominal",
    "kappa_plus",
    "kappa_minus",
    "wing_weight_low",
    "wing_weight_high",
    "climb_thrust_low",
    "climb_thrust_high",
    *CORNERS,
    "torenbeek",
    *(f"lhs_{i:02d}" for i in range(32)),
]


def _tree(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _rule(gains):
    """Return the verdict by the rule of 2.11-question3.md, written again here."""
    return "simultaneous_design" if all(g <= -0.01 for g in gains) else "distance_to_optimum"


def _differences(expected, actual):
    """Paths where two trees of margin.json differ beyond the tolerances of the spec."""
    found = []
    if set(expected) != set(actual):
        return [": keys"]
    if expected["config_hash"] != actual["config_hash"]:
        found.append("/config_hash")
    if expected["nominal"] != pytest.approx(actual["nominal"], rel=1e-12):
        found.append("/nominal")
    if set(expected["cases"]) != set(actual["cases"]):
        return [*found, "/cases: keys"]
    for name, case in expected["cases"].items():
        other = actual["cases"][name]
        if set(case) != set(other):
            found.append(f"/cases/{name}: keys")
            continue
        if case["settings"] != pytest.approx(other["settings"], rel=1e-12):
            found.append(f"/cases/{name}/settings")
        for key, value in case["neo"].items():
            if not math.isclose(value, other["neo"][key], rel_tol=REL_FUEL):
                found.append(f"/cases/{name}/neo/{key}")
        for label in PROBLEMS:
            a, b = case[label], other[label]
            if set(a) != set(b):
                found.append(f"/cases/{name}/{label}: keys")
                continue
            if a["converged"] != b["converged"]:
                found.append(f"/cases/{name}/{label}/converged")
            fuel = "weighted_trip_fuel_kg"
            if not math.isclose(a[fuel], b[fuel], rel_tol=REL_FUEL):
                found.append(f"/cases/{name}/{label}/{fuel}")
        for key in ("gain", "gain_fixed_thickness"):
            if not math.isclose(case[key], other[key], rel_tol=0, abs_tol=ABS_GAIN):
                found.append(f"/cases/{name}/{key}")
    for key in ("verdict", "smallest_gain_case"):
        if expected[key] != actual[key]:
            found.append(f"/{key}")
    if not math.isclose(expected["smallest_gain"], actual["smallest_gain"], abs_tol=ABS_GAIN):
        found.append("/smallest_gain")
    return found


def _subset(tree, names):
    """Return the tree restricted to ``names``, verdict and smallest gain recomputed."""
    cases = {name: tree["cases"][name] for name in names}
    gains = {name: case["gain"] for name, case in cases.items() if name != "torenbeek"}
    worst = max(gains, key=gains.get)
    return {
        **tree,
        "cases": cases,
        "verdict": _rule(gains.values()),
        "smallest_gain": gains[worst],
        "smallest_gain_case": worst,
    }


def _assert_png_150_dpi(path):
    """Assert that the pHYs chunk of a PNG gives 150 dpi (5906 pixels per metre)."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    at = data.index(b"pHYs")
    x, y, unit = struct.unpack(">IIB", data[at + 4 : at + 13])
    assert unit == 1 and x == y == round(150 / 0.0254)


@pytest.fixture(scope="module")
def study():
    """Return the module of studies/q3_margin/run.py (studies is not a package)."""
    path = REPO_DIR / "studies" / "q3_margin" / "run.py"
    spec = importlib.util.spec_from_file_location("q3_margin_run", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def fresh_dir(study, tmp_path_factory):
    out = tmp_path_factory.mktemp("q3_margin")
    study.main(["--out", str(out), "--cases", *FRESH_CASES])
    return out


@pytest.mark.slow
def test_committed_reproducible(fresh_dir):
    """Three cases of the committed file equal a fresh run within the tolerances of the spec."""
    committed = _tree(COMMITTED_DIR / "margin.json")
    fresh = _tree(fresh_dir / "margin.json")
    assert len(committed.pop("commit")) == 40, "the results must come from a clean tree"
    fresh.pop("commit")
    expected = _subset(committed, FRESH_CASES)
    assert _differences(expected, fresh) == []
    _assert_png_150_dpi(fresh_dir / "margin.png")

    # Negative controls: a moved fuel, gain, verdict, hash and case are all seen.
    case = expected["cases"]["nominal"]
    full = case["full"]
    moved_fuel = {**full, "weighted_trip_fuel_kg": full["weighted_trip_fuel_kg"] * (1 + 2e-5)}
    variants = {
        "/cases/nominal/full/weighted_trip_fuel_kg": {"full": moved_fuel},
        "/cases/nominal/gain": {"gain": case["gain"] + 3e-5},
    }
    for path, change in variants.items():
        altered = {**expected, "cases": {**expected["cases"], "nominal": {**case, **change}}}
        assert _differences(expected, altered) == [path]
    other = "simultaneous_design" if expected["verdict"] != "simultaneous_design" else "x"
    assert _differences(expected, {**expected, "verdict": other}) == ["/verdict"]
    assert _differences(expected, {**expected, "config_hash": "0" * 64}) == ["/config_hash"]
    fewer = {**expected, "cases": {"nominal": case}}
    assert _differences(expected, fewer) == ["/cases: keys"]


def test_keys():
    """margin.json holds the keys of the spec and the 48 cases in run order."""
    tree = _tree(COMMITTED_DIR / "margin.json")
    assert set(tree) == TOP_KEYS
    assert list(tree["cases"]) == sorted(ALL_CASES)  # written with sorted keys
    assert set(tree["cases"]) == set(ALL_CASES) and len(ALL_CASES) == 48
    assert set(tree["nominal"]) == SETTINGS_KEYS
    for case in tree["cases"].values():
        assert set(case) == CASE_KEYS
        assert set(case["settings"]) == SETTINGS_KEYS
        assert all(set(case[label]) == POINT_KEYS for label in PROBLEMS)
    assert tree["cases"]["torenbeek"]["settings"]["kappa"] is None
    _assert_png_150_dpi(COMMITTED_DIR / "margin.png")


def _gate_failures(cases):
    """Return the optima of the gate (all but torenbeek's) not converged or with KKT > 1e-6."""
    return [
        f"{name}/{label}"
        for name, case in cases.items()
        if name != "torenbeek"
        for label in PROBLEMS
        if not (case[label]["converged"] and case[label]["kkt_residual"] <= 1e-6)
    ]


def test_verdict_matches_cases():
    """The gains, the verdict and the smallest gain follow from the committed cases.

    The verdict is written only when the gate is met (``verdict`` raises otherwise).
    """
    tree = _tree(COMMITTED_DIR / "margin.json")
    cases = tree["cases"]
    for case in cases.values():
        engine = case["engine_only"]["weighted_trip_fuel_kg"]
        gain = case["full"]["weighted_trip_fuel_kg"] / engine - 1.0
        thin = case["fixed_thickness"]["weighted_trip_fuel_kg"] / engine - 1.0
        assert case["gain"] == pytest.approx(gain, rel=1e-12)
        assert case["gain_fixed_thickness"] == pytest.approx(thin, rel=1e-12)
    gains = {name: case["gain"] for name, case in cases.items() if name != "torenbeek"}
    expected = None if _gate_failures(cases) else _rule(gains.values())
    assert tree["verdict"] == expected
    worst = max(gains, key=gains.get)
    assert (tree["smallest_gain_case"], tree["smallest_gain"]) == (worst, gains[worst])
    # Negative controls of the gate check: an unconverged or a loose optimum is seen.
    nominal = cases["nominal"]
    for change in ({"converged": False}, {"kkt_residual": 2e-6}):
        altered = {**cases, "nominal": {**nominal, "full": {**nominal["full"], **change}}}
        assert "nominal/full" in _gate_failures(altered)


def test_gate():
    """Gate of step spec #118 *Run*: every optimum but torenbeek's converged, KKT <= 1e-6."""
    cases = _tree(COMMITTED_DIR / "margin.json")["cases"]
    assert _gate_failures(cases) == []
    # The two optima within 1 m of the tropopause converge. Not asserted by which route, an ordinary
    # start or the two-sided rule of D-AH-20261221-1500-1: it depends on the platform (#129, #141).
    optima = {f"{name}/{label}": case[label] for name, case in cases.items() for label in PROBLEMS}
    near = [
        key
        for key, point in optima.items()
        if abs(point["design"]["altitude_cruise_m"] - H_TROPOPAUSE_M) <= NEAR_TROPOPAUSE_M
    ]
    assert near == ["lhs_01/full", "lhs_17/fixed_thickness"]
    assert all(optima[key]["converged"] for key in near)


@pytest.mark.parametrize(
    ("name", "gain", "gain_fixed"),
    [
        ("nominal", -0.01221, -0.00545),
        ("kappa_plus", -0.01059, -0.00474),
        ("kappa_minus", -0.01830, -0.00932),
        ("wing_weight_low", -0.01342, -0.00609),
        ("wing_weight_high", -0.01106, -0.00483),
        ("climb_thrust_low", -0.01290, -0.00652),
        ("climb_thrust_high", -0.01744, -0.00999),
        ("corner_hi_hi_lo", -0.00966, -0.00392),
        ("corner_lo_lo_hi", -0.02200, -0.01148),
        ("lhs_01", -0.01634, -0.00943),
    ],
)
def test_prototype_values(name, gain, gain_fixed):
    """The design-session prototype of #141 (tail arm 17.56 m), +/- 0.01 points of gain."""
    case = _tree(COMMITTED_DIR / "margin.json")["cases"][name]
    assert case["gain"] == pytest.approx(gain, abs=1e-4)
    assert case["gain_fixed_thickness"] == pytest.approx(gain_fixed, abs=1e-4)


def _documented_gains(text):
    """Return {case: (gain, gain with t/c fixed)} in % of the results table of 2.11-question3.md."""
    number = r"(−\d+\.\d{3})"
    rows = {
        "nominal": rf"^\| nominal \| {number} % \| {number} % \|$",
        "corner_hi_hi_lo": rf"^\| corners \(8\) \| {number} \(κ \+, [^|]*\| {number} to [^|]*\|$",
    }
    return {name: re.search(row, text, re.MULTILINE).groups() for name, row in rows.items()}


def test_documented_gains():
    """The gains quoted in 2.11-question3.md are those of margin.json, to 3 decimals."""
    text = (REPO_DIR / "docs/knowledge/spec/2.11-question3.md").read_text(encoding="utf-8")
    cases = _tree(COMMITTED_DIR / "margin.json")["cases"]
    expected = {
        name: tuple(
            f"{100.0 * cases[name][key]:.3f}".replace("-", "−")
            for key in ("gain", "gain_fixed_thickness")
        )
        for name in ("nominal", "corner_hi_hi_lo")
    }
    assert _documented_gains(text) == expected
    # Quoted again with the verdict.
    assert f"`corner_hi_hi_lo`, {expected['corner_hi_hi_lo'][0]} %" in text
    # Negative control: a gain of the table one digit off is seen.
    row = f"| nominal | {expected['nominal'][0]} %"
    assert text.count(row) == 1
    assert _documented_gains(text.replace(row, "| nominal | −1.222 %")) != expected


def _synthetic(name, gain, converged=True, kkt=0.0):
    from mdo.aircraft import question3
    from mdo.aircraft import question3_margin as margin
    from mdo.aircraft.model import RemodelSettings

    def point(fuel_kg, ok=True, residual=0.0):
        return question3.Q3Point({}, fuel_kg, ok, residual, (), {}, "")

    full = point(1000.0 * (1.0 + gain), converged, kkt)
    return margin.MarginResult(
        margin.MarginCase(name, RemodelSettings()),
        question3.NeoLimits(0.0, 0.0, 0.0, 0.0),
        point(1000.0),
        full,
        point(1000.0 * (1.0 + gain)),
        gain,
        gain,
    )


def test_gate_and_tree(study):
    """The run's gate sees an unconverged or loose optimum and then writes no verdict."""
    good = [_synthetic("nominal", -0.015), _synthetic("kappa_plus", -0.012)]
    assert study.gate_failures(good) == []
    assert study.margin_tree(good)["verdict"] == "simultaneous_design"
    assert study.margin_tree(good)["smallest_gain_case"] == "kappa_plus"
    for bad in (_synthetic("lhs_00", -0.02, kkt=2e-6), _synthetic("lhs_00", -0.02, False)):
        assert study.gate_failures([*good, bad]) == ["lhs_00/full"]
        assert study.margin_tree([*good, bad])["verdict"] is None
    loose_torenbeek = _synthetic("torenbeek", -0.02, False, 1.0)
    assert study.gate_failures([*good, loose_torenbeek]) == []
