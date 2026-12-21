"""Fuel-time front of question 3 and the cost index of each point.

Usage: ``python studies/q3_pareto/run.py [--out DIR] [--only {front,reference,all}]``.
Contract: ``docs/knowledge/spec/2.11-question3.md``, *Fuel-time front (#42)*. Inputs and file names:
``study.yaml``. The optimisations do not depend on each other (each starts from the initial design),
so they run in ``workers`` processes; the results are those of one process.
"""

import argparse
import dataclasses
import json
import math
import os
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import Executor, ProcessPoolExecutor
from pathlib import Path
from typing import Any

import yaml
from matplotlib.figure import Figure

from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import MissionMix, load_mission_mix
from mdo.aircraft.question3 import default_settings, neo_limits, question3_problem
from mdo.aircraft.question3_pareto import (
    SLOPE_FACTORS,
    TIME_FACTORS,
    FrontPoint,
    airline_cost_index,
    front_slopes,
    mach_cost_index,
    mean_time_min,
    operating_point,
    pareto_front,
    reference_problem,
)
from mdo.common.data import _UniqueKeyLoader
from mdo.common.provenance import config_hash, git_commit
from mdo.core.problem import Problem

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
FIGURE_DPI = 150
NEO_MACH = 0.78  # cruise Mach of the neo, 2.11-question3.md


def _plain(value: Any) -> Any:
    """Dataclasses and mappings as dicts, tuples as lists, numbers that are not finite as null."""
    if dataclasses.is_dataclass(value):
        return {f.name: _plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _write_json(tree: Mapping[str, Any], path: Path) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(_plain(tree), stream, indent=1, sort_keys=True, allow_nan=False)
        stream.write("\n")


def envelope_tree(
    front: Sequence[FrontPoint], slopes_kg_per_min: Mapping[float, float]
) -> dict[float, dict[str, float]]:
    """Cost index of the multiplier against minus the slope of the front, by time factor."""
    cost_index = {point.time_factor: point.cost_index_kg_per_min for point in front}
    return {
        factor: {
            "cost_index_kg_per_min": cost_index[factor],
            "central_difference_kg_per_min": slope,
            "relative_difference": cost_index[factor] / slope - 1.0,
        }
        for factor, slope in slopes_kg_per_min.items()
    }


def _front_task(problem: Problem, mix: MissionMix, factor: float) -> FrontPoint:
    return pareto_front(problem, mix, (factor,))[0]


def _slope_task(problem: Problem, mix: MissionMix, factor: float) -> float:
    return front_slopes(problem, mix, (factor,))[factor]


def solve_front(
    executor: Executor, problem: Problem, mix: MissionMix, factors: Sequence[float] = TIME_FACTORS
) -> tuple[FrontPoint, ...]:
    """``pareto_front`` with one task per factor."""
    n = len(factors)
    return tuple(executor.map(_front_task, [problem] * n, [mix] * n, factors))


def _print_front(label: str, front: Sequence[FrontPoint]) -> None:
    for p in front:
        print(
            f"{label} {p.time_factor:.3f}: {p.point.weighted_trip_fuel_kg:.3f} kg, "
            f"{p.cost_index_kg_per_min:.2f} kg/min, M {p.point.design['mach_cruise']:.4f}, "
            f"h {p.point.design['altitude_cruise_m']:.1f} m, "
            f"KKT {p.point.kkt_residual:.1e}, {'converged' if p.point.converged else 'FAILED'}",
            flush=True,
        )


def redesign_gain(
    front: Sequence[FrontPoint], reference: Sequence[FrontPoint]
) -> dict[float, float]:
    """Fuel of the redesigned aircraft over the reference at the same time, minus 1, by factor."""
    fuel_kg = {p.time_factor: p.point.weighted_trip_fuel_kg for p in reference}
    return {
        p.time_factor: p.point.weighted_trip_fuel_kg / fuel_kg[p.time_factor] - 1.0 for p in front
    }


def airline_tree(
    data: Mapping[str, Any],
    front: Sequence[FrontPoint],
    reference: Sequence[FrontPoint],
    machs: Sequence[float],
    model_kg_per_min: Sequence[float],
    neo_mach_kg_per_min: float,
) -> dict[str, Any]:
    """Return the block ``airline``: the published data against the model and the fronts."""
    scenarios = airline_cost_index(data["beacon_2021"])
    return {
        "data": data,
        "cost_index_kg_per_min": scenarios,
        "mach_cost_index": {"mach": machs, "cost_index_kg_per_min": model_kg_per_min},
        "reference_at_neo_mach_kg_per_min": neo_mach_kg_per_min,
        "operating_points": {
            label: {name: operating_point(points, value) for name, value in scenarios.items()}
            for label, points in (("front", front), ("reference", reference))
        },
    }


def plot_cost_index(airline: Mapping[str, Any], path: Path) -> None:
    """Cost index against cruise Mach at FL350: the model, Airbus 1998 and the airline base."""
    econ = airline["data"]["airbus_1998"]["econ_mach"]
    weights_t = [weight / 1000.0 for weight in econ["gross_weight_kg"]]
    lightest, middle, heaviest = zip(*econ["mach"], strict=True)
    model = airline["mach_cost_index"]
    figure = Figure(figsize=(8.0, 5.5), layout="constrained")
    axes = figure.subplots()
    axes.fill_betweenx(
        econ["cost_index_kg_per_min"],
        lightest,
        heaviest,
        color="tab:gray",
        alpha=0.35,
        label=f"Airbus 1998, A320 with CFM56, {weights_t[0]:.0f} to {weights_t[-1]:.0f} t",
    )
    axes.plot(
        middle, econ["cost_index_kg_per_min"], color="tab:gray", label=f"{weights_t[1]:.0f} t"
    )
    axes.plot(
        model["mach"],
        model["cost_index_kg_per_min"],
        "o-",
        color="tab:orange",
        label="Model, neo with its engine re-optimised",
    )
    base = airline["cost_index_kg_per_min"]["base"]
    axes.axhline(
        base, color="tab:green", ls="--", label=f"Airline base, {base:.1f} kg/min (BEACON 2021)"
    )
    axes.set(
        xlabel="Cruise Mach at FL350",
        ylabel="Cost index (kg/min)",
        title="Speed an airline chooses for its cost of time",
    )
    axes.grid(alpha=0.3)
    axes.legend()
    figure.savefig(path, dpi=FIGURE_DPI)


def plot_front(
    front: Sequence[FrontPoint],
    reference: Sequence[FrontPoint],
    neo: Mapping[str, float],
    airline: Mapping[str, Any] | None,
    path: Path,
) -> None:
    """Weighted trip fuel against mean block time, with the cost index of each point."""
    figure = Figure(figsize=(9.0, 6.0), layout="constrained")
    axes = figure.subplots()
    axes.plot(
        [p.mean_time_min for p in front],
        [p.point.weighted_trip_fuel_kg for p in front],
        "o-",
        color="tab:blue",
        label="Redesigned aircraft (cost index, kg/min)",
    )
    for p in front:
        axes.annotate(
            f"{p.cost_index_kg_per_min:.0f}",
            (p.mean_time_min, p.point.weighted_trip_fuel_kg),
            textcoords="offset points",
            xytext=(-4, -13),
            ha="right",
            fontsize=8,
            color="tab:blue",
        )
    axes.plot(
        [p.mean_time_min for p in reference],
        [p.point.weighted_trip_fuel_kg for p in reference],
        "s--",
        color="tab:orange",
        label="Neo with its engine re-optimised, flown at other speeds",
    )
    axes.plot(neo["mean_time_min"], neo["weighted_trip_fuel_kg"], "k*", ms=12, label="Neo as built")
    if airline is not None:
        points = [p["base"] for p in airline["operating_points"].values() if p["base"] is not None]
        axes.plot(
            [p["mean_time_min"] for p in points],
            [p["weighted_trip_fuel_kg"] for p in points],
            "D",
            ms=9,
            color="tab:green",
            label=f"Airline base, {airline['cost_index_kg_per_min']['base']:.1f} kg/min",
        )
    axes.set(
        xlabel="Mean block time over the departures (min)",
        ylabel="Weighted trip fuel (kg)",
        title="What a faster A320 costs in fuel",
    )
    axes.grid(alpha=0.3)
    axes.legend()
    figure.savefig(path, dpi=FIGURE_DPI)


def main(argv: Sequence[str] | None = None) -> None:
    """Solve the parts asked for and write their files."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="Fuel-time front of question 3")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    parser.add_argument("--only", choices=("front", "reference", "all"), default="all")
    arguments = parser.parse_args(argv)

    reference_dir = REPO_DIR / study["reference_dir"]
    calibration = REPO_DIR / study["calibration"]
    neo_calibration = REPO_DIR / study["neo_calibration"]
    inputs = [
        *reference_dir.glob("*.yaml"),
        calibration,
        neo_calibration,
        *(REPO_DIR / study["question3_dir"]).glob("*.yaml"),
        REPO_DIR / study["airline_data"],
    ]
    provenance = {
        "commit": git_commit(REPO_DIR),  # before anything is written
        "config_hash": config_hash(inputs, REPO_DIR),
    }
    out = arguments.out
    out.mkdir(parents=True, exist_ok=True)
    knobs = load_knobs(calibration, neo_path=neo_calibration)
    mix = load_mission_mix(reference_dir)
    settings = default_settings(knobs, reference_dir)
    limits = neo_limits(knobs, mix, settings, reference_dir)
    neo = {
        "block_time_s": limits.block_time_s,
        "mean_time_min": mean_time_min(mix, limits.block_time_s),
        "weighted_trip_fuel_kg": limits.weighted_trip_fuel_kg,
    }
    problem = question3_problem(knobs, mix, settings, reference_dir=reference_dir)

    start = time.perf_counter()
    front: tuple[FrontPoint, ...] = ()
    reference: tuple[FrontPoint, ...] = ()
    envelope: dict[float, dict[str, float]] | None = None
    airline: dict[str, Any] | None = None
    workers = min(study["workers"], os.cpu_count() or 1)
    with ProcessPoolExecutor(workers) as executor:
        if arguments.only in ("front", "all"):
            n = len(SLOPE_FACTORS)
            slope_tasks = executor.map(_slope_task, [problem] * n, [mix] * n, SLOPE_FACTORS)
            front = solve_front(executor, problem, mix)
            slopes = dict(zip(SLOPE_FACTORS, slope_tasks, strict=True))
            envelope = envelope_tree(front, slopes)
            _print_front("front", front)
            for factor, check in envelope.items():
                print(f"envelope {factor:.3f}: {check['relative_difference']:+.2e}", flush=True)
        if arguments.only in ("reference", "all"):
            operated = reference_problem(knobs, mix, settings, reference_dir)
            reference = solve_front(executor, operated, mix)
            _print_front("reference", reference)
            data = yaml.load(
                (REPO_DIR / study["airline_data"]).read_text(encoding="utf-8"),
                Loader=_UniqueKeyLoader,  # a safe loader that refuses a repeated key
            )
            altitude_m = data["airbus_1998"]["econ_mach"]["altitude_m"]
            machs = (*study["machs"], NEO_MACH)
            *model, at_neo = mach_cost_index(knobs, mix, settings, machs, altitude_m, reference_dir)
            airline = airline_tree(data, front, reference, study["machs"], model, at_neo)
            plot_cost_index(airline, out / outputs["cost_index_figure"])
    print(f"fronts: {time.perf_counter() - start:.1f} s", flush=True)
    tree = {
        "neo": neo,
        "front": front or None,
        "reference": reference or None,
        "redesign_gain": redesign_gain(front, reference) if front and reference else None,
        "envelope": envelope,
        "airline": airline,
    }
    _write_json(provenance | tree, out / outputs["front"])
    plot_front(front, reference, neo, airline, out / outputs["front_figure"])


if __name__ == "__main__":
    main()
