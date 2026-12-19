"""Question 1 on the stage-length mix: the A320neo's fuel gain averaged over the departures.

Usage: ``python studies/q1_mission_mix/run.py [--out DIR]``. Knobs of stage 2 (#97). Contract:
``docs/knowledge/spec/2.11-question1.md``, *Stage-length mix (#106)*. Inputs and file names:
``study.yaml``.
"""

import argparse
import dataclasses
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml
from matplotlib.figure import Figure

from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft.model import ModelKnobs
from mdo.aircraft.question1 import WeightedGain, decomposition_gate_failures, weighted_gain
from mdo.common.provenance import config_hash, git_commit
from mdo.common.units import M_PER_NM

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
FIGURE_SIZE_IN = (9.0, 5.5)
FIGURE_DPI = 150
TERM_STYLES = {  # label and colour of each term of the split
    "tsfc": ("TSFC", "tab:blue"),
    "nacelle_drag": ("Nacelle drag", "tab:orange"),
    "propulsion_weight": ("Propulsion weight", "tab:green"),
    "nacelle_proportions": ("Nacelle proportions", "tab:gray"),
}


def mix_tree(gain: WeightedGain, knobs: ModelKnobs, jfk_den_total_points: float) -> dict[str, Any]:
    """Return the content of ``decomposition_mix.json``, provenance apart."""
    return {
        "knobs": dataclasses.asdict(knobs),
        "mix": dataclasses.asdict(gain.mix),
        "by_mission": [
            {
                "name": mission.name,
                "range_nm": mission.range_m / M_PER_NM,
                "weight": mission.weight,
                "total_points": split.total_points,
                "shapley_points": dict(split.shapley_points),
                "nacelle_proportions_points": split.nacelle_proportions_points,
                "trip_fuel_kg": {name: split.trip_fuel_kg[name] for name in ("ceo", "neo")},
            }
            for mission, split in zip(gain.mix.missions, gain.by_mission, strict=True)
        ],
        "trip_fuel_kg": dict(gain.trip_fuel_kg),
        "total_points": gain.total_points,
        "shapley_points": dict(gain.shapley_points),
        "nacelle_proportions_points": gain.nacelle_proportions_points,
        "closure_error_points": gain.closure_error_points,
        "jfk_den_total_points": jfk_den_total_points,
    }


def plot_mix(gain: WeightedGain, path: Path) -> None:
    """Stacked split of every mission and of the departure-weighted mean, with the totals."""
    splits = [*gain.by_mission, gain]
    labels = [
        f"{mission.range_m / M_PER_NM:,.0f} NM\n{100.0 * mission.weight:.0f} % of flights"
        for mission in gain.mix.missions
    ]
    positions = [*range(len(gain.by_mission)), len(gain.by_mission) + 0.5]
    figure = Figure(figsize=FIGURE_SIZE_IN, layout="constrained")
    axes = figure.subplots()
    above, below = [0.0] * len(splits), [0.0] * len(splits)  # ends of the stacks
    for term, (label, colour) in TERM_STYLES.items():
        values = [
            {**split.shapley_points, "nacelle_proportions": split.nacelle_proportions_points}[term]
            for split in splits
        ]
        starts = [
            up if value >= 0.0 else down
            for value, up, down in zip(values, above, below, strict=True)
        ]
        axes.bar(positions, values, width=0.7, bottom=starts, color=colour, label=label, zorder=2)
        above = [up + max(value, 0.0) for value, up in zip(values, above, strict=True)]
        below = [down + min(value, 0.0) for value, down in zip(values, below, strict=True)]
    totals = [split.total_points for split in splits]
    axes.plot(positions, totals, "D", color="black", label="Total neo / ceo", zorder=3)
    for x, total in zip(positions, totals, strict=True):
        axes.annotate(
            f"{total:+.2f}",
            (x, total),
            xytext=(0, 8),
            textcoords="offset points",
            ha="center",
            color="white",
            fontweight="bold",
            zorder=4,
        )
    axes.set_xticks(positions, [*labels, "Weighted\nby departures"])
    axes.axhline(0.0, color="black", linewidth=0.8)
    axes.grid(axis="y", alpha=0.3)
    axes.set(
        ylabel="Change of trip fuel (% of ceo trip fuel)",
        title="A320neo trip-fuel gain on the stage-length mix, same payload",
    )
    figure.legend(loc="outside lower center", ncols=len(TERM_STYLES) + 1)
    figure.savefig(path, dpi=FIGURE_DPI)


def main(argv: Sequence[str] | None = None) -> None:
    """Run the study and write its two files."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="Question 1: the neo's gain on a mission mix")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    out = parser.parse_args(argv).out

    reference_dir = REPO_DIR / study["reference_dir"]
    calibration = REPO_DIR / study["calibration"]
    neo_calibration = REPO_DIR / study["neo_calibration"]
    commit = git_commit(REPO_DIR)  # before anything is written
    inputs = [*reference_dir.glob("*.yaml"), calibration, neo_calibration]
    configuration = config_hash(inputs, REPO_DIR)
    knobs = load_knobs(calibration, neo_path=neo_calibration)
    jfk_den = json.loads((REPO_DIR / study["jfk_den_decomposition"]).read_text(encoding="utf-8"))

    gain = weighted_gain(load_mission_mix(reference_dir), knobs, reference_dir)
    tree = {
        "commit": commit,
        "config_hash": configuration,
        **mix_tree(gain, knobs, jfk_den["total_points"]),
    }
    out.mkdir(parents=True, exist_ok=True)
    with open(out / outputs["decomposition"], "w", encoding="utf-8", newline="\n") as stream:
        json.dump(tree, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")
    plot_mix(gain, out / outputs["decomposition_figure"])

    for mission, split in zip(gain.mix.missions, gain.by_mission, strict=True):
        print(
            f"{mission.name}: {split.total_points:+.4f} points; "
            f"Breguet sum error {split.breguet_sum_error_points:+.3f} log points"
        )
    # The Breguet split is reported per mission, not weighted and not gated: only the closure is.
    failures = decomposition_gate_failures(0.0, gain.closure_error_points)
    print(
        f"Weighted: {gain.total_points:+.4f} points; closure gate "
        f"{'not met' if failures else 'met'} ({gain.closure_error_points:+.1e} points)"
    )


if __name__ == "__main__":
    main()
