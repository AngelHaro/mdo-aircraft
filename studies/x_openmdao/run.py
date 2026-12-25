"""Check of our MDF against OpenMDAO: Sellar, the open mission and question 3.

Usage: ``python studies/x_openmdao/run.py [--out DIR]
[--only {sellar,open_mission,question3,all}]``.
Contract: ``docs/knowledge/spec/2.12-openmdao.md``. Inputs and file names: ``study.yaml``. Needs the
extra ``[omdao]``. Prints the differences of each problem and gate G5 (every optimum of OpenMDAO
within 0.1 % of ours on Sellar and 0.5 % on the aircraft); ``--only`` gives no verdict.
"""

import argparse
import dataclasses
import importlib.metadata
import json
import math
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy
import yaml

from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft.question3 import default_settings, question3_problem
from mdo.aircraft.question3_architectures import open_mission_problem
from mdo.common.provenance import config_hash, git_commit
from mdo.core.examples.sellar import SELLAR_YAML
from mdo.core.problem import Problem
from mdo.omdao.comparison import Comparison, compare, gate_failures

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
# Gate G5 (SPECIFICATIONS, verification table): relative difference of the optimum.
TOLERANCES = {"sellar": 1e-3, "open_mission": 5e-3, "question3": 5e-3}


def _plain(value: Any) -> Any:
    """Dataclasses, mappings and arrays as plain data; numbers that are not finite as null."""
    if dataclasses.is_dataclass(value):
        return {f.name: _plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, numpy.ndarray):
        return _plain(value.tolist())
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _write_json(tree: Mapping[str, Any], path: Path) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(_plain(tree), stream, indent=1, sort_keys=True, allow_nan=False)
        stream.write("\n")


def committed_objectives(study: Mapping[str, Any]) -> dict[str, float]:
    """Return the committed optima, kg: open mission (best MDF start, Gauss-Seidel), question 3."""
    trees = {
        name: json.loads((REPO_DIR / path).read_text(encoding="utf-8"))
        for name, path in study["committed"].items()
    }
    mission = trees["open_mission"]["aircraft"]["mdf_gauss_seidel"]
    starts = zip(mission["objective"], mission["converged"], strict=True)
    return {
        "open_mission": min(objective for objective, converged in starts if converged),
        "question3": trees["question3"]["best"]["weighted_trip_fuel_kg"],
    }


def problem_tree(comparison: Comparison, committed_objective: float | None) -> dict[str, Any]:
    """Return a comparison as the content of ``problems`` in ``comparison.json``."""
    ours = comparison.ours
    tree = {
        "name": comparison.name,
        "ours": {
            "objective": ours.objective,
            "design": ours.x,
            "converged": ours.converged,
            "kkt_residual": ours.kkt_residual,
            "active": ours.active,
            "multipliers": ours.multipliers,
            "evaluations": ours.n_evaluations,
        },
        "ours_wall_time_s": comparison.ours_wall_time_s,
        "runs": comparison.runs,
        "objective_difference": comparison.objective_difference,
        "derivative_difference": comparison.derivative_difference,
        "multiplier_difference": comparison.multiplier_difference,
    }
    if committed_objective is not None:
        tree["committed_objective"] = committed_objective
        tree["committed_difference"] = ours.objective / committed_objective - 1.0
    return tree


def _print_problem(tree: Mapping[str, Any]) -> None:
    """Print our optimum, the differences and the cost of each run."""
    name, ours = tree["name"], tree["ours"]
    print(
        f"{name}: ours {ours['objective']:.6f}, {sum(ours['evaluations'].values())} calls, "
        f"{tree['ours_wall_time_s']:.1f} s"
    )
    for optimizer, run in tree["runs"].items():
        print(
            f"{name} {optimizer}: {tree['objective_difference'][optimizer]:+.1e} relative, "
            f"{sum(run.evaluations.values())} calls, {run.wall_time_s:.1f} s"
        )
    print(
        f"{name}: derivatives {tree['derivative_difference']:.1e}, "
        f"multipliers {tree['multiplier_difference']:.1e}"
    )
    if "committed_difference" in tree:
        print(f"{name}: ours against the committed optimum {tree['committed_difference']:+.1e}")


def main(argv: Sequence[str] | None = None) -> None:
    """Compare the problems asked for, write ``comparison.json`` and print the gate."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="Check of our MDF against OpenMDAO")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    parser.add_argument("--only", choices=(*TOLERANCES, "all"), default="all")
    arguments = parser.parse_args(argv)
    names = tuple(TOLERANCES) if arguments.only == "all" else (arguments.only,)

    reference_dir = REPO_DIR / study["reference_dir"]
    calibration = REPO_DIR / study["calibration"]
    neo_calibration = REPO_DIR / study["neo_calibration"]
    inputs = [
        *reference_dir.glob("*.yaml"),
        calibration,
        neo_calibration,
        *(REPO_DIR / study["question3_dir"]).glob("*.yaml"),
        SELLAR_YAML,
    ]
    provenance = {
        "commit": git_commit(REPO_DIR),  # before anything is written
        "config_hash": config_hash(inputs, REPO_DIR),
        "openmdao_version": importlib.metadata.version("openmdao"),
    }
    committed = committed_objectives(study)
    out = arguments.out
    out.mkdir(parents=True, exist_ok=True)

    def aircraft(build: Callable[..., Problem]) -> Problem:
        """Build an aircraft problem with the knobs, mix and settings of the committed studies."""
        knobs = load_knobs(calibration, neo_path=neo_calibration)
        settings = default_settings(knobs, reference_dir)
        return build(knobs, load_mission_mix(reference_dir), settings, reference_dir=reference_dir)

    builders: dict[str, Callable[[], Problem]] = {
        "sellar": lambda: Problem.from_yaml(SELLAR_YAML),
        "open_mission": lambda: aircraft(open_mission_problem),
        "question3": lambda: aircraft(question3_problem),
    }
    problems = {}
    failures = []
    for name in names:
        comparison = compare(name, builders[name]())
        problems[name] = problem_tree(comparison, committed.get(name))
        failures += gate_failures(comparison, TOLERANCES[name])
        _print_problem(problems[name])

    evaluated = arguments.only == "all"
    gate = {"met": not failures, "failures": failures} if evaluated else None
    _write_json(provenance | {"problems": problems, "gate": gate}, out / outputs["comparison"])
    for failure in failures:
        print(f"  {failure}")
    if not evaluated:
        print("Gate: not evaluated")
    else:
        print("Gate: not met" if failures else "Gate: met")


if __name__ == "__main__":
    main()
