"""Question 2: optimum bypass ratio of the re-engined A320 and the value of nacelle clearance.

Usage: ``python studies/q2_bpr/run.py [--out DIR] [--only {optimum,bpr,sensitivities,all}]``.
Contract: ``docs/knowledge/spec/2.11-question2.md``. Inputs and file names: ``study.yaml``.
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
from mdo.aircraft.geometry import installation_from_reference
from mdo.aircraft.model import ModelKnobs
from mdo.aircraft.question1 import Mission, decomposition_mission
from mdo.aircraft.question2 import (
    CLEARANCE_LABEL,
    H_MIN_BASE_M,
    STAGE_LENGTHS_NM,
    EnvelopeCheck,
    NeoReference,
    Q2Point,
    Q2Run,
    bpr_sweep,
    clearance_sweep,
    envelope_checks,
    fixed_thrust_sweep,
    gate_g4_failures,
    neo_reference,
    optimise,
    takeoff_field_length_limit_m,
)
from mdo.common.data import load
from mdo.common.provenance import config_hash, git_commit
from mdo.common.units import M_PER_NM

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
CM_PER_M = 100.0
CLEARANCE_FIGURE_SIZE_IN = (8.0, 5.0)
BPR_FIGURE_SIZE_IN = (8.0, 8.0)
FIGURE_DPI = 150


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
    """Trip fuel per cm of clearance at the first limit of the sweep where it is active.

    In kg/cm and in % of the trip fuel per cm; null when no point of the sweep has it active.
    """
    active = [point for point in sweep if CLEARANCE_LABEL in point.sensitivities]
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
    checks: Sequence[EnvelopeCheck],
    knobs: ModelKnobs,
    reference_dir: Path,
) -> dict[str, Any]:
    """Return the content of ``optimum.json``, provenance apart."""
    failures = gate_g4_failures(base, checks)
    return {
        "knobs": knobs,
        "mission": decomposition_mission(reference_dir),
        "takeoff_field_length_limit_m": takeoff_field_length_limit_m(knobs, reference_dir),
        "h_min_m": base.h_min_m,
        "fd_step": base.fd_step,
        "starts": base.starts,
        "best": base.best,
        "neo_as_built": neo.as_built,
        "neo_required": neo.required,
        "gain_vs_neo_required_points": 100.0
        * (base.best.trip_fuel_kg / neo.required.trip_fuel_kg - 1.0),
        "clearance_at_best_m": base.best.outputs["nacelle_clearance_m"],
        **clearance_value(sweep),
        "gate_g4_failures": failures,
        "gate_g4_met": not failures,
    }


def plot_clearance_value(sweep: Sequence[Q2Point], path: Path) -> None:
    """Optimum bypass ratio and trip fuel per cm of clearance against the limit."""
    figure = Figure(figsize=CLEARANCE_FIGURE_SIZE_IN, layout="constrained")
    left = figure.subplots()
    right = left.twinx()
    h_min_m = [point.h_min_m for point in sweep]
    (bpr,) = left.plot(
        h_min_m, [point.bpr for point in sweep], "o-", color="tab:blue", label="Optimum BPR"
    )
    kg_per_cm = [point.sensitivities.get(CLEARANCE_LABEL, 0.0) / CM_PER_M for point in sweep]
    (value,) = right.plot(
        h_min_m, kg_per_cm, "s--", color="tab:orange", label="Trip fuel per cm of clearance"
    )
    left.set(
        xlabel="Minimum nacelle ground clearance (m)",
        ylabel="Optimum bypass ratio",
        title="What the nacelle clearance costs, JFK–DEN (1 608 NM)",
    )
    right.set_ylabel("Trip fuel per cm of clearance (kg/cm)")
    left.grid(alpha=0.3)
    left.legend(handles=[bpr, value], loc="center left")
    figure.savefig(path, dpi=FIGURE_DPI)


def _neo_clearance_m(reference_dir: Path) -> float:
    """Nacelle ground clearance of the A320neo at MRW (Airbus AC §2-3), m."""
    airbus_ac = load(reference_dir / "a320_airbus_ac.yaml")
    engines = load(reference_dir / "engines.yaml")
    installation = installation_from_reference(airbus_ac, engines, "leap_1a26")
    return installation.axis_height_m - engines.leap_1a26.nacelle.max_width_m / 2.0


def plot_bpr_trade(
    rubber: Sequence[Q2Point],
    fixed_thrust: Sequence[Q2Point],
    best: Q2Point,
    neo: NeoReference,
    neo_clearance_m: float,
    path: Path,
) -> None:
    """Trip fuel of both sweeps with the optimum and the neo; nacelle clearance of the rubber one.

    A point that did not converge is a gap in its line.
    """

    def fuel_kg(points: Sequence[Q2Point]) -> list[float]:
        return [point.trip_fuel_kg if point.converged else math.nan for point in points]

    figure = Figure(figsize=BPR_FIGURE_SIZE_IN, layout="constrained")
    top, bottom = figure.subplots(2, 1, sharex=True)
    bprs = [point.bpr for point in rubber]
    top.plot(bprs, fuel_kg(rubber), "o-", color="tab:blue", label="Engine sized by the limits")
    top.plot(
        [point.bpr for point in fixed_thrust],
        fuel_kg(fixed_thrust),
        "--",
        color="tab:gray",
        label="TOC thrust of the LEAP (limits ignored)",
    )
    for point, marker, colour, label in (
        (best, "*", "tab:red", f"Optimum, BPR {best.bpr:.2f}"),
        (neo.required, "D", "tab:green", "A320neo, thrust set by the limits"),
        (neo.as_built, "s", "tab:orange", "A320neo as built (misses the ceiling)"),
    ):
        size = 14 if marker == "*" else 7
        x, y = [point.bpr], [point.trip_fuel_kg]
        top.plot(x, y, marker, color=colour, markersize=size, linestyle="none", label=label)
    top.set(ylabel="Trip fuel (kg)", title="Bypass ratio of the re-engined A320, JFK–DEN")
    clearance_m = [
        point.outputs["nacelle_clearance_m"] if point.converged else math.nan for point in rubber
    ]
    bottom.plot(bprs, clearance_m, "o-", color="tab:blue", label="Engine sized by the limits")
    bottom.axhline(
        H_MIN_BASE_M, color="black", linestyle="--", label=f"Minimum {H_MIN_BASE_M:.3f} m (18 in)"
    )
    bottom.axhline(
        neo_clearance_m, color="tab:orange", linestyle=":", label=f"A320neo {neo_clearance_m:.3f} m"
    )
    bottom.set(xlabel="Bypass ratio", ylabel="Nacelle ground clearance (m)")
    for axes in (top, bottom):
        axes.grid(alpha=0.3)
        axes.legend()
    figure.savefig(path, dpi=FIGURE_DPI)


def sensitivities_tree(
    knobs: ModelKnobs, stage1_knobs: ModelKnobs, reference_dir: Path
) -> dict[str, Any]:
    """Return the content of ``sensitivities.json``, provenance apart: best point per case."""
    payload_kg = decomposition_mission(reference_dir).payload_kg
    return {
        "stage_lengths": {
            f"{length_nm:g}": optimise(
                knobs,
                mission=Mission(payload_kg=payload_kg, range_m=length_nm * M_PER_NM),
                reference_dir=reference_dir,
            ).best
            for length_nm in STAGE_LENGTHS_NM
        },
        "stage1": optimise(stage1_knobs, reference_dir=reference_dir).best,
    }


def main(argv: Sequence[str] | None = None) -> None:
    """Run the parts of the study asked for and write their outputs."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="Question 2: optimum bypass ratio of the A320neo")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    parser.add_argument("--only", choices=("optimum", "bpr", "sensitivities", "all"), default="all")
    arguments = parser.parse_args(argv)

    reference_dir = REPO_DIR / study["reference_dir"]
    calibration = REPO_DIR / study["calibration"]
    neo_calibration = REPO_DIR / study["neo_calibration"]
    commit = git_commit(REPO_DIR)  # before anything is written
    inputs = [*reference_dir.glob("*.yaml"), calibration, neo_calibration]
    provenance = {"commit": commit, "config_hash": config_hash(inputs, REPO_DIR)}
    knobs = load_knobs(calibration, neo_path=neo_calibration)
    out = arguments.out
    out.mkdir(parents=True, exist_ok=True)

    if arguments.only in ("optimum", "bpr", "all"):
        # The BPR part alone needs only the step of the study and an optimum to draw: one start.
        starts = {"n_starts": 1} if arguments.only == "bpr" else {}
        base = optimise(knobs, reference_dir=reference_dir, **starts)
        neo = neo_reference(knobs, base.fd_step, reference_dir=reference_dir)
    if arguments.only in ("optimum", "all"):
        sweep = clearance_sweep(knobs, base, reference_dir=reference_dir)
        checks = envelope_checks(sweep)
        tree = optimum_tree(base, neo, sweep, checks, knobs, reference_dir)
        _write_json(provenance | tree, out / outputs["optimum"])
        tree = {"points": sweep, "envelope_checks": checks}
        _write_json(provenance | tree, out / outputs["clearance_sweep"])
        plot_clearance_value(sweep, out / outputs["clearance_figure"])
        failures = gate_g4_failures(base, checks)
        print(f"Gate G4: not met ({', '.join(failures)})" if failures else "Gate G4: met")
    if arguments.only in ("bpr", "all"):
        rubber = bpr_sweep(knobs, base.fd_step, reference_dir=reference_dir)
        fixed_thrust = fixed_thrust_sweep(knobs, reference_dir=reference_dir)
        tree = {"rubber": rubber, "fixed_thrust": fixed_thrust}
        _write_json(provenance | tree, out / outputs["bpr_sweep"])
        neo_clearance_m = _neo_clearance_m(reference_dir)
        figure = out / outputs["bpr_figure"]
        plot_bpr_trade(rubber, fixed_thrust, base.best, neo, neo_clearance_m, figure)
    if arguments.only in ("sensitivities", "all"):
        tree = sensitivities_tree(knobs, load_knobs(calibration), reference_dir)
        _write_json(provenance | tree, out / outputs["sensitivities"])


if __name__ == "__main__":
    main()
