"""Question 2: optimum bypass ratio of the re-engined A320 and the value of nacelle clearance.

Usage: ``python studies/q2_bpr/run.py [--out DIR] [--only {optimum}]``.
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
from mdo.aircraft.model import ModelKnobs
from mdo.aircraft.question1 import decomposition_mission
from mdo.aircraft.question2 import (
    CLEARANCE_LABEL,
    EnvelopeCheck,
    Q2Point,
    Q2Run,
    clearance_sweep,
    envelope_checks,
    gate_g4_failures,
    neo_reference,
    optimise,
    takeoff_field_length_limit_m,
)
from mdo.common.provenance import config_hash, git_commit

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
CM_PER_M = 100.0
CLEARANCE_FIGURE_SIZE_IN = (8.0, 5.0)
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
    sweep: Sequence[Q2Point],
    checks: Sequence[EnvelopeCheck],
    knobs: ModelKnobs,
    reference_dir: Path,
) -> dict[str, Any]:
    """Return the content of ``optimum.json``, provenance apart."""
    neo = neo_reference(knobs, base.fd_step, reference_dir=reference_dir)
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


def main(argv: Sequence[str] | None = None) -> None:
    """Run the parts of the study asked for and write their outputs."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="Question 2: optimum bypass ratio of the A320neo")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    parser.add_argument("--only", choices=("optimum",), default="optimum")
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

    base = optimise(knobs, reference_dir=reference_dir)
    sweep = clearance_sweep(knobs, base, reference_dir=reference_dir)
    checks = envelope_checks(sweep)
    tree = optimum_tree(base, sweep, checks, knobs, reference_dir)
    _write_json(provenance | tree, out / outputs["optimum"])
    tree = {"points": sweep, "envelope_checks": checks}
    _write_json(provenance | tree, out / outputs["clearance_sweep"])
    plot_clearance_value(sweep, out / outputs["clearance_figure"])
    failures = gate_g4_failures(base, checks)
    print(f"Gate G4: not met ({', '.join(failures)})" if failures else "Gate G4: met")


if __name__ == "__main__":
    main()
