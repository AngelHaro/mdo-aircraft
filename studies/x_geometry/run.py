"""The A320ceo, A320neo and remodelled A320 to scale: planform, wing sections and nacelles.

Usage: ``python studies/x_geometry/run.py [--out DIR]``. Contract, hypotheses and results:
``docs/knowledge/spec/2.4-geometry.md`` (#142). Inputs and file names: ``study.yaml``.
"""

import argparse
import dataclasses
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.patches import Circle

from mdo.aircraft.balance import BalanceReference, HorizontalTail
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.geometry import (
    AirframeIdentity,
    Nacelle,
    calibrate_nacelle_length,
    installation_from_reference,
    nacelle,
    sweep_at_chord,
    trapezoid_mac_m,
)
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft.planform import (
    CrankedReference,
    CrankedWing,
    cranked_wing,
    section,
    section_thickness,
)
from mdo.aircraft.question2 import H_MIN_BASE_M
from mdo.aircraft.question3 import default_settings, neo_values
from mdo.common.data import load
from mdo.common.provenance import config_hash, git_commit

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
FIGURE_DPI = 150
COLOURS = {"ceo": "dimgray", "neo": "tab:blue", "remodelled": "tab:orange"}
NAMES = {"ceo": "A320ceo", "neo": "A320neo", "remodelled": "Remodelled A320"}
STATIONS = ("side", "kink", "tip")
MM_PER_M = 1000.0
# Schematic outline of a nacelle from above: fraction of the length, fraction of the half width.
NACELLE_OUTLINE = ((0.0, 0.80), (0.08, 0.93), (0.35, 1.0), (0.70, 0.90), (1.0, 0.55))
NACELLE_SPACING_M = 3.6  # between the axes of the front view


@dataclass(frozen=True)
class DrawnAircraft:
    """One aircraft of the drawings; lengths in m, thickness ratios as fractions."""

    wing: CrankedWing
    section_thickness: tuple[float, float, float]  # side, kink, tip
    nacelle: Nacelle  # fan, width and ground clearance; its length is the wetted-area cylinder's
    axis_height_m: float
    nacelle_length_m: float  # drawing value scaled with the fan
    inlet_x_m: float


@dataclass(frozen=True)
class Scene:
    """Everything the figures and ``geometry.json`` show."""

    aircraft: Mapping[str, DrawnAircraft]
    tail: HorizontalTail
    tail_quarter_chord_x_m: float  # from the nose
    drawing: Any  # loaded a320_drawing.yaml
    real_neo_fan_m: float


def build_scene(study: Mapping[str, Any]) -> Scene:
    """Return the three aircraft from the files named in ``study``."""
    reference_dir = REPO_DIR / study["reference_dir"]
    identity = load(reference_dir / "a320_identity.yaml")
    engines = load(reference_dir / "engines.yaml")
    airbus_ac = load(reference_dir / "a320_airbus_ac.yaml")
    drawing = load(REPO_DIR / study["drawing"])
    optimum = json.loads((REPO_DIR / study["optimum"]).read_text(encoding="utf-8"))["best"]
    design = optimum["design"]

    knobs = load_knobs(
        REPO_DIR / study["calibration"], neo_path=REPO_DIR / study["neo_calibration"]
    )
    settings = default_settings(knobs, reference_dir)
    neo = neo_values(knobs, load_mission_mix(reference_dir), settings, reference_dir)
    balance_file = REPO_DIR / study["balance"]
    balance = BalanceReference.from_reference(
        balance_file,
        reference_dir,
        neo_wing_weight_kg=float(neo["wing_weight_kg"]),
        neo_propulsion_weight_kg=float(neo["propulsion_weight_kg"]),
        neo_cl_max_landing=float(neo["cl_max_landing"]),
    )

    reference = CrankedReference.from_reference(identity, load(balance_file))
    w = identity.wing
    a320 = cranked_wing(w.area_m2, w.span_m, w.sweep_c4_rad, reference)
    area_m2 = design["wing_area_m2"]
    span_m = math.sqrt(area_m2 * design["aspect_ratio"])  # AR = b**2 / S
    remodelled = cranked_wing(area_m2, span_m, design["sweep_c4_rad"], reference)
    calibration = calibrate_nacelle_length(AirframeIdentity.from_reference(identity), engines)

    def aircraft(
        wing: CrankedWing, thickness_mean: float, engine: str, fan_m: float
    ) -> DrawnAircraft:
        installation = installation_from_reference(airbus_ac, engines, engine)
        is_ceo = engine == "cfm56_5b4"
        outline, stations = drawing.outline, drawing.stations
        length_m = outline.nacelle_length_ceo_m if is_ceo else outline.nacelle_length_neo_m
        return DrawnAircraft(
            wing=wing,
            section_thickness=section_thickness(thickness_mean, identity),
            nacelle=nacelle(fan_m, installation, calibration),
            axis_height_m=installation.axis_height_m,
            nacelle_length_m=length_m * fan_m / getattr(engines, engine).fan_diameter_m,
            inlet_x_m=stations.inlet_ceo_m if is_ceo else stations.inlet_neo_m,
        )

    a320_mean = w.thickness_mean_nd
    fan_ceo_m = engines.cfm56_5b4.fan_diameter_m
    fan_neo_m = float(neo["fan_diameter_m"])
    fan_remodelled_m = optimum["outputs"]["fan_diameter_m"]
    return Scene(
        aircraft={
            "ceo": aircraft(a320, a320_mean, "cfm56_5b4", fan_ceo_m),
            "neo": aircraft(a320, a320_mean, "leap_1a26", fan_neo_m),
            "remodelled": aircraft(
                remodelled, design["thickness_mean"], "leap_1a26", fan_remodelled_m
            ),
        },
        tail=balance.tail,
        tail_quarter_chord_x_m=reference.quarter_chord_x_m + balance.tail.arm_m,
        drawing=drawing,
        real_neo_fan_m=engines.leap_1a26.fan_diameter_m,
    )


def _station_values(aircraft: DrawnAircraft) -> dict[str, dict[str, float]]:
    """Leading and trailing edge, chord and thickness in m at the side, the kink and the tip."""
    wing = aircraft.wing
    return {
        station: {
            "leading_edge_m": edge_m,
            "trailing_edge_m": edge_m + chord_m,
            "chord_m": chord_m,
            "thickness_m": chord_m * ratio,
        }
        for station, edge_m, chord_m, ratio in zip(
            STATIONS,
            wing.leading_edge_x_m[1:],
            wing.chord_m[1:],
            aircraft.section_thickness,
            strict=True,
        )
    }


def differences(scene: Scene) -> dict[str, dict[str, float]]:
    """Return remodelled minus neo at each station, m."""
    new = _station_values(scene.aircraft["remodelled"])
    old = _station_values(scene.aircraft["neo"])
    return {
        station: {name: new[station][name] - old[station][name] for name in new[station]}
        for station in STATIONS
    }


def airbus_check(scene: Scene) -> dict[str, dict[str, float]]:
    """Return the drawn A320 wing against the dimensions printed on the Airbus figures, m."""
    wing, check = scene.aircraft["neo"].wing, scene.drawing.wing_check
    pairs = {
        "outer_chord": (wing.chord_at(check.outer_lateral_m), check.outer_chord_m),
        "outer_leading_edge": (
            wing.leading_edge_at(check.outer_lateral_m),
            check.outer_leading_edge_m,
        ),
        "tip_chord": (wing.chord_m[-1], check.tip_chord_m),
        "tip_leading_edge": (wing.leading_edge_x_m[-1], check.tip_leading_edge_m),
    }
    return {
        name: {"drawn_m": drawn, "printed_m": printed, "difference_m": drawn - printed}
        for name, (drawn, printed) in pairs.items()
    }


def geometry_tree(scene: Scene) -> dict[str, Any]:
    """Return the content of ``geometry.json``, provenance apart."""
    return {
        "aircraft": {
            name: {
                "wing": dataclasses.asdict(drawn.wing),
                "section_thickness": drawn.section_thickness,
                "fan_diameter_m": drawn.nacelle.fan_diameter_m,
                "nacelle_width_m": drawn.nacelle.diameter_m,
                "nacelle_axis_height_m": drawn.axis_height_m,
                "nacelle_clearance_m": drawn.nacelle.ground_clearance_m,
                "nacelle_length_m": drawn.nacelle_length_m,
                "inlet_x_m": drawn.inlet_x_m,
            }
            for name, drawn in scene.aircraft.items()
        },
        "differences": differences(scene),
        "airbus_check": airbus_check(scene),
        "real_neo_fan_m": scene.real_neo_fan_m,
    }


def _mirrored(y_m: Sequence[float], x_m: Sequence[float]) -> tuple[list[float], list[float]]:
    """Close a half outline, given from the front to the back, with its mirror image."""
    return [*y_m, *(-y for y in reversed(y_m))], [*x_m, *reversed(x_m)]


def _wing_outline(wing: CrankedWing) -> tuple[list[float], list[float]]:
    """Outline of both half wings: leading edge tip to tip, trailing edge back."""
    trailing_m = [x + c for x, c in zip(wing.leading_edge_x_m, wing.chord_m, strict=True)]
    left_y = [-y for y in reversed(wing.y_m)]
    left_edge, left_trailing = wing.leading_edge_x_m[::-1], trailing_m[::-1]
    y_m = [*left_y, *wing.y_m, *reversed(wing.y_m), *(-y for y in wing.y_m)]
    return y_m, [*left_edge, *wing.leading_edge_x_m, *left_trailing, *trailing_m]


def _tail_outline(scene: Scene) -> tuple[list[float], list[float]]:
    """Trapezoid of the horizontal tail, its MAC quarter chord at the balance station.

    ``c_r = 2 S/(b (1 + l))`` and ``y_MAC = b/6 (1 + 2 l)/(1 + l)`` (TUM equation list, 2.1).
    """
    tail = scene.tail
    taper = tail.taper_ratio
    span_m = math.sqrt(tail.area_m2 * tail.aspect_ratio)
    root_m = 2.0 * tail.area_m2 / (span_m * (1.0 + taper))
    mac_y_m = span_m / 6.0 * (1.0 + 2.0 * taper) / (1.0 + taper)
    tan_le = math.tan(sweep_at_chord(0.0, tail.sweep_c4_rad, tail.aspect_ratio, taper))
    mac_m = trapezoid_mac_m(tail.area_m2, span_m, taper)
    root_x_m = scene.tail_quarter_chord_x_m - mac_m / 4.0 - tan_le * mac_y_m
    tip_x_m = root_x_m + tan_le * span_m / 2.0
    tip_y_m = span_m / 2.0
    y_m = [-tip_y_m, 0.0, tip_y_m, tip_y_m, 0.0, -tip_y_m]
    tip_back_m = tip_x_m + taper * root_m
    return y_m, [tip_x_m, root_x_m, tip_x_m, tip_back_m, root_x_m + root_m, tip_back_m]


def _draw_nacelles(axes: Axes, scene: Scene, name: str, **style: Any) -> None:
    drawn = scene.aircraft[name]
    half_width_m = drawn.nacelle.diameter_m / 2.0
    y_m, x_m = _mirrored(
        [half * half_width_m for _, half in NACELLE_OUTLINE],
        [drawn.inlet_x_m + s * drawn.nacelle_length_m for s, _ in NACELLE_OUTLINE],
    )
    lateral_m = scene.drawing.stations.engine_lateral_m
    for side in (-1.0, 1.0):
        axes.fill([side * lateral_m + y for y in y_m], x_m, **style)


def _draw_wings(axes: Axes, scene: Scene) -> None:
    """A320 wing filled, remodelled wing as an outline."""
    blue, orange = COLOURS["neo"], COLOURS["remodelled"]
    axes.fill(
        *_wing_outline(scene.aircraft["neo"].wing),
        facecolor=(blue, 0.35),
        edgecolor=blue,
        linewidth=1.0,
        label="A320 wing (ceo and neo)",
        zorder=3,
    )
    axes.fill(
        *_wing_outline(scene.aircraft["remodelled"].wing),
        facecolor="none",
        edgecolor=orange,
        linewidth=1.4,
        label="Remodelled wing",
        zorder=4,
    )


def _top_view_axes(axes: Axes, title: str) -> None:
    axes.set_aspect("equal")
    axes.set(title=title, xlabel="Lateral position (m)", ylabel="Distance from the nose (m)")
    axes.grid(alpha=0.25)


def _dimension(
    axes: Axes, start: tuple[float, float], end: tuple[float, float], text: str, **label: Any
) -> None:
    """Draw a dimension: ticks at both ends joined by a line, and its text."""
    marker = "_" if start[0] == end[0] else "|"
    axes.plot(*zip(start, end, strict=True), color="black", marker=marker, linewidth=1.0, zorder=6)
    middle = ((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0)
    axes.annotate(text, middle, textcoords="offset points", fontsize=9, zorder=6, **label)


def _extension(axes: Axes, start: tuple[float, float], end: tuple[float, float]) -> None:
    axes.plot(*zip(start, end, strict=True), color="black", linewidth=0.6, linestyle=":", zorder=5)


def _draw_tip(axes: Axes, scene: Scene) -> None:
    """Detail of the tip: half span, leading and trailing edge."""
    old, new = scene.aircraft["neo"].wing, scene.aircraft["remodelled"].wing
    change = differences(scene)["tip"]
    old_y, new_y = old.y_m[-1], new.y_m[-1]
    column_y = max(old_y, new_y) + 0.15
    for name, back in (("leading_edge_m", False), ("trailing_edge_m", True)):
        ends = [w.leading_edge_x_m[-1] + (w.chord_m[-1] if back else 0.0) for w in (old, new)]
        for y, x in zip((old_y, new_y), ends, strict=True):
            _extension(axes, (y, x), (column_y, x))
        text = f"{MM_PER_M * change[name]:+.0f} mm"
        _dimension(axes, (column_y, ends[0]), (column_y, ends[1]), text, xytext=(8, 0), va="center")
    front_x = min(old.leading_edge_x_m[-1], new.leading_edge_x_m[-1]) - 0.25
    for y, wing in ((old_y, old), (new_y, new)):
        _extension(axes, (y, wing.leading_edge_x_m[-1]), (y, front_x))
    text = f"half span {MM_PER_M * (new_y - old_y):+.0f} mm"
    _dimension(axes, (old_y, front_x), (new_y, front_x), text, xytext=(0, 8), ha="center")
    axes.set(xlim=(old_y - 1.35, column_y + 0.75), ylim=(22.65, 19.95))


def _draw_side(axes: Axes, scene: Scene) -> None:
    """Detail of the leading edge at the side of the fuselage."""
    old, new = scene.aircraft["neo"].wing, scene.aircraft["remodelled"].wing
    side_m = old.y_m[1]
    ends = [wing.leading_edge_x_m[1] for wing in (old, new)]
    column_y = side_m - 0.35
    text = f"{MM_PER_M * differences(scene)['side']['leading_edge_m']:+.0f} mm"
    _dimension(
        axes,
        (column_y, ends[0]),
        (column_y, ends[1]),
        text,
        xytext=(-8, 0),
        ha="right",
        va="center",
    )
    axes.axvline(side_m, color="black", linewidth=0.8, linestyle="--", zorder=5)
    axes.annotate(
        "side of the fuselage",
        (side_m, 12.32),
        xytext=(5, 0),
        textcoords="offset points",
        fontsize=9,
        va="center",
    )
    axes.set(xlim=(side_m - 1.2, side_m + 1.4), ylim=(13.6, 12.2))


def planform_figure(scene: Scene) -> Figure:
    """Top view to scale: whole aircraft, tip, and leading edge at the side of the fuselage."""
    figure = Figure(figsize=(13.0, 8.5), layout="constrained")
    whole, tip, side = figure.subplot_mosaic(
        [["whole", "tip"], ["whole", "side"]], width_ratios=(1.75, 1.0), height_ratios=(1.3, 1.0)
    ).values()
    outline = scene.drawing.outline
    schematic = {"facecolor": "whitesmoke", "edgecolor": "darkgray", "linewidth": 0.9}
    whole.fill(*_tail_outline(scene), **schematic, zorder=1)
    whole.fill(
        *_mirrored(outline.fuselage_half_width_m, outline.fuselage_station_m),
        **schematic,
        label="Fuselage and tail (schematic)",
        zorder=1,
    )
    for name, line in (("ceo", ":"), ("neo", "-"), ("remodelled", "--")):
        style = {"facecolor": "none", "edgecolor": COLOURS[name], "linestyle": line}
        _draw_nacelles(whole, scene, name, **style, linewidth=1.1, zorder=2)
        whole.fill([], [], **style, label=f"Nacelles, {NAMES[name]} (schematic)")
    for axes, title in (
        (whole, "Planform to scale"),
        (tip, "Wing tip"),
        (side, "Leading edge at the fuselage"),
    ):
        _draw_wings(axes, scene)
        _top_view_axes(axes, title)
    whole.set(xlim=(-18.5, 18.5), ylim=(38.5, -1.0))
    _draw_tip(tip, scene)
    _draw_side(side, scene)
    handles, labels = whole.get_legend_handles_labels()
    figure.legend(handles, labels, loc="outside lower center", ncols=3)
    return figure


def sections_figure(scene: Scene) -> Figure:
    """Sections at the side, the kink and the tip at one scale, each at its longitudinal place."""
    figure = Figure(figsize=(10.0, 7.0), layout="constrained")
    rows = figure.subplots(3, 1, sharex=True, sharey=True)
    old, new = scene.aircraft["neo"], scene.aircraft["remodelled"]
    for i, (axes, station) in enumerate(zip(rows, STATIONS, strict=True)):
        origin_m = old.wing.leading_edge_x_m[i + 1]
        labels = []
        for name, drawn in (("neo", old), ("remodelled", new)):
            chord_m, ratio = drawn.wing.chord_m[i + 1], drawn.section_thickness[i]
            x_m, upper_m, lower_m = section(scene.drawing.airfoil, chord_m, ratio)
            x_m = x_m + drawn.wing.leading_edge_x_m[i + 1] - origin_m
            filled = name == "neo"
            axes.fill(
                [*x_m, *x_m[::-1]],
                [*upper_m, *lower_m[::-1]],
                facecolor=(COLOURS[name], 0.35) if filled else "none",
                edgecolor=COLOURS[name],
                linewidth=1.0 if filled else 1.4,
                label="A320 (ceo and neo)" if filled else NAMES[name],
            )
            labels.append(f"{MM_PER_M * chord_m * ratio:.0f} mm")
        axes.set_aspect("equal")
        axes.set(
            title=f"{station.capitalize()}, y = {old.wing.y_m[i + 1]:.3f} m"
            + ("" if station != "tip" else f" (remodelled {new.wing.y_m[-1]:.3f} m)"),
            ylabel="Height (m)",
            xlim=(-0.4, 7.6),
            ylim=(-0.65, 0.65),
        )
        axes.text(
            7.5,
            0.0,
            f"Maximum thickness\nA320 {labels[0]}\nremodelled {labels[1]}",
            ha="right",
            va="center",
            fontsize=9,
        )
        axes.grid(alpha=0.25)
    rows[-1].set_xlabel("Distance behind the A320 leading edge of the same station (m)")
    figure.suptitle(
        "Wing sections, NASA SC(2)-0612 scaled in thickness (the real ones are not public)"
    )
    figure.legend(*rows[0].get_legend_handles_labels(), loc="outside lower center", ncols=2)
    return figure


def nacelles_figure(scene: Scene) -> Figure:
    """Front view of one nacelle of each aircraft on the same ground line."""
    figure = Figure(figsize=(11.0, 4.8), layout="constrained")
    axes = figure.subplots()
    axes.set_aspect("equal")
    for i, (name, drawn) in enumerate(scene.aircraft.items()):
        centre = (i * NACELLE_SPACING_M, drawn.axis_height_m)
        fan_m, colour = drawn.nacelle.fan_diameter_m, COLOURS[name]
        axes.add_patch(
            Circle(
                centre, drawn.nacelle.diameter_m / 2.0, facecolor=(colour, 0.2), edgecolor=colour
            )
        )
        axes.add_patch(Circle(centre, fan_m / 2.0, facecolor="white", edgecolor=colour))
        text = f"{NAMES[name]}\nfan {fan_m:.3f} m\nnacelle {drawn.nacelle.diameter_m:.2f} m"
        if name == "neo":
            axes.add_patch(
                Circle(
                    centre,
                    scene.real_neo_fan_m / 2.0,
                    facecolor="none",
                    edgecolor="black",
                    linestyle="--",
                    label=f"Real LEAP-1A fan, {scene.real_neo_fan_m:.3f} m",
                )
            )
        axes.text(*centre, text, ha="center", va="center", fontsize=9)
        clearance_m = drawn.nacelle.ground_clearance_m
        text = f"{clearance_m:.3f} m"
        _dimension(
            axes, (centre[0], 0.0), (centre[0], clearance_m), text, xytext=(7, -8), ha="left"
        )
    axes.axhline(0.0, color="black", linewidth=2.0)
    axes.axhline(
        H_MIN_BASE_M,
        color="tab:red",
        linewidth=1.0,
        linestyle="--",
        label=f"Minimum clearance, {H_MIN_BASE_M:.3f} m",
    )
    axes.set(
        xlim=(-1.8, 2.0 * NACELLE_SPACING_M + 1.8),
        ylim=(-0.15, 3.3),
        ylabel="Height above the ground (m)",
        xlabel="Width (m); the spacing between aircraft is arbitrary",
        title="Nacelles from the front, at maximum ramp weight (circles of the nacelle width)",
    )
    figure.legend(*axes.get_legend_handles_labels(), loc="outside lower center", ncols=2)
    return figure


def main(argv: Sequence[str] | None = None) -> None:
    """Run the study and write its four files."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="Drawings of the A320ceo, A320neo and remodelled")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    out = parser.parse_args(argv).out

    commit = git_commit(REPO_DIR)  # before anything is written
    inputs = [
        *(REPO_DIR / study["reference_dir"]).glob("*.yaml"),
        *(REPO_DIR / study["question3_dir"]).glob("*.yaml"),
        *(REPO_DIR / study[name] for name in ("drawing", "calibration", "neo_calibration")),
        REPO_DIR / study["optimum"],
    ]
    scene = build_scene(study)
    tree = {"commit": commit, "config_hash": config_hash(inputs, REPO_DIR)} | geometry_tree(scene)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / outputs["geometry"], "w", encoding="utf-8", newline="\n") as stream:
        json.dump(tree, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")
    for name, draw in (
        ("planform", planform_figure),
        ("sections", sections_figure),
        ("nacelles", nacelles_figure),
    ):
        draw(scene).savefig(out / outputs[name], dpi=FIGURE_DPI)

    for name, row in tree["airbus_check"].items():
        print(f"A320 {name}: {row['drawn_m']:.4f} m, Airbus {row['printed_m']:.2f} m")
    for name, row in tree["aircraft"].items():
        print(
            f"{NAMES[name]}: fan {row['fan_diameter_m']:.4f} m, "
            f"clearance {row['nacelle_clearance_m']:.4f} m"
        )


if __name__ == "__main__":
    main()
