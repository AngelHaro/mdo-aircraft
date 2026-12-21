"""Question 3: exploration of the variables, final optimum and split of the gain.

Usage: ``python studies/q3_remodelled/run.py [--out DIR] [--only {exploration,optimum,split,all}]
[--n-starts N]``. Contract:
``docs/knowledge/spec/2.11-question3.md``, *Exploration and optimum*. Inputs and file names:
``study.yaml``. Prints whether the ranking is valid and the gate of the optima that were run.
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
from mdo.aircraft.question3 import (
    ENGINE_VARIABLES,
    NEAR_TROPOPAUSE_M,
    Q3_VARIABLES,
    TROPOPAUSE_LABEL,
    NeoLimits,
    Q3Point,
    best_q3,
    default_settings,
    neo_limits,
    question3_problem,
    solve_starts,
)
from mdo.aircraft.question3_margin import FIXED_THICKNESS, RETRY_STARTS
from mdo.aircraft.question3_study import (
    GROUPS,
    N_STARTS,
    SEEDS,
    Exploration,
    GainSplit,
    Regression,
    explore,
    neo_start_optimum,
    ranking_failures,
    regress,
    split_gain,
)
from mdo.common.atmosphere import H_TROPOPAUSE_M
from mdo.common.data import load
from mdo.common.provenance import config_hash, git_commit
from mdo.core.problem import Problem

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
FIGURE_DPI = 150
FUEL = "weighted_trip_fuel_kg"
KKT_LIMIT = 1e-6  # gate of step spec #40, Run
SAME_FUEL_REL = 1e-6  # gate of step spec #40: every start within this of the best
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


def start_failures(points: Sequence[Q3Point], n_starts: int) -> list[str]:
    """Reasons why the starts of the final optimum miss the gate; empty when they meet it.

    Every start returned a point; each converged (KKT residual <= 1e-6, feasible), or stopped
    within ``NEAR_TROPOPAUSE_M`` of the tropopause when the point judged there from both sides is
    the best; all within 1e-6 relative in fuel of the best.
    """
    runs = [point for point in points if TROPOPAUSE_LABEL not in point.active]  # judged one apart
    failures = []
    if len(runs) < n_starts:
        failures.append(f"{n_starts - len(runs)} of {n_starts} starts skipped")
    if not any(point.converged for point in points):
        return [*failures, "no start converged"]
    best = best_q3(points)
    held = TROPOPAUSE_LABEL in best.active
    for i, point in enumerate(runs):
        from_tropopause_m = abs(point.design["altitude_cruise_m"] - H_TROPOPAUSE_M)
        converged = point.converged and point.kkt_residual <= KKT_LIMIT
        if not converged and not (held and from_tropopause_m <= NEAR_TROPOPAUSE_M):
            failures.append(f"start {i} not converged")
        elif not abs(point.weighted_trip_fuel_kg / best.weighted_trip_fuel_kg - 1) <= SAME_FUEL_REL:
            failures.append(f"start {i} at another fuel")
    return failures


def split_failures(split: GainSplit) -> list[str]:
    """Subsets of the split of the gain whose optimum did not converge."""
    return [f"subset {name}" for name, point in split.points.items() if not point.converged]


def optimum_tree(
    neo: NeoLimits,
    engine_only: Q3Point,
    starts: Sequence[Q3Point],
    fixed_thickness: Q3Point,
    n_starts: int,
) -> dict[str, Any]:
    """Return the content of ``optimum.json``, provenance apart.

    Without a converged start, ``best`` is the first one and the gate is not met.
    """
    best = best_q3(starts) if any(point.converged for point in starts) else starts[0]
    failures = start_failures(starts, n_starts)
    bounds = [label for label in best.active if label.endswith((":lb", ":ub", ":tropopause"))]
    references = {
        "engine_only": engine_only.weighted_trip_fuel_kg,
        "neo": neo.weighted_trip_fuel_kg,
    }
    return {
        "neo": neo,
        "engine_only": engine_only,
        "starts": starts,
        "best": best,
        "fixed_thickness": fixed_thickness,
        "gains": {
            f"{name}_vs_{reference}": point.weighted_trip_fuel_kg / fuel_kg - 1.0
            for name, point in (("best", best), ("fixed_thickness", fixed_thickness))
            for reference, fuel_kg in references.items()
        },
        "active_rows": [label for label in best.active if label not in bounds],
        "active_bounds": bounds,
        "gate": {"met": not failures, "failures": failures},
    }


def plot_split(split: GainSplit, path: Path) -> None:
    """Gain of each group alone, on average over the orders (Shapley) and added last."""
    series = (("Alone (first)", split.first), ("Shapley", split.shapley), ("Last", split.last))
    figure = Figure(figsize=(8.0, 5.0), layout="constrained")
    axes = figure.subplots()
    width = 0.27
    for i, (label, values) in enumerate(series):
        positions = [p + (i - 1) * width for p in range(len(GROUPS))]
        axes.bar(positions, [100.0 * values[group] for group in GROUPS], width, label=label)
    axes.axhline(0.0, color="black", linewidth=0.8)
    axes.set_xticks(range(len(GROUPS)), [group.capitalize() for group in GROUPS])
    everything = 100.0 * split.gains["+".join(GROUPS)]
    axes.set(
        ylabel="Change of the weighted trip fuel (% of the engine-only optimum)",
        title=f"What each group of variables brings to the gain of {everything:.2f} %",
    )
    axes.grid(axis="y", alpha=0.3)
    axes.legend()
    figure.savefig(path, dpi=FIGURE_DPI)


def main(argv: Sequence[str] | None = None) -> None:
    """Run the parts of the study asked for and write their outputs."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="Question 3: the remodelled A320")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    parser.add_argument("--only", choices=("exploration", "optimum", "split", "all"), default="all")
    parser.add_argument("--n-starts", type=int, default=N_STARTS)
    arguments = parser.parse_args(argv)
    if arguments.n_starts < 1:
        parser.error("--n-starts must be at least 1")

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
    out = arguments.out
    out.mkdir(parents=True, exist_ok=True)

    def problem(free: Sequence[str] = Q3_VARIABLES, fixed: Mapping[str, float] | None = None):
        return question3_problem(knobs, mix, settings, free, fixed, reference_dir)

    if arguments.only in ("exploration", "all"):
        box = DesignBox.from_reference(load(reference_dir / "a320_identity.yaml"))
        run_exploration(problem(), box, out, outputs, provenance)
    failures: list[str] = []
    reduced = ""  # the gate is on N_STARTS starts: a run with fewer says so
    if arguments.only in ("optimum", "all"):
        thin_free = tuple(name for name in Q3_VARIABLES if name != "thickness_mean")
        tree = optimum_tree(
            neo_limits(knobs, mix, settings, reference_dir),
            neo_start_optimum(problem(ENGINE_VARIABLES)),
            solve_starts(problem(), arguments.n_starts, seed=0, retry_starts=RETRY_STARTS),
            neo_start_optimum(problem(thin_free, {"thickness_mean": FIXED_THICKNESS})),
            arguments.n_starts,
        )
        failures += tree["gate"]["failures"]
        if arguments.n_starts < N_STARTS:
            reduced = f" (reduced run, {arguments.n_starts} of {N_STARTS} starts)"
            tree["gate"]["reduced_run"] = True
        _write_json(provenance | tree, out / outputs["optimum"])
        gain = 100.0 * tree["gains"]["best_vs_engine_only"]
        print(f"Optimum: {tree['best'].weighted_trip_fuel_kg:.3f} kg ({gain:+.3f} %)", flush=True)
    if arguments.only in ("split", "all"):
        split = split_gain(knobs, mix, settings, reference_dir)
        missed = split_failures(split)
        failures += missed
        gate = {"gate": {"met": not missed, "failures": missed}}
        _write_json(provenance | _plain(split) | gate, out / outputs["split"])
        plot_split(split, out / outputs["split_figure"])
    if arguments.only != "exploration":
        verdict = f"not met ({', '.join(failures)})" if failures else "met"
        print(f"Gate: {verdict}{reduced}")


if __name__ == "__main__":
    main()
