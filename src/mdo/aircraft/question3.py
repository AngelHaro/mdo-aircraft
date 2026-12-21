"""Question 3: the remodelled A320, engine and wing chosen together (SPECIFICATIONS §2.11).

The A320neo airframe with LEAP-1A26 technology minimises the trip fuel averaged over the
stage-length mix of question 2, with the bypass ratio, the TOC thrust, the wing planform, its mean
thickness and the cruise point free, under the requirements the modelled neo meets. The weights
are *anchored* on the neo certificate, the drag divergence follows Korn's law and the landing lift
is set by the neo's approach speed (:class:`~mdo.aircraft.model.RemodelSettings`). Contract:
``docs/knowledge/spec/2.11-question3.md``; the balance constraints come in #117.
"""

from __future__ import annotations

import os
from pathlib import Path

from mdo.aircraft.aero.discipline import AeroDiscipline
from mdo.aircraft.aero.drag import korn_kappa
from mdo.aircraft.aero.highlift import APPROACH_FACTOR, cl_max
from mdo.aircraft.geometry import wing
from mdo.aircraft.mission_set import MissionMix, MissionSet
from mdo.aircraft.model import (
    DESIGN_VARIABLES,
    ModelKnobs,
    RemodelSettings,
    _reference_values,
    toc_thrust_n,
)
from mdo.aircraft.performance import stall_speed_mps
from mdo.aircraft.question2 import NEO_BPR, THRUST_TOC_BOUNDS
from mdo.common.data import load

Q3_VARIABLES: tuple[str, ...] = (*DESIGN_VARIABLES, "thrust_toc_n")
"""The design variables of question 3, in this order."""

ENGINE_VARIABLES: tuple[str, ...] = ("bpr", "thrust_toc_n")
"""The design variables of the reference problem: the engine alone on the A320 wing."""

EXTRA_OUTPUTS: tuple[str, ...] = (
    "block_time_s",
    "span_total_m",
    "wing_weight_kg",
    "mzfw_kg",
    "mlw_kg",
    "cl_max_landing",
)
"""Outputs of the design-range mission added to those of question 2."""

_MDA_TOL = 1e-8  # relative, SPECIFICATIONS §6
_MDA_MAX_ITER = 100


def _neo_design(reference_dir: str | os.PathLike[str]) -> dict[str, float]:
    """Return the neo of question 3: BPR 11, LEAP TOC thrust, A320 wing, M 0.78, FL350 (SI)."""
    a320 = _reference_values(str(Path(reference_dir).resolve()))[1]
    return {
        "bpr": NEO_BPR,
        **{name: a320[name] for name in DESIGN_VARIABLES if name != "bpr"},
        "thrust_toc_n": toc_thrust_n("leap_1a26", reference_dir),
    }


def _thrust_bounds_n(reference_dir: str | os.PathLike[str]) -> tuple[float, float]:
    """TOC thrust bounds per engine, N: those of question 2 around the LEAP-1A26."""
    leap_n = toc_thrust_n("leap_1a26", reference_dir)
    return (THRUST_TOC_BOUNDS[0] * leap_n, THRUST_TOC_BOUNDS[1] * leap_n)


def _mission_set(
    knobs: ModelKnobs,
    mix: MissionMix,
    settings: RemodelSettings,
    reference_dir: str | os.PathLike[str],
) -> MissionSet:
    """Return the mix in the anchored mode with every variable of :data:`Q3_VARIABLES` an input."""
    return MissionSet(
        mix,
        knobs,
        _thrust_bounds_n(reference_dir),
        reference_dir,
        inner_tol=_MDA_TOL,
        inner_max_iter=_MDA_MAX_ITER,
        mode="anchored",
        design_variables=DESIGN_VARIABLES,
        settings=settings,
        extra_outputs=EXTRA_OUTPUTS,
    )


def default_settings(
    knobs: ModelKnobs, reference_dir: str | os.PathLike[str] = "config/reference"
) -> RemodelSettings:
    """Return the settings of question 3 (``2.11-question3.md``, *Formulation*).

    ``kappa`` from :func:`~mdo.aircraft.aero.drag.korn_kappa` at the ``drag_divergence`` datum of
    ``a320_design_data.yaml`` (M_DD 0.82 at C_L 0.46) on the A320 wing of ``a320_identity.yaml``:
    the datum that calibrated M*, so no new datum enters. ``k_cl_max_landing`` = (V_REF of the
    model / V_REF of the AC)**2 at the weight of ``final_approach_speed.neo`` of
    ``a320_airbus_ac.yaml``, with V_REF = 1.23 VS1g (CS 25.125(b)(2)(i)) on the landing C_L,max of
    the A320 wing: the factor that puts the modelled neo at the published approach speed. The
    other factors are 1.

    Parameters
    ----------
    knobs : ModelKnobs
        Calibrated knobs (``m_star`` of the aerodynamics built for the landing C_L,max).
    reference_dir : str or os.PathLike
        Directory of the reference YAML files.

    Returns
    -------
    RemodelSettings
    """
    directory = Path(reference_dir)
    datum = load(directory / "a320_design_data.yaml").drag_divergence
    w = load(directory / "a320_identity.yaml").wing
    kappa = korn_kappa(
        float(datum.mach_nd), float(w.thickness_mean_nd), float(datum.cl_nd), float(w.sweep_c4_rad)
    )
    aero = AeroDiscipline("leap_1a26", directory, m_star=knobs.m_star, k_cd0=knobs.k_cd0)
    a320 = wing(w.area_m2, w.aspect_ratio_nd, w.sweep_c4_rad, w.thickness_mean_nd, aero.identity)
    approach = load(directory / "a320_airbus_ac.yaml").final_approach_speed.neo
    model_mps = APPROACH_FACTOR * stall_speed_mps(
        float(approach.mlw_kg), a320.area_m2, cl_max(aero.high_lift, a320, aero.landing_config)
    )
    return RemodelSettings(
        kappa=kappa, k_cl_max_landing=(model_mps / float(approach.vapp_mps)) ** 2
    )
