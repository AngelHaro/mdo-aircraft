# D-AH-20261219-0100-1 — MVP review (#37): go to question 3 without changing the model

- **Decided by:** AH (rule: change the model only where official data back the change, never to
  make a result match); analysis by AH-agent, 19 Dec 2026.
- **Step:** #37 (MVP review, gate G4)
- **Problem:** with the results of question 1 (#33, #97) and question 2 (#36) read, is the model
  sound for question 3 as it is (go), or must something change first (change)? Open items: the
  flat optimum, the neo's thrust ceiling (0.9916 as built), the 1.9 in fan offset, the BPR bound at
  800 NM, the reproducibility tolerance and run time of `test_q2_run.py`, and the items inherited
  from the plan.
- **Choice:** **go.** No change to `config/calibration/`, the airframe parameters or the propulsion
  model; the freeze from G4 stands. Follow-ups triaged below.
- **Why:** gate G3 is met (stage 2, `D-AH-20261218-1400-1-g3-gap-location`) and gate G4 is met
  (#36). The one change examined (below) has no official data behind it.
- **Affects:** `docs/knowledge/spec/2.11-question2.md` (*Findings*), STRATEGY.md (#36, #37), the
  design of #39, a new chore step for the tests of #36.

## The change examined and withdrawn

Proposal (AH-agent, this session): the modelled LEAP-1A26 has its fan sized at its predicted TOC
thrust (4 930 lbf, from the take-off rating and the lapse law calibrated on the CFM56-5B4, #20), which
gives 76.09 in against the real 78 in. Scaling the TOC thrust by (78/76.09)² = 1.0508 at BPR 11
gives 78.0 in, a clearance of 0.465 m and a ceiling ratio of 1.034, but a static take-off thrust of
126.8 kN against the certified 120.6 kN (checked with `question2._analysis`, 19 Dec 2026). The
proposal was to fit a LEAP-specific lapse (TOC / take-off thrust ≈ 0.191 instead of 0.182) on the
78 in fan.

Withdrawn because the 78 in fan does not measure the TOC thrust of the -1A26 rating: every LEAP-1A
rating (23 000–35 000 lbf, A319neo to A321XLR) has the same 78 in fan, and the ratings differ by
a data plug, not by hardware (CFM International, LEAP product page, read 19 Dec 2026; AIN Online,
*CFM to build 34K-pound thrust-rated Leap for A321XLR*, 18 Jul 2022). The fan is sized for the
family, not for the A320neo rating, so fitting the A320 rating's lapse on it would force the model.
No maximum-climb thrust of the LEAP-1A26 is published; the neo's ceiling ratio (0.9916 on
JFK–DEN, 0.880 at 79 t) stays a reported limitation of the #20 prediction.

## Reading of question 2 for the report

- The bypass ratio of the LEAP-1A26 lies on the optimum of this model: trip fuel changes by less
  than 3 kg (0.04 %) between BPR 10.8 and 11.4 and by less than 11 kg (0.15 %) between 10.5 and
  12.0 (`bpr_sweep.json`, rubber engine). The left branch (take-off field length sizes the engine)
  falls steeply; the right branch (ceiling sizes it) rises gently.
- Agreement with BPR 11.0 is not a validation criterion of question 2: the real engine serves the
  whole A320neo family and was chosen with objectives the model does not have (other missions,
  cost, noise, maintenance). The model's optimum is that of an engine designed for the A320neo
  alone on JFK–DEN.
- The 3.2 cm between the modelled and the real clearance is reported, not corrected; the answer of
  question 2 is read in model terms (*Model offset*). `Hypothesis:` part of the offset is the family
  sizing of the real fan.

## Triage of #102

| Follow-up | Triage |
|---|---|
| BPR bound 12 active at 800 NM | to the design of #39 (question 3 sets its own bounds); decided there |
| Fan-diameter correction fitted on the LEAP-1A26 | not pursued (above); *Findings* of 2.11-question2.md reworded |
| `test_q2_run.py` repeats the study (reuse `all_dir`) | new chore step, with the next item |
| `REL_POSITION` back to 1e-6 (Windows and Linux agree to ~3e-8 since `best_start`) | new chore step, with the previous item |

## Carried to the design of #39 (question 3)

- Whether question 3 needs a sensitivity of its answer to the TOC / take-off thrust ratio of the
  rubber engine, since the ceiling is the active constraint of question 2 (option, not decided).
- Inherited: OEW of the neo and landing C_L,max (#93); M_DD law (Torenbeek or Korn); `load()`
  cannot be pickled, which the parallel DoE of #40 needs.
