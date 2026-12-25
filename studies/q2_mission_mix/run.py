"""Question 2 on the stage-length mix: optimum bypass ratio for the fuel of the whole fleet.

Usage: ``python studies/q2_mission_mix/run.py [--out DIR] [--only {optimum,bpr,sensitivities,all}]
[--n-starts N]``. Contract: ``docs/knowledge/spec/2.11-question2.md``, *Mission mix*.
Inputs and file names: ``study.yaml``.
"""

import argparse
import dataclasses
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml
from matplotlib.figure import Figure

from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.constraints import CONSTRAINT_SPECS
from mdo.aircraft.mission_set import REFERENCE_FILE, MissionMix, load_mission_mix
from mdo.aircraft.model import ModelKnobs, toc_thrust_n
from mdo.aircraft.question2 import (
    CLEARANCE_LABEL,
    N_STARTS,
    NEO_BPR,
    EnvelopeCheck,
    NeoReference,
    Q2Point,
    Q2Run,
    envelope_checks,
    gate_g4_failures,
    takeoff_field_length_limit_m,
)
from mdo.aircraft.question2_mix import (
    MIX_BPR_BOUNDS,
    bpr_sweep_mix,
    clearance_sweep_mix,
    neo_reference_mix,
    optimise_mix,
)
from mdo.common.data import load
from mdo.common.provenance import config_hash, git_commit
from mdo.common.units import M_PER_NM

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
CM_PER_M = 100.0
SHORT_COVERAGE_NM = 1400.0  # 92 % of the departures, a marker of Hornung's slide 35
FIGURE_SIZE_IN = (8.0, 8.0)
FIGURE_DPI = 150
LIMIT_STYLES = {  # constraint that sets the thrust: colour and name in the figure
    "takeoff_field_length_m:upper": ("tab:blue", "Take-off field length"),
    "thrust_ceiling_ratio_requirement:lower": ("tab:orange", "Ceiling at 1 500 NM"),
    "gradient_second_segment:lower": ("tab:green", "Second segment"),
}
OTHER_LIMIT = ("tab:gray", "Other limit")
REFS = {spec.output: spec.ref for spec in CONSTRAINT_SPECS.values()}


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
        json.dump(_plain(tree), stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")


def clearance_value(sweep: Sequence[Q2Point]) -> dict[str, float | None]:
    """Weighted trip fuel per cm of clearance at the first limit of the sweep where it is active.

    In kg/cm and in % of the weighted trip fuel per cm; null when no converged point has it active.
    """
    active = [
        point for point in sweep if point.converged and CLEARANCE_LABEL in point.sensitivities
    ]
    if not active:
        return {"clearance_kg_per_cm": None, "clearance_points_per_cm": None}
    first = min(active, key=lambda point: point.h_min_m)
    kg_per_cm = first.sensitivities[CLEARANCE_LABEL] / CM_PER_M
    return {
        "clearance_kg_per_cm": kg_per_cm,
        "clearance_points_per_cm": 100.0 * kg_per_cm / first.trip_fuel_kg,
    }


def optimum_tree(
    base: Q2Run,
    neo: NeoReference,
    sweep: Sequence[Q2Point],
    failures: Sequence[str],
    mix: MissionMix,
    knobs: ModelKnobs,
    reference_dir: Path,
) -> dict[str, Any]:
    """Return the content of ``optimum.json``, provenance apart."""
    best = base.best
    tail = len(mix.missions) - 1  # the open group is the last mission
    return {
        "knobs": knobs,
        "mix": mix,
        "takeoff_field_length_limit_m": takeoff_field_length_limit_m(knobs, reference_dir),
        "h_min_m": base.h_min_m,
        "bpr_bounds": MIX_BPR_BOUNDS,
        "fd_step": base.fd_step,
        "starts": base.starts,
        "best": best,
        "neo_as_built": neo.as_built,
        "neo_required": neo.required,
        "gain_vs_neo_required_points": 100.0
        * (best.trip_fuel_kg / neo.required.trip_fuel_kg - 1.0),
        "tail_ceiling_ratio": best.outputs[f"thrust_ceiling_ratio_missions[{tail}]"],
        "bpr_validity_limit_active": "bpr:ub" in best.active,
        "clearance_at_best_m": best.outputs["nacelle_clearance_m"],
        **clearance_value(sweep),
        "gate_g4_failures": failures,
        "gate_g4_met": not failures,
    }


def sizing_limit(point: Q2Point) -> str | None:
    """Return the active row with the largest multiplier: the limit that sets the thrust.

    ``sensitivities`` are per SI unit of each limit; times the ``ref`` of its constraint (1 for
    the rows of the mix, which are ratios) they compare as the multipliers of the scaled problem.
    """

    def multiplier(label: str) -> float:
        return abs(point.sensitivities[label]) * REFS.get(label.split(":")[0], 1.0)

    return max(point.sensitivities, key=multiplier, default=None)


def plot_bpr_trade(
    rubber: Sequence[Q2Point], best: Q2Point, neo: NeoReference, leap_n: float, path: Path
) -> None:
    """Weighted trip fuel and TOC thrust of the rubber engine against its bypass ratio."""
    figure = Figure(figsize=FIGURE_SIZE_IN, layout="constrained")
    top, bottom = figure.subplots(2, 1, sharex=True)
    panels = (
        (top, lambda point: point.trip_fuel_kg),
        (bottom, lambda point: point.thrust_toc_n / leap_n),
    )
    for axes, value in panels:
        line = [value(point) if point.converged else math.nan for point in rubber]
        axes.plot([point.bpr for point in rubber], line, "-", color="lightgray", zorder=1)
        groups: dict[tuple[str, str], list[Q2Point]] = {}
        for point in rubber:
            if point.converged:
                style = LIMIT_STYLES.get(sizing_limit(point) or "", OTHER_LIMIT)
                groups.setdefault(style, []).append(point)
        for (colour, label), points in groups.items():
            x, y = [point.bpr for point in points], [value(point) for point in points]
            axes.plot(x, y, "o", color=colour, label=f"Sized by: {label}")
        axes.plot(
            [best.bpr],
            [value(best)],
            "*",
            color="tab:red",
            markersize=14,
            label=f"Optimum, BPR {best.bpr:.2f}",
        )
        axes.plot([neo.required.bpr], [value(neo.required)], "D", color="black", label="BPR 11.0")
        axes.axvline(NEO_BPR, color="black", linestyle=":", linewidth=1.0)
        axes.grid(alpha=0.3)
        axes.legend()
    top.set(
        ylabel="Trip fuel averaged over the departures (kg)",
        title="Bypass ratio of the re-engined A320 on its stage-length mix",
    )
    bottom.set(xlabel="Bypass ratio", ylabel="TOC thrust / LEAP-1A26 TOC thrust")
    figure.savefig(path, dpi=FIGURE_DPI)


def sensitivity_mixes(reference_dir: Path) -> dict[str, MissionMix]:
    """Return the mix of each sensitivity case: range of the open group and ceiling coverage."""
    groups = load(reference_dir / REFERENCE_FILE).groups
    tails_nm = [range_m / M_PER_NM for range_m in groups.open_group_sensitivity_m]
    open_group_nm = load_mission_mix(reference_dir).missions[-1].range_m / M_PER_NM
    return {
        **{
            f"tail_{tail_nm:.0f}": load_mission_mix(reference_dir, tail_range_nm=tail_nm)
            for tail_nm in tails_nm
        },
        "ceiling_all_missions": load_mission_mix(reference_dir, ceiling_coverage_nm=open_group_nm),
        f"ceiling_up_to_{SHORT_COVERAGE_NM:.0f}": load_mission_mix(
            reference_dir, ceiling_coverage_nm=SHORT_COVERAGE_NM
        ),
    }


def main(argv: Sequence[str] | None = None) -> None:
    """Run the parts of the study asked for and write their outputs."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="Question 2 on the stage-length mix")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    parser.add_argument("--only", choices=("optimum", "bpr", "sensitivities", "all"), default="all")
    parser.add_argument("--n-starts", type=int, default=N_STARTS)
    arguments = parser.parse_args(argv)
    if arguments.n_starts < 1:
        parser.error("--n-starts must be at least 1")

    reference_dir = REPO_DIR / study["reference_dir"]
    calibration = REPO_DIR / study["calibration"]
    neo_calibration = REPO_DIR / study["neo_calibration"]
    commit = git_commit(REPO_DIR)  # before anything is written
    inputs = [*reference_dir.glob("*.yaml"), calibration, neo_calibration]
    provenance = {"commit": commit, "config_hash": config_hash(inputs, REPO_DIR)}
    knobs = load_knobs(calibration, neo_path=neo_calibration)
    mix = load_mission_mix(reference_dir)
    out = arguments.out
    out.mkdir(parents=True, exist_ok=True)

    if arguments.only in ("optimum", "bpr", "all"):
        # The BPR part alone needs only the step of the study and an optimum to draw: one start.
        n_starts = 1 if arguments.only == "bpr" else arguments.n_starts
        base = optimise_mix(knobs, mix, n_starts=n_starts, reference_dir=reference_dir)
        neo = neo_reference_mix(knobs, mix, base.fd_step, reference_dir)
    if arguments.only in ("optimum", "all"):
        sweep = clearance_sweep_mix(knobs, mix, base, reference_dir=reference_dir)
        checks: Sequence[EnvelopeCheck] = envelope_checks(sweep)
        failures = gate_g4_failures(base, checks)
        tree = optimum_tree(base, neo, sweep, failures, mix, knobs, reference_dir)
        _write_json(provenance | tree, out / outputs["optimum"])
        tree = {"points": sweep, "envelope_checks": checks}
        _write_json(provenance | tree, out / outputs["clearance_sweep"])
        print(f"Gate G4: not met ({', '.join(failures)})" if failures else "Gate G4: met")
    if arguments.only in ("bpr", "all"):
        rubber = bpr_sweep_mix(knobs, mix, base.fd_step, reference_dir=reference_dir)
        _write_json(provenance | {"rubber": rubber}, out / outputs["bpr_sweep"])
        leap_n = toc_thrust_n("leap_1a26", reference_dir)
        plot_bpr_trade(rubber, base.best, neo, leap_n, out / outputs["bpr_figure"])
    if arguments.only in ("sensitivities", "all"):
        cases = {
            name: optimise_mix(
                knobs, case, n_starts=arguments.n_starts, reference_dir=reference_dir
            ).best
            for name, case in sensitivity_mixes(reference_dir).items()
        }
        _write_json(provenance | cases, out / outputs["sensitivities"])


if __name__ == "__main__":
    main()
