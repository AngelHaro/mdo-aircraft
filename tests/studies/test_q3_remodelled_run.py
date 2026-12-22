"""Study of question 3 (step spec #40): exploration, final optimum and split of the gain.

The committed ``results/q3_remodelled/`` against a fresh run, its keys, its gate and its gains
against its own points, and the nominal optima of the margin check (#126).
"""

import copy
import csv
import itertools
import json
import math
import struct
import types
from pathlib import Path

import numpy
import pytest

from mdo.aircraft.question3 import Q3_VARIABLES, TROPOPAUSE_LABEL, NeoLimits, Q3Point
from mdo.aircraft.question3_study import Exploration, GainSplit, Regression
from mdo.core.problem import DesignVariable

REPO_DIR = Path(__file__).resolve().parents[2]
COMMITTED_DIR = REPO_DIR / "results" / "q3_remodelled"
FUEL = "weighted_trip_fuel_kg"
GROUPS = ("engine", "planform", "thickness", "cruise")
SUBSETS = ["+".join(s) for size in range(1, 5) for s in itertools.combinations(GROUPS, size)]
# Step spec #40, Measurement: 1e-5 relative in fuel, 2e-5 absolute in each gain, 1e-4 absolute in
# each coefficient; the designs of the optima are judged by their fuel, not compared
# (numerical-tests §13). The neo limits follow the fuel, Q2 and R2 the coefficients.
REL_FUEL = 1e-5
ABS_GAIN = 2e-5
ABS_COEFFICIENT = 1e-4
ABS_SHARE = 1.01 / 500  # one point of the 500 on the limit of a row may change side
GAIN_PARENTS = {"gains", "shapley", "first", "last"}
FIT_PARENTS = {"regression", "coefficients"}
NOT_COMPARED = {"commit", "design", "outputs", "kkt_residual", "message", "active"}
NOT_COMPARED |= {"active_rows", "active_bounds"}  # part of the design: test_gate checks them
PROVENANCE = {"commit", "config_hash"}
EXPLORATION_KEYS = PROVENANCE | {"seeds", "ranking_valid", "ranking_failures"}
OPTIMUM_KEYS = PROVENANCE | {
    "neo",
    "engine_only",
    "starts",
    "best",
    "fixed_thickness",
    "gains",
    "active_rows",
    "active_bounds",
    "gate",
}
SPLIT_KEYS = PROVENANCE | {"gains", "points", "shapley", "first", "last", "gate"}
POINT_KEYS = {
    "design",
    FUEL,
    "converged",
    "kkt_residual",
    "active",
    "outputs",
    "message",
}
JSON_FILES = {
    "exploration": "exploration.json",
    "optimum": "optimum.json",
    "split": "gain_split.json",
}


def _tree(name, directory=COMMITTED_DIR):
    return json.loads((directory / name).read_text(encoding="utf-8"))


def _samples(directory=COMMITTED_DIR):
    """Return the header and the rows of exploration.csv, as floats."""
    with open(directory / "exploration.csv", encoding="utf-8", newline="") as stream:
        header, *rows = csv.reader(stream)
    return header, [[float(value) for value in row] for row in rows]


def _close(a, b, parent, key):
    """Compare two numbers with the tolerance of their quantity."""
    if parent in GAIN_PARENTS:
        return math.isclose(a, b, rel_tol=0, abs_tol=ABS_GAIN)
    if parent in FIT_PARENTS:
        return math.isclose(a, b, rel_tol=0, abs_tol=ABS_COEFFICIENT)
    if parent == "violated_share":
        return math.isclose(a, b, rel_tol=0, abs_tol=ABS_SHARE)
    if parent == "neo" or key == FUEL:
        return math.isclose(a, b, rel_tol=REL_FUEL)
    return a == b  # counts and flags


def _differences(expected, actual, path="", parent="", key=""):
    """Paths where two trees of a JSON of the study differ beyond the tolerances of the spec."""
    if key in NOT_COMPARED:
        return []
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected) != set(actual):
            return [f"{path}: keys"]
        return [
            found
            for k in expected
            for found in _differences(expected[k], actual[k], f"{path}/{k}", key, k)
        ]
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: length"]
        return [
            found
            for i, (a, b) in enumerate(zip(expected, actual, strict=True))
            for found in _differences(a, b, f"{path}/{i}", key, "")
        ]
    numbers = all(type(value) in (int, float) for value in (expected, actual))
    same = _close(expected, actual, parent, key) if numbers else expected == actual
    return [] if same else [path]


def _sample_differences(expected, actual):
    """Rows where two exploration.csv differ: the designs are exact, the fuel at 1e-5."""
    (header, rows), (other_header, other_rows) = expected, actual
    if header != other_header or len(rows) != len(other_rows):
        return ["shape"]
    return [
        i
        for i, (a, b) in enumerate(zip(rows, other_rows, strict=True))
        if a[:-1] != pytest.approx(b[:-1], rel=1e-12)
        or not math.isclose(a[-1], b[-1], rel_tol=REL_FUEL)
    ]


def _assert_png_150_dpi(path):
    """Assert that the pHYs chunk of a PNG gives 150 dpi (5906 pixels per metre)."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    at = data.index(b"pHYs")
    x, y, unit = struct.unpack(">IIB", data[at + 4 : at + 13])
    assert unit == 1 and x == y == round(150 / 0.0254)


@pytest.mark.slow
@pytest.mark.parametrize("part", list(JSON_FILES))
def test_committed_reproducible(q3_fresh, part):
    """Each part of the committed results equals a fresh run within the tolerances of the spec."""
    fresh = q3_fresh(part)
    assert _differences(_tree(JSON_FILES[part]), _tree(JSON_FILES[part], fresh)) == []
    if part == "exploration":
        assert _sample_differences(_samples(), _samples(fresh)) == []
        _assert_png_150_dpi(fresh / "ranking.png")
    if part == "split":
        _assert_png_150_dpi(fresh / "gain_split.png")


def test_differences_are_seen():
    """Negative controls: a moved fuel, gain, coefficient, flag, hash and a missing key."""

    def altered(tree, keys, change):
        copied = copy.deepcopy(tree)
        parent = copied
        for key in keys[:-1]:
            parent = parent[key]
        parent[keys[-1]] = change(parent[keys[-1]])
        return copied

    optimum = _tree("optimum.json")
    split = _tree("gain_split.json")
    exploration = _tree("exploration.json")
    thrust = ("seeds", "1", "regression", "coefficients", "thrust_toc_n")
    cases = [
        (optimum, ("best", FUEL), lambda v: v * (1 + 2e-5)),
        (optimum, ("starts", 3, FUEL), lambda v: v * (1 + 2e-5)),
        (optimum, ("neo", "block_time_s"), lambda v: v * (1 + 2e-5)),
        (optimum, ("gains", "best_vs_neo"), lambda v: v + 3e-5),
        (optimum, ("starts", 0, "converged"), lambda v: not v),
        (optimum, ("config_hash",), lambda v: "0" * 64),
        (split, ("gains", "engine+planform"), lambda v: v + 3e-5),
        (split, ("shapley", "cruise"), lambda v: v + 3e-5),
        (split, ("points", "planform", FUEL), lambda v: v * (1 + 2e-5)),
        (exploration, thrust, lambda v: v + 2e-4),
        (exploration, ("seeds", "0", "n_failed"), lambda v: v + 1),
    ]
    for tree, keys, change in cases:
        path = "/" + "/".join(str(key) for key in keys)
        assert _differences(tree, altered(tree, keys, change)) == [path]
    fewer = altered(split, ("points",), lambda v: {k: v[k] for k in v if k != "cruise"})
    assert _differences(split, fewer) == ["/points: keys"]
    shorter = altered(optimum, ("starts",), lambda v: v[:-1])
    assert _differences(optimum, shorter) == ["/starts: length"]
    for tree in (optimum, split, exploration):
        assert _differences(tree, copy.deepcopy(tree)) == []

    header, rows = _samples()
    moved = [list(row) for row in rows]
    moved[7][-1] *= 1 + 2e-5
    moved[9][1] *= 1 + 1e-9
    assert _sample_differences((header, rows), (header, moved)) == [7, 9]
    assert _sample_differences((header, rows), (header, rows[:-1])) == ["shape"]


def test_keys():
    """The files hold the keys of the spec, 500 points per seed and the 15 subsets."""
    exploration = _tree("exploration.json")
    optimum = _tree("optimum.json")
    split = _tree("gain_split.json")
    assert set(exploration) == EXPLORATION_KEYS
    assert set(optimum) == OPTIMUM_KEYS
    assert set(split) == SPLIT_KEYS
    assert (
        len({(tree["commit"], tree["config_hash"]) for tree in (exploration, optimum, split)}) == 1
    )
    assert len(optimum["commit"]) == 40, "the results must come from a clean tree"
    assert set(exploration["seeds"]) == {"0", "1"}
    for result in exploration["seeds"].values():
        assert set(result) == {"regression", "violated_share", "n_feasible", "n_failed"}
        fit = result["regression"]
        assert set(fit) == {"coefficients", "r2_linear", "q2_linear", "q2_quadratic"}
        assert set(fit["coefficients"]) == set(Q3_VARIABLES)
        assert all(0.0 <= share <= 1.0 for share in result["violated_share"].values())
    header, rows = _samples()
    assert header == ["seed", *Q3_VARIABLES, FUEL]
    for seed, result in exploration["seeds"].items():
        assert sum(row[0] == float(seed) for row in rows) == 500 - result["n_failed"]
    assert len(optimum["starts"]) == 10
    points = [optimum["engine_only"], optimum["best"], optimum["fixed_thickness"]]
    for point in (*points, *optimum["starts"], *split["points"].values()):
        assert set(point) == POINT_KEYS and set(point["design"]) == set(Q3_VARIABLES)
    assert set(split["points"]) == set(SUBSETS) and set(split["gains"]) == {"", *SUBSETS}
    for name in ("shapley", "first", "last"):
        assert set(split[name]) == set(GROUPS)
    for name in ("ranking.png", "gain_split.png"):
        _assert_png_150_dpi(COMMITTED_DIR / name)


def test_gate():
    """Gate of step spec #40: ten converged starts at one fuel and the 15 subsets converged."""
    optimum = _tree("optimum.json")
    split = _tree("gain_split.json")
    best_kg = optimum["best"][FUEL]
    # The active set that 2.11-question3.md, Exploration and optimum, gives; same in every start.
    assert set(optimum["active_rows"]) == {
        "takeoff_field_length_m:upper",
        "landing_field_length_m:upper",
        "span_total_m:upper",
        "block_time_s:upper",
        "thrust_ceiling_ratio_requirement:lower",
    }
    assert optimum["active_bounds"] == ["thickness_mean:lb"]
    active = {*optimum["active_rows"], *optimum["active_bounds"]}
    assert all(set(start["active"]) == active for start in optimum["starts"])
    for start in optimum["starts"]:
        assert start["converged"] and start["kkt_residual"] <= 1e-6
        assert start[FUEL] == pytest.approx(best_kg, rel=1e-6)
    assert all(point["converged"] for point in split["points"].values())
    assert optimum["gate"] == split["gate"] == {"met": True, "failures": []}


def test_gains_match_points():
    """Every gain follows from the committed fuels, and the optima are those of the margin check."""
    optimum = _tree("optimum.json")
    split = _tree("gain_split.json")
    for name in ("best", "fixed_thickness"):
        for reference in ("engine_only", "neo"):
            gain = optimum[name][FUEL] / optimum[reference][FUEL] - 1.0
            assert optimum["gains"][f"{name}_vs_{reference}"] == pytest.approx(gain, rel=1e-12)
    gains = split["gains"]
    engine_kg = split["points"]["engine"][FUEL]
    assert gains[""] == 0.0
    for name, point in split["points"].items():
        assert gains[name] == pytest.approx(point[FUEL] / engine_kg - 1.0, abs=1e-15)
    everything = "+".join(GROUPS)
    assert sum(split["shapley"].values()) == pytest.approx(gains[everything], abs=1e-12)
    for group in GROUPS:
        others = "+".join(name for name in GROUPS if name != group)
        assert split["first"][group] == gains[group]
        assert split["last"][group] == pytest.approx(gains[everything] - gains[others], abs=1e-15)

    # Step spec #40, Measurement: the nominal case of #126 within 1e-5 relative, by both routes.
    nominal = _tree("margin.json", REPO_DIR / "results" / "q3_margin")["cases"]["nominal"]
    pairs = [
        (optimum["engine_only"], "engine_only"),
        (optimum["best"], "full"),
        (optimum["fixed_thickness"], "fixed_thickness"),
        (split["points"]["engine"], "engine_only"),
        (split["points"][everything], "full"),
        (split["points"]["engine+planform+cruise"], "fixed_thickness"),
    ]
    for point, name in pairs:
        assert point[FUEL] == pytest.approx(nominal[name][FUEL], rel=1e-5), name


def _start(fuel_kg=3000.0, converged=True, kkt=0.0, altitude_m=10_850.0, active=()):
    return Q3Point({"altitude_cruise_m": altitude_m}, fuel_kg, converged, kkt, active, {}, "")


def test_start_gate(q3_study):
    """Each way a start misses the gate is listed; the tropopause is accepted only as the best."""
    failures = q3_study.start_failures
    good = [_start()] * 9
    assert failures([*good, _start(3000.0 * (1 + 9e-7))], 10) == []
    assert failures(good, 10) == ["1 of 10 starts skipped"]
    assert failures([*good, _start(converged=False)], 10) == ["start 9 not converged"]
    assert failures([*good, _start(kkt=2e-6)], 10) == ["start 9 not converged"]
    assert failures([*good, _start(3000.0 * (1 + 2e-6))], 10) == ["start 9 at another fuel"]
    assert failures([_start(converged=False)], 1) == ["no start converged"]

    stopped = _start(converged=False, kkt=1e-3, altitude_m=10_999.5)
    judged = _start(altitude_m=11_000.0, active=(TROPOPAUSE_LABEL,))
    assert failures([*[stopped] * 10, judged], 10) == []
    assert failures([*[stopped] * 9, judged], 10) == ["1 of 10 starts skipped"]
    assert failures([*good, stopped], 10) == ["start 9 not converged"]  # nothing judged there
    away = _start(converged=False, altitude_m=10_998.0)
    assert failures([*[stopped] * 9, away, judged], 10) == ["start 9 not converged"]
    worse = _start(3001.0, altitude_m=11_000.0, active=(TROPOPAUSE_LABEL,))
    assert failures([*good, stopped, worse], 10) == ["start 9 not converged"]


def test_optimum_tree(q3_study):
    """Active rows and bounds are told apart; without a converged start the gate is not met."""
    active = ("span_total_m:upper", "thickness_mean:lb", TROPOPAUSE_LABEL)
    neo = NeoLimits(2000.0, 1400.0, 19_000.0, 3100.0)
    best = _start(active=active, altitude_m=11_000.0)
    tree = q3_study.optimum_tree(neo, _start(3200.0), [_start(3000.0), best], _start(3050.0), 1)
    assert tree["gains"]["best_vs_neo"] == pytest.approx(3000.0 / 3100.0 - 1.0, rel=1e-12)
    assert tree["gains"]["fixed_thickness_vs_engine_only"] == pytest.approx(
        3050.0 / 3200.0 - 1.0, rel=1e-12
    )
    tree = q3_study.optimum_tree(neo, _start(3200.0), [best], _start(3050.0), 1)
    assert tree["active_rows"] == ["span_total_m:upper"]
    assert tree["active_bounds"] == ["thickness_mean:lb", TROPOPAUSE_LABEL]
    lost = q3_study.optimum_tree(neo, _start(), [_start(converged=False)], _start(), 1)
    assert lost["gate"] == {"met": False, "failures": ["no start converged"]}


def _split(unconverged=()):
    points = {name: _start(converged=name not in unconverged) for name in SUBSETS}
    zero = dict.fromkeys(GROUPS, 0.0)
    return GainSplit(dict.fromkeys(["", *SUBSETS], 0.0), points, zero, zero, zero)


@pytest.mark.parametrize(
    ("unconverged", "line"),
    [((), "Gate: met"), (("cruise",), "Gate: not met (subset cruise)")],
)
def test_split_gate_is_printed(q3_study, monkeypatch, capsys, tmp_path, unconverged, line):
    """An unconverged subset reaches the printed gate and gain_split.json."""
    monkeypatch.setattr(q3_study, "split_gain", lambda *args: _split(unconverged))
    q3_study.main(["--only", "split", "--out", str(tmp_path)])
    assert capsys.readouterr().out.splitlines()[-1] == line
    failures = [f"subset {name}" for name in unconverged]
    gate = _tree("gain_split.json", tmp_path)["gate"]
    assert gate == {"met": not failures, "failures": failures}


@pytest.mark.parametrize(
    ("n_starts", "lost", "line"),
    [
        (1, False, "Gate: met (reduced run, 1 of 10 starts)"),
        (10, False, "Gate: met"),
        (10, True, "Gate: not met (start 9 not converged)"),
    ],
)
def test_optimum_gate_is_printed(q3_study, monkeypatch, capsys, tmp_path, n_starts, lost, line):
    """A lost start is printed; a run with fewer starts than the gate asks for says so."""

    def starts(problem, n, seed, retry_starts):
        return [*[_start()] * (n - 1), _start(converged=not lost)]

    monkeypatch.setattr(q3_study, "question3_problem", lambda *args: None)
    monkeypatch.setattr(q3_study, "neo_limits", lambda *args: NeoLimits(1.0, 1.0, 1.0, 3100.0))
    monkeypatch.setattr(q3_study, "neo_start_optimum", lambda problem: _start(3050.0))
    monkeypatch.setattr(q3_study, "solve_starts", starts)
    q3_study.main(["--only", "optimum", "--n-starts", str(n_starts), "--out", str(tmp_path)])
    assert capsys.readouterr().out.splitlines()[-1] == line
    gate = _tree("optimum.json", tmp_path)["gate"]
    assert gate["met"] is not lost
    assert gate.get("reduced_run", False) is (n_starts < 10)


@pytest.mark.parametrize(
    ("q2", "line"),
    [
        (0.99, "Ranking: valid"),
        (
            0.94,
            "Ranking: not valid (Q2 of the quadratic model 0.940 below 0.95 in sample 1, "
            "Q2 of the quadratic model 0.940 below 0.95 in sample 2)",
        ),
    ],
)
def test_ranking_is_printed(q3_study, monkeypatch, capsys, tmp_path, q2, line):
    """The validity of the ranking and its reasons reach the output and exploration.json."""

    def explored(problem, box, bounds, seed):
        return Exploration(seed, numpy.zeros((1, 8)), numpy.zeros(1), {"row:upper": 0.0}, 1, 0)

    fit = Regression(dict.fromkeys(Q3_VARIABLES, 0.1), 0.9, 0.9, q2)
    monkeypatch.setattr(q3_study, "explore", explored)
    monkeypatch.setattr(q3_study, "regress", lambda designs, fuel_kg: fit)
    thrust = DesignVariable("thrust_toc_n", 0.0, 1.0, initial=0.5)
    problem = types.SimpleNamespace(design_variables=(thrust,))
    outputs = {
        "samples": "exploration.csv",
        "exploration": "exploration.json",
        "ranking_figure": "ranking.png",
    }
    q3_study.run_exploration(problem, None, tmp_path, outputs, {})
    assert capsys.readouterr().out.splitlines() == [line]
    tree = _tree("exploration.json", tmp_path)
    assert tree["ranking_valid"] is (q2 >= 0.95)
    assert len(tree["ranking_failures"]) == (0 if q2 >= 0.95 else 2)


def test_no_starts_is_refused(q3_study, tmp_path):
    with pytest.raises(SystemExit) as error:
        q3_study.main(["--n-starts", "0", "--out", str(tmp_path)])
    assert error.value.code == 2
