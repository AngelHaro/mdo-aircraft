# D-AH-20261221-1510-1 — Flap moment by Scholz, and how #40 ranks, searches and splits the gain

- **Decided by:** AH (design session of #126 and #40)
- **Step:** #126, #40 · **Plan step:** —
- **Problem:** the trim row used an estimated moment with landing flaps (−0.35) that moved the gains with
  t/c fixed; #40 had no rule for a valid ranking, the starts or the split of the gain.
- **Choice:** (1) moment of each wing by Scholz ch. 11, eqs. 11.30, 11.31 and 11.33, with c'/c at its
  geometric limit, 1.245; (2) ranking valid with Q² ≥ 0.95 of the quadratic model and the same order in both
  seeds; (3) four groups (engine, planform, thickness, cruise), first, last and Shapley; (4) ten starts.
- **Why:** (1) with a value per wing the nominal gains do not depend on c'/c, which Airbus does not
  publish; (2) the linear model leaves 14 % of the variance unexplained, the quadratic 0.3 %; (3) t/c
  stops at a validity limit of the model, so its share must be visible; (4) the rule of question 2.
- **Affects:** `config/question3/a320_balance.yaml`, `src/mdo/aircraft/balance.py`, `question3.py`,
  `results/q3_margin/`; `studies/q3_remodelled/`, `docs/knowledge/spec/2.11-question3.md`.
