# 15 — Reference YAMLs for ceo, neo, engines, mission and a320_identity

Implementation: S2 · Issue: #15 · Branch: created by the queue
Type: code
Smoke: `.venv\Scripts\python -c "from mdo.common.data import load; print(load('config/reference/engines.yaml').leap_1a26.fan_diameter_m)"`
Status: queued

## Goal
The public facts of the two aircraft and engines, and the A320 identity with the bounds of the
design variables, in sourced YAML files that load through `mdo.common.data.load` (#14). Consumers:
#16 (wing, fuselage, span limit, clearance), #18 and #20 (engine cycle and sizing inputs), #23 and
#25 (weights, mission), every study (class A and B of SPECIFICATIONS §1.5).

## Done when
`.venv\Scripts\python -m pytest tests/reference` passes: every file of `config/reference/` loads
through `mdo.common.data.load`, values match primer Table 10 and SPECIFICATIONS §1.5, to-check and
estimated values carry their status, and the primer K values are reproduced from the loaded data.

## Context to read
- `SPECIFICATIONS.md` §1.5 *What stays A320* (classes A and B, wing table, span bound) and §2.3 *Reference data*
- `docs/knowledge/spec/2.5-propulsion.md` (sizing condition and engine data needed by #20)
- `src/mdo/common/data.py` (loader rules and unit-suffix table, from #14)
- `config/reference/a320_airbus_ac.yaml` (whole file: rewritten here)
- `docs/primer/scripts/make_artifacts.py` lines 171–200 (`k_from_ab` and the payload–range access: adapted here)
- `docs/primer/primer.tex` lines 717–756 (Table 10, `tab:datos`) and line 376 (Roskam fractions)

## Interfaces
Five new files and one rewritten file in `config/reference/`. Every numeric key carries a unit
suffix of the #14 table; every block has a `source` (`document`, `read_on`, optional `url`,
`locator`) at file or block level. Values below are the complete content; the builder writes them
as given (layout and comments free).

**`a320_airbus_ac.yaml` (rewritten, same values, same top-level source):**
```yaml
nacelle_ground_clearance:          # locator: section 2-3-0, nacelle low point (N1)
  ceo_cfm56_5b: {light_oew_41244kg_mid_cg_m: 0.672, mrw_range_m: [0.568, 0.592]}
  ceo_v2500:    {light_oew_41244kg_mid_cg_m: 0.854, mrw_range_m: [0.750, 0.769]}
  neo_leap_1a:  {light_41000kg_mid_cg_m: 0.56, mrw_fwd_cg_m: 0.46, mrw_aft_cg_m: 0.47, jacked_m: 1.13}
final_approach_speed:              # locator: section 3-5-0
  ceo: {vapp_kt: 136.0, mlw_kg: 66000}
  neo: {vapp_kt: 131.5, mlw_kg: 67400}
ground_clearance_light:            # locator: FIGURE-2-3-0-991-029-A01 (ceo, sharklet, OEW 41 244 kg) and -032-A01 (neo, 41 000 kg); CG 26.5 %; read 2026-12-15
  ceo: {d1_m: 3.482, cp1_m: 4.276, w1_m: 6.798, w2_m: 4.158, vt_m: 12.078, n1_m: 0.672}
  neo: {d1_m: 3.48, cp1_m: 4.28, w1_m: 6.80, w2_m: 4.16, vt_m: 12.08, n1_m: 0.56}
dimensions:                        # locator: section 2-2-0
  {span_fences_m: 34.10, span_sharklets_m: 35.80, length_m: 37.57, wheelbase_m: 12.64, track_m: 7.59}
payload_range:                     # locator: section 3-2-1; ISA; A, B, C as before
  ceo_sharklet:
    mtow_73500: {A: {payload_t: 18.04, range_nm: 1738}, B: {payload_t: 11.62, range_nm: 3128}}
    # ... every point of the current file, each [payload, range] pair becoming {payload_t, range_nm}
```
The comment lines of the current file (accuracy of the figures, "given for information only")
are kept.

**`a320ceo.yaml`** (A320-214, CFM56-5B4); source EASA TCDS A.064 and Airbus A320ceo web page
(primer Table 10), read 2026-12-14; the basic weight variant WV000 with locator Airbus AC 2-1-1:
`designation: A320-214`, `engine: CFM56-5B4`; `weights_basic: {mtow_kg: 73500, mlw_kg: 64500,
mzfw_kg: 60500}`; `weights_max: {mtow_kg: 78000, mlw_kg: 66000, mzfw_kg: 62500}`;
`usable_fuel_l: [23859, 24209]`; `mmo_nd: 0.82`; `vmo_kt: 350`; `max_altitude_ft: 39100`;
`range_sharklets_nm: 3350`; `seats_max_nd: 180`; `seats_two_class_nd: [140, 170]`.

**`a320neo.yaml`** (A320-251N, LEAP-1A26), same sources, WV050: `weights_basic: {mtow_kg: 73500,
mlw_kg: 66300, mzfw_kg: 62800}`; `weights_max: {mtow_kg: 79000, mlw_kg: 68400, mzfw_kg: 65300}`;
`usable_fuel_l: 23725`; `mmo_nd: 0.82`; `vmo_kt: 350`; `max_altitude_ft: 39100`; `range_nm: 3400`;
`seats_max_nd: 194`; `seats_two_class_nd: [150, 180]`.

**`engines.yaml`** (`status` is block-level, so every value with its own status sits in its own block):
```yaml
cfm56_5b4:                           # source: EASA TCDS E.003; Aircraft Commerce 2019 (primer Table 10)
  bpr_nd: 5.7
  fan_diameter_in: 68.3
  dry_weight_kg: 2454.8              # dry (TCDS E.003)
  takeoff_thrust_dan: 12010          # -5B4/P
  max_climb:                         # source: CFM56-5B fact sheet (see below); status: to_check
    {thrust_lbf: 5630}               # FL350, M 0.80, ISA, installed
  nacelle:                           # source: Airbus A320 AC rev. May 01/23, FIGURE-2-12-0-991-028-A01; read 2026-12-15
    {max_width_m: 2.1, overall_height_m: 2.3}   # section A-A (inlet) width; side-view height
  cycle:                             # source: primer Table 3; status: estimate
    {opr_nd: 32.0, tt4_K: 1450.0, eta_is_fan_nd: 0.90, eta_is_comp_nd: 0.88, eta_is_turb_nd: 0.90}
leap_1a26:                           # source: Aircraft Commerce 2019; CFM International product page (primer Table 10)
  bpr_nd: 11.0
  fan_diameter_in: 78.0
  takeoff:                           # secondary source (primer Table 10); status: to_check
    {thrust_lbf: 26000}
  nacelle:                           # source: Airbus A320 AC rev. May 01/23, FIGURE-2-12-0-991-055-A01; read 2026-12-15
    {max_width_m: 2.60, overall_height_m: 2.52} # view A width; height from nacelle bottom to top
  certificate_weight:                # source: FAA TCDS E00089EN; status: to_check
    {weight_kg: 2990.0, note: "basic engine incl. accessories, oil and fuel; not homogenised (#19)"}
  cycle:                             # source: primer Table 3, "+2 points" column; status: estimate
    {opr_nd: 40.0, tt4_K: 1550.0, eta_is_fan_nd: 0.92, eta_is_comp_nd: 0.90, eta_is_turb_nd: 0.92}
common_cycle:                        # source: primer §3.4 (TUM Flight Propulsion assumptions); status: estimate
  {pi_inlet_nd: 0.99, pi_burner_nd: 0.96, eta_mech_nd: 0.99, eta_burner_nd: 0.995}
sizing:                              # source: docs/knowledge/spec/2.5-propulsion.md (#19); status: estimate
  {toc_mach_nd: 0.80, toc_altitude_ft: 35000, fan_face_mach_nd: 0.62, hub_tip_ratio_nd: 0.30}
```
The `status` and `source` of each block are written as YAML keys (the comments above say which).
The fact-sheet source is `document: "CFM International, CFM56-5B engine fact sheet"`,
`locator: "Max. climb thrust, 35,000 ft Mach 0.8 ISA, engine installed (CFM56-5B4 column)"`.

**`mission.yaml`:**
```yaml
segment_weight_fractions:   # Roskam 1986 via UPM Aeronaves de Ala Fija (primer §5.1), status verified
  {engine_start_nd: 0.990, taxi_nd: 0.990, takeoff_nd: 0.995, climb_nd: 0.980, descent_nd: 0.990, landing_taxi_nd: 0.992}
reference_cruise:           # SPECIFICATIONS §1.5 class B (decision 5: t_ref at M 0.78)
  {mach_nd: 0.78, altitude_fl: 350}
```
No reserves: they arrive with #24 (decision below).

**`a320_identity.yaml`** (source `SPECIFICATIONS.md §1.5, blueprint decisions 15 and 18`,
read 2026-12-15; the wing block has its own source: Airbus ATA 57 training manual (2013), Lufthansa
ATA 51–57 training manual, Jenkinson et al. Data A, as listed in SPECIFICATIONS §1.5):
```yaml
class_a:
  fuselage: {length_m: 37.57, width_m: 3.95, cabin_width_m: 3.70, seats_nd: [150, 180], reason: "..."}
  configuration: {wing: low, engines: "two, under the wing", tail: conventional, reason: "..."}
  landing_gear: {track_m: 7.59, wheelbase_m: 12.64, reason: "..."}
  airport: {span_max_m: 36.0, sharklet_span_increment_m: 1.89, wing_span_max_m: 34.11, reason: "ICAO code C ..."}
  weight_class: {mtow_range_kg: [73500, 79000], reason: "..."}
  airfoil_family: {reason: "A320 supercritical family; only the mean thickness ratio moves"}
wing:
  {area_m2: 122.40, span_m: 33.91, aspect_ratio_nd: 9.40, root_chord_m: 6.07, kink_chord_m: 3.76,
   tip_chord_m: 1.50, mac_m: 4.19, taper_ratio_nd: 0.25, sweep_c4_deg: 24.9667,
   thickness_root_pct: 15.15, thickness_kink_pct: 11.75, thickness_tip_pct: 10.84, thickness_mean_pct: 11.9}
class_b:
  bpr:              {ceo_nd: 5.7, neo_nd: 11.0, bounds_nd: [5.7, 12.0], reason: "..."}
  wing_area:        {bounds_m2: [110.0, 135.0], reason: "+/- 10 % of 122.4 m2"}
  aspect_ratio:     {reason: "upper bound from wing_span_max_m: AR <= b_max**2 / S"}
  sweep_c4:         {bounds_deg: [22.0, 28.0], reason: "..."}
  thickness_mean:   {bounds_pct: [10.9, 12.9], reason: "+/- 1 point; root, kink and tip scaled together"}
  cruise_mach:      {bounds_nd: [0.76, 0.80], reason: "..."}
  cruise_altitude:  {bounds_fl: [330, 390], reason: "..."}
```
Each `reason` is the one-line *Why* of SPECIFICATIONS §1.5 for that row.

`make_artifacts.py`: `k_from_ab` reads `curve["A"]["payload_t"]`, `curve["A"]["range_nm"]` (raw
YAML through `yaml.safe_load`, as now; no other change to the script).

### Data contracts
- `make_artifacts.py` × `a320_airbus_ac.yaml`: the script reads `payload_range.<variant>.<mtow>.{A,B}`
  for `ceo_sharklet.mtow_73500`, `ceo_sharklet.mtow_78000`, `neo.mtow_73500`, `neo.mtow_79000`;
  all four exist in the current file (checked in the design session) and keep their names.
- "Every numeric leaf has a unit suffix": checked by the loader itself (#14 raises otherwise).
- Documented states: values with `status: to_check` (LEAP take-off thrust, LEAP weight, CFM56
  maximum climb thrust) and `status: estimate` (cycle and sizing blocks).

### Run
None.

### Measurement
- Reference: the *Validation* values (design session, 15 Dec 2026), deterministic.
- Comparison key: each quantity of *Validation*, compared one by one.
- Conditions that must match: None. (deterministic algebra, no run)
- Near-limit rule: None.
- Premises: None.
- Recalibration: none — because the step changes no cost per unit.
- Comparable subsets: None.
- Gate: the tolerances of *Validation* · if not met: PR with the per-quantity breakdown, no tuning of data or constants to reach them.
- Generalisation: None.

## Files
- Modify: `config/reference/a320_airbus_ac.yaml` — unit suffixes on every numeric leaf, values unchanged
- Create: `config/reference/a320ceo.yaml`, `config/reference/a320neo.yaml`, `config/reference/engines.yaml`, `config/reference/mission.yaml`, `config/reference/a320_identity.yaml`
- Modify: `docs/primer/scripts/make_artifacts.py` — payload–range access in `k_from_ab` only
- Tests: `tests/reference/test_reference_data.py`
- Must not change: `docs/primer/generated/values.tex` (must come out identical), `docs/primer/generated/*.pdf` (the script rewrites them byte-differently: restore them with `git checkout`, never commit them)

## Plan steps

### P1 — Airbus AC file compliant, primer K values reproduced (tracer bullet)
- **What:** `a320_airbus_ac.yaml` rewritten with suffixes; `make_artifacts.py` adapted; a test
  recomputes the primer's K and implied OEW from the **loaded** data (SI, converted back to t and
  NM in the test) with primer eq. 38: `OEW = MZFW - PL_A`, `K = (R_B - R_A) / ln((OEW + PL_A) /
  (OEW + PL_B))`, MZFW 60.5 t (ceo) and 62.8 t (neo).
- **Acceptance criterion:** the test passes; running `.venv\Scripts\python docs/primer/scripts/make_artifacts.py`
  then `git diff --exit-code docs/primer/generated/values.tex` exits 0.
- **Tests:** `tests/reference/test_reference_data.py::test_airbus_ac_loads`,
  `tests/reference/test_reference_data.py::test_primer_k_values_reproduced`
- **Still failing after this step (owned by later steps):** `test_all_reference_files_load`, `test_aircraft_weights`, `test_engine_data_and_status`, `test_identity_baseline_inside_bounds`, `test_wing_consistency`, `test_mission_fractions`, `test_neo_airframe_unchanged` (P2)

### P2 — ceo, neo, engines, mission and identity files
- **What:** the five new files with the content of *Interfaces*, and the `ground_clearance_light` block of `a320_airbus_ac.yaml`.
- **Acceptance criterion:** all six files load; values and statuses as in *Validation*.
- **Tests:** `tests/reference/test_reference_data.py::test_all_reference_files_load` (parametrised
  over `config/reference/*.yaml`), `::test_aircraft_weights`, `::test_engine_data_and_status`,
  `::test_identity_baseline_inside_bounds`, `::test_wing_consistency`, `::test_mission_fractions`,
  `::test_neo_airframe_unchanged`
- **Still failing after this step (owned by later steps):** None.

## Decisions
- `mission.yaml` holds only sourced values (Roskam fractions and the reference cruise); the
  reserves are added by task #24 from the Airbus AC, with no provisional numbers now, because a
  placeholder would silently enter the calibration (AH, design session 15 Dec 2026).
- `payload_range` points become `{payload_t, range_nm}` mappings and the primer script is adapted,
  because the loader renames keys by suffix and a list `[t, NM]` has no unit key (AH).
- The LEAP-1A weight is stored as published (2990 kg with fluids), `status: to_check`, no
  homogenisation (#19, decision 8) (AH).
- Sweep stored in degrees with 4 decimals (24.9667 = 24° 58 min); the loader converts to radians (AH).
- Engine and aircraft data are separate files, and nothing is duplicated between them: common
  A320 geometry lives only in `a320_identity.yaml` or `a320_airbus_ac.yaml` (AH).
- Free: YAML layout, comments, `reason` wording (from SPECIFICATIONS §1.5), order of keys.
- `a320_identity.yaml` restates the class-A values that also appear in `a320_airbus_ac.yaml` (fuselage length, track, wheelbase) and the BPR baselines of `engines.yaml`, as the only exception to the no-duplication rule, because SPECIFICATIONS §1.5 stores the whole of class A in that file and #16 reads `class_a.fuselage.length_m` from it; a test asserts each copy equals its source. (AH, preflight)
- Every block-level `source` that *Interfaces* gives without a date gets `read_on: 2026-12-14` when its value comes from primer Table 10 (date of the table caption) and `read_on: 2026-12-15` otherwise (CFM56-5B fact sheet, primer Table 3 and §3.4, `2.5-propulsion.md`, Roskam fractions, SPECIFICATIONS §1.5 and the wing sources); the LEAP take-off block has `document: "Aircraft Commerce 2021 (secondary, primer Table 10)"` — because the loader rejects a `source` without `read_on` and a nearer `source` replaces the file-level one. (AH, preflight)
- `ground_clearance_light` carries its own block `source` (same document as the file, `read_on: 2026-12-15`, `locator` with the two figure numbers, the weights and CG 26.5 %), because it was read on a later date than the file-level source. (AH, preflight)
- `a320_airbus_ac.yaml` stays ASCII-only, because `make_artifacts.py` reads it with `Path.read_text()` without an encoding (cp1252 on Windows) and the script must not change beyond `k_from_ab`. (AH, preflight)
- Engine certificate citations follow `docs/knowledge/spec/2.5-propulsion.md` (#19: EASA TCDS E.003 for the CFM56-5B4, FAA TCDS E00089EN for the LEAP-1A26), because it is the newer contract; the PR lists under Follow-ups that SPECIFICATIONS §2.3 still says "TCDS E.067/E.110" and a reserves policy in `mission.yaml`. (AH, preflight)

## Out of scope
- Reserves and field-length curves — #24.
- A321 files — #46.
- Any calibration constant (`k_D`, `k_W`, clearance axis height): computed at run time by #16 and #20, never stored.
- Changing primer values or the primer text.

## Validation
- K values from the loaded payload–range data (primer `values.tex`): `K_ceo = 12391 NM`,
  `K_neo = 15017 NM` (± 1 NM, rounding of the primer), implied OEW 42.46 t and 45.08 t (± 0.01 t).
- Loaded SI values (hand conversions): `engines.leap_1a26.fan_diameter_m == 78.0*0.0254`;
  `engines.cfm56_5b4.max_climb.thrust_n == 5630*4.4482216152605` (1e-9 relative);
  `a320_identity.wing.sweep_c4_rad == radians(24.9667)`; `mission.reference_cruise.altitude_m == 350*30.48`.
- Status: `engines.leap_1a26.certificate_weight.source.status`, `engines.leap_1a26.takeoff.source.status`
  and `engines.cfm56_5b4.max_climb.source.status` are `"to_check"`; the `cycle`, `common_cycle` and
  `sizing` blocks `"estimate"`; `engines.cfm56_5b4.source.status` and the wing block `"verified"`.
- Wing consistency: `sqrt(aspect_ratio * area) == span` within 0.05 m (33.92 vs 33.91);
  `span + sharklet_span_increment == 35.80` within 0.005 m; `wing_span_max == span_max - sharklet_span_increment` within 1e-9.
- Identity bounds (negative control included): each class-B baseline lies inside its bounds
  (BPR 5.7 and 11 in [5.7, 12], 122.4 in [110, 135], 24.97° in [22, 28], 11.9 % in [10.9, 12.9],
  M 0.78 in [0.76, 0.80], FL350 in [330, 390]); the test also checks that a copy of the identity
  with `bpr.bounds_nd` set to `[6.0, 12.0]` (built in the test, not a file) makes the same check fail.
- Mission: product of the six fractions = 0.9386 (± 1e-4).
- Same airframe, lower nacelle (AC figures read in the design session): in
  `ground_clearance_light`, every airframe point of the neo (`d1`, `cp1`, `w1`, `w2`, `vt`) equals
  the ceo one within 0.01 m, while `n1` drops by 0.112 m; `test_neo_airframe_unchanged` asserts
  both. Nacelle width / fan diameter: 1.2105 (ceo) and 1.3123 (neo), ± 1e-4.
- Cross-file copies (in `test_identity_baseline_inside_bounds`): identity `class_a.fuselage.length_m`, `class_a.landing_gear.track_m` and `wheelbase_m` equal `a320_airbus_ac.dimensions.length_m`, `track_m`, `wheelbase_m`; `class_b.bpr.ceo_nd` and `neo_nd` equal `engines.cfm56_5b4.bpr_nd` and `engines.leap_1a26.bpr_nd` (1e-9 relative).
- Baselines of the identity-bounds check: `class_b.bpr.ceo_nd` and `neo_nd`; `wing.area_m2`, `wing.sweep_c4_rad`, `wing.thickness_mean_nd`; `mission.reference_cruise.mach_nd` and `altitude_m`; each against the SI-converted `bounds_*` of its `class_b` entry.

## Pre-approved
Pre-approved: packages: none; downloads: none; long runs: none

## Progress
- P1: done
- P2: done
