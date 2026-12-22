"""The two drag-divergence laws compared on aircraft data (SPECIFICATIONS §2.11).

Questions 1 and 2 use Torenbeek eq. 7-38 and question 3 Korn's equation. :func:`fit_law` fits
each law to the 29 aircraft of Ciornei (2005) and :func:`sweep_trend` gives its trend with sweep.
:func:`chart_errors`, :func:`jfk_den_gain` and :func:`question2_optimum` solve questions 1 and 2
again with the law of a :class:`~mdo.aircraft.model.RemodelSettings`, the calibration unchanged:
the code of those questions is frozen since gate G4 and takes no settings. Contract:
``docs/knowledge/spec/2.11-question3.md``, *Drag-divergence law*; study:
``studies/x_drag_law/run.py``.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal

from mdo.aircraft.aero.drag import drag_divergence_mach, korn_drag_divergence_mach, korn_kappa
from mdo.aircraft.calibration import (
    CHARTS,
    _golden_section,
    _reference,
    chart_weights,
    m_star_for_mdd,
)
from mdo.aircraft.mission_set import MissionMix, MissionSet
from mdo.aircraft.model import (
    ModelKnobs,
    RemodelSettings,
    build_aircraft,
    solve_aircraft,
    toc_thrust_n,
)
from mdo.aircraft.question1 import _apparent_k_m, _chart_name, decomposition_mission
from mdo.aircraft.question2 import (
    H_MIN_BASE_M,
    N_STARTS,
    SEED,
    THRUST_TOC_BOUNDS,
    Q2Point,
    best_start,
)
from mdo.aircraft.question2_mix import _driver, mix_point_from_result, mix_problem
from mdo.aircraft.weights import CertificateWeights
from mdo.common.units import M_PER_NM
from mdo.core.drivers import DriverOptions, multistart
from mdo.core.problem import Problem

Law = Literal["torenbeek", "korn", "torenbeek_1988"]
"""``torenbeek_1988``: the form Ciornei (2005) evaluates; only in the fit and the trend."""

CONSTANT_BOUNDS: tuple[float, float] = (0.75, 1.60)
"""Search interval of M* and kappa (step spec #145, *Interfaces*)."""

_CONSTANT_XTOL = 1e-10  # golden-section bracket at which the fit stops
_BOUND_MARGIN = 1e-6  # a constant this close to a bound is the bound, not a minimum
_SWEEP_UNIT_RAD = math.radians(10.0)  # the slope of the error is per 10 deg
_MDD_LOWER = 0.40  # lower end of the M_DD bracket, as in aero/drag.py
_MDD_XTOL = 1e-12  # bracket width at which the M_DD bisection stops


@dataclass(frozen=True)
class LawFit:
    """One law fitted to the 29 aircraft, one constant per airfoil class."""

    constants: Mapping[str, float]  # airfoil class -> M* or kappa
    rms_error: float  # of M_DD, law - data
    sweep_slope_per_10deg: float  # within-class slope of the error
    sweep_slope_se: float
    errors: tuple[float, ...]  # law - data, in the order of the file


def _torenbeek_1988_mach(
    thickness_ratio: float, cl: float, sweep_c4_rad: float, m_star: float
) -> float:
    """Drag-divergence Mach of Torenbeek's law as Ciornei (2005) writes it.

    Root in M of ``t/c = 0.30 c {[1 - ((5 + x**2)/(5 + p**2))**3.5] sqrt(1 - x**2)/x**2}**(2/3)``
    with ``c = cos L_c4``, ``x = M sqrt(c)`` and ``p = m_star - cl/4`` (Ciornei 2005, eq. 2.6 with
    exponent 0.5 and eqs. 3.2 to 3.4). The right side falls with M and vanishes at x = min(p, 1),
    so the root is unique; it is found by bisection.

    Raises
    ------
    ValueError
        No root at or above M = 0.40.
    """
    cos_sweep = math.cos(sweep_c4_rad)
    p = m_star - cl / 4.0

    def thickness(mach: float) -> float:
        x = mach * math.sqrt(cos_sweep)
        base = 1.0 - ((5.0 + x**2) / (5.0 + p**2)) ** 3.5
        return 0.30 * cos_sweep * (base * math.sqrt(1.0 - x**2) / x**2) ** (2.0 / 3.0)

    lower, upper = _MDD_LOWER, min(p, 1.0) / math.sqrt(cos_sweep) - 1e-9
    if not (upper > lower and thickness(lower) >= thickness_ratio):
        raise ValueError(
            f"no drag-divergence Mach >= {_MDD_LOWER} at m_star = {m_star!r}, cl = {cl!r}, "
            f"thickness_ratio = {thickness_ratio!r}"
        )
    while upper - lower > _MDD_XTOL:
        mid = 0.5 * (lower + upper)
        if thickness(mid) > thickness_ratio:
            lower = mid
        else:
            upper = mid
    return 0.5 * (lower + upper)


_MACH_DD: Mapping[str, Callable[[float, float, float, float], float]] = MappingProxyType(
    {
        "torenbeek": drag_divergence_mach,
        "korn": korn_drag_divergence_mach,
        "torenbeek_1988": _torenbeek_1988_mach,
    }
)
"""M_DD of each law from (t/c, C_L, quarter-chord sweep in rad, M* or kappa)."""


def _mach_function(law: Law) -> Callable[[float, float, float, float], float]:
    if law not in _MACH_DD:
        raise ValueError(f"law must be one of {tuple(_MACH_DD)}, got {law!r}")
    return _MACH_DD[law]


def datum_constant(law: Law, reference_dir: str | os.PathLike[str] = "config/reference") -> float:
    """M* or kappa that puts the A320 wing at the published drag-divergence datum.

    The datum is ``drag_divergence`` of ``a320_design_data.yaml`` (M_DD 0.82 at C_L 0.46), the one
    that calibrated ``m_star``.

    Parameters
    ----------
    law : {"torenbeek", "korn", "torenbeek_1988"}
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    float

    Raises
    ------
    ValueError
        Unknown law.
    """
    _mach_function(law)
    if law == "torenbeek":
        return m_star_for_mdd(reference_dir)
    wing = _reference(reference_dir, "a320_identity.yaml").wing
    datum = _reference(reference_dir, "a320_design_data.yaml").drag_divergence
    mach, cl = float(datum.mach_nd), float(datum.cl_nd)
    thickness, sweep_rad = float(wing.thickness_mean_nd), float(wing.sweep_c4_rad)
    if law == "korn":
        return korn_kappa(mach, thickness, cl, sweep_rad)
    # The equation of _torenbeek_1988_mach solved for p = m_star - cl/4.
    cos_sweep = math.cos(sweep_rad)
    x2 = mach**2 * cos_sweep
    base = (thickness / (0.30 * cos_sweep)) ** 1.5 * x2 / math.sqrt(1.0 - x2)
    return math.sqrt((5.0 + x2) / (1.0 - base) ** (1.0 / 3.5) - 5.0) + cl / 4.0


def fit_law(law: Law, aircraft: Any) -> LawFit:
    """Fit a law to aircraft data: least squares of M_DD, one constant per airfoil class.

    The slope of the error with sweep is taken within the classes: with d = sweep/10 deg and
    r = error, both minus their class mean, ``b = sum(d r)/sum(d**2)`` and its standard error is
    ``sqrt(sum((r - b d)**2)/(n - n_classes - 1)/sum(d**2))`` (least squares with one intercept
    per class).

    Parameters
    ----------
    law : {"torenbeek", "korn", "torenbeek_1988"}
    aircraft : Any
        ``config/drag_law/ciornei_2005.yaml`` as :func:`mdo.common.data.load` returns it, or any
        object with the sequences ``aircraft``, ``airfoil_class``, ``thickness_mean_nd``,
        ``sweep_c4_rad``, ``cl_cruise_nd`` and ``mach_dd_nd``.

    Returns
    -------
    LawFit

    Raises
    ------
    ValueError
        Lists of different length, an unknown law, a number that is not finite, too few aircraft
        for the standard error, or a class whose best constant is outside ``CONSTANT_BOUNDS``.
    """
    mach_dd = _mach_function(law)
    names = (
        "aircraft",
        "airfoil_class",
        "thickness_mean_nd",
        "sweep_c4_rad",
        "cl_cruise_nd",
        "mach_dd_nd",
    )
    lengths = {name: len(getattr(aircraft, name)) for name in names}
    if len(set(lengths.values())) != 1:
        raise ValueError(f"the lists must have the same length, got {lengths}")
    for name in names[2:]:
        for aircraft_name, value in zip(aircraft.aircraft, getattr(aircraft, name), strict=True):
            if not math.isfinite(value):
                raise ValueError(f"{name} of {aircraft_name} must be finite, got {value!r}")
    members: dict[str, list[int]] = {}
    for i, airfoil_class in enumerate(aircraft.airfoil_class):
        members.setdefault(airfoil_class, []).append(i)
    freedom = lengths["aircraft"] - len(members) - 1
    if freedom < 1:
        raise ValueError(f"too few aircraft: {lengths['aircraft']} in {len(members)} classes")

    def error(i: int, constant: float) -> float:
        mach = mach_dd(
            aircraft.thickness_mean_nd[i],
            aircraft.cl_cruise_nd[i],
            aircraft.sweep_c4_rad[i],
            constant,
        )
        return mach - aircraft.mach_dd_nd[i]

    def squares(indices: Sequence[int], constant: float) -> float:
        try:
            return sum(error(i, constant) ** 2 for i in indices)
        except ValueError:  # constant too low for the law to have a root: search above it
            return math.inf

    constants = {
        name: _golden_section(
            lambda constant, indices=indices: squares(indices, constant),
            *CONSTANT_BOUNDS,
            _CONSTANT_XTOL,
        )
        for name, indices in members.items()
    }
    lower, upper = CONSTANT_BOUNDS
    for name, constant in constants.items():
        if not lower + _BOUND_MARGIN < constant < upper - _BOUND_MARGIN:
            raise ValueError(f"{name}: no best constant of {law} inside {CONSTANT_BOUNDS}")
    errors = tuple(error(i, constants[name]) for i, name in enumerate(aircraft.airfoil_class))
    d, r = [0.0] * len(errors), [0.0] * len(errors)
    for indices in members.values():
        sweep_mean = sum(aircraft.sweep_c4_rad[i] for i in indices) / len(indices)
        error_mean = sum(errors[i] for i in indices) / len(indices)
        for i in indices:
            d[i] = (aircraft.sweep_c4_rad[i] - sweep_mean) / _SWEEP_UNIT_RAD
            r[i] = errors[i] - error_mean
    d_squares = sum(di**2 for di in d)
    slope = sum(di * ri for di, ri in zip(d, r, strict=True)) / d_squares
    residual = sum((ri - slope * di) ** 2 for di, ri in zip(d, r, strict=True))
    return LawFit(
        constants=MappingProxyType(constants),
        rms_error=math.sqrt(sum(e**2 for e in errors) / len(errors)),
        sweep_slope_per_10deg=slope,
        sweep_slope_se=math.sqrt(residual / freedom / d_squares),
        errors=errors,
    )


def sweep_trend(
    law: Law, constant: float, thickness_mean: float, cl: float, sweeps_rad: Sequence[float]
) -> tuple[float, ...]:
    """Drag-divergence Mach of a law at each sweep, everything else fixed.

    Parameters
    ----------
    law : {"torenbeek", "korn", "torenbeek_1988"}
    constant : float
        M* (the two forms of Torenbeek's law) or kappa (Korn).
    thickness_mean : float
        Mean t/c of the wing.
    cl : float
        Lift coefficient.
    sweeps_rad : Sequence[float]
        Quarter-chord sweeps.

    Returns
    -------
    tuple of float

    Raises
    ------
    ValueError
        Unknown law, or no drag-divergence Mach at a sweep.
    """
    mach_dd = _mach_function(law)
    return tuple(mach_dd(thickness_mean, cl, sweep_rad, constant) for sweep_rad in sweeps_rad)


def chart_errors(
    knobs: ModelKnobs,
    settings: RemodelSettings,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> dict[str, float]:
    """Relative range error at every point of the ceo and neo charts, with ``settings``.

    As :func:`~mdo.aircraft.calibration.chart_range_m`: fixed mode, weights of
    :func:`~mdo.aircraft.calibration.chart_weights` and the MLW of the certificate.

    Parameters
    ----------
    knobs : ModelKnobs
        Calibrated knobs.
    settings : RemodelSettings
        ``RemodelSettings()`` for Torenbeek's law; with ``kappa`` for Korn's.
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    dict of str to float
        Model over Airbus range minus 1, by point name (``"chart_ceo_78_A"``), as in
        ``results/q1_validation/prediction.json``.

    Raises
    ------
    MDANotConverged
        An MDA does not converge.
    """
    errors = {}
    for variant, mtow_t in CHARTS:
        chart = chart_weights(variant, mtow_t, reference_dir)
        certificate = _reference(reference_dir, f"a320{variant}.yaml").weights_max
        weights = CertificateWeights(
            mtow_kg=chart.mtow_kg, mlw_kg=float(certificate.mlw_kg), mzfw_kg=chart.mzfw_kg
        )
        for point, airbus_m in chart.range_m.items():
            problem = build_aircraft(
                variant,
                "fixed",
                point,
                reference_dir=reference_dir,
                knobs=knobs,
                weights=weights,
                settings=settings,
            )
            range_m = float(solve_aircraft(problem).values["range_m"])
            errors[_chart_name(variant, mtow_t, point)] = range_m / airbus_m - 1.0
    return errors


def k_ratio_error_points(
    errors: Mapping[str, float], reference_dir: str | os.PathLike[str] = "config/reference"
) -> float:
    """Error of the neo / ceo ratio of apparent range parameters, model minus Airbus.

    The quantity of gate G3 (``k_ratio_error_points`` of
    :class:`~mdo.aircraft.question1.NeoPrediction`), from the ranges of the 73.5 t charts.

    Parameters
    ----------
    errors : Mapping[str, float]
        Result of :func:`chart_errors`.
    reference_dir : str or os.PathLike

    Returns
    -------
    float
        Percentage points.
    """
    ranges_nm = {}
    for variant, mtow_t in CHARTS:
        for point, airbus_m in chart_weights(variant, mtow_t, reference_dir).range_m.items():
            name = _chart_name(variant, mtow_t, point)
            airbus_nm = airbus_m / M_PER_NM
            ranges_nm[name] = (airbus_nm * (1.0 + errors[name]), airbus_nm)
    k_app_m = _apparent_k_m(ranges_nm, reference_dir)
    model = k_app_m["model_neo"] / k_app_m["model_ceo"]
    return 100.0 * (model - k_app_m["airbus_neo"] / k_app_m["airbus_ceo"])


def jfk_den_gain(
    knobs: ModelKnobs,
    settings: RemodelSettings,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> float:
    """Trip fuel of the neo against the ceo on JFK-DEN, with ``settings``.

    Both fly :func:`~mdo.aircraft.question1.decomposition_mission`, the mission of the gain split
    of question 1.

    Parameters
    ----------
    knobs, settings, reference_dir
        As :func:`chart_errors`.

    Returns
    -------
    float
        neo / ceo - 1, percent.

    Raises
    ------
    MDANotConverged
        An MDA does not converge.
    """
    mission = decomposition_mission(reference_dir)

    def trip_fuel_kg(variant: Literal["ceo", "neo"]) -> float:
        problem = build_aircraft(
            variant,
            "fixed",
            "design",
            reference_dir=reference_dir,
            knobs=knobs,
            design_payload_kg=mission.payload_kg,
            design_range_m=mission.range_m,
            settings=settings,
        )
        return float(solve_aircraft(problem).values["trip_fuel_kg"])

    return 100.0 * (trip_fuel_kg("neo") / trip_fuel_kg("ceo") - 1.0)


def question2_optimum(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    reference_dir: str | os.PathLike[str] = "config/reference",
) -> Q2Point:
    """Optimum engine of question 2 on the mix, with ``settings`` in every mission.

    The problem, starts, driver options and choice of the best start are those of
    :func:`~mdo.aircraft.question2_mix.optimise_mix` (10 starts, seed 0). About 10 s.

    Parameters
    ----------
    knobs, settings, reference_dir
        As :func:`chart_errors`, the knobs with the neo calibration file.
    mix : MissionMix
        Missions of the objective and the two requirement missions.

    Returns
    -------
    Q2Point

    Raises
    ------
    ValueError
        No start converged.
    """
    leap_n = toc_thrust_n("leap_1a26", reference_dir)
    bounds_n = (THRUST_TOC_BOUNDS[0] * leap_n, THRUST_TOC_BOUNDS[1] * leap_n)
    base = mix_problem(knobs, mix, reference_dir=reference_dir)
    problem = Problem(
        [MissionSet(mix, knobs, bounds_n, reference_dir, settings=settings)],
        base.design_variables,
        base.objective,
        base.constraints,
        base.parameters,
        name=base.name,
    )
    results = multistart(_driver(problem, DriverOptions()), N_STARTS, SEED)
    points = [mix_point_from_result(result, problem, H_MIN_BASE_M) for result in results]
    converged = [point for point in points if point.converged]
    if not converged:
        raise ValueError(f"no start of {N_STARTS} converged")
    return best_start(converged)
