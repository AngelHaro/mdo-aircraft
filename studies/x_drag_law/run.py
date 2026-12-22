"""Why two drag-divergence laws: Torenbeek's and Korn's on aircraft data.

Usage: ``python studies/x_drag_law/run.py --only fit --out DIR``. Contract and results:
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
from mdo.aircraft.drag_law import Law, LawFit, datum_constant, fit_law, sweep_trend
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
    parser = argparse.ArgumentParser(description="Torenbeek's and Korn's drag-divergence laws")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", choices=("fit",), default="fit")
    out = parser.parse_args(argv).out

    reference_dir = REPO_DIR / study["reference_dir"]
    calibration = REPO_DIR / study["calibration"]
    neo_calibration = REPO_DIR / study["neo_calibration"]
    aircraft_data = REPO_DIR / study["aircraft_data"]
    commit = git_commit(REPO_DIR)  # before anything is written
    inputs = [*reference_dir.glob("*.yaml"), calibration, neo_calibration, aircraft_data]
    m_star = load_knobs(calibration).m_star
    kappa = datum_constant("korn", reference_dir)
    constants = {
        "torenbeek": m_star,
        "korn": kappa,
        "torenbeek_1988": datum_constant("torenbeek_1988", reference_dir),
    }
    aircraft = load(aircraft_data)
    fits = {law: fit_law(law, aircraft) for law in get_args(Law)}
    tree = {
        "commit": commit,
        "config_hash": config_hash(inputs, REPO_DIR),
        "kappa": kappa,
        "m_star": m_star,
        "fit": fits,
        "trend": trend_tree(constants, study["trend_sweep_deg"], reference_dir),
    }
    print_fits(fits)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / study["outputs"]["drag_law"], "w", encoding="utf-8", newline="\n") as stream:
        json.dump(_plain(tree), stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
