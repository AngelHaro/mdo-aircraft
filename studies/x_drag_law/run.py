"""Why two drag-divergence laws: Torenbeek's and Korn's on aircraft data and on questions 1 and 2.

Usage: ``python studies/x_drag_law/run.py [--out DIR] [--only {fit,questions,all}]``; a partial
run needs ``--out``, so that it never replaces the committed file. Contract and results:
``docs/knowledge/spec/2.11-question3.md``, *Drag-divergence law* (#145). Inputs and file names:
``study.yaml``.
"""

import argparse
import dataclasses
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, get_args

import yaml

from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.drag_law import (
    Law,
    LawFit,
    chart_errors,
    datum_constant,
    fit_law,
    jfk_den_gain,
    k_ratio_error_points,
    question2_optimum,
    sweep_trend,
)
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft.model import ModelKnobs, RemodelSettings
from mdo.aircraft.question1 import gate_g3_failures
from mdo.common.data import load
from mdo.common.provenance import config_hash, git_commit

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")


def _plain(value: Any) -> Any:
    """Dataclasses and mappings as dicts, tuples as lists."""
    if dataclasses.is_dataclass(value):
        return {f.name: _plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    return value


def trend_tree(
    constants: Mapping[str, float], sweeps_deg: Sequence[float], reference_dir: Path
) -> dict[str, Any]:
    """M_DD of the A320 wing against sweep, one list per law, at the lift of the datum."""
    thickness = load(reference_dir / "a320_identity.yaml").wing.thickness_mean_nd
    cl = load(reference_dir / "a320_design_data.yaml").drag_divergence.cl_nd
    sweeps_rad = [math.radians(sweep_deg) for sweep_deg in sweeps_deg]
    return {
        "sweep_deg": list(sweeps_deg),
        **{
            law: sweep_trend(law, constant, thickness, cl, sweeps_rad)
            for law, constant in constants.items()
        },
    }


def stage_tree(knobs: ModelKnobs, settings: RemodelSettings, reference_dir: Path) -> dict[str, Any]:
    """Question 1 with the knobs of one stage: chart errors, gate G3 and gain on JFK-DEN."""
    errors = chart_errors(knobs, settings, reference_dir)
    k_ratio_points = k_ratio_error_points(errors, reference_dir)
    return {
        "chart_errors": errors,
        "k_ratio_error_points": k_ratio_points,
        "gate_g3_failures": gate_g3_failures(errors, k_ratio_points),
        "jfk_den_gain_percent": jfk_den_gain(knobs, settings, reference_dir),
    }


def questions_tree(
    stage1: ModelKnobs, stage2: ModelKnobs, kappa: float, reference_dir: Path
) -> dict[str, Any]:
    """Questions 1 and 2 with each law and the frozen knobs."""
    mix = load_mission_mix(reference_dir)
    laws = {"torenbeek": RemodelSettings(), "korn": RemodelSettings(kappa=kappa)}
    return {
        law: {
            "stage1": stage_tree(stage1, settings, reference_dir),
            "stage2": stage_tree(stage2, settings, reference_dir),
            "question2": question2_optimum(stage2, mix, settings, reference_dir),
        }
        for law, settings in laws.items()
    }


def print_questions(questions: Mapping[str, Any]) -> None:
    """Print the results of each law on questions 1 and 2."""
    for law, tree in questions.items():
        for stage in ("stage1", "stage2"):
            result = tree[stage]
            print(
                f"{law}, {stage}: outside gate G3 {list(result['gate_g3_failures'])}, "
                f"gain JFK-DEN {result['jfk_den_gain_percent']:.3f} %"
            )
        best = tree["question2"]
        print(
            f"{law}, question 2: BPR {best.bpr:.4f}, TOC thrust {best.thrust_toc_n:.1f} N, "
            f"weighted fuel {best.trip_fuel_kg:.3f} kg, active {list(best.active)}"
        )


def print_fits(fits: Mapping[str, LawFit]) -> None:
    """Print one line per law."""
    for law, fit in fits.items():
        print(
            f"{law}: RMS error of M_DD {fit.rms_error:.4f}, slope with sweep "
            f"{fit.sweep_slope_per_10deg:+.4f} +- {fit.sweep_slope_se:.4f} per 10 deg"
        )


def main(argv: Sequence[str] | None = None) -> None:
    """Run the study and write its file."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    committed_dir = REPO_DIR / study["outputs"]["directory"]
    parser = argparse.ArgumentParser(description="Torenbeek's and Korn's drag-divergence laws")
    parser.add_argument("--out", type=Path, default=committed_dir)
    parser.add_argument("--only", choices=("fit", "questions", "all"), default="all")
    arguments = parser.parse_args(argv)
    out, only = arguments.out, arguments.only
    if only != "all" and out.resolve() == committed_dir.resolve():
        parser.error(f"--only {only} writes a partial file: give an --out other than the results")

    reference_dir = REPO_DIR / study["reference_dir"]
    calibration = REPO_DIR / study["calibration"]
    neo_calibration = REPO_DIR / study["neo_calibration"]
    aircraft_data = REPO_DIR / study["aircraft_data"]
    commit = git_commit(REPO_DIR)  # before anything is written
    inputs = [*reference_dir.glob("*.yaml"), calibration, neo_calibration, aircraft_data]
    stage1 = load_knobs(calibration)
    stage2 = load_knobs(calibration, neo_path=neo_calibration)
    kappa = datum_constant("korn", reference_dir)
    tree: dict[str, Any] = {
        "commit": commit,
        "config_hash": config_hash(inputs, REPO_DIR),
        "kappa": kappa,
        "m_star": stage1.m_star,
    }
    if only in ("fit", "all"):
        aircraft = load(aircraft_data)
        tree["fit"] = {law: fit_law(law, aircraft) for law in get_args(Law)}
        constants = {
            "torenbeek": stage1.m_star,
            "korn": kappa,
            "torenbeek_1988": datum_constant("torenbeek_1988", reference_dir),
        }
        tree["trend"] = trend_tree(constants, study["trend_sweep_deg"], reference_dir)
        print_fits(tree["fit"])
    if only in ("questions", "all"):
        tree["questions"] = questions_tree(stage1, stage2, kappa, reference_dir)
        print_questions(tree["questions"])
    out.mkdir(parents=True, exist_ok=True)
    with open(out / study["outputs"]["drag_law"], "w", encoding="utf-8", newline="\n") as stream:
        json.dump(_plain(tree), stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
