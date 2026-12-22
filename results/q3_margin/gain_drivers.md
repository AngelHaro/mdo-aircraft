# What the gains of the margin check contain

> Measured with the former tail arm (13.53 m); #141 replaced it with 17.56 m.
>
> Measured with the fixed flap moment −0.35 at `fb1119c`; superseded by #126 for the flap moment
> (each wing its own, `docs/knowledge/spec/2.11-question3.md`, *Balance*).

Review of #116–#118, 21 Dec 2026 (Linux, code of #118). Two questions the PRs leave open: whether the
balance rows, which use two estimated inputs, act on the perturbed cases, and why the engine-only
optimum stays at the neo in many of them.

## Balance rows and landing-length row

Run from the repository root.

```python
import json
from pathlib import Path

from mdo.aircraft import question3 as q3, question3_margin as m
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import load_mission_mix
from mdo.core.drivers import MDF, DriverOptions
from mdo.core.mda import GaussSeidel
from mdo.core.problem import Problem

ref, cal = Path("config/reference"), Path("config/calibration")
knobs, mix = load_knobs(cal / "ceo.yaml", neo_path=cal / "neo.yaml"), load_mission_mix(ref)
cases = json.load(open("results/q3_margin/margin.json"))["cases"]
rule = {name: case for name, case in cases.items() if name != "torenbeek"}
balance = ("static_margin_change_low:lower", "static_margin_change_cruise:lower")
balance += ("tail_load_ratio:upper",)
for label in ("full", "fixed_thickness"):
    bound = [n for n, c in rule.items() if set(balance) & set(c[label]["active"])]
    print(f"balance row active, {label}: {len(bound)} of {len(rule)}")
row = "landing_field_length_m"
held = [n for n, c in rule.items() if f"{row}:upper" in c["engine_only"]["active"]]
print(f"landing row active, engine only: {len(held)} of {len(rule)}")
settings = {c.name: c.settings for c in m.margin_cases(q3.default_settings(knobs, ref))}
for name in (*held, "corner_hi_hi_lo"):
    p = q3.question3_problem(knobs, mix, settings[name], q3.ENGINE_VARIABLES, reference_dir=ref)
    rows = [c for c in p.constraints if c.name != row]
    p = Problem(p.disciplines, p.design_variables, p.objective, rows, p.parameters, name="no row")
    r = MDF(p, GaussSeidel(p, tol=1e-8, max_iter=100), DriverOptions(fd_step=1e-6)).run()
    kept = rule[name]["engine_only"]["weighted_trip_fuel_kg"]
    points = 100 * (r.objective / kept - 1)
    print(f"{name}: {r.converged} BPR {r.x['bpr']:.2f}, fuel {points:+.3f} %")
```

Output:

```text
balance row active, full: 20 of 47
balance row active, fixed_thickness: 39 of 47
landing row active, engine only: 22 of 47
climb_thrust_high: True BPR 12.18, fuel -0.238 %
corner_hi_hi_hi: True BPR 12.18, fuel -0.236 %
corner_hi_lo_hi: True BPR 12.18, fuel -0.257 %
corner_lo_hi_hi: True BPR 12.18, fuel -0.218 %
corner_lo_lo_hi: True BPR 12.18, fuel -0.240 %
kappa_plus: True BPR 11.22, fuel -0.095 %
lhs_01: True BPR 12.18, fuel -0.251 %
lhs_04: True BPR 11.15, fuel -0.065 %
lhs_06: True BPR 11.31, fuel -0.130 %
lhs_07: True BPR 11.29, fuel -0.120 %
lhs_08: True BPR 12.18, fuel -0.246 %
lhs_09: True BPR 11.78, fuel -0.205 %
lhs_10: True BPR 12.18, fuel -0.240 %
lhs_11: True BPR 11.57, fuel -0.170 %
lhs_15: True BPR 11.34, fuel -0.138 %
lhs_17: True BPR 12.18, fuel -0.249 %
lhs_18: True BPR 12.18, fuel -0.229 %
lhs_19: True BPR 11.90, fuel -0.214 %
lhs_25: True BPR 12.18, fuel -0.247 %
lhs_26: True BPR 11.76, fuel -0.209 %
lhs_29: True BPR 12.07, fuel -0.232 %
lhs_31: True BPR 12.18, fuel -0.229 %
corner_hi_hi_lo: True BPR 9.99, fuel -0.000 %
```

Reading: with the row "landing length no worse than the neo", a heavier engine raises the MLW and
breaks the row on the A320 wing, so the reference stays at the neo; the larger wing of the full
problem lets the engine grow. That is part of designing both together, but it is not aerodynamics.

## Balance data

Gain in %, full / t/c fixed at 11.9 %, against the engine-only optimum of the case; one start at the neo,
finite-difference step 1e-6, one value of `config/question3/a320_balance.yaml` changed at a time.
`C_m0` is `zero_lift_moment_flaps_nd` (−0.35) and `x_w` is `wing_cg_chord_nd` (0.40).

| Case | No balance rows | As committed | C_m0 −0.2 | C_m0 −0.5 | x_w 0.30 | x_w 0.50 |
|---|---|---|---|---|---|---|
| nominal | −1.221 / −0.614 | −1.221 / −0.559 | −1.221 / −0.580 | −1.221 / −0.519 | −1.221 / −0.559 | −1.221 / −0.559 |
| kappa_minus | −1.942 / −1.180 | −1.871 / −0.955 | −1.871 / −1.037 | −1.837 / −0.859 | −1.878 / −0.955 | −1.858 / −0.955 |
| climb_thrust_high | −1.771 / −1.172 | −1.762 / −0.999 | −1.766 / −1.091 | −1.743 / −0.922 | −1.762 / −0.984 (a) | −1.761 / −0.999 |
| corner_lo_lo_hi | −2.496 / −1.582 | −2.252 / −1.127 | −2.315 / −1.364 | −2.163 / −0.976 | −2.252 / −1.127 | −2.252 / −1.127 |
| corner_hi_hi_lo | −0.966 / −0.392 | −0.966 / −0.392 | — | −0.966 / −0.392 | — | −0.966 / −0.392 |

(a) The t/c-fixed run did not converge (KKT residual 2e-4).

Reading: the case that fixes the verdict, `corner_hi_hi_lo`, does not depend on either estimate. The
gains with t/c fixed do depend on `C_m0`, by up to 0.4 points in the most favourable corner.
