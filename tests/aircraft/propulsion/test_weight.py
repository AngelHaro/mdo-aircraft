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
    """Drela eqs. 21-30 by hand, collapsed to one bracket, at 1e-9 relative (round-off).

    With d in inches, S_nace = 12 (d/24)**2 = d**2/48 ft2 and A_core = S_nace/(1 + BPR) (d_LPC =
    d/sqrt(1 + BPR)), so W [lb] = S_nace [0.4 (2.5 + 0.0238 d) + 0.2 x 1.9 + 0.4 (2.5 + 0.0363 d)
    + 1.9/(1 + BPR)] = S_nace [2.38 + 0.02404 d + 1.9/(1 + BPR)]. 68.3 in, BPR 5.7: 97.1852 ft2 x
    4.305514 lb/ft2 = 418.436 lb = 189.7977 kg. The design session printed these values to 6
    significant digits (189.798, 253.742); the hand values round to them.
    """
    s_nace_ft2 = d_in**2 / 48.0
    hand_kg = s_nace_ft2 * (2.38 + 0.02404 * d_in + 1.9 / (1.0 + bpr)) * KG_PER_LB
    assert nacelle_weight_drela_kg(d_in * IN_TO_M, bpr) == pytest.approx(hand_kg, rel=1e-9)
    assert round(hand_kg, 3) == expected_kg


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
