"""Drela's historical weight model against hand calculations (step spec #20 *Validation*).

M. Drela, *Turbofan weight model from historical data*, TASOPT 2.16, 11 Nov 2016: eq. 1 and
Table 2 (bare engine), eq. 31 (accessories), eqs. 21-30 (nacelle), eq. 32 (pylon). The hand
values were computed in the design session (16 Dec 2026) and are written out term by term below.
"""

import math

import pytest

from mdo.aircraft.propulsion.weight import (
    engine_weight_drela_kg,
    nacelle_weight_drela_kg,
    pylon_weight_drela_kg,
)

KG_PER_LB = 0.45359237  # exact (1959)
IN_TO_M = 0.0254  # exact


def test_drela_bare_weight_hand_calculation():
    """100 lb/s, OPR 30, BPR 5: every bracket term is its constant, 1.10 x 3364.4 lb.

    1684.5 + 17.7 + 1662.2 = 3364.4 lb; x 1.10 = 3700.84 lb = 1678.67 kg. Tolerance 1e-9:
    exact arithmetic. A wrong BPR exponent or normalisation would still pass at this point,
    so a second point with BPR 10 checks the 1.2 exponent: 1662.2 x 2**1.2.
    """
    flow_kg_s = 100.0 * KG_PER_LB
    assert engine_weight_drela_kg(flow_kg_s, 30.0, 5.0) == pytest.approx(
        1.10 * 3364.4 * KG_PER_LB, rel=1e-9
    )
    hand_kg = 1.10 * 3364.4 * KG_PER_LB
    assert hand_kg == pytest.approx(1678.67, abs=0.005)
    expected_lb = 1.10 * 0.5 * (1684.5 + 17.7 * 40.0 / 30.0 + 1662.2 * 2.0**1.2)
    assert engine_weight_drela_kg(0.5 * flow_kg_s, 40.0, 10.0) == pytest.approx(
        expected_lb * KG_PER_LB, rel=1e-9
    )


def test_tech_factor_scales_linearly():
    """The technology factor multiplies the weight and nothing else."""
    base = engine_weight_drela_kg(40.0, 32.0, 5.7)
    assert engine_weight_drela_kg(40.0, 32.0, 5.7, 1.081) == pytest.approx(1.081 * base, rel=1e-14)
    # Linear in the core flow (eq. 1).
    assert engine_weight_drela_kg(80.0, 32.0, 5.7) == pytest.approx(2.0 * base, rel=1e-14)


@pytest.mark.parametrize(
    ("d_in", "bpr", "expected_kg"),
    [(68.3, 5.7, 189.798), (78.0, 11.0, 253.742)],
)
def test_nacelle_hand_calculation(d_in, bpr, expected_kg):
    """Drela eqs. 21-30 by hand (design session values printed to 6 significant digits).

    Tolerance 5e-4 kg, half a unit of the last printed digit: 189.798 is the rounding of
    189.7977, 1.6e-6 relative away, so the spec's 1e-6 relative is below the rounding itself.

    68.3 in, BPR 5.7: S_nace = 12 (5.6917/2)**2 = 97.185 ft2; inlet 0.4 S (2.5 + 0.0238 x 68.3)
    = 160.38 lb; fan cowl 0.2 S 1.9 = 36.93 lb; exit 0.4 S (2.5 + 0.0363 x 68.3) = 193.57 lb;
    d_LPC = 5.6917/sqrt(6.7) ft, A_core = 12 (d_LPC/2)**2 = 14.505 ft2, x 1.9 = 27.56 lb;
    total 418.43 lb = 189.798 kg.
    """
    assert nacelle_weight_drela_kg(d_in * IN_TO_M, bpr) == pytest.approx(expected_kg, abs=5e-4)


def test_nacelle_core_cowl_term():
    """Only the core cowl depends on BPR: the difference of two BPRs is that term alone."""
    d_m = 68.3 * IN_TO_M
    d_ft = 68.3 / 12.0
    core_lb = lambda bpr: 12.0 * (0.5 * d_ft / math.sqrt(1.0 + bpr)) ** 2 * 1.9  # noqa: E731
    difference_kg = (core_lb(5.7) - core_lb(11.0)) * KG_PER_LB
    assert nacelle_weight_drela_kg(d_m, 5.7) - nacelle_weight_drela_kg(d_m, 11.0) == (
        pytest.approx(difference_kg, rel=1e-9)
    )


def test_pylon_hand_calculation():
    """0.10 (2454.8 + 189.798) = 264.4598 kg (Drela eq. 32)."""
    assert pylon_weight_drela_kg(2454.8, 189.798) == pytest.approx(264.460, rel=1e-6)


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf])
def test_invalid_inputs_raise(bad):
    """Every input must be finite and > 0."""
    for call, match in (
        (lambda: engine_weight_drela_kg(bad, 30.0, 5.0), "core_corrected_flow_kg_s"),
        (lambda: engine_weight_drela_kg(40.0, bad, 5.0), "opr"),
        (lambda: engine_weight_drela_kg(40.0, 30.0, bad), "bpr"),
        (lambda: engine_weight_drela_kg(40.0, 30.0, 5.0, bad), "tech_factor"),
        (lambda: nacelle_weight_drela_kg(bad, 5.0), "fan_diameter_m"),
        (lambda: nacelle_weight_drela_kg(1.7, bad), "bpr"),
        (lambda: pylon_weight_drela_kg(bad, 190.0), "engine_weight_kg"),
        (lambda: pylon_weight_drela_kg(2400.0, bad), "nacelle_weight_kg"),
    ):
        with pytest.raises(ValueError, match=match):
            call()
