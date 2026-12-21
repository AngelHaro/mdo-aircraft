# D-AH-20261221-1630-1 — What #41 and #42 compare, and the sources of the cost index

- **Decided by:** AH (design session of #41 and #42)
- **Step:** #41, #42 · **Plan step:** —
- **Problem:** the coupling of question 3 is weak, so MDF and IDF cost about the same on it; the fuel–time front
  needed a range, an independent check and a reading that does not rest on the model alone.
- **Choice:** (1) MDF against IDF on one open mission and on an analytical pair with a variable coupling;
  (2) time from −3 % to +3 % in 13 points; (3) the reference aircraft flown at other speeds beside the front;
  (4) NSGA-II 80 × 100, then polished; (5) the implied cost index is compared, not gated, with Airbus,
  *Getting to Grips with the Cost Index* (1998: Fig. 27, Table 2), and with the A320 costs per minute of
  BEACON D3.2 (SESAR JU, 2021: Tables 4, 8 and 22).
- **Why:** (1) the pair shows what the aircraft cannot; (2) it reaches both Mach bounds, 0.76 and 0.80; (3) it
  separates redesign from operation; (4) it uses neither gradients nor the neo as start; (5) Airbus gives the
  Mach of each cost index and BEACON what an airline pays, but the first is a CFM56 aircraft at 1998 prices and the
  second spans 3 to 51 kg/min.
- **Affects:** `studies/q3_mdf_idf/`, `studies/q3_pareto/`, `docs/knowledge/spec/2.11-question3.md`.
