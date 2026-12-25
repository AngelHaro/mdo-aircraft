"""Numbers, tables and figures of the report, from the committed results. The model never runs.

Usage: ``python docs/report/scripts/make_artifacts.py [--out DIR]`` (default
``docs/report/generated/``). The quoted numbers are declared in ``docs/report/values.yaml``; one
whose result file does not exist is written as ``?``, the pending mark of ``main.tex``. The tables,
the figures and the 3D views need all their results: if one is missing, nothing is written.
"""

import argparse
import json
import math
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import yaml  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
REPORT = ROOT / "docs" / "report"
PENDING = "?"
WIDTH_IN = 6.3  # text width of the page
HALF_IN = 3.05  # a figure that shares the row with another
SHARED = "#C9C9C9"  # what two aircraft have in common
CEO, NEO, NEW, GREY = "#4C72B0", "#DD8452", "#2A9D6F", "#7A7A7A"  # one colour per aircraft
PURPLE, RED, SKY = "#8172B3", "#C44E52", "#3A9FBF"  # laws, methods and causes: not an aircraft
STYLE = {
    "font.size": 8.5,
    "axes.titlesize": 8.5,
    "legend.fontsize": 7.5,
    "axes.grid": True,
    "grid.alpha": 0.3,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "pdf.fonttype": 42,
    "figure.constrained_layout.use": True,
}


# ----------------------------------------------------------------------------- values
def read(path: str, root: Path) -> Any:
    """Return a committed JSON or YAML file; ``config/...`` or a path inside ``results/``."""
    file = root / path if path.startswith("config/") else root / "results" / path
    text = file.read_text(encoding="utf-8")
    return json.loads(text) if file.suffix == ".json" else yaml.safe_load(text)


def _lookup(tree: Any, key: Sequence[Any], skip: str | None) -> list[float]:
    """Return the numbers under ``key``; ``"*"`` runs over every entry but ``skip``."""
    if not key:
        return [float(tree)]
    head, rest = key[0], key[1:]
    if head == "*":
        return [x for name in tree if name != skip for x in _lookup(tree[name], rest, skip)]
    try:
        below = tree[head]
    except (IndexError, TypeError) as error:  # a shorter list, or a number where a level was
        raise KeyError(head) from error
    return _lookup(below, rest, skip)


def evaluate(entry: Mapping[str, Any], root: Path) -> str:
    """Return one formatted number of ``values.yaml``: ``((x - minus)/over + offset) scale``."""
    tree = read(entry["file"], root)
    key = entry["key"]
    keys = key if isinstance(key[0], list) else [key]
    numbers = [x for k in keys for x in _lookup(tree, k, entry.get("skip"))]
    reduce = entry.get("reduce")
    if reduce is None:
        (x,) = numbers
    elif reduce == "count":
        x = float(len(numbers))
    elif reduce == "count_above":
        x = float(sum(n > entry["limit"] for n in numbers))
    elif reduce == "count_below":
        x = float(sum(n < entry["limit"] for n in numbers))
    elif reduce == "max_abs":
        x = max(numbers, key=abs)
    else:
        x = {"max": max, "min": min}[reduce](numbers)
    if "minus" in entry:
        other = entry["minus"]
        x -= _lookup(read(other["file"], root), other["key"], None)[0]
    over = entry.get("over", 1.0)
    if isinstance(over, dict):
        over = _lookup(read(over["file"], root), over["key"], None)[0]
    x = (x / over + entry.get("offset", 0.0)) * entry.get("scale", 1.0)
    if entry.get("abs"):
        x = abs(x)
    return f"{x:.{entry['sci']}e}" if "sci" in entry else f"{x:.{entry['decimals']}f}"


def _declared(text: str) -> dict[str, dict[str, Any]]:
    """Return the entries of ``values.yaml``; ValueError names a repeated macro."""
    names = [key.value for key, _ in yaml.compose(text).value]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise ValueError(f"values.yaml declares twice: {', '.join(repeated)}")
    return yaml.safe_load(text)


def values(root: Path = ROOT) -> dict[str, str]:
    r"""Return every ``\Val`` macro of the report, name without ``Val`` to formatted number.

    ``root`` holds ``results/`` and ``config/``. KeyError names the macro whose result lacks a key.
    """
    numbers = {}
    for name, entry in _declared((REPORT / "values.yaml").read_text(encoding="utf-8")).items():
        try:
            numbers[name] = evaluate(entry, root)
        except FileNotFoundError:
            numbers[name] = PENDING
        except KeyError as error:
            raise KeyError(f"{name}: {entry['file']} has no key {error}") from error
    return numbers


# ----------------------------------------------------------------------------- tables
def _tabular(columns: str, header: str, rows: Sequence[str]) -> str:
    body = " \\\\\n".join(rows)
    return (
        f"\\begin{{tabular}}{{{columns}}}\n\\toprule\n{header} \\\\\n\\midrule\n{body} \\\\\n"
        "\\bottomrule\n\\end{tabular}\n"
    )


def _n(x: float, decimals: int) -> str:
    return f"\\num{{{x:.{decimals}f}}}"


def table_calibration(ceo: Any) -> str:
    """Knobs of the ceo in the order of the calibration, with their datum and residual."""
    knobs, residuals = ceo["knobs"], ceo["fit_residuals"]

    def worst(prefix: str) -> str:
        found = [100.0 * v for k, v in residuals.items() if k.startswith(prefix)]
        return _n(max(found, key=abs), 1)

    rows = [
        ("Drag divergence, $M^*$", "m_star", 3, "$\\MDD$ of the A320 \\cite{ciornei2005}", "0"),
        (
            "Parasite drag",
            "k_cd0",
            3,
            "Weight limits at FL390 and FL370 \\cite{airbus_gtg_perf}",
            worst("fcom_edge"),
        ),
        (
            "Installed consumption",
            "k_tsfc",
            3,
            "Three cruise fuel flows \\cite{airbus_gtg_perf}",
            worst("fcom_ff"),
        ),
        (
            "Fuel of short segments",
            "k_short_segments",
            3,
            "Payload--range, \\qty{78}{\\tonne} \\cite{airbus_ac}",
            worst("chart_ceo_78"),
        ),
        (
            "Take-off length, \\unit{\\metre\\cubed\\per\\newton}",
            "k_takeoff",
            3,
            "Take-off curve, sea level \\cite{airbus_ac}",
            worst("takeoff_sl"),
        ),
        (
            "Take-off safety speed ratio",
            "v2_factor",
            3,
            "Climb-limited part of the same curve",
            worst("second_segment"),
        ),
        (
            "Landing length, \\unit{\\metre\\cubed\\per\\newton}",
            "k_landing",
            3,
            "Landing curve, sea level \\cite{airbus_ac}",
            worst("landing_sl"),
        ),
    ]
    return _tabular(
        "@{}lrlr@{}",
        "Parameter & Value & Datum & Largest residual, \\unit{\\percent}",
        [f"{name} & {_n(knobs[key], d)} & {datum} & {r}" for name, key, d, datum, r in rows],
    )


def table_drag_laws(study: Any) -> str:
    """Questions 1 and 2 with each drag-divergence law (study x_drag_law)."""
    data = study["questions"]

    def worst(law: str, stage: str) -> str:
        errors = [v for k, v in data[law][stage]["chart_errors"].items() if "neo" in k]
        return _n(100.0 * max(errors, key=abs), 2)

    laws = ("torenbeek", "korn")
    rows = [
        "Question 1, first stage, worst range error, \\unit{\\percent} & "
        + " & ".join(worst(law, "stage1") for law in laws),
        "Question 1, second stage, worst range error, \\unit{\\percent} & "
        + " & ".join(worst(law, "stage2") for law in laws),
        "Fuel of the neo against the ceo, one route, \\unit{\\percent} & "
        + " & ".join(_n(data[law]["stage2"]["jfk_den_gain_percent"], 2) for law in laws),
        "Question 2, optimum bypass ratio & "
        + " & ".join(_n(data[law]["question2"]["bpr"], 2) for law in laws),
        "Question 2, weighted trip fuel, \\unit{\\kilogram} & "
        + " & ".join(_n(data[law]["question2"]["trip_fuel_kg"], 1) for law in laws),
    ]
    return _tabular("@{}lrr@{}", " & Torenbeek & Korn", rows)


def table_designs(tree: Any) -> str:
    """Engine only, remodelled, and remodelled with the thickness fixed."""
    points = [tree[k] for k in ("engine_only", "best", "fixed_thickness")]
    reference = points[0]["weighted_trip_fuel_kg"]
    lines = [
        ("Bypass ratio", "bpr", 1.0, 2),
        ("Thrust at top of climb, \\unit{\\kilo\\newton}", "thrust_toc_n", 1e-3, 2),
        ("Wing area, \\unit{\\metre\\squared}", "wing_area_m2", 1.0, 1),
        ("Aspect ratio", "aspect_ratio", 1.0, 2),
        ("Sweep, \\unit{\\degree}", "sweep_c4_rad", 180.0 / math.pi, 1),
        ("Mean thickness ratio, \\unit{\\percent}", "thickness_mean", 100.0, 1),
        ("Cruise Mach number", "mach_cruise", 1.0, 3),
        ("Cruise altitude, \\unit{\\metre}", "altitude_cruise_m", 1.0, 0),
    ]
    rows = [
        f"{label} & " + " & ".join(_n(p["design"][key] * scale, d) for p in points)
        for label, key, scale, d in lines
    ]
    span = " & ".join(_n(p["outputs"]["span_total_m"], 2) for p in points)
    rows.append(f"Span with sharklets, \\unit{{\\metre}} & {span}")
    fuel = " & ".join(_n(p["weighted_trip_fuel_kg"], 1) for p in points)
    rows.append(f"\\midrule Weighted trip fuel, \\unit{{\\kilogram}} & {fuel}")
    gains = [100.0 * (p["weighted_trip_fuel_kg"] / reference - 1.0) for p in points[1:]]
    rows.append("Gain, \\unit{\\percent} & reference & " + " & ".join(_n(g, 2) for g in gains))
    return _tabular("@{}lrrr@{}", " & Engine only & Remodelled & Remodelled, $t/c$ fixed", rows)


def table_openmdao(comparison: Any) -> str:
    """Relative differences of the optima, derivatives and multipliers."""
    problems = comparison["problems"]
    names = {"sellar": "Sellar", "open_mission": "Single mission", "question3": "Question 3"}
    rows = []
    for key, label in names.items():
        p = problems[key]
        numbers = [
            p["objective_difference"]["SLSQP"],
            p["objective_difference"]["COBYLA"],
            p["derivative_difference"],
            p["multiplier_difference"],
        ]
        rows.append(f"{label} & " + " & ".join(f"\\num{{{x:.1e}}}" for x in numbers))
    return _tabular(
        "@{}lrrrr@{}",
        "Problem & Optimum, SLSQP & Optimum, COBYLA & Derivatives & Multipliers",
        rows,
    )


def table_ranking(exploration: Any) -> str:
    """Standardised coefficients of the two samples, in order of size."""
    seeds = exploration["seeds"]
    a, b = (seeds[s]["regression"]["coefficients"] for s in ("0", "1"))
    labels = {
        "thrust_toc_n": "Thrust at top of climb",
        "aspect_ratio": "Aspect ratio",
        "wing_area_m2": "Wing area",
        "mach_cruise": "Cruise Mach number",
        "thickness_mean": "Mean thickness ratio",
        "sweep_c4_rad": "Sweep",
        "bpr": "Bypass ratio",
        "altitude_cruise_m": "Cruise altitude",
    }
    order = sorted(labels, key=lambda name: -abs(a[name]))
    rows = [f"{labels[k]} & {_n(a[k], 2)} & {_n(b[k], 2)}" for k in order]
    return _tabular("@{}lrr@{}", "Variable & First sample & Second sample", rows)


def table_margin_cases(margin: Any) -> str:
    """Gain of every case of the margin check, two cases per row."""
    cases = margin["cases"]
    cells = []
    for case in cases.values():
        s = case["settings"]
        kappa = "Torenbeek" if s["kappa"] is None else _n(s["kappa"], 4)
        cells.append(
            f"{kappa} & {_n(s['k_wing_weight'], 2)} & {_n(s['k_climb_thrust'], 3)} & "
            f"{_n(100 * case['gain'], 2)} & {_n(100 * case['gain_fixed_thickness'], 2)}"
        )
    half = math.ceil(len(cells) / 2)
    right = cells[half:] + [" & & & & "] * (2 * half - len(cells))
    head = "$\\kappa$ & Wing & Thrust & Gain, \\unit{\\percent} & $t/c$ fixed, \\unit{\\percent}"
    return _tabular(
        "@{}rrrrr@{\\hspace{2em}}rrrrr@{}",
        f"{head} & {head}",
        [f"{x} & {y}" for x, y in zip(cells[:half], right, strict=True)],
    )


STAGES = {
    "q1_validation/prediction.json": ", first stage",
    "q1_validation/prediction_stage2.json": ", second stage",
}


def table_provenance(*studies: Any) -> str:
    """Commit and configuration hash of the main file of each study."""
    rows = []
    for file, tree in zip(PROVENANCE, studies, strict=True):
        name = file.split("/")[0].replace("_", "\\_")
        code, data = tree["commit"][:7], tree["config_hash"][:7]
        rows.append(
            f"\\texttt{{{name}}}{STAGES.get(file, '')} & \\texttt{{{code}}} & \\texttt{{{data}}}"
        )
    return _tabular("@{}lll@{}", "Study & Code & Data", rows)


PROVENANCE = (  # main file of each study; both stages of question 1, whose input data differ
    "q1_validation/prediction.json",
    "q1_validation/prediction_stage2.json",
    "q1_mission_mix/decomposition_mix.json",
    "q2_bpr/optimum.json",
    "q2_mission_mix/optimum.json",
    "q3_mdf_idf/comparison.json",
    "q3_margin/margin.json",
    "q3_remodelled/optimum.json",
    "q3_pareto/front.json",
    "x_openmdao/comparison.json",
    "x_a321/cross_check.json",
    "x_drag_law/drag_law.json",
    "x_geometry/geometry.json",
    "x_openvsp/models.json",
)
TABLES = {  # file name: builder, and the files whose contents it takes, in order
    "tab_calibration": (table_calibration, ("config/calibration/ceo.yaml",)),
    "tab_drag_laws": (table_drag_laws, ("x_drag_law/drag_law.json",)),
    "tab_designs": (table_designs, ("q3_remodelled/optimum.json",)),
    "tab_openmdao": (table_openmdao, ("x_openmdao/comparison.json",)),
    "tab_ranking": (table_ranking, ("q3_remodelled/exploration.json",)),
    "tab_margin_cases": (table_margin_cases, ("q3_margin/margin.json",)),
    "tab_provenance": (table_provenance, PROVENANCE),
}


def tables(root: Path = ROOT) -> dict[str, str]:
    """Return every table of the report, file name without suffix to its ``tabular``."""
    return {
        name: build(*(read(file, root) for file in files))
        for name, (build, files) in TABLES.items()
    }


# ----------------------------------------------------------------------------- figures
def _figure(height_in: float, columns: int = 1, width_in: float = WIDTH_IN, **kwargs: Any):
    figure, axes = plt.subplots(1, columns, figsize=(width_in, height_in), **kwargs)
    return figure, axes


def fig_drag_laws(root: Path) -> Figure:
    """M_DD against sweep, and the errors of both laws on the 29 aircraft."""
    data = read("x_drag_law/drag_law.json", root)
    sweep = read("config/drag_law/ciornei_2005.yaml", root)["sweep_c4_deg"]
    for law in ("torenbeek", "korn"):  # joined by position: the same aircraft in the same order
        if len(data["fit"][law]["errors"]) != len(sweep):
            raise ValueError(
                f"{law}: {len(data['fit'][law]['errors'])} errors, {len(sweep)} sweeps"
            )
    figure, (left, right) = _figure(2.2, 2)
    for law, colour, label in (("torenbeek", RED, "Torenbeek"), ("korn", SKY, "Korn")):
        left.plot(data["trend"]["sweep_deg"], data["trend"][law], color=colour, label=label)
        right.plot(sweep, data["fit"][law]["errors"], "o", ms=3.5, color=colour, label=label)
    left.set(xlabel="Quarter-chord sweep (deg)", ylabel="Drag-divergence Mach")
    right.axhline(0.0, color="black", lw=0.8)
    right.set(xlabel="Quarter-chord sweep (deg)", ylabel="Mach error, law $-$ data")
    left.legend()
    return figure


def fig_coupling(root: Path) -> Figure:
    """Discipline calls of each architecture against the coupling strength of the pair."""
    pair = read("q3_mdf_idf/comparison.json", root)["pair"]
    figure, axes = _figure(2.7, width_in=4.2)
    for key, colour, label, mark in (
        ("mdf_gauss_seidel", PURPLE, "MDF, Gauss-Seidel", "o"),
        ("mdf_newton", RED, "MDF, Newton", "s"),
        ("idf", SKY, "IDF", "D"),
    ):
        calls = [pair[k][key]["median"]["calls"] for k in pair]
        axes.semilogy([float(k) for k in pair], calls, mark + "-", ms=4, color=colour, label=label)
    axes.set(xlabel="Coupling strength $k$", ylabel="Discipline calls")
    axes.legend()
    return figure


def fig_payload_range(root: Path) -> Figure:
    """Airbus payload-range charts and the ranges of the model, both stages."""
    ac = read("config/reference/a320_airbus_ac.yaml", root)["payload_range"]
    charts = (("ceo", "ceo_sharklet", 78, CEO), ("neo", "neo", 79, NEO))
    figure, both = _figure(2.3, 2, sharey=True)
    for axes, file in zip(both, ("prediction.json", "prediction_stage2.json"), strict=True):
        ranges = read(f"q1_validation/{file}", root)["chart_ranges_nm"]
        for variant, block, mtow_t, colour in charts:
            chart = ac[block][f"mtow_{mtow_t}000"]
            payload_t = [chart[p]["payload_t"] for p in "ABC"]
            pairs = [ranges[f"chart_{variant}_{mtow_t}_{p}"] for p in "ABC"]
            label = f"A320{variant}, {mtow_t} t"
            axes.plot([p[1] for p in pairs], payload_t, color=colour, label=f"{label}, Airbus")
            axes.plot([p[0] for p in pairs], payload_t, "o", ms=4.5, color=colour, label="Model")
        axes.set(xlabel="Range (NM)", ylim=(0, None))
    both[0].set(ylabel="Payload (t)", title="First stage: no neo datum")
    both[1].set(title="Second stage: LEAP consumption corrected")
    both[0].legend(loc="lower left", fontsize=6.5)
    return figure


def fig_gain_source(root: Path) -> Figure:
    """Stacked Shapley terms of the gain of the neo, per mission and for the mix."""
    data = read("q1_mission_mix/decomposition_mix.json", root)
    columns = [*data["by_mission"], data]
    labels = [f"{m['range_nm']:.0f}" for m in data["by_mission"]]
    figure, axes = _figure(2.75, width_in=HALF_IN)
    up = [0.0] * len(columns)
    terms = (
        ("tsfc", PURPLE, "Consumption"),
        ("nacelle_drag", RED, "Nacelle drag"),
        ("propulsion_weight", SKY, "Weight"),
        ("proportions", GREY, "Nacelle proportions"),
    )
    for key, colour, label in terms:
        heights = [
            c["nacelle_proportions_points"] if key == "proportions" else c["shapley_points"][key]
            for c in columns
        ]
        bottom = [0.0] * len(columns) if key == "tsfc" else up
        axes.bar(range(len(columns)), heights, 0.62, bottom=bottom, color=colour, label=label)
        if key != "tsfc":
            up = [a + b for a, b in zip(up, heights, strict=True)]
    totals = [c["total_points"] for c in columns]
    axes.plot(range(len(columns)), totals, "D", ms=4, color="black", label="Total")
    for x, y in enumerate(totals):
        axes.annotate(f"{y:.1f}", (x, y), xytext=(0, 5), textcoords="offset points", ha="center",
                      color="white", fontsize=6)  # fmt: skip
    axes.axhline(0.0, color="black", lw=0.8)
    axes.set_xticks(range(len(columns)), [*labels, "Mean"], fontsize=7)
    axes.set(xlabel="Distance (NM)", ylabel="Change of trip fuel (%)", ylim=(-21, 11))
    axes.grid(axis="x", visible=False)
    axes.legend(ncols=2, loc="upper center", fontsize=6.5, columnspacing=1.0)
    return figure


def fig_bpr(root: Path) -> Figure:
    """Fuel and thrust of the rubber engine against the bypass ratio, by sizing limit."""
    sweep = read("q2_mission_mix/bpr_sweep.json", root)["rubber"]
    optimum = read("q2_mission_mix/optimum.json", root)
    leap_n = optimum["neo_as_built"]["thrust_toc_n"]
    figure, (top, bottom) = plt.subplots(2, 1, figsize=(HALF_IN, 2.75), sharex=True)
    series = (
        (top, lambda p: p["trip_fuel_kg"], "Trip fuel (kg)"),
        (bottom, lambda p: p["thrust_toc_n"] / leap_n, "Thrust / LEAP-1A26"),
    )
    for axes, quantity, label in series:
        axes.plot([p["bpr"] for p in sweep], [quantity(p) for p in sweep], color=GREY, lw=0.8)
        for prefix, colour, name in (
            ("takeoff", PURPLE, "Sized by the take-off length"),
            ("thrust_ceiling", SKY, "Sized by the climb ceiling"),
        ):
            chosen = [p for p in sweep if p["active"][0].startswith(prefix)]
            axes.plot([p["bpr"] for p in chosen], [quantity(p) for p in chosen], "o", ms=4,
                      color=colour, label=name)  # fmt: skip
        best = optimum["best"]
        axes.plot(best["bpr"], quantity(best), "*", ms=10, color=RED, label="Optimum")
        axes.set(ylabel=label)
    bottom.set(xlabel="Bypass ratio")
    top.legend(fontsize=6.5)
    return figure


MAGNIFICATION = 5  # of the change of the wing, right panel of fig_planform


def fig_planform(root: Path) -> Figure:
    """Right wing of the neo and of the redesign: to scale and with the change magnified."""
    aircraft = read("x_geometry/geometry.json", root)["aircraft"]
    neo, new = (aircraft[name]["wing"] for name in ("neo", "remodelled"))
    figure, panels = _figure(2.9, 2, sharey=True)
    titles = ("To scale", f"Change magnified {MAGNIFICATION} times")
    for axes, factor, title in zip(panels, (1, MAGNIFICATION), titles, strict=True):
        moved = {
            key: [a + factor * (b - a) for a, b in zip(neo[key], new[key], strict=True)]
            for key in ("y_m", "leading_edge_x_m", "chord_m")
        }
        (lead, trail), (lead_new, trail_new) = (
            (wing["leading_edge_x_m"],
             [x + c for x, c in zip(wing["leading_edge_x_m"], wing["chord_m"], strict=True)])
            for wing in (neo, moved)
        )  # fmt: skip
        outlines = (
            ([*neo["y_m"], *reversed(neo["y_m"])], [*lead, *reversed(trail)]),
            ([*moved["y_m"], *reversed(moved["y_m"])], [*lead_new, *reversed(trail_new)]),
        )
        # Each wing in its colour; the common part, the second wing clipped by the first, on top.
        for (y, x), colour in zip(outlines, (NEO, NEW), strict=True):
            axes.fill(y, x, facecolor=colour, lw=0)
        (common,) = axes.fill(*outlines[1], facecolor=SHARED, lw=0)
        (clip,) = axes.fill(*outlines[0], facecolor="none", lw=0)
        common.set_clip_path(clip)
        for (y, x), colour, label in zip(
            outlines, (NEO, NEW), ("A320neo", "Remodelled"), strict=True
        ):
            axes.plot([*y, y[0]], [*x, x[0]], color=colour, lw=0.7, label=label)
        axes.axvline(neo["y_m"][1], color="black", ls=":", lw=0.8)
        axes.set(title=title, xlabel="Spanwise station (m)", aspect="equal", xlim=(0.0, 18.0))
    panels[0].set_ylabel("Station from the nose (m)")
    panels[0].invert_yaxis()
    handles = [
        Patch(facecolor=NEO, label="Only A320neo"),
        Patch(facecolor=NEW, label="Only remodelled A320"),
        Patch(facecolor=SHARED, label="Both"),
        Line2D([], [], color="black", ls=":", lw=0.8, label="Side of the fuselage"),
    ]
    figure.legend(handles=handles, loc="outside lower center", ncols=4, frameon=False)
    return figure


def fig_margin(root: Path) -> Figure:
    """Sorted gains of the margin check, with the thickness free and fixed."""
    cases = read("q3_margin/margin.json", root)["cases"]
    rows = sorted((c["gain"], c["gain_fixed_thickness"], n) for n, c in cases.items()
                  if n != "torenbeek")  # fmt: skip
    figure, axes = _figure(2.2, width_in=HALF_IN)
    x = range(1, len(rows) + 1)
    axes.plot(x, [100 * r[0] for r in rows], "o", ms=4, color=NEW, label="Thickness free")
    axes.plot(x, [100 * r[1] for r in rows], "o", ms=3, color=GREY, label="Thickness fixed")
    axes.axhline(-1.0, color="black", ls="--", lw=0.8)
    names = [r[2] for r in rows]
    for name, label, offset in (("nominal", "nominal", (0, -14)), (names[-1], "worst", (-4, 8))):
        i = names.index(name)
        axes.annotate(label, (i + 1, 100 * rows[i][0]), xytext=offset, ha="center",
                      textcoords="offset points", fontsize=7.5)  # fmt: skip
    axes.set(xlabel="Combination, sorted by gain", ylabel="Change of fuel (%)", ylim=(None, 0))
    axes.legend(loc="lower right")
    return figure


def fig_gain_split(root: Path) -> Figure:
    """Gain of each group of variables: first, Shapley and last."""
    split = read("q3_remodelled/gain_split.json", root)
    groups = ("planform", "thickness", "engine", "cruise")
    figure, axes = _figure(2.2, width_in=HALF_IN)
    for i, (key, colour, label) in enumerate(
        (("first", SKY, "Alone"), ("shapley", PURPLE, "Shapley"), ("last", RED, "Added last"))
    ):
        y = [g + 0.27 * (i - 1) for g in range(len(groups))]
        bars = axes.barh(y, [100 * split[key][g] for g in groups], 0.25, color=colour, label=label)
        axes.bar_label(bars, fmt="%.2f", fontsize=6.5, padding=2)
    axes.axvline(0.0, color="black", lw=0.8)
    axes.set_yticks(range(len(groups)), ["Planform", "Thickness", "Engine", "Cruise"])
    axes.set(xlabel="Change of fuel (%)", xlim=(-0.85, 0.0))
    axes.invert_yaxis()
    axes.grid(axis="y", visible=False)
    axes.legend(loc="lower left", fontsize=6.5)
    return figure


def fig_front(root: Path) -> Figure:
    """Fuel-time front, reference aircraft, NSGA-II and the neo."""
    data = read("q3_pareto/front.json", root)
    minutes = data["neo"]["mean_time_min"]
    figure, axes = _figure(2.5, width_in=HALF_IN)
    for key, colour, label in (
        ("reference", NEO, "Reference aircraft"),
        ("front", NEW, "Redesigned aircraft"),
    ):
        points = data[key]
        fuel = [p["point"]["weighted_trip_fuel_kg"] for p in points]
        time = [p["mean_time_min"] for p in points]
        axes.plot(time, fuel, "o-", ms=3.5, color=colour, label=label)
    people = read("q3_pareto/nsga2.json", root)["individuals"]
    axes.plot([p["time_factor"] * minutes for p in people],
              [p["weighted_trip_fuel_kg"] for p in people], "x", ms=3.5, color=GREY,
              label="NSGA-II, last generation")  # fmt: skip
    axes.plot(minutes, data["neo"]["weighted_trip_fuel_kg"], "*", ms=11, color=NEO, mec="black",
              mew=0.7, label="A320neo", zorder=3)  # fmt: skip
    axes.set(xlabel="Mean block time (min)", ylabel="Weighted trip fuel (kg)")
    axes.legend(fontsize=6.5)
    return figure


def fig_a321(root: Path) -> Figure:
    """Error of the ranges of the A321 against the Airbus charts, with both altitude rules."""
    data = read("x_a321/cross_check.json", root)
    names = list(data["points"])
    airbus = [data["points"][n]["airbus_range_nm"] for n in names]
    figure, axes = _figure(2.5, width_in=HALF_IN)
    for key, colour, face, label in (
        ("charts_fl350", GREY, "none", "At FL350"),
        ("charts", PURPLE, PURPLE, "With margin"),
    ):
        ranges = [data["baseline"][key][n]["range_nm"] for n in names]
        errors = [100.0 * (x / ref - 1.0) for x, ref in zip(ranges, airbus, strict=True)]
        axes.plot(errors, range(len(names)), "o", ms=4.5, color=colour, mfc=face, label=label)
    axes.axvline(0.0, color="black", lw=0.8)
    labels = []
    for name in names:
        variant, mtow_t, _ = name.split("_")
        payload_t = data["points"][name]["payload_kg"] / 1000.0
        labels.append(f"{variant}, {mtow_t} t, {payload_t:.1f} t")
    axes.set_yticks(range(len(names)), labels, fontsize=7)
    axes.set_ylim(len(names) + 1.6, -0.6)
    axes.set(xlabel="Error of the range (%)")
    axes.legend(loc="lower left", fontsize=6.5, ncols=2, columnspacing=0.8, handletextpad=0.2)
    return figure


def fig_clearance(root: Path) -> Figure:
    """Optimum bypass ratio and value of a centimetre against the minimum clearance."""
    points = read("q2_mission_mix/clearance_sweep.json", root)["points"]
    h = [p["h_min_m"] for p in points]
    cost = [p["sensitivities"].get("nacelle_clearance_m:lower", 0.0) / 100.0 for p in points]
    figure, (left, right) = _figure(2.4, 2, width_in=5.4)
    left.plot(h, [p["bpr"] for p in points], "o-", ms=3.5, color=PURPLE)
    right.plot(h, cost, "o-", ms=3.5, color=PURPLE)
    left.set(xlabel="Minimum clearance (m)", ylabel="Optimum bypass ratio")
    right.set(xlabel="Minimum clearance (m)", ylabel="Fuel per centimetre (kg)")
    return figure


def fig_cost_index(root: Path) -> Figure:
    """Cost index against Mach: model and Airbus."""
    airline = read("q3_pareto/front.json", root)["airline"]
    econ, model = airline["data"]["airbus_1998"]["econ_mach"], airline["mach_cost_index"]
    ci = econ["cost_index_kg_per_min"]
    figure, axes = _figure(2.7, width_in=4.2)
    light, middle, heavy = zip(*econ["mach"], strict=True)
    axes.fill_betweenx(ci, light, heavy, color=GREY, alpha=0.3, label="Airbus, 60 to 70 t")
    axes.plot(middle, ci, color=GREY, label="Airbus, 65 t")
    axes.plot(model["mach"], model["cost_index_kg_per_min"], "o-", ms=3.5, color=NEO,
              label="Model, reference aircraft")  # fmt: skip
    axes.set(xlabel="Cruise Mach number", ylabel="Cost index (kg/min)")
    axes.legend()
    return figure


FIGURES = {
    f.__name__: f
    for f in (
        fig_drag_laws,
        fig_coupling,
        fig_payload_range,
        fig_gain_source,
        fig_bpr,
        fig_planform,
        fig_margin,
        fig_gain_split,
        fig_front,
        fig_a321,
        fig_clearance,
        fig_cost_index,
    )
}


def figures(root: Path = ROOT) -> dict[str, Figure]:
    """Return every figure of the report, file name without suffix to figure."""
    drawn = {}
    with plt.rc_context(STYLE):
        for name, build in FIGURES.items():
            drawn[name] = build(root)
            plt.close(drawn[name])  # pyplot forgets it; the figure can still be saved
    return drawn


COPIES = {  # 3D view, drawn by its study
    "fig_aircraft.png": "x_openvsp/aircraft.png",
}


def main(argv: Sequence[str] | None = None) -> None:
    """Write ``values.tex``, the tables and the figures, and copy the 3D view."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPORT / "generated")
    out = parser.parse_args(argv).out
    try:  # everything is built before the first file is written
        numbers, drawn_tables, drawn = values(ROOT), tables(ROOT), figures(ROOT)
        pictures = {name: (ROOT / "results" / file).read_bytes() for name, file in COPIES.items()}
    except FileNotFoundError as error:
        sys.exit(f"nothing written, a result is missing: {error.filename}")
    out.mkdir(parents=True, exist_ok=True)
    head = "% generated by docs/report/scripts/make_artifacts.py from "

    lines = [f"\\newcommand{{\\Val{name}}}{{{x}}}" for name, x in sorted(numbers.items())]
    texts = {"values": head + "docs/report/values.yaml\n" + "\n".join(lines) + "\n"}
    for name, table in drawn_tables.items():
        paths = (f if f.startswith("config/") else f"results/{f}" for f in TABLES[name][1])
        texts[name] = f"{head}{', '.join(paths)}\n{table}"
    for name, text in texts.items():
        (out / f"{name}.tex").write_text(text, encoding="utf-8", newline="\n")
    with plt.rc_context(STYLE):  # the font type is read when the file is written
        for name, figure in drawn.items():
            figure.savefig(out / f"{name}.pdf", metadata={"CreationDate": None})
    for name, picture in pictures.items():
        (out / name).write_bytes(picture)
    pending = [name for name, x in numbers.items() if x == PENDING]
    print(f"{len(numbers)} values; pending: {', '.join(pending) or 'nothing'}")


if __name__ == "__main__":
    main()
