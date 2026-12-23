"""Numbers and figures of the theory guide (``docs/theory/theory.tex``).

Usage: ``python docs/theory/scripts/make_artifacts.py [--out DIR]`` (default
``docs/theory/generated/``), a few seconds. Results come from the committed files in ``results/``
and ``config/``. Two examples run the model: one multidisciplinary analysis of the A320neo and the
finite-difference step study of its trip fuel, both on the 1500 NM mission of ``q3_mdf_idf``.
"""

import argparse
import json
import math
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import yaml  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

from mdo.aircraft.aero.drag import drag_divergence_mach, korn_drag_divergence_mach  # noqa: E402
from mdo.aircraft.calibration import load_knobs  # noqa: E402
from mdo.aircraft.mission_set import load_mission_mix  # noqa: E402
from mdo.aircraft.question3 import default_settings  # noqa: E402
from mdo.aircraft.question3_architectures import (  # noqa: E402
    coupled_pair_problem,
    open_mission_problem,
)
from mdo.core.drivers import MDF, DriverOptions, fd_step_study  # noqa: E402
from mdo.core.mda import GaussSeidel  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
THEORY = ROOT / "docs" / "theory"
REFERENCE = ROOT / "config" / "reference"
G0 = 9.80665  # m/s^2
FUEL_HEATING_VALUE = 43.0e6  # J/kg, kerosene, rounded: only for the overall efficiency
NM = 1852.0  # m
WIDTH_IN = 6.3  # text width of the page
BLUE, ORANGE, GREEN, GREY = "#4C72B0", "#DD8452", "#2A9D6F", "#7A7A7A"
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


def read(path: str) -> Any:
    """Return a committed file: ``config/...`` (YAML) or a path inside ``results/`` (JSON)."""
    file = ROOT / path if path.startswith("config/") else ROOT / "results" / path
    text = file.read_text(encoding="utf-8")
    return json.loads(text) if file.suffix == ".json" else yaml.safe_load(text)


def _comma(axes: Axes, x: int | None = None, y: int | None = None) -> None:
    """Decimal comma on the axes, with a fixed number of decimals."""
    for axis, decimals in ((axes.xaxis, x), (axes.yaxis, y)):
        if decimals is not None:
            axis.set_major_formatter(
                FuncFormatter(lambda v, _, d=decimals: f"{v:.{d}f}".replace(".", ","))
            )


# ------------------------------------------------------------------------ model examples
def loop_history() -> tuple[tuple[float, ...], dict[float, tuple[float, ...]]]:
    """Residual of Gauss-Seidel per iteration: the A320neo and the analytical pair."""
    problem = _mission()
    start = {variable.name: variable.initial for variable in problem.design_variables}
    aircraft = GaussSeidel(problem, tol=1e-12, max_iter=100).solve(start).residual_history
    pairs = {
        k: GaussSeidel(coupled_pair_problem(k), tol=1e-12, max_iter=2000)
        .solve({"x": 1.0})
        .residual_history
        for k in (0.5, 0.9)
    }
    return aircraft, pairs


def _mission() -> Any:
    calibration = ROOT / "config" / "calibration"
    knobs = load_knobs(calibration / "ceo.yaml", neo_path=calibration / "neo.yaml")
    settings = default_settings(knobs, REFERENCE)
    return open_mission_problem(knobs, load_mission_mix(REFERENCE), settings, REFERENCE)


def step_errors() -> tuple[np.ndarray, np.ndarray, tuple[float, float], float]:
    """Error of d(trip fuel)/d(t/c) against the step, its plateau and the step chosen.

    The reference is the central difference with a step of 1e-4 of the range.
    """
    problem = _mission()
    start = {variable.name: variable.initial for variable in problem.design_variables}
    column = [variable.name for variable in problem.design_variables].index("thickness_mean")
    mda = GaussSeidel(problem, tol=1e-8, max_iter=100)
    study = fd_step_study(MDF(problem, mda, DriverOptions()), start)
    central = MDF(problem, mda, DriverOptions(fd_scheme="central"))
    exact = fd_step_study(central, start, steps=(1e-4,)).derivatives[0, 0, column]
    errors = np.abs(study.derivatives[:, 0, column] / exact - 1.0)
    if study.plateau is None:
        raise RuntimeError("no plateau in the step study: the text of the guide would be wrong")
    return np.array(study.steps), errors, study.plateau, study.chosen


# ------------------------------------------------------------------------------- values
def values() -> dict[str, str]:
    r"""Return every ``\Val`` macro of the guide, name to number."""
    out: dict[str, str] = {}

    def put(name: str, number: float, decimals: int) -> None:
        text = f"{number:.{decimals}f}"
        out[name] = text.lstrip("-") if float(text) == 0.0 else text

    # Question 1: states of the two aircraft on JFK-DEN and the split of the gain
    split = read("q1_validation/decomposition_stage2.json")
    for tag, state in (("Ceo", split["states"]["ceo"]), ("Neo", split["states"]["neo"])):
        tsfc, ld = state["tsfc_cruise_kg_ns"], state["lift_to_drag"]
        speed = state["range_parameter_m"] * G0 * tsfc / ld
        put(f"Tsfc{tag}", 1e6 * tsfc, 2)
        put(f"Ld{tag}", ld, 2)
        put(f"K{tag}", state["range_parameter_m"] / 1e3, 0)
        put(f"Tow{tag}", state["takeoff_weight_kg"] / 1e3, 2)
        put(f"Lw{tag}", state["landing_weight_kg"] / 1e3, 2)
        put(f"Oew{tag}", state["oew_kg"] / 1e3, 2)
        put(f"Cl{tag}", state["cl_cruise"], 3)
        put(f"Eta{tag}", 100 * speed / (tsfc * FUEL_HEATING_VALUE), 1)
        put(f"Fuel{tag}", split["trip_fuel_kg"][tag.lower()], 0)
    ceo = split["states"]["ceo"]
    distance = split["mission"]["range_m"]
    put("Speed", speed, 1)
    put("RouteNm", distance / NM, 0)
    put("RouteKm", distance / 1e3, 0)
    put("ExpCeo", math.exp(-distance / ceo["range_parameter_m"]), 4)
    put(
        "ShortCeo",
        ceo["landing_weight_kg"]
        / ceo["takeoff_weight_kg"]
        * math.exp(distance / ceo["range_parameter_m"]),
        4,
    )
    put("RouteGain", split["total_points"], 1)
    put("LogTsfc", split["breguet_points"]["tsfc"], 1)
    put("LogLd", split["breguet_points"]["lift_to_drag"], 1)
    put("LogWeight", split["breguet_points"]["weight"], 1)
    put("LogTotal", split["total_log_points"], 1)
    mix = read("q1_mission_mix/decomposition_mix.json")
    put("MixGainAbs", abs(mix["total_points"]), 1)
    put("MixTsfc", mix["shapley_points"]["tsfc"], 1)
    put("MixNacelle", mix["shapley_points"]["nacelle_drag"], 1)
    put("MixWeight", mix["shapley_points"]["propulsion_weight"], 1)
    put("MixProportions", mix["nacelle_proportions_points"], 1)
    long = mix["by_mission"][4]
    share = long["weight"] * long["trip_fuel_kg"]["ceo"] / mix["trip_fuel_kg"]["ceo"]
    put("LongShare", 100 * share, 0)
    put("LongDepartures", 100 * long["weight"], 0)

    # Calibration
    knobs = read("config/calibration/ceo.yaml")
    put("KnobMStar", knobs["knobs"]["m_star"], 3)
    put("KnobDrag", knobs["knobs"]["k_cd0"], 3)
    put("KnobTsfc", knobs["knobs"]["k_tsfc"], 3)
    put("KnobShort", knobs["knobs"]["k_short_segments"], 3)
    put("Condition", knobs["sensitivity"]["condition_number"], 0)
    put("HoldA", 100 * knobs["validation"]["chart_ceo_73.5_A"], 2)
    put("HoldB", 100 * knobs["validation"]["chart_ceo_73.5_B"], 2)
    put("KnobLeap", read("config/calibration/neo.yaml")["knobs"]["k_tsfc_leap"], 3)
    for tag, file in (("One", "prediction"), ("Two", "prediction_stage2")):
        errors = read(f"q1_validation/{file}.json")["chart_residuals"]
        neo = [value for key, value in errors.items() if "chart_neo" in key]
        put(f"Stage{tag}Worst", 100 * max(neo, key=abs), 1)

    # Loop and derivatives
    aircraft, _ = loop_history()
    factor = (aircraft[5] / aircraft[1]) ** 0.25
    put("LoopFactor", factor, 3)
    put("LoopK", math.sqrt(factor), 2)
    comparison = read("q3_mdf_idf/comparison.json")
    put("LoopIterations", comparison["mda_iterations_at_neo"]["gauss_seidel"], 0)
    put("LoopNewton", comparison["mda_iterations_at_neo"]["newton"], 0)
    put("CallsMdf", comparison["aircraft"]["mdf_gauss_seidel"]["median"]["calls"], 0)
    put("CallsIdf", comparison["aircraft"]["idf"]["median"]["calls"], 0)
    pair = comparison["pair"]["0.9"]
    put("PairMdf", pair["mdf_gauss_seidel"]["median"]["calls"], 0)
    put("PairIdf", pair["idf"]["median"]["calls"], 0)

    # Question 2
    q2 = read("q2_mission_mix/optimum.json")
    best = q2["best"]
    put("QTwoBpr", best["bpr"], 2)
    put("QTwoFuel", best["trip_fuel_kg"], 1)
    put("QTwoThrust", best["thrust_toc_n"] / 1e3, 2)
    put("QTwoClearance", q2["clearance_at_best_m"], 3)

    # Question 3
    q3 = read("q3_remodelled/optimum.json")
    for tag, point in (("Ref", q3["engine_only"]), ("Best", q3["best"])):
        design = point["design"]
        put(f"{tag}Bpr", design["bpr"], 2)
        put(f"{tag}Area", design["wing_area_m2"], 1)
        put(f"{tag}Sweep", math.degrees(design["sweep_c4_rad"]), 1)
        put(f"{tag}Thickness", 100 * design["thickness_mean"], 1)
        put(f"{tag}Mach", design["mach_cruise"], 3)
        put(f"{tag}Altitude", design["altitude_cruise_m"], 0)
        put(f"{tag}Span", point["outputs"]["span_total_m"], 2)
        put(f"{tag}Fuel", point["weighted_trip_fuel_kg"], 1)
    put("GainAbs", 100 * abs(q3["gains"]["best_vs_engine_only"]), 2)
    put("GainFixedAbs", 100 * abs(q3["gains"]["fixed_thickness_vs_engine_only"]), 2)
    put("ActiveLimits", len(q3["best"]["active"]), 0)
    margin = read("q3_margin/margin.json")
    put("Kappa", margin["nominal"]["kappa"], 4)
    put("GainWorstAbs", 100 * abs(margin["smallest_gain"]), 2)
    torenbeek = margin["cases"]["torenbeek"]
    put("GainTorenbeekAbs", 100 * abs(torenbeek["gain"]), 1)
    put("SweepTorenbeek", math.degrees(torenbeek["full"]["design"]["sweep_c4_rad"]), 1)
    for tag, law in (("Torenbeek", _torenbeek), ("Korn", _korn)):
        put(f"{tag}Low", law(22.0), 3)
        put(f"{tag}High", law(28.0), 3)
    laws = read("x_drag_law/drag_law.json")
    put("LawAircraft", len(laws["fit"]["korn"]["errors"]), 0)
    for tag, law in (("Torenbeek", "torenbeek"), ("Korn", "korn"), ("Other", "torenbeek_1988")):
        put(f"LawRms{tag}", laws["fit"][law]["rms_error"], 3)
        put(f"LawSlope{tag}", laws["fit"][law]["sweep_slope_per_10deg"], 3)
        put(f"LawSe{tag}", laws["fit"][law]["sweep_slope_se"], 3)
    for tag, law in (("Torenbeek", "torenbeek"), ("Korn", "korn")):
        put(f"LawGain{tag}", laws["questions"][law]["stage2"]["jfk_den_gain_percent"], 2)
        put(f"LawBpr{tag}", laws["questions"][law]["question2"]["bpr"], 2)
    sweeps = [round(sweep) for sweep in laws["trend"]["sweep_deg"]]
    put("LawOtherLow", laws["trend"]["torenbeek_1988"][sweeps.index(22)], 3)
    put("LawOtherHigh", laws["trend"]["torenbeek_1988"][sweeps.index(28)], 3)
    groups = read("q3_remodelled/gain_split.json")
    a = 100 * groups["gains"]["planform"]
    b = 100 * groups["gains"]["thickness"]
    both = 100 * groups["gains"]["planform+thickness"]
    put("PairPlanform", a, 2)
    put("PairThickness", b, 2)
    put("PairBoth", both, 2)
    put("PairPlanformLast", both - b, 2)
    put("PairThicknessLast", both - a, 2)
    put("PairPlanformShapley", (a + both - b) / 2, 2)
    put("PairThicknessShapley", (b + both - a) / 2, 2)
    regressions = [
        seed["regression"] for seed in read("q3_remodelled/exploration.json")["seeds"].values()
    ]
    put("QuadraticFit", min(r["q2_quadratic"] for r in regressions), 3)
    front = read("q3_pareto/front.json")
    put("CostIndex", front["front"][6]["cost_index_kg_per_min"], 1)
    put("CostIndexAirline", front["airline"]["cost_index_kg_per_min"]["base"], 1)
    checks = front["envelope"].values()
    worst = max(abs(check["relative_difference"]) for check in checks)
    exponent = math.floor(math.log10(worst))
    out["Envelope"] = f"{math.ceil(worst / 10.0**exponent)}e{exponent}"  # one digit, rounded up

    cases = margin["cases"].values()
    put("Cases", len(cases), 0)
    put("StaticMargin", 100 * abs(q3["best"]["outputs"]["static_margin_change_low"]), 2)
    put("StaticActive", _held(case["full"] for case in cases), 0)
    put("StaticActiveFixed", _held(case["fixed_thickness"] for case in cases), 0)

    # Drawn wings
    geometry = read("x_geometry/geometry.json")
    side, tip = (geometry["differences"][station] for station in ("side", "tip"))
    put("RootForward", -1e3 * side["leading_edge_m"], 0)
    put("RootThinner", -1e3 * side["thickness_m"], 0)
    put("TipAft", 1e3 * tip["leading_edge_m"], 0)
    wings = [geometry["aircraft"][name]["wing"] for name in ("neo", "remodelled")]
    put("TipOut", 500 * (wings[1]["span_m"] - wings[0]["span_m"]), 0)
    airbus = geometry["airbus_check"].values()
    put("AirbusCheck", 1e3 * max(abs(row["difference_m"]) for row in airbus), 0)

    # Checks
    problems = read("x_openmdao/comparison.json")["problems"].values()
    worst = max(abs(d) for p in problems for d in p["objective_difference"].values())
    out["Omdao"] = f"{worst:.0e}"
    put("AThreeTwoOne", 100 * read("x_a321/cross_check.json")["baseline"]["rms_error"], 1)
    return out


def _held(optima: Iterable[dict[str, Any]]) -> int:
    """Return how many optima the static margin holds."""
    return sum(any("static_margin" in row for row in o["active"]) for o in optima)


# ------------------------------------------------------------------------------ figures
DATUM = {"thickness_ratio": 0.119, "cl": 0.46}  # A320 wing, drag-divergence datum of Ciornei


def _torenbeek(sweep_deg: float) -> float:
    m_star = read("config/calibration/ceo.yaml")["knobs"]["m_star"]
    return drag_divergence_mach(**DATUM, sweep_c4_rad=math.radians(sweep_deg), m_star=m_star)


def _korn(sweep_deg: float) -> float:
    kappa = read("q3_margin/margin.json")["nominal"]["kappa"]
    return korn_drag_divergence_mach(**DATUM, sweep_c4_rad=math.radians(sweep_deg), kappa=kappa)


def fig_laws() -> Figure:
    """M_DD of the A320 wing against sweep with the two laws."""
    figure, axes = plt.subplots(figsize=(0.55 * WIDTH_IN, 2.2))
    sweep = np.linspace(20.0, 30.0, 41)
    axes.plot(sweep, [_torenbeek(s) for s in sweep], color=ORANGE, label="Torenbeek (P1 y P2)")
    axes.plot(sweep, [_korn(s) for s in sweep], color=GREEN, label="Korn (P3)")
    axes.plot(24.97, 0.82, "o", color="black", ms=4, zorder=3, label="Dato del A320")
    axes.set(xlabel="Flecha a c/4 [°]", ylabel="$M_{DD}$ [-]")
    _comma(axes, 0, 2)
    axes.legend(frameon=False)
    return figure


def fig_numerics() -> Figure:
    """Left: residual of the loop. Right: error of a derivative against its step."""
    figure, (left, right) = plt.subplots(1, 2, figsize=(WIDTH_IN, 2.5))
    aircraft, pairs = loop_history()
    lines = [("Avión", aircraft, BLUE, (6.6, 1e-10))]
    for (k, history), colour, at in zip(
        pairs.items(), (ORANGE, GREY), ((13.0, 1e-7), (12.0, 0.15)), strict=True
    ):
        lines.append((f"Par, $k={k}$".replace(".", "{,}"), history, colour, at))
    for label, history, colour, at in lines:
        left.semilogy(range(1, len(history) + 1), history, "o-", ms=2.5, color=colour)
        left.annotate(label, at, xytext=(4, 0), textcoords="offset points", color=colour)
    left.axhline(1e-8, color="black", lw=0.8, ls="--")
    left.text(24.8, 1.6e-9, "tolerancia", fontsize=7, ha="right")
    left.set(xlim=(0, 25), ylim=(1e-14, 5), xlabel="Iteración", ylabel="Residuo relativo")
    steps, errors, plateau, chosen = step_errors()
    right.axvspan(plateau[1], plateau[0], color=GREEN, alpha=0.15, lw=0, label="Meseta")
    right.loglog(steps, errors, "o-", ms=3, color=BLUE)
    right.axvline(chosen, color=GREEN, lw=1.0, label="Paso elegido")
    right.set(xlabel="Paso, fracción del rango", ylabel="Error relativo")
    right.legend(frameon=False, loc="upper center")
    return figure


def fig_bpr() -> Figure:
    """Fuel and thrust of the engine that meets every requirement at each bypass ratio."""
    figure, (left, right) = plt.subplots(1, 2, figsize=(WIDTH_IN, 2.4))
    points = read("q2_mission_mix/bpr_sweep.json")["rubber"]
    best = read("q2_mission_mix/optimum.json")["best"]
    limits = (
        ("takeoff_field_length_m:upper", BLUE, "Manda el despegue"),
        ("thrust_ceiling_ratio_requirement:lower", ORANGE, "Manda el techo de subida"),
    )
    for row, colour, label in limits:
        chosen = [p for p in points if row in p["active"]]
        bpr = [p["bpr"] for p in chosen]
        left.plot(bpr, [p["trip_fuel_kg"] for p in chosen], "o-", ms=3, color=colour, label=label)
        right.plot(bpr, [p["thrust_toc_n"] / 1e3 for p in chosen], "o-", ms=3, color=colour)
    left.plot(best["bpr"], best["trip_fuel_kg"], "*", ms=9, color="black", label="Óptimo")
    right.plot(best["bpr"], best["thrust_toc_n"] / 1e3, "*", ms=9, color="black")
    left.set(xlabel="BPR [-]", ylabel="Combustible medio [kg]")
    right.set(xlabel="BPR [-]", ylabel="Empuje de subida [kN]")
    _comma(right, 0, 1)
    left.legend(frameon=False)
    return figure


def fig_results() -> Figure:
    """Left: gain of each group of variables. Right: front of fuel against time."""
    figure, (left, right) = plt.subplots(1, 2, figsize=(WIDTH_IN, 2.6))
    split = read("q3_remodelled/gain_split.json")
    names = {
        "planform": "Planta",
        "thickness": "Espesor",
        "engine": "Motor",
        "cruise": "Crucero",
    }
    x = np.arange(len(names))
    series = (
        ("first", GREY, "Solo"),
        ("shapley", BLUE, "Shapley"),
        ("last", ORANGE, "Añadido el último"),
    )
    for i, (key, colour, label) in enumerate(series):
        heights = [-100 * split[key][group] for group in names]
        left.bar(x + 0.27 * (i - 1), heights, 0.25, color=colour, label=label)
    left.set_xticks(x, list(names.values()))
    left.set(ylabel="Ahorro [%]")
    left.grid(axis="x", visible=False)
    _comma(left, None, 1)
    left.legend(frameon=False)
    front = read("q3_pareto/front.json")
    curves = (("reference", GREY, "Referencia a otra velocidad"), ("front", GREEN, "Rediseño"))
    for key, colour, label in curves:
        time = [p["mean_time_min"] for p in front[key]]
        fuel = [p["point"]["weighted_trip_fuel_kg"] for p in front[key]]
        right.plot(time, fuel, "o-", ms=3, color=colour, label=label)
    centre = front["front"][6]
    t0, slope = centre["mean_time_min"], centre["cost_index_kg_per_min"]
    f0 = centre["point"]["weighted_trip_fuel_kg"]
    t = np.array([t0 - 1.6, t0 + 1.6])
    tangent = "Tangente: índice de coste"
    right.plot(t, f0 - slope * (t - t0), "--", color="black", lw=1.2, label=tangent)
    right.set(xlabel="Tiempo medio de bloque [min]", ylabel="Combustible medio [kg]")
    right.legend(frameon=False)
    return figure


def fig_wing() -> Figure:
    """Right half wing of the A320 and of the redesign, to scale and with the change times five."""
    figure, panels = plt.subplots(1, 2, figsize=(WIDTH_IN, 2.7), sharey=True)
    aircraft = read("x_geometry/geometry.json")["aircraft"]
    stations = ("y_m", "leading_edge_x_m", "chord_m")
    base, new = (
        [np.array(aircraft[name]["wing"][key]) for key in stations]
        for name in ("neo", "remodelled")
    )
    for axes, factor, title in zip(panels, (1, 5), ("A escala", "Cambio × 5"), strict=True):
        moved = [b + factor * (n - b) for b, n in zip(base, new, strict=True)]
        for (y, leading, chord), style in (
            (base, {"facecolor": "#D5DEEC", "edgecolor": BLUE, "label": "A320 (ceo y neo)"}),
            (moved, {"facecolor": "none", "edgecolor": ORANGE, "lw": 1.4, "label": "Remodelado"}),
        ):
            outline = np.concatenate([leading, (leading + chord)[::-1]])
            axes.fill(np.concatenate([y, y[::-1]]), outline, **style)
        axes.axvline(base[0][1], color=GREY, lw=0.8, ls=":")
        axes.set(title=title, xlabel="Distancia al eje [m]", aspect="equal", xlim=(-0.8, 18.4))
    panels[0].set_ylabel("Distancia al morro [m]")
    panels[0].invert_yaxis()
    panels[0].legend(frameon=False, loc="lower left")
    return figure


FIGURES: dict[str, Callable[[], Figure]] = {
    "fig_laws": fig_laws,
    "fig_numerics": fig_numerics,
    "fig_bpr": fig_bpr,
    "fig_results": fig_results,
    "fig_wing": fig_wing,
}


def main() -> None:
    """Write ``values.tex`` and the figures."""
    parser = argparse.ArgumentParser(description="Artifacts of the theory guide")
    parser.add_argument("--out", type=Path, default=THEORY / "generated")
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    lines = ["% generated by docs/theory/scripts/make_artifacts.py from results/ and config/"]
    lines += [f"\\newcommand{{\\Val{name}}}{{{text}}}" for name, text in values().items()]
    (out / "values.tex").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    with plt.rc_context(STYLE):
        for name, draw in FIGURES.items():
            figure = draw()
            figure.savefig(out / f"{name}.pdf", metadata={"CreationDate": None})
            plt.close(figure)


if __name__ == "__main__":
    main()
