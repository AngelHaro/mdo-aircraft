"""Question 1: the A320neo predicted with the knobs of the A320ceo (SPECIFICATIONS §1, gate G3).

Contract: ``docs/knowledge/spec/2.11-question1.md`` (#32). Only what Airbus and EASA publish for
the neo changes (engine, weights, usable fuel, the MZFW of each neo chart); no knob is fitted here.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from mdo.aircraft.calibration import chart_range_m, chart_weights, load_knobs
from mdo.aircraft.model import ModelKnobs
from mdo.common.units import M_PER_NM

NEO_CHART_POINTS: tuple[tuple[float, str], ...] = ((79.0, "A"),)
"""(MTOW in t, point) of the Airbus neo payload-range charts."""


@dataclass(frozen=True)
class NeoPrediction:
    """The predicted neo against its published data."""

    knobs: ModelKnobs  # exactly those of the ceo calibration
    chart_residuals: Mapping[str, float]  # "chart_neo_79_A" ...: model / Airbus - 1
    chart_ranges_nm: Mapping[str, tuple[float, float]]  # name -> (model, Airbus), NM


def predict_neo(
    knobs: ModelKnobs | None = None,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> NeoPrediction:
    """Predict the neo at the chart weights, with the knobs of the ceo.

    Parameters
    ----------
    knobs : ModelKnobs or None
        Default: :func:`~mdo.aircraft.calibration.load_knobs`.
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    NeoPrediction

    Raises
    ------
    MDANotConverged
        An MDA does not converge; no partial result is returned.
    """
    knobs = load_knobs() if knobs is None else knobs
    ranges_nm = {
        f"chart_neo_{mtow_t:g}_{point}": (
            chart_range_m("neo", mtow_t, point, knobs, reference_dir) / M_PER_NM,
            chart_weights("neo", mtow_t, reference_dir).range_m[point] / M_PER_NM,
        )
        for mtow_t, point in NEO_CHART_POINTS
    }
    return NeoPrediction(
        knobs=knobs,
        chart_residuals=MappingProxyType(
            {name: model / airbus - 1.0 for name, (model, airbus) in ranges_nm.items()}
        ),
        chart_ranges_nm=MappingProxyType(ranges_nm),
    )
