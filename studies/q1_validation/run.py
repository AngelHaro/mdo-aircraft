"""Question 1: the A320neo predicted from the calibrated A320ceo, and its fuel gain by source.

Usage: ``python studies/q1_validation/run.py [--out DIR] [--only {prediction,decomposition,all}]
[--stage {1,2,both}]``. Stage 1 is the pure prediction (knobs of ``ceo.yaml``); stage 2 adds the
LEAP knob of ``neo.yaml`` fitted on the Lido flight plans (#97) and writes ``*_stage2`` files.
Contract: ``docs/knowledge/spec/2.11-question1.md``. Inputs and file names: ``study.yaml``.
"""

import argparse
import dataclasses
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml
from matplotlib.axes import Axes
from matplotlib.figure import Figure

from mdo.aircraft.calibration import chart_weights, load_knobs
from mdo.aircraft.question1 import (
    GainDecomposition,
    NeoPrediction,
    decompose_gain,
    decomposition_gate_failures,
    predict_neo,
)
from mdo.common.provenance import config_hash, git_commit
from mdo.common.units import KG_PER_T, M_PER_NM

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
FIGURE_CHARTS = (("ceo", 78.0, "tab:blue"), ("neo", 79.0, "tab:orange"))
FIGURE_SIZE_IN = (8.0, 5.0)
DECOMPOSITION_FIGURE_SIZE_IN = (12.0, 5.0)
FIGURE_DPI = 150
TERM_LABELS = {
    "tsfc": "TSFC",
    "nacelle_drag": "Nacelle\ndrag",
    "propulsion_weight": "Propulsion\nweight",
    "lift_to_drag": "L/D",
    "weight": "Landing\nweight",
}


def prediction_tree(prediction: NeoPrediction, commit: str, configuration: str) -> dict[str, Any]:
    """Return the content of ``prediction.json``."""
    return {
        "commit": commit,
        "config_hash": configuration,
        "knobs": dataclasses.asdict(prediction.knobs),
        "chart_residuals": dict(prediction.chart_residuals),
        "chart_ranges_nm": dict(prediction.chart_ranges_nm),
        "k_app_nm": {name: k_m / M_PER_NM for name, k_m in prediction.k_app_m.items()},
        "k_ratio_error_points": prediction.k_ratio_error_points,
        "oew_model_kg": prediction.oew_model_kg,
        "oew_implied_kg": dict(prediction.oew_implied_kg),
        "lido": dict(prediction.lido),
        "checks": dict(prediction.checks),
        "gate_g3_failures": list(prediction.gate_g3_failures),
        "gate_g3_met": not prediction.gate_g3_failures,
    }


def plot_payload_range(prediction: NeoPrediction, reference_dir: Path, path: Path) -> None:
    """Airbus A-B-C polylines and the model ranges at the same payloads and weights."""
    figure = Figure(figsize=FIGURE_SIZE_IN, layout="constrained")
    axes = figure.subplots()
    for variant, mtow_t, colour in FIGURE_CHARTS:
        payload_kg = chart_weights(variant, mtow_t, reference_dir).payload_kg
        payload_t = [kg / KG_PER_T for kg in payload_kg.values()]
        ranges_nm = [
            prediction.chart_ranges_nm[f"chart_{variant}_{mtow_t:g}_{point}"]
            for point in payload_kg
        ]
        label = f"A320{variant}, MTOW {mtow_t:g} t"
        airbus_nm = [airbus for _, airbus in ranges_nm]
        axes.plot(airbus_nm, payload_t, "--", color=colour, label=f"{label}: Airbus")
        model_nm = [model for model, _ in ranges_nm]
        axes.plot(model_nm, payload_t, "o", color=colour, label=f"{label}: model")
        for point, x_nm, y_t in zip(payload_kg, airbus_nm, payload_t, strict=True):
            axes.annotate(
                point, (x_nm, y_t), color=colour, xytext=(6, 6), textcoords="offset points"
            )
    axes.set(
        xlabel="Range (NM)",
        ylabel="Payload (t)",
        title="Payload–range at the Airbus chart weights",
        ylim=(0.0, None),
    )
    axes.grid(alpha=0.3)
    axes.legend()
    figure.savefig(path, dpi=FIGURE_DPI)


def decomposition_tree(
    decomposition: GainDecomposition, commit: str, configuration: str
) -> dict[str, Any]:
    """Return the content of ``decomposition.json``: every field, plus the provenance."""
    return {
        "commit": commit,
        "config_hash": configuration,
        "mission": dataclasses.asdict(decomposition.mission),
        "trip_fuel_kg": dict(decomposition.trip_fuel_kg),
        "total_points": decomposition.total_points,
        "shapley_points": dict(decomposition.shapley_points),
        "one_at_a_time_points": dict(decomposition.one_at_a_time_points),
        "nacelle_proportions_points": decomposition.nacelle_proportions_points,
        "breguet_points": dict(decomposition.breguet_points),
        "breguet_sum_error_points": decomposition.breguet_sum_error_points,
        "total_log_points": decomposition.total_log_points,
        "states": {variant: dict(state) for variant, state in decomposition.states.items()},
        "totals_by_route_points": dict(decomposition.totals_by_route_points),
    }


def _term_bars(axes: Axes, terms: dict[str, float], total: float, total_label: str) -> None:
    """One bar per term, and the total apart, each with its value."""
    positions = [*range(len(terms)), len(terms) + 0.5]
    colours = [*["tab:blue"] * len(terms), "tab:gray"]
    bars = axes.bar(positions, [*terms.values(), total], width=0.7, color=colours, zorder=2)
    axes.bar_label(bars, fmt="%+.2f", padding=8)
    axes.set_xticks(positions, [*terms, total_label])
    axes.axhline(0.0, color="black", linewidth=0.8)
    axes.margins(y=0.15)
    axes.grid(axis="y", alpha=0.3)


def plot_decomposition(decomposition: GainDecomposition, path: Path) -> None:
    """Shapley split with the one-at-a-time values, and the Breguet log split beside it."""
    figure = Figure(figsize=DECOMPOSITION_FIGURE_SIZE_IN, layout="constrained")
    exact, breguet = figure.subplots(1, 2)
    terms = {TERM_LABELS[name]: value for name, value in decomposition.shapley_points.items()}
    terms["Nacelle\nproportions"] = decomposition.nacelle_proportions_points
    _term_bars(exact, terms, decomposition.total_points, "Total\nneo / ceo")
    alone = [decomposition.one_at_a_time_points[name] for name in decomposition.shapley_points]
    exact.plot(range(len(alone)), alone, "D", color="tab:orange", label="One at a time, on the ceo")
    exact.set(
        ylabel="Change of trip fuel (% of ceo trip fuel)",
        title="Factors swapped in the model (bars: mean over the 6 orders)",
    )
    exact.legend(loc="lower center")
    terms = {TERM_LABELS[name]: value for name, value in decomposition.breguet_points.items()}
    _term_bars(breguet, terms, decomposition.total_log_points, "Total\nneo / ceo")
    breguet.set(ylabel="log points (100 Δln)", title="Breguet log split, linearised at the ceo")
    figure.suptitle("A320neo trip-fuel gain, JFK–DEN (1 608 NM), same payload")
    figure.savefig(path, dpi=FIGURE_DPI)


def _write_json(tree: dict[str, Any], path: Path) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(tree, stream, indent=2, sort_keys=True)
        stream.write("\n")


def _verdict(failures: Sequence[str]) -> str:
    return f"not met ({', '.join(failures)})" if failures else "met"


def main(argv: Sequence[str] | None = None) -> None:
    """Run the parts of the study asked for and write their outputs."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(
        description="Question 1: neo prediction from the ceo, and decomposition of its gain"
    )
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    parser.add_argument("--only", choices=("prediction", "decomposition", "all"), default="all")
    parser.add_argument("--stage", choices=("1", "2", "both"), default="both")
    arguments = parser.parse_args(argv)

    reference_dir = REPO_DIR / study["reference_dir"]
    calibration = REPO_DIR / study["calibration"]
    neo_calibration = REPO_DIR / study["neo_calibration"]
    commit = git_commit(REPO_DIR)  # before anything is written
    out = arguments.out
    stages = ("1", "2") if arguments.stage == "both" else (arguments.stage,)

    for stage in stages:
        suffix, label = ("", "") if stage == "1" else ("_stage2", " (stage 2)")
        inputs = [*reference_dir.glob("*.yaml"), calibration]
        if stage == "1":
            knobs = load_knobs(calibration)
        else:
            knobs = load_knobs(calibration, neo_path=neo_calibration)
            inputs.append(neo_calibration)
        configuration = config_hash(inputs, REPO_DIR)

        if arguments.only in ("prediction", "all"):
            prediction = predict_neo(knobs, reference_dir)
            out.mkdir(parents=True, exist_ok=True)
            tree = prediction_tree(prediction, commit, configuration)
            _write_json(tree, out / outputs[f"prediction{suffix}"])
            plot_payload_range(prediction, reference_dir, out / outputs[f"payload_range{suffix}"])
            print(f"Gate G3{label}, prediction half: {_verdict(prediction.gate_g3_failures)}")
        if arguments.only in ("decomposition", "all"):
            decomposition = decompose_gain(knobs, reference_dir)
            out.mkdir(parents=True, exist_ok=True)
            tree = decomposition_tree(decomposition, commit, configuration)
            _write_json(tree, out / outputs[f"decomposition{suffix}"])
            plot_decomposition(decomposition, out / outputs[f"decomposition_figure{suffix}"])
            split = sum(decomposition.shapley_points.values())
            closure = split + decomposition.nacelle_proportions_points - decomposition.total_points
            error = decomposition.breguet_sum_error_points
            failures = decomposition_gate_failures(error, closure)
            print(
                f"Decomposition gate{label}: {_verdict(failures)}; "
                f"Breguet sum error {error:+.3f} points"
            )


if __name__ == "__main__":
    main()
