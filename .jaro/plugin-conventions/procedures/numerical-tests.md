# Procedure: tests for numerical code

Read before writing tests when *Validation* has numerical cases or the step discretises a model. Methods, not just the rule "validate against *Validation*". Each point has a one-line example.

Done when: every numerical test names where its expected value comes from, why its tolerance is that size, and the case that would make it fail.

1. **Independent oracle.** Name its source in the spec, or search for one (a published worked example, an open-source reference) before accepting that there is none. The expected value comes from *Validation*, a published reference, an analytical solution or a hand calculation written in the test — never from running the code under test, and never from re-implementing the same formula the same way (that test can only agree with itself). The docstring cites the source (book/paper + equation or table).
   - `expected_cl = 2 * math.pi * alpha_rad  # thin-airfoil theory, Anderson, Fundamentals of Aerodynamics, ch. 4`
2. **Justified tolerance.** Say which error it absorbs and where its size comes from: round-off (`rel=1e-12`), a reference given to 3 digits (`rel=5e-4`), discretisation error at this mesh (from the convergence test below).
   - `assert cl == pytest.approx(expected_cl, rel=2e-2)  # 20 panels: discretisation error ~1 %`
3. **Physical limit cases.** The limits where the answer is known: zero angle, infinite aspect ratio, flat plate, symmetric geometry, zero load, a single element.
   - `assert lift_n(alpha_rad=0.0, camber=0.0) == pytest.approx(0.0, abs=1e-12)`
4. **Conservation and invariants.** What must hold whatever the input: forces sum to zero at equilibrium, energy is conserved, a matrix is symmetric or positive definite, results do not depend on units or on the order of the inputs.
   - `assert np.allclose(k_matrix, k_matrix.T)`
5. **Order of convergence.** With discretisation, refine 2–3 times and check the observed order against the method's: `p = log(e1/e2) / log(h1/h2)` within ± a stated tolerance.
   - `assert p_observed == pytest.approx(2.0, abs=0.2)  # second-order scheme`
6. **Manufactured solution** when there is no analytical one: choose the solution, derive the source term by hand, check the code recovers the chosen solution.
   - `u_exact = np.sin(np.pi * x); f = np.pi**2 * u_exact  # for -u'' = f`
7. **Units in names** of every quantity with a unit (`span_m`, `velocity_m_s`, `alpha_rad`), and SI unless the spec says otherwise.
8. **A test that can fail.** For each test, the faulty behaviour it would catch is clear from its name or a comment (a sign error, a missing factor of 2, the wrong mesh order); a test that would pass with the wrong code is removed.

9. **No exact equality on floating-point results.** Results of BLAS, LAPACK, iterative solvers or sums in another order are compared with a tolerance of a few ulp or a justified relative one; `==` only for values exact by construction, said in the test.
   - `assert x_n == pytest.approx(x_ref, rel=4 * np.finfo(float).eps)`
10. **Finite-difference criteria that can hold.** A derivative check by finite differences uses steps scaled to the reference value (e.g. 1e-4…1e-6 × ref) and asks for a plateau over them, or a tolerance that scales with h (forward) or h² (central): at a fixed step the truncation of a high-order term (a quartic wave-drag term at 1e-3 × ref) is not a bug. Points where the function is not smooth are excluded by name, each with the check that replaces it: an interpolation knot (C¹ across it, plateau just off it), an output that is an argmin or comes from an iterative search (its derivative is round-off noise: test the smooth quantities it feeds), a clip or a branch switch.
    - `assert rel_err(fd_central(f, x, h), df(x)) < 10 * (h / ref) ** 2  # O(h²) truncation`
11. **Tolerances in a chain.** When one tolerance controls the error of an input to another criterion (a finite-difference step feeding a KKT residual, an inner solver feeding an outer one), the error it admits stays below the second criterion's tolerance; say both numbers in the test.

12. **Tie-breaks.** A selection of the best of N candidates (starts, seeds, configurations) defines its tie-break: candidates within the tolerance tie, and the tie goes to the one that is best on a named quality criterion.
    - `best = min((c for c in cands if c.obj <= best_obj + tol), key=lambda c: c.constraint_violation)`
13. **Reproducibility across platforms.** A reproducibility tolerance is sized from the run-to-run noise on every platform that runs the test (local OS and CI), and separates robust quantities (an objective value) from sensitive ones (the location of a flat optimum, iteration counts). It is set or tightened only with measurements on all of them; with one platform measured it keeps the spec's value or the earlier pattern's, and the other platform's verdict comes from the CI.
    - `assert obj_ci == pytest.approx(obj_local, rel=1e-6)  # objective; argmin checked by its objective, not by position`
14. **Premises in the step's configuration.** A premise is checked with the configuration the step will run (calibrated parameters, the defaults it changes), not with the default one.

Smallest inputs that still show the property: these tests run in every check of every iteration.
