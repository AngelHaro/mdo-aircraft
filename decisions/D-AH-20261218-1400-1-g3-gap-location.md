# D-AH-20261218-1400-1 — Where the G3 gap lies: the LEAP installed cruise TSFC

- **Decided by:** AH (asked for the three checks after #95); analysis by AH-agent. **Pending AH:**
  the choice between options A and B below.
- **Step:** follow-up of #33 and of `D-AH-20261218-1330-1-eedb-engine-check` (issue #93)
- **Problem:** G3 (prediction half) is missed (79 t A −5.74 %, K ratio −5.13 points), and anchoring
  the cycles to official SLS engine data moves the prediction further away. Is the reference (the
  Airbus charts) the outlier, or the model, and where?

## Check 1 — assumptions of the Airbus charts

Airbus A320 AC rev. May 2023, section 3-2-1 (read 2026-12-18): the three payload-range figures
(CFM56 wing tip fence, CFM56 sharklet, neo) carry only the note that the curves are for information
and that approved data are in each operator's manuals. No reserves, alternate, cruise speed, flight
level, fuel density or OEW is stated. The list of effective content dates the two CFM56 figures May
01/15 and the third figure (the neo, by elimination) Dec 01/18. **Result:** the charts cannot be put
on a common basis from the document; no correction can be derived without inventing assumptions.

## Check 2 — the independent operational data (Lido)

Aircraft Commerce 123 (2019) Lido flight plans, each variant at its own zero-fuel weight and still-air
distance (`a320_design_data.yaml`, `lido_flight_plans`; neo data were kept for validation only, #28):
block fuel neo / ceo = 0.858–0.859 on the four routes. The model's neo / ceo trip-fuel ratio is
3.6–5.1 % higher (`prediction.json`, `lido_ratio_*`). **The operational data agree with the charts,
not with the model.**

Diagnosis (neo-only scale f on the installed TSFC, ceo untouched; not a calibration):

| Matched data | f | Implied installed cruise TSFC LEAP / CFM |
|---|---|---|
| Lido, mean of the four `lido_ratio` residuals = 0 | 0.9599 | 0.8243 |
| Airbus charts, K ratio error = 0 | 0.9573 | 0.8221 |
| Model today | 1 | 0.8587 |
| Cycle anchored to the ICAO databank at SLS (previous decision) | — | 0.8723 / 0.8945 |

The two neo datasets, built independently, agree within 0.27 %. With f fitted on Lido alone, the
charts give: 79 t A −1.12 %, B −0.39 %, C +4.70 %; 73.5 t A +3.40 %, B +0.50 %; K ratio −0.32
points — gate G3 would hold, the charts unused in the fit. The two largest residuals (79 C, 73.5 A)
are the points most sensitive to the neo OEW, which the model has 1.34 t below the charts.

## Check 3 — what this means

1. The deficit is a single, well-located quantity: the **installed cruise TSFC of the LEAP-1A26
   relative to the CFM56-5B4**. External data imply about −17.6 %; the model gives −14.1 %.
2. It is consistent with the manufacturer's figure: 15 % less fuel than the CFM56 at aircraft level
   is about what −17.6 % of TSFC gives after the model's own installation penalties (nacelle drag,
   propulsion weight, nacelle proportions: +2.6 points in #33).
3. **Why official engine data do not help:** the ICAO databank is sea-level static. There the
   databank gives LEAP / CFM = 0.7575; the external data imply 0.82 at cruise. The model's cycle
   (design point at every condition, constant OPR, BPR and component efficiencies) carries 0.7575
   to 0.87–0.89 at cruise: it loses too much of the LEAP's advantage between take-off and cruise.
   The weak link is the SLS → cruise behaviour of the simple cycle, not the engine data. No public
   official cruise TSFC exists for either engine to close it from engine data alone.
4. The Airbus charts are therefore not the outlier. The earlier wording of
   `D-AH-20261218-1330-1-eedb-engine-check` ("the gap is ... not in the engine data") is refined
   here: the gap is in the engine's cruise behaviour, which the public engine data do not reach.

## Options (decision of AH)

- **A. Keep question 1 as pure prediction.** G3 stays not met, with this diagnosis as the result:
  a model calibrated only on the ceo, with a first-principles cycle, captures about three quarters
  of the neo gain; the missing quarter is the LEAP cruise TSFC (≈ 4 %), confirmed by two independent
  datasets. Nothing changes in the code.
- **B. Two-stage question 1.** Stage 1 = A. Stage 2: one engine knob for the LEAP's installed cruise
  TSFC, fitted on the Lido neo / ceo ratios only (f ≈ 0.960), and the Airbus charts kept as
  out-of-sample validation (G3 would hold: K −0.32 points, all points within ±5 %). It is an engine
  knob, not airframe retuning (blueprint G3: "without airframe retuning"), but it reverses the #28
  rule that the neo Lido data are validation only, and it must be declared as post-hoc in the report.
  The calibrated neo is then the starting point of question 2 (#35 decides how the knob extends to
  other BPRs).
- Either way, the neo OEW (model 43.9 t, charts 45.0–45.2 t, Aircraft Commerce +1.2 t over the ceo)
  stays a separate open item.

- **Reproduce:** the commands in
  `docs/knowledge/spec/2.11-question1.md`, *Where the G3 gap lies*.
- **Affects:** `docs/knowledge/spec/2.11-question1.md`; option B would affect `calibration.py`,
  `question1.py`, `config/calibration/`, SPECIFICATIONS and the blueprint (gate G3 text).
