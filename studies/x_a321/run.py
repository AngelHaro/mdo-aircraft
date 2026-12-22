"""A321ceo and A321neo predicted with the calibration of the A320, nothing retuned.

Usage: ``python studies/x_a321/run.py [--out DIR]``. Contract, results and limits:
``docs/knowledge/spec/2.11-a321.md`` (#46). Inputs and file names: ``study.yaml``.
"""

import argparse
import dataclasses
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml
from matplotlib.figure import Figure

from mdo.aircraft.a321 import (
    ChartPoint,
    CrossCheck,
    PointResult,
    RouteResult,
    chart_points,
    cross_check,
)
from mdo.aircraft.calibration import load_knobs, sharklet_ratio
from mdo.common.data import load
from mdo.common.provenance import config_hash, git_commit
from mdo.common.units import KG_PER_T, M_PER_FL, M_PER_NM

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
FIGURE_SIZE_IN = (12.0, 5.5)
FIGURE_DPI = 150
CHART_STYLES = {"89": ("tab:blue", "o"), "93.5": ("tab:orange", "s")}  # MTOW (t): colour, marker


def _flight_level(altitude_m: float) -> int:
    return round(altitude_m / M_PER_FL)


def _point_tree(result: PointResult) -> dict[str, Any]:
    tree = dataclasses.asdict(result)
    tree["flight_level_fl"] = _flight_level(tree.pop("altitude_m"))
    tree["range_nm"] = tree.pop("range_m") / M_PER_NM
    return tree


def _route_tree(result: RouteResult) -> dict[str, Any]:
    tree = dataclasses.asdict(result)
    tree["flight_level_fl"] = _flight_level(tree.pop("altitude_m"))
    return tree


def check_tree(check: CrossCheck) -> dict[str, Any]:
    """Return the fields of one cross-check, ranges in NM and altitudes as flight levels."""
    return {
        "wing_area_m2": check.wing_area_m2,
        "charts": {name: _point_tree(result) for name, result in check.charts.items()},
        "charts_fl350": {name: _point_tree(result) for name, result in check.charts_fl350.items()},
        "rms_error": check.rms_error,
        "rms_error_fl350": check.rms_error_fl350,
        "lido": {
            variant: {route: _route_tree(result) for route, result in routes.items()}
            for variant, routes in check.lido.items()
        },
        "lido_ratio_error": dict(check.lido_ratio_error),
        "lido_difference_error": {
            variant: dict(errors) for variant, errors in check.lido_difference_error.items()
        },
    }


def points_tree(points: Sequence[ChartPoint]) -> dict[str, Any]:
    """Return the weights and the Airbus range of every chart point."""
    return {
        point.name: {
            "tow_kg": point.tow_kg,
            "zfw_kg": point.zfw_kg,
            "payload_kg": point.payload_kg,
            "airbus_range_nm": point.range_m / M_PER_NM,
        }
        for point in points
    }


def _plot_model(
    axes: Any,
    points: Sequence[ChartPoint],
    results: Mapping[str, PointResult],
    style: Mapping[str, Any],
    label_offset_pt: tuple[float, float],
    label_colour: str,
) -> None:
    """Model points at the payload of the chart, each with its error in %."""
    for point in points:
        x, y = results[point.name].range_m / M_PER_NM, point.payload_kg / KG_PER_T
        axes.plot(x, y, linestyle="none", **style)
        axes.annotate(
            f"{100.0 * results[point.name].error:+.1f}",
            (x, y),
            xytext=label_offset_pt,
            textcoords="offset points",
            ha="center",
            va="center",
            fontsize=8,
            color=label_colour,
        )


def plot_payload_range(points: Sequence[ChartPoint], check: CrossCheck, path: Path) -> None:
    """One panel per variant: Airbus points, model points by the altitude rule and at FL350."""
    figure = Figure(figsize=FIGURE_SIZE_IN, layout="constrained")
    for axes, variant in zip(figure.subplots(1, 2, sharey=True), ("ceo", "neo"), strict=True):
        for mtow_t, (colour, marker) in CHART_STYLES.items():
            chart = [p for p in points if p.name.startswith(f"{variant}_{mtow_t}_")]
            axes.plot(
                [p.range_m / M_PER_NM for p in chart],
                [p.payload_kg / KG_PER_T for p in chart],
                color="black",
                linestyle="none",
                marker={"o": "+", "s": "x"}[marker],
                markersize=9,
                label=f"Airbus, MTOW {mtow_t} t",
                zorder=4,
            )
            solid = {"marker": marker, "color": colour, "markersize": 7, "zorder": 3}
            hollow = {**solid, "markerfacecolor": "none", "markersize": 10, "zorder": 2}
            _plot_model(axes, chart, check.charts, solid, (0, 13), colour)
            # Where the rule keeps FL350 both points are the same: one label is enough.
            lower = [p for p in chart if check.charts[p.name] != check.charts_fl350[p.name]]
            _plot_model(axes, lower, check.charts_fl350, hollow, (7, -14), "dimgray")
            axes.plot([], [], linestyle="none", label=f"Model, MTOW {mtow_t} t", **solid)
            axes.plot([], [], linestyle="none", label=f"Model at FL350, {mtow_t} t", **hollow)
        axes.set(xlabel="Range (NM)", title=f"A321{variant}")
        axes.margins(x=0.10, y=0.10)
        axes.grid(alpha=0.3)
    figure.axes[0].set_ylabel("Payload (t)")
    figure.suptitle("A321 predicted with the A320 calibration; labels: range error in %")
    handles, labels = figure.axes[0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="outside lower center", ncols=3)
    figure.savefig(path, dpi=FIGURE_DPI)


def print_check(title: str, check: CrossCheck) -> None:
    """Print one line per chart point and per route."""
    print(f"{title}, {check.wing_area_m2:g} m2")
    for name, result in check.charts.items():
        print(
            f"  {name}: FL{_flight_level(result.altitude_m)} {result.range_m / M_PER_NM:.1f} NM, "
            f"error {100.0 * result.error:+.2f} % "
            f"(FL350 {100.0 * check.charts_fl350[name].error:+.2f} %)"
        )
    print(f"  RMS {100.0 * check.rms_error:.2f} % (FL350 {100.0 * check.rms_error_fl350:.2f} %)")
    for route, error in check.lido_ratio_error.items():
        fuel = ", ".join(
            f"{variant} {routes[route].trip_fuel_kg:.0f} kg"
            for variant, routes in check.lido.items()
        )
        print(f"  {route}: {fuel}; neo/ceo ratio error {100.0 * error:+.2f} %")


def main(argv: Sequence[str] | None = None) -> None:
    """Run the study and write its two files."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="A321 cross-check with the A320 calibration")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    out = parser.parse_args(argv).out

    reference_dir = REPO_DIR / study["reference_dir"]
    calibration = REPO_DIR / study["calibration"]
    neo_calibration = REPO_DIR / study["neo_calibration"]
    a321_data = REPO_DIR / study["a321_data"]
    commit = git_commit(REPO_DIR)  # before anything is written
    inputs = [*reference_dir.glob("*.yaml"), calibration, neo_calibration, a321_data]
    configuration = config_hash(inputs, REPO_DIR)
    knobs = load_knobs(calibration, neo_path=neo_calibration)
    data = load(a321_data)

    points = chart_points(data)
    baseline = cross_check(data, knobs, data.wing_area.baseline.area_m2, reference_dir)
    extended = cross_check(data, knobs, data.wing_area.extended.area_m2, reference_dir)
    tree = {
        "commit": commit,
        "config_hash": configuration,
        "knobs": dataclasses.asdict(knobs),
        "sharklet_ratio": sharklet_ratio(reference_dir),
        "points": points_tree(points),
        "baseline": check_tree(baseline),
        "extended_wing": check_tree(extended),
    }
    out.mkdir(parents=True, exist_ok=True)
    with open(out / outputs["cross_check"], "w", encoding="utf-8", newline="\n") as stream:
        json.dump(tree, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")
    plot_payload_range(points, baseline, out / outputs["payload_range"])

    print_check("Baseline wing", baseline)
    print_check("Extended wing", extended)


if __name__ == "__main__":
    main()
