# Session 20261217-2200 — #28 Calibration design (knobs, targets, identifiability)

| Time | Who | What | Ref |
|---|---|---|---|
| 19:45 | AH-agent | Uncalibrated ceo/neo residuals and sensitivity matrix: kappa 21 094 with four knobs, 331 with three; k_reserve and k_short_segments collinear | 2.10-calibration.md |
| 20:10 | AH-agent | Found chart weight variants (ceo 73.5 t MZFW 60.9 t, neo 79 t 64.5 t) and checked the Lido fit (k_short 0.1-0.3) | 2.10-calibration.md |
| 20:28 | AH | Options 1a-6a: chart weights, 78 t fit + 73.5 t hold-out, k_reserve fixed, M* from M_DD, field block, Q1 criteria kept | #28 |
| 21:00 | AH-agent | FCOM cruise table (GtG fig. F27) read and verified in the browser: thrust-limited edges and fuel flows | a320_design_data.yaml |
| 21:19 | AH | Option 7a: triangular chain (M*, k_cd0, k_tsfc, k_short_segments, field knobs), one datum per knob | #28 |
| 22:00 | AH-agent | Contract 2.10-calibration.md; SPECIFICATIONS and blueprint gates G2/G3 at chart weights | this PR |
