"""Coupled A320 model against step spec #29 *Validation*.

Reference values are hand values of the design session (17 Dec 2026) built from the reference
files, the #20 LEAP prediction (``tests/aircraft/propulsion/test_engine.py``) and the certificate
data of ``config/reference``; each tolerance is the one of *Validation* unless stated. The MDA
results of the uncalibrated model are printed (run with ``-s``), not asserted: the knobs are
provisional until #30.
"""

import math
from pathlib import Path

import pytest

from mdo.aircraft.model import (
    DESIGN_VARIABLES,
    ENGINE_OF_VARIANT,
    GeometryDiscipline,
    ModelKnobs,
    build_aircraft,
    propulsion_group_weight_kg,
    solve_aircraft,
    toc_thrust_n,
)
from mdo.aircraft.weights import WingWeightReference
from mdo.common.data import load
from mdo.common.units import M_PER_IN, N_PER_LBF
from mdo.core.errors import MDANotConverged
from mdo.core.mda import n2_report

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "config" / "reference"
FIXED_POINT_TOL = 1e-7  # *Validation*: re-evaluated outputs; 10x the MDA tolerance 1e-8


def _identity():
    return load(REFERENCE_DIR / "a320_identity.yaml")


def _fixed_point_error(problem, values):
    """Largest change of any discipline output when re-evaluated at ``values``.

    Relative in the core's sense (``mdo.core.mda.MDA._residual``): ``|new - old| / max(|old|,
    ref)``, so an output near zero (``cd_wave``) is scaled by its declared ``ref``. A discipline
    whose inputs are not all in ``values`` (the state of an MDA stopped inside an earlier block)
    is skipped; the number of disciplines checked is returned with the error.
    """
    worst = 0.0
    checked = 0
    for discipline in problem.disciplines:
        if any(variable.name not in values for variable in discipline.inputs):
            continue
        checked += 1
        outputs = discipline.evaluate(values)
        for name, new in outputs.items():
            if name not in values:
                return math.inf, checked  # an output never written is not a fixed point
            old = float(values[name])
            scale = max(abs(old), problem.variables[name].ref)
            worst = max(worst, abs(float(new) - old) / scale)
    return worst, checked


def _feedback_names(problem, order):
    """Couplings produced by a discipline and consumed by one earlier in ``order``."""
    by_name = {d.name: d for d in problem.disciplines}
    position = {name: i for i, name in enumerate(order)}
    consumers: dict[str, list[str]] = {}
    for d in problem.disciplines:
        for variable in d.inputs:
            consumers.setdefault(variable.name, []).append(d.name)
    names = set()
    for producer in order:
        for variable in by_name[producer].outputs:
            for consumer in consumers.get(variable.name, []):
                if position[consumer] < position[producer]:
                    names.add(variable.name)
    return names


@pytest.mark.parametrize(
    ("variant", "fan_in", "clearance_m", "capacity_kg"),
    [("ceo", 68.3, 0.580, 19004.065), ("neo", 78.0, 0.465, 18624.125)],
)
def test_geometry_discipline_a320(variant, fan_in, clearance_m, capacity_kg):
    """A320 wing: span, nacelle clearance and fuel capacity.

    Span = sqrt(AR S); clearance of the real fan (#16, 3 digits); capacity = usable volume x
    785 kg/m**3 at the A320 wing (Torenbeek ratio 1 by construction, #26).
    """
    w = _identity().wing
    discipline = GeometryDiscipline(variant, REFERENCE_DIR)
    out = discipline.evaluate(
        {
            "wing_area_m2": w.area_m2,
            "aspect_ratio": w.aspect_ratio_nd,
            "sweep_c4_rad": w.sweep_c4_rad,
            "thickness_mean": w.thickness_mean_nd,
            "fan_diameter_m": fan_in * M_PER_IN,
        }
    )
    assert out["span_m"] == pytest.approx(math.sqrt(9.4 * 122.4), rel=1e-6)
    assert out["span_m"] == pytest.approx(33.919906, rel=1e-6)
    assert out["span_total_m"] == pytest.approx(35.809906, rel=1e-6)
    assert out["nacelle_clearance_m"] == pytest.approx(clearance_m, abs=5e-4)  # 3 digits
    assert out["fuel_capacity_kg"] == pytest.approx(capacity_kg, rel=1e-6)
    with pytest.raises(ValueError, match="variant must be one of"):
        GeometryDiscipline("a321neo", REFERENCE_DIR)


def test_toc_thrust():
    """CFM56: 5 630 lbf published (1e-9); LEAP: 4 930 +- 25 lbf, the #20 prediction."""
    assert toc_thrust_n("cfm56_5b4", REFERENCE_DIR) == pytest.approx(5630.0 * N_PER_LBF, rel=1e-9)
    assert toc_thrust_n("cfm56_5b4", REFERENCE_DIR) == pytest.approx(25043.49, abs=0.005)
    leap_lbf = toc_thrust_n("leap_1a26", REFERENCE_DIR) / N_PER_LBF
    print(f"\nLEAP-1A26 TOC thrust: {leap_lbf:.1f} lbf")
    assert leap_lbf == pytest.approx(4930.0, abs=25.0)
    assert ENGINE_OF_VARIANT == {"ceo": "cfm56_5b4", "neo": "leap_1a26"}
    with pytest.raises(ValueError, match="engine must be one of"):
        toc_thrust_n("cfm56_7b", REFERENCE_DIR)


def test_propulsion_group_weight():
    """2 (2 454.80 certificate engine + 189.80 nacelle + 264.46 pylon) = 5 818.11 +- 0.01 kg."""
    expected_kg = 2.0 * (2454.80 + 189.80 + 264.46)
    assert propulsion_group_weight_kg("cfm56_5b4", REFERENCE_DIR) == pytest.approx(
        expected_kg, abs=0.01
    )


def test_provisional_w_rest():
    """The provisional w_rest literal follows #20 and the reference files (0.01 kg).

    w_rest = chart-implied ceo OEW (MZFW - payload of A, 78 t sharklet chart) - reference wing -
    CFM56 propulsion group.
    """
    identity = _identity()
    ceo = load(REFERENCE_DIR / "a320ceo.yaml")
    chart = load(REFERENCE_DIR / "a320_airbus_ac.yaml").payload_range.ceo_sharklet.mtow_78000
    oew_kg = ceo.weights_max.mzfw_kg - chart.A.payload_kg
    assert oew_kg == pytest.approx(42950.0, abs=1e-6)
    wing_kg = WingWeightReference.from_reference(identity, ceo).wing_weight_kg
    expected_kg = oew_kg - wing_kg - propulsion_group_weight_kg("cfm56_5b4", REFERENCE_DIR)
    assert ModelKnobs().w_rest_kg == pytest.approx(expected_kg, abs=0.01)


def test_ceo_point_a_converges():
    """Fixed ceo at point A converges with Gauss-Seidel at tol 1e-8 (uncalibrated range printed)."""
    problem = build_aircraft("ceo", "fixed", "A", REFERENCE_DIR)
    assert problem.design_variables == ()
    assert set(problem.parameters) == {*DESIGN_VARIABLES, "thrust_toc_n"}
    result = solve_aircraft(problem)
    assert result.converged
    assert result.values["mtow_kg"] == 78000.0  # certificate weight, exact by construction
    airbus_nm = load(REFERENCE_DIR / "a320_airbus_ac.yaml").payload_range.ceo_sharklet
    airbus_nm = airbus_nm.mtow_78000.A.range_m / 1852.0
    range_nm = result.values["range_m"] / 1852.0
    print(
        f"\nceo A: {result.iterations} iterations, range {range_nm:.0f} NM "
        f"(Airbus {airbus_nm:.0f} NM, uncalibrated {range_nm / airbus_nm - 1:+.1%})"
    )


def test_fixed_point_property():
    """The converged state is a fixed point of every discipline (1e-7).

    Negative control: the state of a 1-iteration MDANotConverged fails the same check.
    """
    problem = build_aircraft("ceo", "fixed", "A", REFERENCE_DIR)
    result = solve_aircraft(problem)
    error, checked = _fixed_point_error(problem, result.values)
    assert checked == len(problem.disciplines)
    assert error <= FIXED_POINT_TOL
    with pytest.raises(MDANotConverged) as caught:
        solve_aircraft(problem, max_iter=1)
    assert not caught.value.result.converged
    error, checked = _fixed_point_error(problem, caught.value.result.values)
    assert checked >= 1
    assert error > FIXED_POINT_TOL


def test_fixed_mode_n2():
    """Fixed mode: 2 feedbacks after reordering, on mach_v2 and cl_cruise (spec *Traps*)."""
    problem = build_aircraft("ceo", "fixed", "A", REFERENCE_DIR)
    report = n2_report(problem)
    assert report.feedbacks_reordered == 2
    assert _feedback_names(problem, report.reordered) == {"mach_v2", "cl_cruise"}
