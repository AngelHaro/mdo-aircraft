"""Margin check of question 3: the gain of a new wing against the uncertainty of the model.

Usage: ``python studies/q3_margin/run.py [--out DIR] [--cases NAME ...]``. Contract:
``docs/knowledge/spec/2.11-question3.md``, *Margin check*. Inputs and file names: ``study.yaml``.
Prints the wall time of each case, the gate (every optimum but torenbeek's converged, so feasible
and with KKT residual <= 1e-6) and the verdict.
"""

import argparse
import dataclasses
import json
import math
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml
from matplotlib.figure import Figure

from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft.question3 import default_settings
from mdo.aircraft.question3_margin import (
    GAIN_THRESHOLD,
    TORENBEEK,
    MarginResult,
    margin_cases,
    smallest_gain,
    solve_case,
    unconverged,
    verdict,
)
from mdo.common.provenance import config_hash, git_commit

REPO_DIR = Path(__file__).resolve().parents[2]
STUDY_FILE = Path(__file__).with_name("study.yaml")
FIGURE_DPI = 150
KKT_LIMIT = 1e-6  # gate of step spec #118, Run
PROBLEMS = ("engine_only", "full", "fixed_thickness")


def _plain(value: Any) -> Any:
    """Dataclasses and mappings as dicts, tuples as lists, numbers that are not finite as null."""
    if dataclasses.is_dataclass(value):
        return {f.name: _plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _write_json(tree: Mapping[str, Any], path: Path) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(_plain(tree), stream, indent=1, sort_keys=True, allow_nan=False)
        stream.write("\n")


def gate_failures(results: Sequence[MarginResult]) -> list[str]:
    """Optima of the gate (all but torenbeek's) not converged or with KKT residual > 1e-6."""
    failures = unconverged(results)
    for result in results:
        if result.case.name == TORENBEEK:
            continue
        for label in PROBLEMS:
            point = getattr(result, label)
            name = f"{result.case.name}/{label}"
            if name not in failures and not point.kkt_residual <= KKT_LIMIT:
                failures.append(name)
    return failures


def margin_tree(results: Sequence[MarginResult]) -> dict[str, Any]:
    """Return the content of ``margin.json``, provenance and nominal settings apart."""
    failures = gate_failures(results)
    gain, case = smallest_gain(results)
    return {
        "cases": {
            result.case.name: {
                "settings": result.case.settings,
                "neo": result.neo,
                **{label: getattr(result, label) for label in PROBLEMS},
                "gain": result.gain,
                "gain_fixed_thickness": result.gain_fixed_thickness,
            }
            for result in results
        },
        "verdict": None if failures else verdict(results),
        "smallest_gain": gain,
        "smallest_gain_case": case,
    }


def plot_margin(results: Sequence[MarginResult], path: Path) -> None:
    """Gain of each case, full and with t/c fixed, against the threshold line."""
    names = [result.case.name for result in results]
    full = [100.0 * result.gain for result in results]
    fixed = [100.0 * result.gain_fixed_thickness for result in results]
    figure = Figure(figsize=(max(8.0, 0.25 * len(names) + 2.0), 5.0), layout="constrained")
    axes = figure.subplots()
    positions = range(len(names))
    width = 0.4
    axes.bar([p - width / 2 for p in positions], full, width, label="Full", color="tab:blue")
    axes.bar(
        [p + width / 2 for p in positions],
        fixed,
        width,
        label="t/c fixed at 11.9 %",
        color="tab:orange",
    )
    axes.axhline(-100.0 * GAIN_THRESHOLD, color="tab:red", linestyle="--", label="1 % threshold")
    axes.axhline(0.0, color="black", linewidth=0.8)
    axes.set_xticks(list(positions), names, rotation=90, fontsize=7)
    axes.set(
        ylabel="Weighted trip fuel / engine-only optimum - 1 (%)",
        title="Gain of a new wing on the A320neo under the uncertainty of the model",
    )
    axes.grid(axis="y", alpha=0.3)
    axes.legend()
    figure.savefig(path, dpi=FIGURE_DPI)


def main(argv: Sequence[str] | None = None) -> None:
    """Solve the cases asked for, write ``margin.json`` and ``margin.png`` and print the verdict."""
    study = yaml.safe_load(STUDY_FILE.read_text(encoding="utf-8"))
    outputs = study["outputs"]
    parser = argparse.ArgumentParser(description="Margin check of question 3")
    parser.add_argument("--out", type=Path, default=REPO_DIR / outputs["directory"])
    parser.add_argument("--cases", nargs="+", metavar="NAME", default=None)
    arguments = parser.parse_args(argv)

    reference_dir = REPO_DIR / study["reference_dir"]
    calibration = REPO_DIR / study["calibration"]
    neo_calibration = REPO_DIR / study["neo_calibration"]
    commit = git_commit(REPO_DIR)  # before anything is written
    inputs = [
        *reference_dir.glob("*.yaml"),
        calibration,
        neo_calibration,
        *(REPO_DIR / study["question3_dir"]).glob("*.yaml"),
    ]
    knobs = load_knobs(calibration, neo_path=neo_calibration)
    mix = load_mission_mix(reference_dir)
    nominal = default_settings(knobs, reference_dir)
    cases = margin_cases(nominal, study["n_combined"], study["seed"])
    if arguments.cases is not None:
        known = {case.name for case in cases}
        unknown = [name for name in arguments.cases if name not in known]
        if unknown:
            parser.error(f"unknown cases {unknown}")
        cases = tuple(case for case in cases if case.name in arguments.cases)
    out = arguments.out
    out.mkdir(parents=True, exist_ok=True)

    results = []
    for case in cases:
        start = time.perf_counter()
        result = solve_case(knobs, mix, case, reference_dir=reference_dir)
        results.append(result)
        print(
            f"{case.name}: gain {100.0 * result.gain:+.3f} %, t/c fixed "
            f"{100.0 * result.gain_fixed_thickness:+.3f} % ({time.perf_counter() - start:.1f} s)",
            flush=True,
        )
    provenance = {"commit": commit, "config_hash": config_hash(inputs, REPO_DIR)}
    tree = margin_tree(results)
    _write_json(provenance | {"nominal": nominal} | tree, out / outputs["margin"])
    plot_margin(results, out / outputs["figure"])
    failures = gate_failures(results)
    print(f"Gate: not met ({', '.join(failures)})" if failures else "Gate: met")
    print(f"Smallest gain: {100.0 * tree['smallest_gain']:+.3f} % ({tree['smallest_gain_case']})")
    print(f"Verdict: {tree['verdict']}")


if __name__ == "__main__":
    main()
