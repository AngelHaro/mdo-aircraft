# 22 — Aerodynamics: drag build-up, Oswald factor, wave drag, polar and C_L,max

Implementation: S4 · Issue: #22 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.aircraft.aero.discipline import AeroDiscipline as A; d = A('cfm56_5b4', 'config/reference', m_star=1.15); print(d.evaluate({'wing_area_m2': 122.4, 'aspect_ratio': 9.4, 'sweep_c4_rad': 0.43575, 'thickness_mean': 0.119, 'fan_diameter_m': 1.73482, 'mach_cruise': 0.78, 'altitude_cruise_m': 10668.0, 'cl_cruise': 0.5}))"`
Status: done

## Goal
The aerodynamic discipline of SPECIFICATIONS §2.6: from the geometry (#16) and a flight condition
it gives the zero-lift drag by the Roskam component build-up of the course notes, the Oswald factor,
the drag-divergence Mach, the wave drag, the parabolic polar and the maximum lift coefficients of
each A320 high-lift configuration. Every formula is from the UPM *Aeronaves de Ala Fija* (AAF)
notes or, where they have none, from a published reference checked against A320 data (source rule
of 16 Dec 2026). Consumers: #25 (mission: C_D, L/D), #26 (field, approach and climb constraints:
C_L,max), #28/#29 (calibration of k_CD0 and M*, MDA). Buffet onset is not in this step (see *Out of
scope*).

## Done when
`.venv\Scripts\python -m pytest tests/aircraft/aero` passes: the A320 cruise C_D0 reproduces the
hand build-up of *Validation* and lies in AAF's 0.014–0.020, the Oswald factor reproduces Niță–Scholz
(0.833, inside AAF's 0.75–0.85), the Torenbeek drag-divergence Mach and the wave drag reproduce the
hand values, the R_LS and R_WB fits meet their residual gates, C_L,max reproduces the VS1g data by
calibration and predicts the Airbus AC ceo approach speed within 2 %, and `AeroDiscipline` passes its
standalone test.

## Context to read
- `docs/knowledge/spec/2.6-aerodynamics.md` (whole file: methods and sources agreed on 16 Dec 2026)
- `SPECIFICATIONS.md` §2.6 *Aerodynamics* (lines 271–282), §2.4 *Geometry* (lines 227–248), §4 *Module rules* (lines 424–456)
- `src/mdo/aircraft/geometry.py` (whole file, 332 lines: `AirframeIdentity`, `WingGeometry`, `_sweep_at`, `wing`, `EngineName`, `installation_from_reference`, `calibrate_nacelle_length`, `Nacelle`, `nacelle`, `WettedAreas`, `wetted_areas`)
- `src/mdo/common/atmosphere.py` (`isa`, `IsaState`, layer constants), `src/mdo/common/data.py` lines 90–140 (SI key renaming: `_kt` → `_mps`, `_deg` → `_rad`, `_t` → `_kg`, `_pct` → `_nd`)
- `src/mdo/core/discipline.py` (`Discipline`), `src/mdo/core/variables.py` (`Variable`), `docs/knowledge/spec/2.2-mdo-core.md` lines 60–75 (canonical unit strings)
- `src/mdo/aircraft/propulsion/discipline.py` once #20 is merged, otherwise the #20 step spec *Interfaces* (issue #20): the pattern of a discipline that loads its reference files once in `__init__`
- `config/reference/datcom_drag_factors.yaml`, `config/reference/a320_design_data.yaml` (blocks `jenkinson`, `tail_thickness_statistics`, `stall_speeds`, `high_lift_devices`), `config/reference/a320_identity.yaml` (`wing`, `class_a.fuselage`), `config/reference/engines.yaml` (`<engine>.nacelle`, `cfm56_5b4.nacelle.inlet`), `config/reference/a320_airbus_ac.yaml` (`final_approach_speed`)
- `tests/aircraft/test_geometry.py` lines 1–40 (how tests locate and load `config/reference/`)

## Interfaces

```python
# src/mdo/common/atmosphere.py  (added)
SUTHERLAND_BETA_KG_MSK05: float = 1.458e-6  # US76 eq. 51, kg/(m s K**0.5)
SUTHERLAND_S_K: float = 110.4               # US76 eq. 51, K

def dynamic_viscosity_pa_s(temperature_K: float) -> float:
    """Sutherland's law, US76 eq. 51: beta T**1.5 / (T + S). ValueError for T <= 0 or non-finite."""

# src/mdo/aircraft/geometry.py  (added; existing names unchanged)
def sweep_at_chord(x_chord: float, sweep_c4_rad: float, aspect_ratio: float, taper: float) -> float:
    """Public form of _sweep_at (same equation and citation); wing() keeps calling _sweep_at or this."""

def trapezoid_mac_m(area_m2: float, span_m: float, taper: float) -> float:
    """MAC of a straight-tapered surface: c_r = 2 S / (b (1 + l)), MAC = 2/3 c_r (1 + l + l**2)/(1 + l)
    (TUM equation list eq. 2.1, as in wing()). A fin is passed as its mirrored surface (2 S_V, 2 h).
    ValueError for non-positive area or span, taper outside (0, 1]."""

def wing_strip_area_m2(wing: WingGeometry, y_inner_m: float, y_outer_m: float) -> float:
    """Planform area of both half-wings between spanwise stations y_inner_m < y_outer_m (from the
    centreline) of the reference trapezoid. ValueError unless 0 <= y_inner_m < y_outer_m <= b/2."""
```

```python
# src/mdo/aircraft/aero/drag.py
L_SUPERCRITICAL: float = 1.2       # AAF tema 5 slide 13: L in 1.2-2.0; 1.2 for t/c_max at >= 0.3 c
X_TMAX_CHORD: float = 0.35         # chord fraction of the maximum-thickness line (Decisions)
K_E_D0_JET: float = 0.873          # Niță-Scholz 2012, k_e,D0 of jet transports
WAVE_DRAG_AT_MDD: float = 0.002    # AAF tema 5 slide 19
WAVE_DELTA_MACH: float = 0.1       # Lock: Delta M of the AAF form (Decisions)
WAVE_EXPONENT: float = 4.0         # Lock: n of the AAF form

def skin_friction_turbulent(reynolds: float) -> float:
    """c_f = 0.455 / (log10 Re)**2.58 (AAF tema 5 slide 14). ValueError for Re <= 1e3."""

def form_factor_lifting(thickness_ratio: float, l_factor: float = L_SUPERCRITICAL) -> float:
    """1 + L t/c + 100 (t/c)**4 (AAF tema 5 slide 13). ValueError for t/c outside (0, 0.3)."""

def form_factor_body(fineness_ratio: float) -> float:
    """1 + 60/(l/d)**3 + 0.0025 l/d (AAF tema 5 slide 13). ValueError for l/d <= 1."""

@dataclass(frozen=True)
class DragFactorFits:
    r_ls_coeffs: tuple[float, ...]        # total-degree-3 polynomial in (M, cos): terms (i, j), i + j <= 3, order i outer, j inner
    r_wb_coeffs: tuple[float, ...]        # Chebyshev tensor product, degree 3 in M x 6 in log10 Re, order i outer
    log10_re_bounds: tuple[float, float]  # min and max log10 Re over all r_wb points (Chebyshev mapping)
    re_clamp: tuple[float, float]         # (max of per-curve minima, min of per-curve maxima) of Re
    r_ls_max_residual: float
    r_wb_max_residual: float

    @classmethod
    def from_reference(cls, datcom: Any) -> "DragFactorFits":
        """Least-squares fits (numpy.linalg.lstsq) of every point of the loaded
        datcom_drag_factors.yaml (all Mach curves together)."""

    def r_ls(self, mach: float, cos_sweep_tmax: float) -> float:
        """R_LS; mach clamped to [0.25, 0.90]; ValueError for cos outside [0.5, 1]."""

    def r_wb(self, mach: float, reynolds_fuselage: float) -> float:
        """R_WB; mach clamped to [0.25, 0.90], Re clamped to re_clamp. Chebyshev mapping:
        u = 2 (M - 0.25)/0.65 - 1, v = 2 (log10 Re - lo)/(hi - lo) - 1 with log10_re_bounds."""

@dataclass(frozen=True)
class Surface:                     # one fixed lifting surface (tail), SI
    mac_m: float
    sweep_tmax_rad: float          # sweep at X_TMAX_CHORD
    thickness_ratio: float
    wetted_area_m2: float

@dataclass(frozen=True)
class AirframeAero:                # class-A data the drag build-up needs
    fuselage_length_m: float
    fuselage_width_m: float
    horizontal_tail: Surface
    vertical_tail: Surface
    highlight_to_fan_ratio: float  # D_hl / D_fan of the CFM56-5B4: 1.6 m / 1.73482 m

    @classmethod
    def from_reference(cls, identity: Any, design_data: Any, engines: Any,
                       wetted: WettedAreas) -> "AirframeAero":
        """Tails from design_data.jenkinson; t/c = tail_thickness_statistics ratios x the A320
        identity wing.thickness_mean_nd (class A: not the design t/c); HT: trapezoid_mac_m(S, b, l),
        AR 5.00; VT: trapezoid_mac_m(2 S, 2 h, l), AR = 2 h**2 / S; sweep_at_chord(X_TMAX_CHORD, ...);
        wetted areas from `wetted` (Sforza, #16)."""

@dataclass(frozen=True)
class ZeroLiftDrag:                # contributions referred to the design wing area S, before k_cd0
    wing: float
    fuselage: float
    horizontal_tail: float
    vertical_tail: float
    nacelles: float                # both nacelles
    r_ls_wing: float
    r_wb: float
    lip_thickness_m: float
    k_cd0: float
    total: float                   # k_cd0 * (r_wb (wing + fuselage) + horizontal_tail + vertical_tail + nacelles)

def zero_lift_drag(wing: WingGeometry, nacelle: Nacelle, wetted: WettedAreas, airframe: AirframeAero,
                   fits: DragFactorFits, mach: float, altitude_m: float, k_cd0: float = 1.0) -> ZeroLiftDrag:
    """Roskam build-up of AAF tema 5 (slides 13, 16) at ISA (mach, altitude_m). The wing, fuselage
    fields hold c_f FF (R_LS) S_wet / S before R_WB; tails include their own R_LS.
    ValueError for mach outside (0, 1), k_cd0 <= 0, or a lip thickness <= 0."""

def oswald_factor(wing: WingGeometry, fuselage_width_m: float) -> float:
    """Niță-Scholz 2012 without k_e,M: e = k_e,F k_e,D0 / (1 + f(l - Dl) AR),
    f(x) = 0.0524 x**4 - 0.15 x**3 + 0.1659 x**2 - 0.0706 x + 0.0119,
    Dl = -0.357 + 0.45 exp(-0.0375 phi25[deg]), k_e,F = 1 - 2 (d_F/b)**2, k_e,D0 = K_E_D0_JET."""

def drag_divergence_mach(thickness_ratio: float, cl: float, sweep_c4_rad: float, m_star: float) -> float:
    """Root M of Torenbeek eq. 7-38 (AAF temas 11-12): t/c = 0.30/M (1/(M c) - M c)**(1/3)
    [1 - ((5 + M**2 c**2)/(5 + M'**2 c**2))**3.5]**(2/3), c = cos L, M' = m_star - cl/(4 c**2).
    Own bisection (no scipy.optimize, SPECIFICATIONS §4) on [0.40, min(M', 1/c) - 1e-9] to 1e-12. ValueError if
    t/c(0.40) < thickness_ratio (no root: the section is too thick for M >= 0.40), cl < 0 or M' <= 0.40."""

def wave_drag(mach: float, mach_dd: float) -> float:
    """0.002 [1 + (M - M_DD)/0.1]**4 for M >= M_DD - 0.1, else 0.0 (AAF tema 5 slide 19 with Lock's
    n and Delta M)."""

def drag_coefficient(cl: float, cd0: float, oswald: float, aspect_ratio: float, cd_wave: float) -> float:
    """C_D = C_D0 + C_L**2 / (pi AR e) + C_DW (AAF tema 5, parabolic polar)."""
```

```python
# src/mdo/aircraft/aero/highlift.py
HighLiftConfig = Literal["1", "1+F", "2", "3", "FULL"]
WING_TRANSFER: float = 0.92        # AAF tema 13 slide 23
DELTA_CL_FOWLER: float = 1.3       # AAF tema 13 slide 24, times c'/c (Decisions: c'/c = 1)
DELTA_CL_SLAT: float = 0.4         # AAF tema 13 slide 24, times c'/c (Decisions: c'/c = 1)
APPROACH_FACTOR: float = 1.23      # V_REF = 1.23 V_SR, CS 25.125 (primer eq. of tab:clmax section)

@dataclass(frozen=True)
class HighLiftModel:
    clean_over_cos: float                    # (C_L,max,clean / cos L_c4) of the A320 reference wing
    factors: dict[str, float]                # lumped factor K per HighLiftConfig
    flap_span_ratio: float                   # jenkinson.high_lift.flap_span_ratio_nd (0.78)
    fuselage_width_m: float

def flapped_area_ratios(wing: WingGeometry, fuselage_width_m: float, flap_span_ratio: float) -> tuple[float, float]:
    """(S_fw,flap / S, S_fw,slat / S): flaps from y = d_F/2 to flap_span_ratio b/2, slats from
    y = d_F/2 to b/2 (wing_strip_area_m2)."""

def lift_increment_unit(wing: WingGeometry, fuselage_width_m: float, flap_span_ratio: float,
                        config: str) -> float:
    """0.92 cos L_c4 [S_fw,flap/S 1.3 + S_fw,slat/S 0.4] for 1+F, 2, 3, FULL; slat term only for "1"."""

def stall_lift_coefficient(vs1g_mps: float, weight_kg: float, area_m2: float) -> float:
    """2 W g0 / (rho0 S V**2), rho0 = ISA sea level (VS1g is CAS: rho0 basis)."""

def calibrate_high_lift(identity: Any, design_data: Any) -> HighLiftModel:
    """On the A320 reference wing (identity.wing: area, AR, sweep, mean t/c; taper from identity)
    and design_data.stall_speeds: clean_over_cos = C_L(VS1g clean)/cos L; K_config =
    (C_L(VS1g config) - C_L,clean) / lift_increment_unit(config)."""

def cl_max(model: HighLiftModel, wing: WingGeometry, config: str | None) -> float:
    """config None = clean: clean_over_cos cos L; else clean + K_config lift_increment_unit(config).
    ValueError for an unknown config."""

def approach_speed_mps(model: HighLiftModel, wing: WingGeometry, weight_kg: float,
                       config: str = "FULL") -> float:
    """1.23 sqrt(2 W g0 / (rho0 S C_L,max)), CAS at sea level."""
```

```python
# src/mdo/aircraft/aero/discipline.py
class AeroDiscipline(Discipline):
    def __init__(self, engine: EngineName, reference_dir: str | os.PathLike[str], m_star: float,
                 k_cd0: float = 1.0, takeoff_config: str = "1+F", landing_config: str = "FULL",
                 name: str | None = None) -> None:
        """Loads a320_identity, a320_design_data, a320_airbus_ac, engines and datcom_drag_factors
        from reference_dir once; builds AirframeIdentity, EngineInstallation(engine),
        NacelleCalibration, DragFactorFits and HighLiftModel once; keeps no loaded tree.
        ValueError for an unknown engine or config, m_star <= 0, k_cd0 <= 0."""
```

Discipline variables (`ref` = scaling; bounds not set):

| Name | Unit | ref | In/out | Meaning |
|---|---|---|---|---|
| `wing_area_m2` | `"m**2"` | 120.0 | in | S |
| `aspect_ratio` | `"1"` | 10.0 | in | AR |
| `sweep_c4_rad` | `"rad"` | 0.4 | in | quarter-chord sweep |
| `thickness_mean` | `"1"` | 0.12 | in | mean t/c (wing and drag divergence) |
| `fan_diameter_m` | `"m"` | 2.0 | in | from propulsion |
| `mach_cruise` | `"1"` | 1.0 | in | |
| `altitude_cruise_m` | `"m"` | 1.0e4 | in | ISA geopotential |
| `cl_cruise` | `"1"` | 0.5 | in | |
| `cd0` | `"1"` | 0.02 | out | `ZeroLiftDrag.total` |
| `oswald` | `"1"` | 1.0 | out | |
| `mach_dd` | `"1"` | 1.0 | out | at `thickness_mean`, `cl_cruise` |
| `cd_wave` | `"1"` | 1.0e-3 | out | |
| `cd` | `"1"` | 0.03 | out | |
| `lift_to_drag` | `"1"` | 18.0 | out | `cl_cruise / cd` |
| `cl_max_clean` | `"1"` | 1.3 | out | |
| `cl_max_takeoff` | `"1"` | 2.0 | out | `takeoff_config` |
| `cl_max_landing` | `"1"` | 2.7 | out | `landing_config` |

Traps and equations:
- Reynolds numbers at the flight condition: `Re = rho V l / mu`, `V = M a`, `mu = dynamic_viscosity_pa_s(T)`; lengths: wing MAC (trapezoid), fuselage length, each tail MAC, nacelle length (`Nacelle.length_m`).
- R_LS argument: `cos(sweep_at_chord(X_TMAX_CHORD, ...))` of each surface. R_WB argument: fuselage Reynolds number.
- Nacelle (AAF tema 5 slide 16, engine running): body expression with `l/d = Nacelle.length_m / t_lip`, `t_lip = (Nacelle.diameter_m - highlight_to_fan_ratio * Nacelle.fan_diameter_m) / 2`; no R factor and no base drag on the nacelles; both nacelles (`WettedAreas.nacelles_m2`).
- Fuselage fineness `l/d = fuselage_length_m / fuselage_width_m`; base-drag term `C_Db S_B/S = 0` (Decisions).
- `zero_lift_drag` uses the wetted areas of `geometry.wetted_areas` (Sforza) for every component; S is `wing.area_m2`.
- Torenbeek 7-38 has `t/c -> 0` as `M -> M'`, and t/c is decreasing in M on the bracket (checked in the design session on m_star {1.12, 1.15} × C_L {0, 0.3, 0.6, 0.8} × L_c4 {20, 24.97, 30} deg × t/c {0.09, 0.13}, 400 points each), so the root is unique; t/c(0.40) ≈ 0.43–0.59 there, so the no-root error only fires for M' ≤ 0.40. A bracket upper end above M' makes the bracket base negative and the power complex: never evaluate there.
- `wave_drag` is C³-continuous at `M_DD - 0.1` (value and three derivatives zero).
- The VS1g data are CAS: `stall_lift_coefficient` uses rho0 = `isa(0.0).density_kg_m3` and g0 from `mdo.common.constants`.

### Data contracts
- `load("config/reference/datcom_drag_factors.yaml")`: `r_ls.mach_0_25|0_60|0_80|0_90.{mach_nd, cos_sweep_tmax_nd, r_ls_nd}` (26, 34, 34, 37 points), `r_wb.mach_0_25|0_40|0_60|0_70|0_80|0_85|0_90.{mach_nd, reynolds_fuselage_nd, r_wb_nd}`; equal list lengths per curve (checked). Re range per curve from 2.94e6–3.05e6 to 5.93e8–7.03e8 (checked): `re_clamp` = (3.047e6, 5.927e8). Block `status: to_check` (digitisation not yet compared with DTIC): accepted, listed in the PR.
- `load("config/reference/a320_design_data.yaml")` exposes (checked): `jenkinson.horizontal_tail.{area_m2, span_m, aspect_ratio_nd, taper_ratio_nd, sweep_c4_rad}`, `jenkinson.vertical_tail.{area_m2, height_m, aspect_ratio_nd, taper_ratio_nd, sweep_c4_rad}`, `jenkinson.high_lift.flap_span_ratio_nd` 0.78, `tail_thickness_statistics.{horizontal_to_wing_nd 0.8129, vertical_to_wing_nd 0.924}`, `stall_speeds.{weight_kg 78000, vs1g_clean_mps, vs1g_conf_1_mps, vs1g_conf_1f_mps, vs1g_conf_2_mps, vs1g_conf_3_mps, vs1g_conf_full_mps}` (status to_check).
- `load("config/reference/engines.yaml")`: `cfm56_5b4.nacelle.inlet.highlight_diameter_m` 1.6 (to_check), `cfm56_5b4.fan_diameter_m` 1.73482, `leap_1a26.fan_diameter_m` 1.9812 (checked).
- `load("config/reference/a320_airbus_ac.yaml")`: `final_approach_speed.ceo.{vapp_mps, mlw_kg 66000}`, `final_approach_speed.neo.{vapp_mps, mlw_kg 67400}` (checked).
- Config-name to key map: `"1"`→`vs1g_conf_1_mps`, `"1+F"`→`vs1g_conf_1f_mps`, `"2"`→`vs1g_conf_2_mps`, `"3"`→`vs1g_conf_3_mps`, `"FULL"`→`vs1g_conf_full_mps`, clean→`vs1g_clean_mps`.

### Measurement
- Reference: the *Validation* values (design session 16 Dec 2026, script with the formulas of *Interfaces*), deterministic.
- Comparison key: each quantity of *Validation*, one by one.
- Conditions that must match: None. (deterministic algebra and least squares)
- Near-limit rule: None.
- Premises: None.
- Recalibration: none — because the step changes no cost per unit.
- Comparable subsets: None.
- Gate: the tolerances of *Validation*; the neo approach speed and the LEAP nacelle term are reported, not gated · if not met: PR with the per-quantity breakdown, no tuning of data or constants.
- Generalisation: None.

## Files
- Create: `src/mdo/aircraft/aero/__init__.py`, `src/mdo/aircraft/aero/drag.py`, `src/mdo/aircraft/aero/highlift.py`, `src/mdo/aircraft/aero/discipline.py`
- Modify: `src/mdo/common/atmosphere.py` — Sutherland viscosity
- Modify: `src/mdo/aircraft/geometry.py` — `sweep_at_chord`, `trapezoid_mac_m`, `wing_strip_area_m2`
- Modify: `docs/knowledge/spec/2.6-aerodynamics.md` — title "design notes" → contract; section "Decisions of #22" with the Decisions below and the validation results; the "Open" list reduced to the buffet item
- Modify: `SPECIFICATIONS.md` — §2.6 *Contract* (wave drag: Torenbeek 7-38 M_DD + Lock form of AAF; C_L,max: AAF tema 13 with one lumped factor per configuration calibrated on VS1g; buffet onset in its own step) and *Source and status*
- Tests: `tests/aircraft/aero/test_drag.py`, `tests/aircraft/aero/test_highlift.py`, `tests/aircraft/aero/test_aero_discipline.py`, `tests/common/test_atmosphere.py` (new tests only), `tests/aircraft/test_geometry.py` (new tests only)
- Must not change: `config/reference/` (data are read only), `docs/primer/` (Ángel's document), existing tests of `tests/common/test_atmosphere.py` and `tests/aircraft/test_geometry.py`, `src/mdo/aircraft/propulsion/`

## Plan steps

### P1 — C_D0 build-up end to end (tracer)
- **What:** Sutherland viscosity; the three geometry helpers; `skin_friction_turbulent`, both form factors, `DragFactorFits`, `Surface`, `AirframeAero`, `ZeroLiftDrag`, `zero_lift_drag`. Out-of-range inputs raise as in *Interfaces*; clamping as in *Interfaces* (no warning).
- **Acceptance criterion:** A320 cruise build-up reproduces every component of *Validation*; total in [0.014, 0.020]; fit residual gates met.
- **Tests:** `tests/common/test_atmosphere.py::test_sutherland_viscosity`, `tests/aircraft/test_geometry.py::test_sweep_at_chord_matches_wing`, `::test_trapezoid_mac_matches_wing`, `::test_strip_area_full_span_equals_area`, `tests/aircraft/aero/test_drag.py::test_skin_friction_hand_value`, `::test_form_factors_hand_values`, `::test_fit_residuals`, `::test_fits_at_a320_points`, `::test_fits_clamp_and_reject`, `::test_a320_cruise_cd0_components`, `::test_a320_cd0_in_aaf_range`, `::test_leap_nacelle_term_reported`, `::test_k_cd0_scales_total`, `::test_invalid_inputs_raise`
- **Still failing after this step (owned by later steps):** `test_drag.py::test_oswald_a320`, `::test_drag_divergence_hand_values`, `::test_drag_divergence_no_root_raises`, `::test_wave_drag_values_and_continuity`, `::test_polar_hand_value`, `test_highlift.py::*`, `test_aero_discipline.py::*` (P2–P4)

### P2 — Oswald factor, drag divergence, wave drag and polar
- **What:** `oswald_factor`, `drag_divergence_mach`, `wave_drag`, `drag_coefficient`.
- **Acceptance criterion:** values of *Validation*; `wave_drag` and its first derivative continuous at `M_DD - 0.1` and at `M_DD` (finite-difference check).
- **Tests:** `tests/aircraft/aero/test_drag.py::test_oswald_a320`, `::test_drag_divergence_hand_values`, `::test_drag_divergence_no_root_raises`, `::test_wave_drag_values_and_continuity`, `::test_polar_hand_value`
- **Still failing after this step (owned by later steps):** `test_highlift.py::*`, `test_aero_discipline.py::*` (P3–P4)

### P3 — Maximum lift and approach speed
- **What:** `highlift.py` complete.
- **Acceptance criterion:** calibration reproduces each VS1g C_L at the reference wing (by construction, 1e-12); factors and flapped-area ratios of *Validation*; ceo approach speed within 2 %; neo approach speed printed (`-s`) and written in `2.6-aerodynamics.md`; C_L,max/cos L inside the AAF table rows of *Validation*; `cl_max` scales with cos L and S_fw/S (a sweep change of +2 deg lowers every C_L,max).
- **Tests:** `tests/aircraft/aero/test_highlift.py::test_flapped_area_ratios`, `::test_calibration_reproduces_vs1g`, `::test_factors_hand_values`, `::test_ceo_approach_speed_airbus_ac`, `::test_neo_approach_speed_reported`, `::test_inside_aaf_table`, `::test_sweep_trend`, `::test_unknown_config_raises`
- **Still failing after this step (owned by later steps):** `test_aero_discipline.py::*` (P4)

### P4 — Aerodynamic discipline and documents
- **What:** `AeroDiscipline` with the variable table; built directly and through a problem YAML (`class: "mdo.aircraft.aero.discipline:AeroDiscipline"`, `kwargs: {engine: cfm56_5b4, reference_dir: <path>, m_star: 1.15}`); `compute_partials` returns `None`. Documents of *Files → Modify*.
- **Acceptance criterion:** outputs equal the module functions field by field at the A320 point; central finite-difference derivatives of `cd`, `lift_to_drag` and `cl_max_landing` with respect to every input agree within 1e-5 relative for steps 1e-3…1e-6 of the variable's ref (plateau; 1e-4…1e-6 for the three pairs whose 1e-3 step carries an O(h²) truncation error above 1e-5, listed in the test — review of queue C), and within an absolute threshold of 1e-10 for the derivatives that are zero (`cl_max_landing` does not depend on Mach, altitude, cruise C_L, fan diameter or t/c); `pickle.dumps(discipline)` succeeds; strict Sphinx build passes.
- **Tests:** `tests/aircraft/aero/test_aero_discipline.py::test_outputs_match_functions`, `::test_variables_and_units`, `::test_built_from_problem_yaml`, `::test_finite_difference_plateau`, `::test_picklable`, `::test_leap_point_standalone`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- Roskam build-up exactly as AAF tema 5 slide 13: `{c_fW FF_W R_LS S_wet,W/S + c_fB FF_B S_wet,B/S} R_WB`, tails "same expression as the wing" (slide 16) with their own R_LS, nacelles with the body expression on the lip thickness (slide 16) — because Ángel's source rule puts his notes first; R_WB multiplies the wing and the fuselage terms, as the slide writes it (the earlier notes put it on the fuselage only). (AH)
- Skin friction `0.455/(log10 Re)^2.58`, fully turbulent, no compressibility factor — because the notes give no Mach term; k_CD0 (#28) absorbs the level. (AH)
- R_LS: least-squares polynomial of total degree 3 in (M, cos L_tmax); R_WB: least-squares Chebyshev tensor product, degree 3 in M and 6 in log10 Re; inputs clamped to the data range — because SLSQP needs C¹ functions near the optimum (Martins & Ning §1.4.1) and regression, not interpolation, suits digitised data (§10.3); degrees chosen in the design session by leave-one-Mach-curve-out validation (§10.3.4): R_LS max residual 0.0069, R_WB 0.0193. Residual gates: R_LS ≤ 0.010, R_WB ≤ 0.025. (AH, option 3)
- `L = 1.2` and `X_TMAX_CHORD = 0.35`: hypothesis of a supercritical section with maximum thickness behind 0.3 c (AAF: L between 1.2 and 2.0 by airfoil type) — because no A320 section data are public; the sweep difference between 0.25 c and 0.35 c is under 1.3 deg. (AH)
- Base drag of the fuselage set to zero — because AAF tema 5 slide 15 states the separated wake of a large transport is a small fraction of the fuselage section and k_CD0 absorbs the level. (AH)
- Tail t/c = HAW statistical ratios × the A320 identity mean t/c (not the design t/c) — because the tails are class A (SPECIFICATIONS §1.5). (AH)
- Lip thickness `(D_nac − r_hl D_fan)/2` with `r_hl` of the CFM56-5B (1.6/1.73482) for both engines — because the Airbus AC gives no LEAP highlight diameter; the form factor has a flat minimum at l/t = 16.4, so t in 0.30–0.45 m moves the LEAP nacelle form factor only 1.057–1.096. (AH, 16 Dec 2026)
- Oswald factor by Niță–Scholz without k_e,M (compressibility is in C_DW), used as AAF's φ in the parabolic polar — because the notes give no formula and the result (0.833) sits inside their φ range 0.75–0.85. (AH)
- M_DD from Torenbeek eq. 7-38 (AAF temas 11-12) with the mean t/c, solved by an own bisection (review of 16 Dec 2026: brentq broke SPECIFICATIONS §4, as in #23 q2); `m_star` a constructor input without default — because #28 calibrates it in [1.12, 1.15] on the cruise points; this step only reproduces the equation. (AH, option 2c)
  Review of queue C (17 Dec 2026): [1.12, 1.15] cannot reproduce the A320 (M_DD 0.80–0.82 needs M* ≈ 1.22–1.26, see 2.6 *Findings*); the range is left to the #28 design session. (AH-agent)
- Wave drag `0.002 [1 + (M − M_DD)/ΔM]^n` of AAF slide 19 with Lock's n = 4, ΔM = 0.1 (= 20 (M − M_crit)⁴, M_crit = M_DD − 0.1), zero below — because the slide leaves n and ΔM open. (AH)
- C_L,max: `C_L,clean = (C_L,clean/cos L)_A320 cos L` (the AAF table normalises by cos L) plus `K_config × 0.92 cos L [S_fw,f/S 1.3 + S_fw,s/S 0.4]` (AAF tema 13), c'/c = 1, one lumped factor K per configuration calibrated on the A320 VS1g stall speeds at 78 t — because c'/c, Fowler motion and the deflection effect are not public; K carries all three and is reported. Basis VS1g (CS 25.103: V_SR ≥ VS1g) so that V_REF = 1.23 V_SR matches the approach constraint of #26; Jenkinson's 3.00 is the conventional-stall basis (3.03 = 2.68/0.94²) and is only a cross-check. (AH, option 1a revised)
- Flaps from the fuselage side to 0.78 b/2 (Jenkinson flap span ratio read as a fraction of the semi-span from the centreline), slats from the fuselage side to the tip — because no A320 spanwise stations are public; K absorbs the level, only the S-dependence uses these stations. (AH)
- The thickness-ratio effect on C_L,max is not modelled — because the notes give it only as a chart for NACA sections. (AH)
- Test files have no `__init__.py` (as `tests/aircraft/propulsion/`); the discipline tests are `test_aero_discipline.py` because #20 owns `tests/aircraft/propulsion/test_discipline.py` and pytest's default import mode rejects two test modules with the same basename. (AH)
- Both data items checked on 16 Dec 2026; treat them as closed, do not block the step. (1) stall_speeds (VS1g at 78 t): ACCEPTED, cross-validated; status stays to_check (the FCOM is closed access, no primary copy is public). Independent check against a primary source: VS1g FULL 120 kt at 78 t, scaled to MLW 66 t and times 1.23 (CS 25.103 VREF basis), gives 135.8 kt against the 136 kt final approach speed of the Airbus AC rev. May 2023 (3-5-0), a 0.2 % difference; the FULL value used for the V_app test is therefore consistent with Airbus primary data. Second secondary source: Lucht, "Numerical and Analytical Takeoff Field Length Calculations for Jet Aircraft", Bachelor thesis, HAW Hamburg 2022 (supervisor D. Scholz), Table 8.8, read from the Airbus A318/A320/A321 FCOM (2005): VS1g at 78 t of 136 / 129 / 127.5 / 122.5 kt (1+F / 2 / 3 / FULL), against 136 / 127 / 125 / 120 kt in the repository (difference 0 to +2.1 %; clean and CONF 1 are not given there). Keep the repository values; record Lucht as a second source with this spread in a320_design_data.yaml. (2) CFM56 inlet highlight diameter 1.6 m: VERIFIED as printed. The value is vector text in the AC PDF ("1.6 m (5.2 ft)", FIGURE-2-12-0-991-028-A01, page 2-12-0 p. 10), not a screen reading. It is the inner diameter of the inlet lip, measured normal to the 6 deg drooped inlet axis. Only rounding remains (±0.05 m, so t_lip = 0.25 ± 0.025 m): over that range the nacelle form factor moves from 1.0546 to 1.0582, i.e. less than 0.3 % of the nacelle term and about 3e-6 in C_D0. Record in engines.yaml: status verified, note "printed to 0.1 m". The data-file edits are done in a separate design PR by AH-agent, not in this step. (AH, preflight)
- #22 runs after #20 (Blocked by) and in any order with #23, which also changes SPECIFICATIONS.md — because #20 provides the discipline pattern of *Context to read* and its test-file names, and #23 changes only §2.7 while this step changes only §2.6. (AH, preflight)
- Free: private helper names and module layout inside `aero/` beyond the public names of *Interfaces*.
- Free: how `DragFactorFits` stores and evaluates its basis (numpy or plain Python), as long as the coefficient order of *Interfaces* holds.

## Out of scope
- Buffet onset C_L(M) — its method (Bérard & Isikveren 2009) needs the paper's equations; separate step.
- Low-speed polar of the second segment (flap and gear drag) — #26.
- Calibration of k_CD0 and M* — #28.
- Any change to `config/reference/` (new data go through a design PR).
- A geometry or weights discipline wrapper; Korn's equation; laminar flow; interference factors on nacelles.

## Validation
All at the A320 point: S 122.4 m², AR 9.4, L_c4 24.9667°, t/c 0.119, taper 0.25 (identity), CFM56-5B4 nacelle from #16 geometry (D 2.1 m, L 3.7106 m), cruise M 0.78 at 10 668 m ISA (T 218.808 K, rho 0.379597 kg/m³, a 296.535 m/s). Values from the design-session script with the formulas of *Interfaces*; tolerance 2e-3 relative unless stated.
- Viscosity at 218.808 K: 1.43345e-5 Pa s — source: US76 eq. 51.
- Wing: Re 2.47546e7, c_f 2.60828e-3, sweep at 0.35 c 23.753°, R_LS 1.23931, term (before R_WB) 6.23974e-3.
- Fuselage: Re 2.30119e8, c_f 1.89870e-3, term 6.21876e-3; R_WB 1.01458.
- Horizontal tail: MAC 2.78119 m, term 1.86723e-3. Vertical tail: MAC 3.76209 m, term 1.51175e-3.
- Nacelles (CFM56): t_lip 0.25 m, l/t 14.842, term 1.11556e-3. LEAP-1A26 nacelle (D 2.6 m, L 4.2376 m): t_lip 0.38638 m, l/t 10.967, term 1.57141e-3 (reported).
- C_D0 total (k_CD0 = 1): 0.0171347; inside 0.014–0.020 — source: AAF tema 5 typical values (primer Table 4).
- Fits: R_LS max residual 0.00686 (≤ 0.010); R_WB max residual 0.01931 (≤ 0.025).
- Oswald: Dl −0.180557, f 2.08540e-3, e 0.832994 (1e-4 relative); inside 0.75–0.85 — source: Niță & Scholz, DLRK 2012; AAF tema 5 slide 17 range.
- M_DD (t/c 0.119, L_c4 24.9667°): m_star 1.15 → C_L 0.4: 0.779063, 0.5: 0.761723, 0.6: 0.743791; m_star 1.12 → C_L 0.5: 0.744042, 0.6: 0.725548 (1e-6 absolute); t/c at M 0.78, C_L 0.5, m_star 1.15: 0.108742 — source: Torenbeek eq. 7-38 (AAF temas 11-12); finding: M_DD < 0.78 with the mean t/c.
- Wave drag: at M_DD 0.002000; at M_DD + 0.05 0.0101250; at M_DD − 0.1 and below 0.0 (1e-12 absolute).
- Polar: C_L 0.5, C_D0 0.0171347, e 0.832994, AR 9.4, C_DW 0 → C_D 0.0272984 (C_L²/(π AR e) = 0.0101637).
- High lift: S_fw,flap/S 0.704775, S_fw,slat/S 0.821815, cos L 0.906553; C_L from VS1g at 78 t: clean 1.30315, 1 1.88529, 1+F 2.08436, 2 2.39025, 3 2.46735, FULL 2.67725; K: 1 (slat only) 2.12332, 1+F 0.752388, 2 1.04699, 3 1.12125, FULL 1.32340.
- Approach speed ceo: 1.23 VS1g(FULL) at 66 000 kg = 135.77 kt against Airbus AC 136.0 kt (gate ±2 %) — source: Airbus A320 AC rev. May 2023, section 3-5-0. Neo at 67 400 kg: 137.20 kt against 131.5 kt (+4.3 %, reported, not gated).
- AAF table (primer Table 7): C_L,max/cos L FULL 2.953 inside [2.50, 3.20]; 1+F 2.299 inside [2.00, 2.60].
- Negative controls: `drag_divergence_mach(0.119, 3.0, 0.43575, 1.15)` raises (M' = 0.237 ≤ 0.40); `zero_lift_drag` with `highlight_to_fan_ratio` 1.25 (lip ≤ 0) raises; `DragFactorFits.r_ls(0.78, 0.4)` raises; `cl_max(..., "4")` raises.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
- P3: done
- P4: done
