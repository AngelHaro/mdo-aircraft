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
  `tests/aircraft/propulsion/test_eedb_check.py`. The hypothesis is **rejected**:
  1. At sea-level static take-off the databank gives TSFC LEAP / CFM = 0.7575 (CFM56-5B4/P, UID
     3CM026: 1.132 kg/s at 120.11 kN; LEAP-1A26, UID 20CM089: 0.861 kg/s at 120.6 kN). The model,
     with its own OPR, BPR and take-off Tt4, gives 0.7416: it already credits the LEAP with a
     slightly *larger* advantage than the official data.
  2. Anchoring each engine's component efficiencies to its own databank TSFC (same shift on the
     three isentropic efficiencies, found by bisection) and carrying them to cruise (M 0.78, FL350)
     *raises* the cruise TSFC ratio from 0.8587 to 0.8723 (SLS evaluated with the databank OPR and
     BPR) or 0.8945 (with the model's OPR and BPR).
  3. With that ratio the G3 errors grow (approximation: the ceo is re-fitted by `k_tsfc`, so only
     the neo moves): K ratio −6.9 / −9.7 points, 79 t A −7.5 / −10.2 %.
- **Why not adopt the anchored cycle:** it moves the prediction away from every neo datum, and the
  SLS → cruise transfer of a design-point-everywhere cycle with constant OPR is itself uncertain (the
  two transfer variants differ by 2.6 %). The estimates stay; the databank becomes validation data.
- **Consequence for G3:** with official engine data the prediction half cannot be met without fitting
  on neo data. G3 stays "decomposition met; prediction not met, diagnosed". The remaining gap lies
  between the model (14.6 % TSFC gain, 12.1 % trip-fuel gain on JFK–DEN) and the apparent K of the
  Airbus charts (+20.2 %), not in the engine data: the manufacturer states 15 % lower fuel burn
  (CFM International / Safran product pages).
- **Open:** (a) the databank values are read from the copy shipped in pycontrails 0.66.1, identical
  in OpenAP 2.6.2 and, for the LEAP, in two independent studies; `status: to_check` until AH confirms
  them in the EASA xlsx. (b) The neo OEW gap (model 43.9 t, charts 45.0–45.2 t, Aircraft Commerce
  +1.2 t over the ceo) is not addressed here.
- **Affects:** `config/reference/engines.yaml`, `tests/aircraft/propulsion/test_eedb_check.py`,
  `docs/knowledge/spec/2.11-question1.md` (*Engine check against ICAO data*), committed results of
  `results/q1_validation/` (configuration hash only).
