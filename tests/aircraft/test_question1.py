"""Question 1, neo prediction, against step spec #32 *Validation*.

Expected values are hand values of the design session (17 Dec 2026) from the Airbus AC charts and
the Lido table, or definitions recomputed here from independent model runs. The predicted residuals
are a measurement (``results/q1_validation/``) and are not asserted.
"""

from pathlib import Path

import pytest
import yaml

from mdo.aircraft import question1 as q1
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.model import build_aircraft, solve_aircraft
from mdo.aircraft.weights import CertificateWeights

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "config" / "reference"
CEO_YAML = REFERENCE_DIR.parent / "calibration" / "ceo.yaml"
REL_MDA = 1e-7  # two MDAs converged to 1e-8 on the coupling variables


@pytest.fixture(scope="module")
def prediction():
    """One prediction for the whole module (about 20 MDAs, spec *Decisions*)."""
    return q1.predict_neo(load_knobs(CEO_YAML), REFERENCE_DIR)


def test_single_point(prediction):
    """Neo 79 t A flown at the MZFW of its chart, 64 525.875 kg, against Airbus's 2 450 NM."""
    weights = CertificateWeights(mtow_kg=79000.0, mlw_kg=68400.0, mzfw_kg=64525.875)
    problem = build_aircraft(
        "neo", "fixed", "A", REFERENCE_DIR, knobs=load_knobs(CEO_YAML), weights=weights
    )
    range_nm = solve_aircraft(problem).values["range_m"] / 1852.0
    model_nm, airbus_nm = prediction.chart_ranges_nm["chart_neo_79_A"]
    assert model_nm == pytest.approx(range_nm, rel=REL_MDA)
    assert airbus_nm == pytest.approx(2450.0, rel=1e-12)
    residual = prediction.chart_residuals["chart_neo_79_A"]
    assert residual == pytest.approx(range_nm / 2450.0 - 1.0, abs=REL_MDA)


def test_knobs_untouched(prediction):
    """The neo flies with the knobs of the ceo calibration, which met gate G2 (premise 1)."""
    assert prediction.knobs == load_knobs(CEO_YAML)
    assert yaml.safe_load(CEO_YAML.read_text(encoding="utf-8"))["gate_g2"] is True
