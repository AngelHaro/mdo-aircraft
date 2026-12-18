# D-AH-20261218-1330-1 — Engine check against the ICAO Engine Emissions Databank

- **Decided by:** AH (asked for official engine data after the #32/#33 review); analysis by AH-agent
- **Step:** follow-up of #33 (issue #93) · **Plan step:** —
- **Problem:** #33 left the hypothesis that the model's LEAP-1A26 TSFC is too high relative to the
  CFM56-5B4, which would explain the G3 miss of #32 (79 t A −5.74 %, K ratio −5.13 points). Both
  cycles use estimated parameters (`engines.yaml`, `cycle`, `status: estimate`, primer Table 3).
  The check had to use official data that are not the neo payload-range charts (G3 forbids fitting
  on them).
- **Choice:** keep the cycle estimates unchanged; record the databank values of both engines in
  `engines.yaml` (`icao_eedb`, read by no model input) and the check in
  `tests/aircraft/propulsion/test_eedb_check.py`. For the CFM56-5B4 standards rated at 120.1 kN
  the hypothesis is **not supported**:
  1. At sea-level static (SLS) take-off the databank gives TSFC LEAP / CFM = 0.7575 (CFM56-5B4/P,
     UID 3CM026: 1.132 kg/s at 120.11 kN; LEAP-1A26, UID 20CM089: 0.861 kg/s at 120.6 kN). The
     model, with its own OPR, BPR and take-off Tt4, gives 0.7416: it already credits the LEAP with
     a slightly larger advantage than these data.
  2. Anchoring each engine's component efficiencies to its own databank TSFC (same shift on the
     three isentropic efficiencies, found by bisection) and carrying them to cruise (M 0.78, FL350)
     raises the cruise TSFC ratio by 1.6 % or 4.2 %, from 0.8587 to 0.8723 (SLS evaluated with the
     databank OPR and BPR) or 0.8945 (with the model's OPR and BPR). The LEAP cruise TSFC advantage
     falls from 14.1 % to 12.8 % or 10.6 %.
  3. With that ratio the G3 errors grow (approximation: the ceo is re-fitted by `k_tsfc`, so only
     the neo moves): K ratio −6.9 / −9.7 points, 79 t A −7.5 / −10.2 %.
- **Which CFM56-5B4:** the result depends on the standard, so it is fixed by a criterion chosen
  before this check: the take-off thrust of `engines.yaml` (12 010 daN, CFM56-5B4/P, since #20),
  which is also the engine of the Lido flight plans used in #28. The databank has five standards:

  | UID | Standard | Rated thrust | SLS ratio LEAP / CFM | Anchored cruise ratio |
  |---|---|---|---|---|
  | 2CM014 | 5B4 | 117.9 kN | 0.7219 | 0.8185 / 0.8401 |
  | 2CM018 | 5B4/2 (DAC) | 117.9 kN | 0.7133 | 0.8196 / 0.8275 |
  | 3CM021 | 5B4/2P | 120.1 kN | 0.7521 | 0.8634 / 0.8861 |
  | 3CM026 | 5B4/P | 120.11 kN | 0.7575 | 0.8723 / 0.8945 |
  | 01P08CM105 | 5B4/3 | 120.1 kN | 0.7508 | 0.8807 / 0.8840 |

  The three standards rated at 120.1 kN all raise the ratio (tested). The two original 117.9 kN
  standards would lower it to 0.82–0.84 and would favour G3; they are not the engine rated in
  `engines.yaml`, and choosing them after seeing this result would be fitting on the outcome.
- **Why not adopt the anchored cycle:** it moves the prediction away from every neo datum, and the
  SLS → cruise transfer of a design-point-everywhere cycle with constant OPR is itself uncertain (the
  two transfer variants differ by 2.5 % in the ratio). The estimates stay; the databank becomes
  validation data.
- **Consequence for G3:** with the official data of the rated engines, the prediction half cannot be
  met without fitting on neo data. G3 stays "decomposition met; prediction not met, diagnosed". The
  remaining gap lies between the model (cruise TSFC −14.1 %; JFK–DEN trip fuel −12.1 %, of which the
  Shapley TSFC term is −14.6 points) and the apparent K of the Airbus charts (+20.2 %). The
  manufacturer states 15 % less fuel than the CFM56
  (<https://www.cfmaeroengines.com/leap/delivering-on-promises>; Safran LEAP-1A page
  <https://www.safran-group.com/products-services/leap-1a-new-generation-engine-single-aisle-commercial-jets>).
- **Sources of the databank values:** ICAO Aircraft Engine Emissions Databank issue 32B
  (<https://www.easa.europa.eu/en/downloads/131424/en>, `edb-emissions-databank_v32B__web_.xlsx`,
  sheet *Gaseous Emissions and Smoke*), read in the built-in browser on 2026-12-18 (AH-agent); all
  six CFM56-5B4 and seven LEAP-1A26 rows equal the v32 copies shipped in pycontrails 0.66.1 and
  OpenAP 2.6.2, which were used first. The LEAP values
  are also quoted by a Cranfield ASME accepted manuscript, Table 2 (take-off 861, climb 710)
  (<https://dspace.lib.cranfield.ac.uk/server/api/core/bitstreams/5e838c06-ee2e-4712-9cc0-4773a1600848/content>),
  and by the IST LPPT emissions repository README
  (<https://github.com/bernardoespiritosanto-IST/Assessment-of-Aircraft-Exhaust-Emissions-from-LPPT-Air-Traffic-Using-Flight-Simulation>).
  20CM089 is superseded by 01P20CM128 (same values), itself superseded by 08P28CM155 (fuel flow
  0.8648 kg/s, +0.4 %; OPR 33.18; BPR 10.71); with 08P28CM155 the SLS ratio is 0.7606 and the
  verdict is unchanged.
- **Open:** the neo OEW gap (model 43.9 t, charts 45.0–45.2 t, Aircraft
  Commerce +1.2 t over the ceo) is not addressed here.
- **Reproduce the G3 numbers of item 3:** with `k = load_knobs()`, build the neo with
  `replace(k, k_tsfc=k.k_tsfc * f)` for f = 0.8723 / 0.8587 = 1.0158 and 0.8945 / 0.8587 = 1.0417,
  then `chart_range_m` and `chart_apparent_k_m` of `mdo.aircraft.calibration` at the 73.5 t and 79 t
  chart points, the ceo kept at `k` (as in `question1._apparent_k_m`). Not a test: it runs about
  70 MDAs.
- **Affects:** `config/reference/engines.yaml`, `tests/aircraft/propulsion/test_eedb_check.py`,
  `docs/knowledge/spec/2.11-question1.md` (*Engine check against ICAO data*), committed results of
  `results/q1_validation/` (configuration hash only).
