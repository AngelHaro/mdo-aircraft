"""MDF against IDF: one open mission of question 3 solved by three architectures.

Usage: ``python studies/q3_mdf_idf/run.py [--out DIR] [--only aircraft] [--n-starts N]``.
Contract: ``docs/knowledge/spec/2.11-question3.md``, *MDF against IDF (#41)*. Inputs and file
names: ``study.yaml``. Prints the median cost of each architecture and the gate (on the aircraft,
10 of 10 starts of each architecture converged with KKT residual <= 1e-6 and every optimum within
1e-6 relative of the best).
"""

import argparse
import dataclasses
import json
import math
import statistics
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft.model import solve_aircraft
from mdo.aircraft.question3 import default_settings
from mdo.aircraft.question3_architectures import (
    ARCHITECTURES,
    ArchitectureRun,
    compare,
    open_mission_problem,
)
from mdo.common.provenance import config_hash, git_commit
from mdo.core.drivers import DriverOptions

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
# Gate of step spec #41, Run.
GATE_STARTS = 10
KKT_LIMIT = 1e-6
OBJECTIVE_REL = 1e-6


def _plain(value: Any) -> Any:
    """Dataclasses and mappings as dicts, tuples as lists, numbers that are not finite as null."""
    if dataclasses.is_dataclass(value):
        return {f.name: _plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _write_json(tree: Mapping[str, Any], path: Path) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(tree, stream, indent=1, sort_keys=True, allow_nan=False)
        stream.write("\n")


def run_tree(run: ArchitectureRun) -> dict[str, Any]:
    """Return a run as plain data with the medians of its counts over all its starts."""
    calls = [sum(counts.values()) for counts in run.evaluations]
    medians = {
        "calls": statistics.median(calls),
        "evaluations": {
            name: statistics.median(counts[name] for counts in run.evaluations)
            for name in run.evaluations[0]
        },
        "mda_iterations": statistics.median(run.mda_iterations),
        "wall_time_s": statistics.median(run.wall_time_s),
    }
    return {**_plain(run), "median": medians}


def gate_failures(aircraft: Mapping[str, Any]) -> list[str]:
    """Return why the ``aircraft`` tree of ``comparison.json`` misses the gate; empty: met."""
    failures = []
    objectives = [
        value
        for name in ARCHITECTURES
        for value, ok in zip(aircraft[name]["objective"], aircraft[name]["converged"], strict=True)
        if ok
    ]
    best = min(objectives, default=math.nan)
    for name in ARCHITECTURES:
        run = aircraft[name]
        if len(run["objective"]) != GATE_STARTS:
            failures.append(f"{name}: {len(run['objective'])} of {GATE_STARTS} starts")
        starts = zip(run["objective"], run["converged"], run["kkt_residual"], strict=True)
        for i, (objective, converged, kkt) in enumerate(starts):
            if not converged:  # the driver's test: SLSQP success, feasible, KKT <= 1e-6
                failures.append(f"{name}[{i}]: not converged")
            elif kkt is None or not kkt <= KKT_LIMIT:
                failures.append(f"{name}[{i}]: KKT residual {kkt}")
            elif not objective - best <= OBJECTIVE_REL * abs(best):
                failures.append(f"{name}[{i}]: objective {objective} against {best}")
    return failures


def _print_runs(label: str, runs: Mapping[str, Any]) -> None:
    """Print the converged starts and the median cost of each architecture."""
    for name, run in runs.items():
        median = run["median"]
        print(
            f"{label} {name}: {sum(run['converged'])}/{len(run['converged'])} converged, "
            f"median calls {median['calls']:g}, MDA iterations {median['mda_iterations']:g}, "
            f"{median['wall_time_s']:.2f} s",
            flush=True,
        )


def _options(section: Mapping[str, Any]) -> DriverOptions:
    return DriverOptions(fd_step=section["fd_step"], fd_scheme=section["fd_scheme"])


def main(argv: Sequence[str] | None = None) -> None:
    """Run the comparison, write its files and print the gate."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="MDF against IDF on question 3")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    parser.add_argument("--only", choices=("aircraft",), default="aircraft")
    parser.add_argument("--n-starts", type=int, default=study["n_starts"])
    arguments = parser.parse_args(argv)
    if arguments.n_starts < 1:
        parser.error("--n-starts must be >= 1")

    reference_dir = REPO_DIR / study["reference_dir"]
    calibration = REPO_DIR / study["calibration"]
    neo_calibration = REPO_DIR / study["neo_calibration"]
    inputs = [*reference_dir.glob("*.yaml"), calibration, neo_calibration, STUDY_FILE]
    tree: dict[str, Any] = {
        "commit": git_commit(REPO_DIR),  # before anything is written
        "config_hash": config_hash(inputs, REPO_DIR),
    }
    out = arguments.out
    out.mkdir(parents=True, exist_ok=True)

    knobs = load_knobs(calibration, neo_path=neo_calibration)
    mix = load_mission_mix(reference_dir)
    settings = default_settings(knobs, reference_dir)
    problem = open_mission_problem(knobs, mix, settings, reference_dir)
    tree["mda_iterations_at_neo"] = {
        solver: solve_aircraft(problem, solver=solver).iterations
        for solver in ("gauss_seidel", "newton")
    }
    section = study["aircraft"]
    runs = compare(
        problem, _options(section), arguments.n_starts, study["seed"], section["mda_max_iter"]
    )
    tree["aircraft"] = {name: run_tree(run) for name, run in runs.items()}
    _print_runs("aircraft", tree["aircraft"])
    failures = gate_failures(tree["aircraft"])
    tree["gate"] = "missed" if failures else "met"

    _write_json(tree, out / outputs["comparison"])
    for failure in failures:
        print(f"  {failure}")
    print(f"Gate: {tree['gate']}")


if __name__ == "__main__":
    main()
