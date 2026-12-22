"""3D model of the A320ceo, A320neo and remodelled A320: OpenVSP and STEP files, and two figures.

Usage: ``python studies/x_openvsp/run.py [--openvsp DIR] [--out DIR]``. Needs OpenVSP 3.57.1, in the
folder of ``--openvsp`` or of the variable ``OPENVSP_DIR``; without it, exit code 2, and
1 if a build fails. Contract,
hypotheses and results: ``docs/knowledge/spec/2.4-geometry.md`` (#143). Inputs: ``study.yaml``.
"""

import argparse
import json
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy
import yaml
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.patches import Patch

from mdo.aircraft.model3d import Part, aircraft_parts, magnified
from mdo.aircraft.openvsp_export import Model, OpenVSPError, build_model, load_openvsp
from mdo.aircraft.render3d import FRONT, TOP, View, extent, oblique, overlay, shade
from mdo.common.data import load
from mdo.common.provenance import config_hash, git_commit

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
EXIT_NO_OPENVSP = 2
NAMES = {"ceo": "A320ceo", "neo": "A320neo", "remodelled": "Remodelled A320"}
FIGURE_WIDTH_IN = 7.2
FIGURE_DPI = 300
OVERSAMPLING = 2  # pixels drawn per pixel of the figure: smooth edges
# Frame of the change of the wing in the top view: the right wing, m (y; minus x).
WING_FRAME_M = (0.0, 19.2, -24.8, -10.4)


def input_files(study: Mapping[str, Any]) -> list[Path]:
    """Files whose content enters ``config_hash``."""
    folders = [REPO_DIR / folder for folder in study["hashed_folders"]]
    return [
        *(path for folder in folders for path in folder.glob("*.yaml")),
        REPO_DIR / study["design_data"],
        REPO_DIR / study["geometry"],
    ]


def load_parts(study: Mapping[str, Any]) -> dict[str, dict[str, Part]]:
    """Parts of the three aircraft and of the magnified change, from the files of ``study``."""
    aircraft = json.loads((REPO_DIR / study["geometry"]).read_text(encoding="utf-8"))["aircraft"]
    factor = study["magnification"]
    cases = {name: aircraft[name] for name in NAMES}
    cases[f"magnified_{factor}"] = magnified(aircraft["neo"], aircraft["remodelled"], factor)
    shapes, drawing = load(REPO_DIR / study["shapes"]), load(REPO_DIR / study["drawing"])
    tail = load(REPO_DIR / study["design_data"]).jenkinson.horizontal_tail
    tip_x_m = load(REPO_DIR / study["balance"]).tail_position.tip_trailing_edge_to_nose_m
    return {
        name: aircraft_parts(values, shapes, drawing, tail, tip_x_m)
        for name, values in cases.items()
    }


def build_models(
    vsp: Any, parts: Mapping[str, Mapping[str, Part]], airfoil: Any, raw: Path
) -> dict[str, Model]:
    """Build every case; only the three aircraft leave files in ``raw``.

    The magnified wing is no aircraft: its files go to a temporary folder, so that nobody opens its
    STEP by mistake.
    """
    models = {}
    with tempfile.TemporaryDirectory() as temporary:
        for name, case in parts.items():
            folder = raw if name in NAMES else Path(temporary)
            models[name] = build_model(vsp, case, airfoil, folder, name)
    return models


def models_tree(models: Mapping[str, Model]) -> dict[str, Any]:
    """Return ``aircraft`` of ``models.json``."""
    return {
        name: {
            "boxes_m": model.boxes_m,
            "wing_area_m2": model.wing_area_m2,
            "wing_span_m": model.wing_span_m,
            "triangles": {part: len(mesh) for part, mesh in model.meshes.items()},
        }
        for name, model in models.items()
    }


def _whole(model: Model) -> numpy.ndarray:
    return numpy.concatenate(list(model.meshes.values()))


def _show(axes: Axes, rgb: numpy.ndarray, frame_m: tuple[float, float, float, float]) -> None:
    axes.imshow(rgb, extent=frame_m, interpolation="antialiased", aspect="equal")


def _panel_px(share: float) -> int:
    """Columns of an image that takes a share of the width of the figure."""
    return round(share * FIGURE_WIDTH_IN * FIGURE_DPI * OVERSAMPLING)


def aircraft_figure(models: Mapping[str, Model], view: View) -> Figure:
    """Three aircraft in columns at one scale, in the oblique view and from ahead."""
    meshes = {name: _whole(models[name]) for name in NAMES}
    # One width for every panel, so that all of them have the same scale.
    frames = [extent(list(meshes.values()), v) for v in (view, FRONT)]
    half_m = max(right - left for left, right, _, _ in frames) / 2.0
    frames = [
        ((left + right) / 2.0 - half_m, (left + right) / 2.0 + half_m, bottom, top)
        for left, right, bottom, top in frames
    ]
    heights = [top - bottom for _, _, bottom, top in frames]
    panel_in = FIGURE_WIDTH_IN / len(NAMES)
    figure = Figure(
        figsize=(FIGURE_WIDTH_IN, panel_in * sum(heights) / (2.0 * half_m) + 0.45),
        layout="constrained",
    )
    rows = figure.subplots(2, len(NAMES), height_ratios=heights)
    for row, (axes_row, v, frame_m) in enumerate(zip(rows, (view, FRONT), frames, strict=True)):
        for axes, (name, mesh) in zip(axes_row, meshes.items(), strict=True):
            image = shade(mesh, v, frame_m, _panel_px(1.0 / len(NAMES)))
            grey = numpy.where(numpy.isnan(image), 1.0, image)
            _show(axes, numpy.repeat(grey[..., None], 3, axis=2), frame_m)
            axes.set_axis_off()
            if row == 0:
                axes.set_title(NAMES[name], fontsize=9)
    return figure


def wing_change_figure(models: Mapping[str, Model], magnified_name: str, factor: float) -> Figure:
    """Right wing from above, neo against remodelled: to scale and with the change magnified."""
    figure = Figure(figsize=(FIGURE_WIDTH_IN, 3.6), layout="constrained")
    panels = figure.subplots(1, 2, sharey=True)
    width_px = _panel_px(0.5)
    neo = shade(_whole(models["neo"]), TOP, WING_FRAME_M, width_px)
    for axes, name, title in (
        (panels[0], "remodelled", "To scale"),
        (panels[1], magnified_name, f"Change magnified {factor:g} times"),
    ):
        image = overlay(neo, shade(_whole(models[name]), TOP, WING_FRAME_M, width_px))
        _show(axes, image, WING_FRAME_M)
        axes.set_title(title, fontsize=9)
        axes.set_xlabel("Lateral position (m)", fontsize=8)
        axes.tick_params(labelsize=8)
        axes.yaxis.set_major_formatter(lambda value, _: f"{-value:g}")
    panels[0].set_ylabel("Distance from the nose (m)", fontsize=8)
    one = numpy.array([[1.0, numpy.nan, 1.0]])
    colours = overlay(one, numpy.array([[numpy.nan, 1.0, 1.0]]))[0]
    labels = ("Only A320neo", "Only remodelled A320", "Both")
    handles = [Patch(facecolor=c, label=t) for c, t in zip(colours, labels, strict=True)]
    figure.legend(handles=handles, loc="outside lower center", ncols=3, fontsize=8, frameon=False)
    return figure


def main(argv: Sequence[str] | None = None) -> None:
    """Build the models and write ``models.json``, the two figures and the raw files."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="3D model of the three aircraft in OpenVSP")
    parser.add_argument("--openvsp", type=Path, help="folder with vsp.exe (default: OPENVSP_DIR)")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    arguments = parser.parse_args(argv)
    try:
        vsp = load_openvsp(arguments.openvsp)
    except OpenVSPError as error:
        print(error, file=sys.stderr)
        raise SystemExit(EXIT_NO_OPENVSP) from error

    commit = git_commit(REPO_DIR)  # before anything is written
    out = arguments.out
    airfoil = load(REPO_DIR / study["drawing"]).airfoil
    try:
        models = build_models(vsp, load_parts(study), airfoil, (out / outputs["raw"]).resolve())
    except OpenVSPError as error:
        raise SystemExit(f"OpenVSP failed: {error}") from error  # to stderr, exit code 1
    tree = {
        "commit": commit,
        "config_hash": config_hash(input_files(study), REPO_DIR),
        "openvsp_version": vsp.GetVSPVersion(),
        "aircraft": models_tree(models),
    }
    with open(out / outputs["models"], "w", encoding="utf-8", newline="\n") as stream:
        json.dump(tree, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")
    factor = study["magnification"]
    view = oblique(study["views"]["azimuth_deg"], study["views"]["elevation_deg"])
    for name, figure in (
        ("aircraft", aircraft_figure(models, view)),
        ("wing_change", wing_change_figure(models, f"magnified_{factor}", factor)),
    ):
        figure.savefig(out / outputs[name], dpi=FIGURE_DPI)

    print(tree["openvsp_version"])
    for name, row in tree["aircraft"].items():
        print(f"{name}: wing {row['wing_area_m2']:.4f} m2, span {row['wing_span_m']:.3f} m")


if __name__ == "__main__":
    main()
