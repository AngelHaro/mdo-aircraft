"""Numbers, code positions and excerpts of the walkthrough (``docs/walkthrough/walkthrough.tex``).

Usage: ``python docs/walkthrough/scripts/make_artifacts.py [--out DIR]`` (default
``docs/walkthrough/generated/``), about 15 s. It follows one mission of question 3 through the
model and runs one optimisation from the A320neo. The ``file:line`` of every object named in the
text is read from the code, so the references stay right when the code moves.
"""

import argparse
import ast
import inspect
import subprocess
import textwrap
from pathlib import Path
from typing import Any

from mdo.aircraft import (
    a321,
    calibration,
    constraints,
    drag_law,
    mission_set,
    model,
    model3d,
    openvsp_export,
    planform,
    question1,
    question2_mix,
    question3,
    question3_margin,
    question3_pareto,
    question3_study,
    render3d,
    weights,
)
from mdo.aircraft.aero.discipline import AeroDiscipline
from mdo.aircraft.balance import BalanceDiscipline
from mdo.aircraft.mission import MissionDiscipline
from mdo.aircraft.performance import PerformanceDiscipline, SpeedsDiscipline
from mdo.aircraft.propulsion.discipline import PropulsionDiscipline
from mdo.aircraft.propulsion.engine import size_engine
from mdo.common import data, provenance
from mdo.core import discipline, drivers, mda, problem, result, variables

ROOT = Path(__file__).resolve().parents[3]
WALKTHROUGH = ROOT / "docs" / "walkthrough"
PACKAGE = ROOT / "src" / "mdo"
M_PER_NM = 1852.0
TRACED = 2  # mission of the mix followed step by step: the 1 122 NM one

LOCATED: dict[str, Any] = {
    "Variable": variables.Variable,
    "Discipline": discipline.Discipline,
    "Evaluate": discipline.Discipline.evaluate,
    "Problem": problem.Problem,
    "Rows": problem.Problem.evaluate_functions,
    "Solve": mda.MDA.solve,
    "Seidel": mda.GaussSeidel,
    "Blocks": mda._blocks,
    "Evaluator": drivers._Evaluator,
    "Jacobian": drivers._Evaluator.jacobian,
    "Run": drivers._Driver.run,
    "Mdf": drivers.MDF,
    "Idf": drivers.IDF,
    "Study": drivers.fd_step_study,
    "Multistart": drivers.multistart,
    "Optimality": drivers._optimality,
    "Result": result.OptResult,
    "Load": data.load,
    "Provenance": provenance.config_hash,
    "Propulsion": PropulsionDiscipline,
    "SizeEngine": size_engine,
    "Geometry": model.GeometryDiscipline,
    "Aero": AeroDiscipline,
    "Weights": weights.WeightsDiscipline,
    "Mission": MissionDiscipline,
    "Speeds": SpeedsDiscipline,
    "Performance": PerformanceDiscipline,
    "Balance": BalanceDiscipline,
    "Build": model.build_aircraft,
    "Knobs": model.ModelKnobs,
    "SolveAircraft": model.solve_aircraft,
    "MissionSet": mission_set.MissionSet,
    "Mix": mission_set.load_mission_mix,
    "Specs": constraints.ConstraintSpec,
    "Calibrate": calibration.calibrate,
    "LoadKnobs": calibration.load_knobs,
    "Overridden": question1.OverriddenOutputs,
    "Predict": question1.predict_neo,
    "Gain": question1.decompose_gain,
    "MixProblem": question2_mix.mix_problem,
    "QThree": question3.question3_problem,
    "Starts": question3.solve_starts,
    "Tropopause": question3.tropopause_optimum,
    "Explore": question3_study.explore,
    "Split": question3_study.split_gain,
    "Margin": question3_margin.solve_case,
    "Nsga": question3_pareto.nsga2_front,
    "CrossCheck": a321.cross_check,
    "FitLaw": drag_law.fit_law,
    "LawQTwo": drag_law.question2_optimum,
    "Kink": planform.kink_station_m,
    "Cranked": planform.cranked_wing,
    "Parts": model3d.aircraft_parts,
    "OpenVsp": openvsp_export.build_model,
    "Shade": render3d.shade,
    "Front": question3_pareto.pareto_front,
}


def location(obj: Any) -> str:
    """Return ``file:line`` of a class or function, the file relative to ``src/mdo``."""
    file = Path(inspect.getsourcefile(obj)).resolve().relative_to(PACKAGE).as_posix()
    return f"{file}:{inspect.getsourcelines(obj)[1]}"


def excerpt(function: Any) -> str:
    """Return the source of a function without its docstring."""
    lines = textwrap.dedent(inspect.getsource(function)).splitlines()
    node = ast.parse("\n".join(lines)).body[0]
    if ast.get_docstring(node) is not None:
        doc = node.body[0]
        del lines[doc.lineno - 1 : doc.end_lineno]
    return "\n".join(lines) + "\n"


def code_lines(files: list[Path]) -> int:
    """Return the number of lines of ``files``."""
    return sum(len(file.read_text(encoding="utf-8").splitlines()) for file in files)


def trace(aircraft: Any, x: dict[str, Any]) -> tuple[Any, list[dict[str, float]]]:
    """Solve one mission and return its result and the outputs of each iteration."""
    calls: list[tuple[str, dict[str, Any]]] = []

    def watched(name: str, compute: Any) -> Any:
        def run(inputs: Any) -> dict[str, Any]:
            outputs = compute(inputs)
            calls.append((name, {**inputs, **outputs}))
            return outputs

        return run

    for item in aircraft.disciplines:
        item.compute = watched(type(item).__name__, item.compute)
    try:
        solved = model.solve_aircraft(aircraft, x)
    finally:
        for item in aircraft.disciplines:
            del item.compute
    rows = []
    aero = [state for name, state in calls if name == "AeroDiscipline"]
    mission = [state for name, state in calls if name == "MissionDiscipline"]
    for a, m in zip(aero, mission, strict=True):
        rows.append({"cl": a["cl_cruise"], "ld": a["lift_to_drag"], "fuel": m["trip_fuel_kg"]})
    return solved, rows


def case() -> tuple[dict[str, str], str]:
    """Follow question 3 from the A320neo: the numbers and the table of the iterations."""
    out: dict[str, str] = {}
    folder = ROOT / "config" / "calibration"
    reference = ROOT / "config" / "reference"
    knobs = calibration.load_knobs(folder / "ceo.yaml", neo_path=folder / "neo.yaml")
    mix = mission_set.load_mission_mix(reference)
    settings = question3.default_settings(knobs, reference)
    q3 = question3.question3_problem(knobs, mix, settings, reference_dir=reference)
    missions = q3.disciplines[0].problems
    aircraft = missions[TRACED]
    x = {variable.name: variable.initial for variable in q3.design_variables}

    engines = data.load(reference / "engines.yaml")
    out["ClimbThrust"] = f"{engines.cfm56_5b4.max_climb.thrust_n:.0f}"
    out["Payload"] = f"{mix.missions[TRACED].payload_kg:.0f}"
    out["TracedRange"] = f"{mix.missions[TRACED].range_m / M_PER_NM:.0f}"
    out["Problems"] = str(len(missions))
    out["Rows"] = str(len(q3.row_labels()[0]))
    out["Couplings"] = str(len(aircraft.couplings))
    out["Names"] = str(len(aircraft.variables))

    solved, rows = trace(aircraft, x)
    out["Iterations"] = str(solved.iterations)
    out["Calls"] = str(sum(solved.n_evaluations.values()))
    body = " \\\\\n".join(
        f"{i} & \\num{{{r['cl']:.5f}}} & \\num{{{r['ld']:.4f}}} & \\num{{{r['fuel']:.3f}}} & "
        f"\\num{{{residual:.1e}}}"
        for i, (r, residual) in enumerate(zip(rows, solved.residual_history, strict=True), 1)
    )
    table = (
        "\\begin{tabular}{@{}rrrrr@{}}\n\\toprule\n"
        "Iteración & $C_L$ que entra & $L/D$ & Combustible [kg] & Residuo \\\\\n\\midrule\n"
        f"{body} \\\\\n\\bottomrule\n\\end{{tabular}}\n"
    )

    values = mda.GaussSeidel(q3).solve(x).values
    out["NeoFuel"] = f"{values['weighted_trip_fuel_kg']:.1f}"
    out["NeoMissionFuel"] = f"{values['trip_fuel_kg_missions'][TRACED]:.1f}"
    for problem_ in missions:
        for item in problem_.disciplines:
            item.n_evaluations = 0
    driver = drivers.MDF(q3, mda.GaussSeidel(q3), drivers.DriverOptions())
    optimum = driver.run()
    if not optimum.converged:
        raise RuntimeError(f"the case of the walkthrough did not converge: {optimum.message}")
    designs = optimum.n_evaluations["MissionSet"]
    study = 1 + len(drivers.DEFAULT_STUDY_STEPS) * len(q3.design_variables)
    out["Designs"] = str(designs)
    out["StudyDesigns"] = str(study)
    out["SearchDesigns"] = str(designs - study)
    out["OuterIterations"] = str(optimum.n_mda_iterations)
    calls = sum(item.n_evaluations for p in missions for item in p.disciplines)
    out["AllCalls"] = str(calls)
    out["BestFuel"] = f"{optimum.objective:.1f}"
    out["Kkt"] = f"{optimum.kkt_residual:.0e}"
    out["Active"] = str(len(optimum.active))
    out["BestBpr"] = f"{optimum.x['bpr']:.2f}"
    return out, table


def repository() -> dict[str, str]:
    """Return the size of the code and the commit it was read at."""

    def python(folder: str) -> list[Path]:
        return sorted((ROOT / folder).rglob("*.py"))

    last = ["git", "log", "-1", "--format=%h", "--", "src", "studies", "config"]
    commit = subprocess.run(last, cwd=ROOT, check=True, capture_output=True, text=True)
    sizes = {
        "Core": python("src/mdo/core"),
        "Common": python("src/mdo/common"),
        "Aircraft": python("src/mdo/aircraft"),
        "Omdao": python("src/mdo/omdao"),
        "Studies": python("studies"),
        "Tests": python("tests"),
    }
    drawing = ("planform", "model3d", "openvsp_export", "render3d")
    sizes["Drawing"] = [PACKAGE / "aircraft" / f"{name}.py" for name in drawing]
    sizes["Aircraft"] = [file for file in sizes["Aircraft"] if file not in sizes["Drawing"]]
    out = {f"Lines{name}": f"{code_lines(files):.0f}" for name, files in sizes.items()}
    return {**out, "Commit": commit.stdout.strip()}


def main() -> None:
    """Write ``values.tex``, the table of the iterations and the excerpts."""
    parser = argparse.ArgumentParser(description="Artifacts of the code walkthrough")
    parser.add_argument("--out", type=Path, default=WALKTHROUGH / "generated")
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    numbers, table = case()
    lines = ["% generated by docs/walkthrough/scripts/make_artifacts.py from the code"]
    for name, text in {**numbers, **repository()}.items():
        lines.append(f"\\newcommand{{\\Val{name}}}{{{text}}}")
    for name, obj in LOCATED.items():
        place = location(obj).replace("_", "\\_")
        lines.append(f"\\newcommand{{\\Loc{name}}}{{\\texttt{{{place}}}}}")
    files = {
        "values.tex": "\n".join(lines) + "\n",
        "tab_loop.tex": table,
        "ex_seidel.txt": excerpt(mda.GaussSeidel._iterate),
        "ex_missions.txt": excerpt(mission_set.MissionSet.compute),
    }
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
