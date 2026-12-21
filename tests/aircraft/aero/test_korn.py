"""Korn's drag-divergence law (Mason, Configuration Aerodynamics ch. 7, eq. 7-4).

Oracles: the hand form of kappa on the A320 datum (step spec #116, *Validation*) and the sweep
trend of the prototype of ``2.11-question3.md``.
"""

import math
from pathlib import Path

import pytest

from mdo.aircraft.aero.drag import korn_drag_divergence_mach, korn_kappa
from mdo.common.data import load

REFERENCE_DIR = Path(__file__).resolve().parents[3] / "config" / "reference"
SWEEP_A320_RAD = math.radians(24.9667)


def test_a320_datum():
    """The factor kappa puts M_DD 0.82 at C_L 0.46 on the A320 wing; hand form of step spec #116."""
    datum = load(REFERENCE_DIR / "a320_design_data.yaml").drag_divergence
    w = load(REFERENCE_DIR / "a320_identity.yaml").wing
    assert w.sweep_c4_rad == pytest.approx(SWEEP_A320_RAD, abs=1e-9)
    kappa = korn_kappa(datum.mach_nd, w.thickness_mean_nd, datum.cl_nd, w.sweep_c4_rad)
    c = math.cos(SWEEP_A320_RAD)
    hand = (0.82 + 0.119 / c**2 + 0.046 / c**3) * c
    assert kappa == pytest.approx(0.9306121, abs=1e-6)
    assert kappa == pytest.approx(hand, abs=1e-12)
    back = korn_drag_divergence_mach(w.thickness_mean_nd, datum.cl_nd, w.sweep_c4_rad, kappa)
    assert back == pytest.approx(0.82, abs=1e-12)


@pytest.mark.parametrize(
    ("sweep_deg", "expected"), [(22.0, 0.8076), (24.9667, 0.8200), (28.0, 0.8345)]
)
def test_sweep_trend(sweep_deg, expected):
    """M_DD at t/c 0.119, C_L 0.46 grows with sweep (prototype of 2.11-question3.md)."""
    mach_dd = korn_drag_divergence_mach(0.119, 0.46, math.radians(sweep_deg), 0.9306121)
    assert mach_dd == pytest.approx(expected, abs=1e-4)


def test_unswept_form():
    """Without sweep the law is M_DD = kappa - t/c - C_L/10 (Mason eq. 7-4 at c = 1)."""
    assert korn_drag_divergence_mach(0.12, 0.5, 0.0, 0.95) == pytest.approx(0.78, abs=1e-12)


def test_bad_arguments():
    for cl in (-0.1, math.nan, math.inf):
        with pytest.raises(ValueError, match="cl"):
            korn_drag_divergence_mach(0.12, cl, 0.4, 0.93)
    for kappa in (0.0, -0.9, math.nan):
        with pytest.raises(ValueError, match="kappa"):
            korn_drag_divergence_mach(0.12, 0.5, 0.4, kappa)
    with pytest.raises(ValueError, match="positive"):
        korn_drag_divergence_mach(0.9, 0.5, 0.4, 0.5)
    with pytest.raises(ValueError, match="cl"):
        korn_kappa(0.8, 0.12, -0.1, 0.4)
    for args in ((math.nan, 0.12, 0.5, 0.4), (0.8, 0.12, 0.5, math.inf), (0.8, math.nan, 0.5, 0.4)):
        with pytest.raises(ValueError, match="finite"):
            korn_kappa(*args)
    with pytest.raises(ValueError, match="positive"):
        korn_kappa(-2.0, 0.12, 0.0, 0.0)
