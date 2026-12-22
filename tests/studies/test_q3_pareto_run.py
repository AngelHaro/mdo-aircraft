"""Study of the fuel-time front of question 3 (step spec #42).

The committed ``results/q3_pareto/`` against its own gate, the optimum of #40, its keys, and three
points of the front and three polished individuals solved again.
"""

import importlib.util
import json
import math
import sys
from pathlib import Path

import pytest

from mdo.aircraft import question3_pareto as pareto
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft.question3 import Q3Point, default_settings, question3_problem

REPO_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_DIR / "config"
RESULTS_DIR = REPO_DIR / "results"
REL_FUEL = 1e-5  # step spec #42, Measurement: across platforms
REL_COST_INDEX = 1e-3
FRESH_FACTORS = (0.970, 1.000, 1.030)  # both ends (Mach at a bound at the first) and the neo's time
FRESH_POLISHED = (0, 4, 9)
POINT_KEYS = {
    "design",
    "weighted_trip_fuel_kg",
    "converged",
    "kkt_residual",
    "active",
    "outputs",
    "message",
}
FRONT_KEYS = {
    "commit",
    "config_hash",
    "neo",
    "front",
    "reference",
    "redesign_gain",
    "envelope",
    "airline",
    "gate",
}
NSGA2_KEYS = {
    "commit",
    "config_hash",
    "settings",
    "counts",
    "individuals",
    "polished",
    "above_front",
}


def _tree(name):
    return json.loads((RESULTS_DIR / name).read_text(encoding="utf-8"))


def _front(points):
    return [pareto.FrontPoint(**{**p, "point": Q3Point(**p["point"])}) for p in points]


def _individuals(tree):
    return [pareto.Individual(**one) for one in tree["individuals"]]


def _fuel_differs(expected, actual, rel=REL_FUEL):
    return not math.isclose(expected, actual, rel_tol=rel)


@pytest.fixture(scope="module")
def mix():
    return load_mission_mix(CONFIG_DIR / "reference")


@pytest.fixture(scope="module")
def problem(mix):
    calibration = CONFIG_DIR / "calibration"
    knobs = load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml")
    reference_dir = CONFIG_DIR / "reference"
    settings = default_settings(knobs, reference_dir)
    return question3_problem(knobs, mix, settings, reference_dir=reference_dir)


@pytest.mark.slow
@pytest.mark.parametrize("factor", FRESH_FACTORS)
def test_committed_reproducible(problem, mix, factor):
    """A point of the committed front equals a fresh optimisation."""
    committed = {p.time_factor: p for p in _front(_tree("q3_pareto/front.json")["front"])}[factor]
    (fresh,) = pareto.pareto_front(problem, mix, (factor,))
    assert fresh.point.converged
    fuel_kg = committed.point.weighted_trip_fuel_kg
    assert not _fuel_differs(fuel_kg, fresh.point.weighted_trip_fuel_kg)
    assert _fuel_differs(fuel_kg * (1 + 2e-5), fresh.point.weighted_trip_fuel_kg)  # control
    assert fresh.cost_index_kg_per_min == pytest.approx(
        committed.cost_index_kg_per_min, rel=REL_COST_INDEX
    )


@pytest.mark.slow
@pytest.mark.parametrize("index", FRESH_POLISHED)
def test_polished_reproducible(problem, index):
    """A committed individual polished again gives the committed polished point.

    NSGA-II is not run: its population is not reproduced across platforms (step spec #42).
    """
    tree = _tree("q3_pareto/nsga2.json")
    entry = tree["polished"][index]
    individual = _individuals(tree)[entry["individual"]]
    assert individual.time_factor == entry["time_factor"]
    fresh = pareto.polish(problem, individual)
    assert fresh.converged
    fuel_kg = entry["polished"]["weighted_trip_fuel_kg"]
    assert not _fuel_differs(fuel_kg, fresh.weighted_trip_fuel_kg)
    assert _fuel_differs(individual.weighted_trip_fuel_kg, fresh.weighted_trip_fuel_kg)  # it moved


def test_gate():
    """The gate of *Run* on the committed files, and the optimum of #40 at the neo's time."""
    tree, nsga2 = _tree("q3_pareto/front.json"), _tree("q3_pareto/nsga2.json")
    front, reference = _front(tree["front"]), _front(tree["reference"])
    polished = [(Q3Point(**p["polished"]), Q3Point(**p["from_neo"])) for p in nsga2["polished"]]
    slopes = {float(f): c["central_difference_kg_per_min"] for f, c in tree["envelope"].items()}
    failures = pareto.gate_failures(front, reference, _individuals(nsga2), polished, slopes)
    assert tree["gate"] == {"met": not failures, "failures": failures}
    assert failures == []

    optimum = _tree("q3_remodelled/optimum.json")
    for points, name in ((front, "best"), (reference, "engine_only")):
        at_neo = next(p for p in points if p.time_factor == 1.0)
        fuel_kg = optimum[name]["weighted_trip_fuel_kg"]
        assert not _fuel_differs(fuel_kg, at_neo.point.weighted_trip_fuel_kg)


def test_keys():
    """The files hold the keys of the spec, from a clean tree, and their figures exist."""
    tree, nsga2 = _tree("q3_pareto/front.json"), _tree("q3_pareto/nsga2.json")
    assert set(tree) == FRONT_KEYS and set(nsga2) == NSGA2_KEYS
    assert tree["commit"] == nsga2["commit"] and len(tree["commit"]) == 40
    for points in (tree["front"], tree["reference"]):
        assert [p["time_factor"] for p in points] == list(pareto.TIME_FACTORS)
        assert all(set(p["point"]) == POINT_KEYS for p in points)
    assert len(tree["redesign_gain"]) == 13
    airline = tree["airline"]
    assert set(airline["data"]) == {"airbus_1998", "beacon_2021"}
    assert all("source" in data and "url" in data for data in airline["data"].values())
    assert len(airline["mach_cost_index"]["cost_index_kg_per_min"]) == 7
    for points in airline["operating_points"].values():
        assert set(points) == {"low", "base", "high"}
    assert nsga2["settings"].items() >= {"population": 80, "generations": 100, "seed": 0}.items()
    for figure in ("front.png", "cost_index.png"):
        assert (RESULTS_DIR / "q3_pareto" / figure).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_missing_pymoo(monkeypatch, tmp_path, capsys):
    """Without pymoo the study stops before solving anything and names the extra."""
    path = REPO_DIR / "studies" / "q3_pareto" / "run.py"
    spec = importlib.util.spec_from_file_location("q3_pareto_run", path)
    study = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(study)
    monkeypatch.setitem(sys.modules, "pymoo", None)
    out = tmp_path / "out"
    for only in ("nsga2", "all"):
        with pytest.raises(SystemExit) as stop:
            study.main(["--out", str(out), "--only", only])
        assert stop.value.code == 2
        assert "[moo]" in capsys.readouterr().err
    assert not out.exists()
