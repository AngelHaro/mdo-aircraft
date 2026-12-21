# D-AH-20261221-0230-1 — Question 3 (#39): Korn's law, anchored weights and a balance constraint

- **Decided by:** AH (options 1a–13a, design session of 21 Dec 2026); analysis by AH-agent. The 0.5 % MAC
  tolerance of the balance, dropping the landing C_L,max from the margin check and the extra step that
  builds the problem were proposed by AH-agent and accepted by AH.
- **Step:** #39 (design)
- **Problem:** which drag-divergence law, weight mode, reference and extra constraints make the
  optimum of question 3 defensible.
- **Choice:** `docs/knowledge/spec/2.11-question3.md`. In short: Korn with sweep instead of Torenbeek
  7-38 (question 3 only); MTOW fixed at 79 t with MLW and MZFW anchored on the neo; gain measured
  against the engine-only optimum; balance no worse than the neo with the tail fixed; balance and
  margin steps before #40; #44 and #46 last.
- **Why:** Torenbeek's sweep trend is contradicted by the 29 aircraft of Ciornei (2005) and takes the
  sweep to its bound; a free MTOW would turn the known OEW error of the neo into a design gain; a
  balance constraint added after #40 would force #40–#42 to be repeated.
- **Affects:** blueprint and SPECIFICATIONS (§1 scope, class-B table, §2.11), STRATEGY §S8, the step
  specs of S8. Questions 1 and 2, their calibration and their results do not change.
