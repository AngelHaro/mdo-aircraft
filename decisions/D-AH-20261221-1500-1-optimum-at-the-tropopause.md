# D-AH-20261221-1500-1 — An optimum at the tropopause is judged from both sides

- **Decided by:** AH (accepted on 21 Dec 2026, PR #124); proposed by Claude in the
  review of #116–#118
- **Step:** #118 (gate of *Run*) · **Plan step:** 2
- **Problem:** the full optimum of `lhs_01` lies at 11 000 m, where the ISA temperature gradient jumps.
  The gradients of the ceiling ratio and of the block time do not exist there, so the KKT residual of
  the driver cannot be trusted: the gate (1e-6) fails and `margin.json` has no verdict.
- **Choice:** when an optimisation stops unconverged within 1 m of the tropopause, solve the problem
  with the altitude <= 11 000 m and with the altitude >= 11 000 m (`question3.tropopause_optimum`).
  Accept the point only if both sides converge there, under the same 1e-6 limit, with the same fuel
  (1e-9 relative). If a side finds an optimum away from the tropopause, that one is kept.
- **Why:** each side is smooth, so the KKT conditions hold on each; stationary on both sides means that
  no feasible direction improves the design to first order. The gate limit, the ranges, the 1 %
  threshold and the atmosphere do not change. Rejected: raising the KKT limit for this case (it would
  accept a point without evidence); excluding `lhs_01` from the gate (it hides a valid optimum);
  smoothing the ISA (it changes the model of questions 1 and 2, frozen since G4).
- **Affects:** `src/mdo/aircraft/question3.py`, `src/mdo/aircraft/question3_margin.py`,
  `results/q3_margin/`, `tests/studies/test_q3_margin_run.py::test_gate`; #40, which should use the
  same function.
