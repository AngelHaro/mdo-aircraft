"""Question 3: exploration of the variables of the remodelled A320.

Usage: ``python studies/q3_remodelled/run.py [--out DIR] [--only {exploration,all}]``. Contract:
``docs/knowledge/spec/2.11-question3.md``, *Exploration and optimum*. Inputs and file names:
``study.yaml``. Prints whether the ranking of the variables is valid.
"""

import argparse
import csv
import dataclasses
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml
from matplotlib.figure import Figure

from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft.model import DesignBox
from mdo.aircraft.question3 import Q3_VARIABLES, default_settings, question3_problem
from mdo.aircraft.question3_study import (
    SEEDS,
    Exploration,
    Regression,
    explore,
    ranking_failures,
    regress,
)
from mdo.common.data import load
from mdo.common.provenance import config_hash, git_commit
from mdo.core.problem import Problem

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
FIGURE_DPI = 150
FUEL = "weighted_trip_fuel_kg"
LABELS = {  # axis labels of the variables
    "bpr": "Bypass ratio",
    "wing_area_m2": "Wing area",
    "aspect_ratio": "Aspect ratio",
    "sweep_c4_rad": "Sweep",
    "thickness_mean": "Mean t/c",
    "mach_cruise": "Cruise Mach",
    "altitude_cruise_m": "Cruise altitude",
    "thrust_toc_n": "TOC thrust",
}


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
        json.dump(_plain(tree), stream, indent=1, sort_keys=True, allow_nan=False)
        stream.write("\n")


def write_samples(explorations: Sequence[Exploration], path: Path) -> None:
    """Write ``exploration.csv``: seed, the eight variables (SI) and the weighted trip fuel."""
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["seed", *Q3_VARIABLES, FUEL])
        for sample in explorations:
            for design, fuel_kg in zip(sample.designs, sample.fuel_kg, strict=True):
                writer.writerow([sample.seed, *(float(v) for v in design), float(fuel_kg)])


def exploration_tree(
    explorations: Sequence[Exploration], regressions: Sequence[Regression]
) -> dict[str, Any]:
    """Return the content of ``exploration.json``, provenance apart."""
    failures = ranking_failures(*regressions)
    return {
        "seeds": {
            str(sample.seed): {
                "regression": fit,
                "violated_share": sample.violated_share,
                "n_feasible": sample.n_feasible,
                "n_failed": sample.n_failed,
            }
            for sample, fit in zip(explorations, regressions, strict=True)
        },
        "ranking_valid": not failures,
        "ranking_failures": failures,
    }


def plot_ranking(regressions: Mapping[int, Regression], path: Path) -> None:
    """|Standardised coefficient| of each variable in both seeds, largest of the first on top."""
    first = next(iter(regressions.values())).coefficients
    names = sorted(first, key=lambda name: abs(first[name]))
    figure = Figure(figsize=(8.0, 5.0), layout="constrained")
    axes = figure.subplots()
    height = 0.8 / len(regressions)
    for i, (seed, fit) in enumerate(regressions.items()):
        axes.barh(
            [p + 0.4 - (i + 0.5) * height for p in range(len(names))],
            [abs(fit.coefficients[name]) for name in names],
            height,
            label=f"Seed {seed}",
        )
    signs = {name: "+" if first[name] > 0 else "−" for name in names}
    axes.set_yticks(range(len(names)), [f"{LABELS[name]} ({signs[name]})" for name in names])
    axes.set(
        xlabel="|Standardised coefficient| of the weighted trip fuel (−)",
        title="What moves the fuel of the remodelled A320 over the design box",
    )
    axes.grid(axis="x", alpha=0.3)
    axes.legend()
    figure.savefig(path, dpi=FIGURE_DPI)


def run_exploration(
    problem: Problem, box: DesignBox, out: Path, outputs: Mapping[str, str], provenance: Any
) -> None:
    """Sample both seeds, write the exploration files and print the validity of the ranking."""
    bounds = {dv.name: (dv.lower, dv.upper) for dv in problem.design_variables}
    explorations = [explore(problem, box, bounds["thrust_toc_n"], seed=seed) for seed in SEEDS]
    regressions = [regress(sample.designs, sample.fuel_kg) for sample in explorations]
    tree = exploration_tree(explorations, regressions)
    write_samples(explorations, out / outputs["samples"])
    _write_json(provenance | tree, out / outputs["exploration"])
    plot_ranking(dict(zip(SEEDS, regressions, strict=True)), out / outputs["ranking_figure"])
    failures = tree["ranking_failures"]
    verdict = f"not valid ({', '.join(failures)})" if failures else "valid"
    print(f"Ranking: {verdict}", flush=True)


def main(argv: Sequence[str] | None = None) -> None:
    """Run the parts of the study asked for and write their outputs."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="Question 3: the remodelled A320")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    parser.add_argument("--only", choices=("exploration", "all"), default="all")
    arguments = parser.parse_args(argv)

    reference_dir = REPO_DIR / study["reference_dir"]
    calibration = REPO_DIR / study["calibration"]
    neo_calibration = REPO_DIR / study["neo_calibration"]
    commit = git_commit(REPO_DIR)  # before anything is written
    inputs = [
        *reference_dir.glob("*.yaml"),
        calibration,
        neo_calibration,
        *(REPO_DIR / study["question3_dir"]).glob("*.yaml"),
    ]
    provenance = {"commit": commit, "config_hash": config_hash(inputs, REPO_DIR)}
    knobs = load_knobs(calibration, neo_path=neo_calibration)
    mix = load_mission_mix(reference_dir)
    settings = default_settings(knobs, reference_dir)
    problem = question3_problem(knobs, mix, settings, reference_dir=reference_dir)
    out = arguments.out
    out.mkdir(parents=True, exist_ok=True)

    if arguments.only in ("exploration", "all"):
        box = DesignBox.from_reference(load(reference_dir / "a320_identity.yaml"))
        run_exploration(problem, box, out, outputs, provenance)


if __name__ == "__main__":
    main()
