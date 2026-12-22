"""The two drag-divergence laws against step spec #145, *Validation*.

Independent oracles: the fit Ciornei (2005) publishes for his form of Torenbeek's law, and the
closed-form least squares of Korn's equation, linear in kappa. The other numbers are those of the
design session.
"""

import math
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from mdo.aircraft.aero.drag import drag_divergence_mach, korn_drag_divergence_mach
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.drag_law import datum_constant, fit_law, sweep_trend
from mdo.common.data import load

REPO_DIR = Path(__file__).resolve().parents[2]
REFERENCE_DIR = REPO_DIR / "config" / "reference"
CALIBRATION_DIR = REPO_DIR / "config" / "calibration"
CLASSES = ("conventional", "peaky", "older_supercritical", "modern_supercritical")
LISTS = (
    "aircraft",
    "airfoil_class",
    "thickness_mean_nd",
    "sweep_c4_rad",
    "cl_cruise_nd",
    "mach_dd_nd",
)
LAWS = ("torenbeek", "korn", "torenbeek_1988")
ABS_FIT = 1e-5  # step spec #145, P1; the table is printed to 1e-6
# Step spec #145, Validation: constants in the order of CLASSES, RMS, slope, standard error.
FITS = {
    "torenbeek": ((1.032751, 1.238067, 1.166740, 1.231900), 0.054176, -0.053640, 0.014291),
    "korn": ((0.848324, 0.912514, 0.893657, 0.912988), 0.037937, -0.006153, 0.012567),
    "torenbeek_1988": ((0.997621, 1.168151, 1.112302, 1.156163), 0.043754, -0.029636, 0.013251),
}
THICKNESS, CL = 0.119, 0.46  # A320 wing at the drag_divergence datum


@pytest.fixture(scope="module")
def aircraft():
    return load(REPO_DIR / "config" / "drag_law" / "ciornei_2005.yaml")


def _changed(data, **changes):
    return SimpleNamespace(**{name: getattr(data, name) for name in LISTS} | changes)


def _ciornei_thickness(mach, cos_sweep, cl, m_star):
    """t/c of Ciornei (2005) eq. 3.4 (eq. 2.6 with exponent 0.5), written out again here."""
    x = mach * np.sqrt(cos_sweep)
    p = m_star - 0.25 * cl
    bracket = 1.0 - ((5.0 + x * x) / (5.0 + p * p)) ** 3.5
    return 0.30 * cos_sweep * np.cbrt((bracket * np.sqrt(1.0 - x * x) / (x * x)) ** 2)


def test_data_file(aircraft):
    """29 aircraft in every list, 8 / 6 / 8 / 7 per class, and the A321 at the datum."""
    assert {len(getattr(aircraft, name)) for name in LISTS} == {29}
    assert len(set(aircraft.aircraft)) == 29
    assert Counter(aircraft.airfoil_class) == dict(zip(CLASSES, (8, 6, 8, 7), strict=True))
    i = aircraft.aircraft.index("Airbus A321-200")
    datum = load(REFERENCE_DIR / "a320_design_data.yaml").drag_divergence
    assert (aircraft.mach_dd_nd[i], aircraft.cl_cruise_nd[i]) == (datum.mach_nd, datum.cl_nd)
    assert math.degrees(aircraft.sweep_c4_rad[i]) == pytest.approx(25.0, rel=1e-12)


@pytest.mark.parametrize("law", LAWS)
def test_fit_values(law, aircraft):
    """The table of the step spec, and the RMS that belongs to the reported errors."""
    fit = fit_law(law, aircraft)
    constants, rms_error, slope, slope_se = FITS[law]
    expected = dict(zip(CLASSES, constants, strict=True))
    assert dict(fit.constants) == pytest.approx(expected, abs=ABS_FIT)
    assert fit.rms_error == pytest.approx(rms_error, abs=ABS_FIT)
    assert fit.sweep_slope_per_10deg == pytest.approx(slope, abs=ABS_FIT)
    assert fit.sweep_slope_se == pytest.approx(slope_se, abs=ABS_FIT)
    assert len(fit.errors) == 29
    # Order and sign (law - data) of the errors: the A321 row, from the law itself.
    i = aircraft.aircraft.index("Airbus A321-200")
    mach = sweep_trend(
        law, fit.constants["modern_supercritical"], THICKNESS, CL, [aircraft.sweep_c4_rad[i]]
    )[0]
    assert fit.errors[i] == pytest.approx(mach - 0.82, abs=1e-12)


def test_slope_is_a_regression(aircraft):
    """Slope and standard error equal a least squares with one intercept per class (numpy)."""
    fit = fit_law("korn", aircraft)
    sweep = np.degrees(aircraft.sweep_c4_rad) / 10.0
    dummies = [[float(name == c) for name in aircraft.airfoil_class] for c in CLASSES]
    matrix = np.column_stack([sweep, *dummies])
    solution, squares, _, _ = np.linalg.lstsq(matrix, np.array(fit.errors))
    covariance = squares[0] / (29 - 5) * np.linalg.inv(matrix.T @ matrix)
    assert fit.sweep_slope_per_10deg == pytest.approx(solution[0], rel=1e-9)  # round-off
    assert fit.sweep_slope_se == pytest.approx(math.sqrt(covariance[0, 0]), rel=1e-9)


@pytest.mark.parametrize("law", LAWS)
def test_fit_recovers_constant(law, aircraft):
    """Data made with a law and known constants: they come back, with no error and no slope."""
    known = dict(zip(CLASSES, (1.02, 1.21, 1.12, 1.17), strict=True))
    if law == "korn":
        known = dict(zip(CLASSES, (0.85, 0.91, 0.89, 0.95), strict=True))
    mach_dd = tuple(
        sweep_trend(law, known[name], thickness, cl, [sweep_rad])[0]
        for name, thickness, cl, sweep_rad in zip(
            aircraft.airfoil_class,
            aircraft.thickness_mean_nd,
            aircraft.cl_cruise_nd,
            aircraft.sweep_c4_rad,
            strict=True,
        )
    )
    fit = fit_law(law, _changed(aircraft, mach_dd_nd=mach_dd))
    # The search stops at 1e-10; the bisection of M_DD at 1e-12.
    assert dict(fit.constants) == pytest.approx(known, abs=1e-8)
    assert fit.rms_error == pytest.approx(0.0, abs=1e-8)
    assert fit.sweep_slope_per_10deg == pytest.approx(0.0, abs=1e-8)
    assert max(map(abs, fit.errors)) < 1e-8


def test_published_fit(aircraft):
    """Ciornei (2005), section 4 and appendix D: M* per class fitted on t/c, RMS error 2.49 %.

    It checks the data file with nothing of the package but the loader.
    """
    mach = np.array(aircraft.mach_dd_nd)
    cos_sweep = np.cos(aircraft.sweep_c4_rad)
    cl = np.array(aircraft.cl_cruise_nd)
    thickness = np.array(aircraft.thickness_mean_nd)
    classes = np.array(aircraft.airfoil_class)
    grid = np.arange(0.90, 1.30, 1e-4)  # step 20 times below the tolerance of M*
    published = dict(zip(CLASSES, (0.991, 1.158, 1.098, 1.143), strict=True))
    total = 0.0
    for name, m_star in published.items():
        members = classes == name
        errors = (
            _ciornei_thickness(mach[members], cos_sweep[members], cl[members], grid[:, np.newaxis])
            - thickness[members]
        )
        squares = (errors**2).sum(axis=1)
        assert grid[squares.argmin()] == pytest.approx(m_star, abs=0.002)
        total += squares.min()
    assert 100.0 * math.sqrt(total / 29) == pytest.approx(2.49, abs=0.02)


def test_korn_closed_form(aircraft):
    """M_DD is linear in kappa: kappa = sum(y/c)/sum(1/c**2), y = M + (t/c)/c**2 + cl/(10 c**3)."""
    fit = fit_law("korn", aircraft)
    cos_sweep = np.cos(aircraft.sweep_c4_rad)
    y = (
        np.array(aircraft.mach_dd_nd)
        + np.array(aircraft.thickness_mean_nd) / cos_sweep**2
        + np.array(aircraft.cl_cruise_nd) / (10.0 * cos_sweep**3)
    )
    for name in CLASSES:
        members = np.array(aircraft.airfoil_class) == name
        c = cos_sweep[members]
        kappa = (y[members] / c).sum() / (1.0 / c**2).sum()
        assert fit.constants[name] == pytest.approx(kappa, rel=1e-7)  # step spec, Validation


def test_datum_constants():
    """Each constant gives M_DD 0.82 at C_L 0.46 on the A320 wing; values of the step spec."""
    constants = {law: datum_constant(law, REFERENCE_DIR) for law in LAWS}
    knobs = load_knobs(CALIBRATION_DIR / "ceo.yaml")
    assert constants["torenbeek"] == pytest.approx(knobs.m_star, rel=1e-9)
    assert constants["korn"] == pytest.approx(0.9306121, abs=1e-7)
    assert constants["torenbeek_1988"] == pytest.approx(1.195436, abs=1e-6)
    sweep_rad = load(REFERENCE_DIR / "a320_identity.yaml").wing.sweep_c4_rad
    for law, constant in constants.items():
        mach = sweep_trend(law, constant, THICKNESS, CL, [sweep_rad])[0]
        assert mach == pytest.approx(0.82, abs=1e-10)


def test_trend_signs():
    """From 20 to 30 deg M_DD falls with the form of the course notes and rises with the others."""
    sweeps_rad = [math.radians(sweep_deg) for sweep_deg in range(20, 31)]
    trends = {
        law: sweep_trend(law, datum_constant(law, REFERENCE_DIR), THICKNESS, CL, sweeps_rad)
        for law in LAWS
    }
    assert (np.diff(trends["torenbeek"]) < 0.0).all()
    assert (np.diff(trends["korn"]) > 0.0).all()
    assert (np.diff(trends["torenbeek_1988"]) > 0.0).all()
    # The public laws of the model, at 22 deg.
    m_star = datum_constant("torenbeek", REFERENCE_DIR)
    kappa = datum_constant("korn", REFERENCE_DIR)
    assert trends["torenbeek"][2] == drag_divergence_mach(THICKNESS, CL, sweeps_rad[2], m_star)
    assert trends["korn"][2] == korn_drag_divergence_mach(THICKNESS, CL, sweeps_rad[2], kappa)
    # Step spec, Validation, at 22, 25 and 28 deg.
    values = [trends["torenbeek_1988"][i] for i in (2, 5, 8)]
    assert values == pytest.approx([0.815776, 0.820050, 0.824861], abs=ABS_FIT)


def test_1988_form_inverts_the_published_equation():
    """The M_DD of the third law put back in Ciornei's eq. 3.4 gives the t/c it came from."""
    for sweep_deg in (0.0, 15.0, 35.0):
        sweep_rad = math.radians(sweep_deg)
        mach = sweep_trend("torenbeek_1988", 1.16, 0.11, 0.4, [sweep_rad])[0]
        # The slope of t/c with M is of order 1: 1e-10 is far above the bisection's 1e-12.
        assert _ciornei_thickness(mach, math.cos(sweep_rad), 0.4, 1.16) == pytest.approx(
            0.11, abs=1e-10
        )


def test_bad_lists_raise(aircraft):
    for name in LISTS:
        with pytest.raises(ValueError, match="same length"):
            fit_law("korn", _changed(aircraft, **{name: getattr(aircraft, name)[:-1]}))
    few = {name: getattr(aircraft, name)[:2] for name in LISTS}
    with pytest.raises(ValueError, match="too few"):
        fit_law("korn", SimpleNamespace(**few))
    with pytest.raises(ValueError, match="law must be one of"):
        fit_law("mason", aircraft)
    with pytest.raises(ValueError, match="no drag-divergence Mach"):
        sweep_trend("torenbeek_1988", 0.75, 0.30, 0.8, [0.4])
