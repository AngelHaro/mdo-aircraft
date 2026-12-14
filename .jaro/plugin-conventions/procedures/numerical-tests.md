# Procedure: tests for numerical code

Read before writing tests when *Validation* has numerical cases or the step discretises a model. Methods, not just the rule "validate against *Validation*". Each point has a one-line example.

Done when: every numerical test names where its expected value comes from, why its tolerance is that size, and the case that would make it fail.

1. **Independent oracle.** The expected value comes from *Validation*, a published reference, an analytical solution or a hand calculation written in the test — never from running the code under test, and never from re-implementing the same formula the same way (that test can only agree with itself). The docstring cites the source (book/paper + equation or table).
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

Smallest inputs that still show the property: these tests run in every check of every iteration.
