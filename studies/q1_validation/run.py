"""Question 1: the A320neo predicted from the calibrated A320ceo, compared with Airbus.

Usage: ``python studies/q1_validation/run.py [--out DIR] [--only {prediction,decomposition,all}]``.
Contract: ``docs/knowledge/spec/2.11-question1.md``. Inputs and file names: ``study.yaml``.
"""

import argparse
import dataclasses
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml
from matplotlib.figure import Figure

from mdo.aircraft.calibration import chart_weights, load_knobs
from mdo.aircraft.question1 import NeoPrediction, predict_neo
from mdo.common.provenance import config_hash, git_commit
from mdo.common.units import KG_PER_T, M_PER_NM

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
FIGURE_CHARTS = (("ceo", 78.0, "tab:blue"), ("neo", 79.0, "tab:orange"))
FIGURE_SIZE_IN = (8.0, 5.0)
FIGURE_DPI = 150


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


def main(argv: Sequence[str] | None = None) -> None:
    """Run the parts of the study asked for and write their outputs."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="Question 1: neo prediction from the ceo")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    parser.add_argument("--only", choices=("prediction", "decomposition", "all"), default="all")
    arguments = parser.parse_args(argv)
    if arguments.only != "prediction":
        raise NotImplementedError("--only decomposition belongs to #33; use --only prediction")

    reference_dir = REPO_DIR / study["reference_dir"]
    calibration = REPO_DIR / study["calibration"]
    commit = git_commit(REPO_DIR)  # before anything is written
    configuration = config_hash([*reference_dir.glob("*.yaml"), calibration], REPO_DIR)
    prediction = predict_neo(load_knobs(calibration), reference_dir)

    arguments.out.mkdir(parents=True, exist_ok=True)
    tree = prediction_tree(prediction, commit, configuration)
    with open(arguments.out / outputs["prediction"], "w", encoding="utf-8", newline="\n") as stream:
        json.dump(tree, stream, indent=2, sort_keys=True)
        stream.write("\n")
    plot_payload_range(prediction, reference_dir, arguments.out / outputs["payload_range"])
    failures = ", ".join(prediction.gate_g3_failures)
    print(f"Gate G3, prediction half: {f'not met ({failures})' if failures else 'met'}")


if __name__ == "__main__":
    main()
