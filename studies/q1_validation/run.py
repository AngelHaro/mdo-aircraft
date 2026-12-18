"""Question 1: the A320neo predicted from the calibrated A320ceo, compared with Airbus.

Usage: ``python studies/q1_validation/run.py [--out DIR] [--only {prediction,decomposition,all}]``.
"""

import argparse
import dataclasses
import json
from collections.abc import Sequence
from pathlib import Path

from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.question1 import predict_neo
from mdo.common.provenance import config_hash, git_commit

REPO_DIR = Path(__file__).resolve().parents[2]


def main(argv: Sequence[str] | None = None) -> None:
    """Run the parts of the study asked for and write their outputs."""
    parser = argparse.ArgumentParser(description="Question 1: neo prediction from the ceo")
    parser.add_argument("--out", type=Path, default=REPO_DIR / "results" / "q1_validation")
    parser.add_argument("--only", choices=("prediction", "decomposition", "all"), default="all")
    arguments = parser.parse_args(argv)
    if arguments.only != "prediction":
        raise NotImplementedError("--only decomposition belongs to #33; use --only prediction")

    reference_dir = REPO_DIR / "config" / "reference"
    calibration = REPO_DIR / "config" / "calibration" / "ceo.yaml"
    commit = git_commit(REPO_DIR)
    prediction = predict_neo(load_knobs(calibration), reference_dir)
    tree = {
        "commit": commit,
        "config_hash": config_hash([*reference_dir.glob("*.yaml"), calibration], REPO_DIR),
        "knobs": dataclasses.asdict(prediction.knobs),
        "chart_residuals": dict(prediction.chart_residuals),
        "chart_ranges_nm": dict(prediction.chart_ranges_nm),
    }
    arguments.out.mkdir(parents=True, exist_ok=True)
    with open(arguments.out / "prediction.json", "w", encoding="utf-8", newline="\n") as stream:
        json.dump(tree, stream, indent=2, sort_keys=True)
        stream.write("\n")


if __name__ == "__main__":
    main()
