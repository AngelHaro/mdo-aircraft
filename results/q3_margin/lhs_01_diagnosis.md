# lhs_01, full problem: why the optimum does not pass the KKT test

> Measured with the former tail arm (13.53 m); #141 replaced it with 17.56 m.
>
> Measured with the fixed flap moment −0.35 (before #126). With the flap moment of each wing the
> third start converges and the two sides do not (`docs/knowledge/spec/2.11-question3.md`,
> *Optimum at the tropopause*).

Diagnosis of the gate failure of the margin run (step #118), run on 21 Dec 2026 at commit
`7014994` (the run inputs `src`, `studies`, `config` equal those of the run at `62d2fb1`).
Run from the repository root with `.venv/Scripts/python <script>`.

## The three starts of lhs_01, full problem

```python
from pathlib import Path
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft import question3 as q3, question3_margin as m
from mdo.core.drivers import MDF, DriverOptions, multistart
from mdo.core.mda import GaussSeidel

ref = Path("config/reference")
cal = Path("config/calibration")
knobs = load_knobs(cal / "ceo.yaml", neo_path=cal / "neo.yaml")
mix = load_mission_mix(ref)
case = {c.name: c for c in m.margin_cases(q3.default_settings(knobs, ref))}["lhs_01"]
p = q3.question3_problem(knobs, mix, case.settings, reference_dir=ref)
print(
    [(dv.name, dv.lower, dv.upper) for dv in p.design_variables if dv.name == "altitude_cruise_m"]
)
d = MDF(p, GaussSeidel(p, tol=q3._MDA_TOL, max_iter=q3._MDA_MAX_ITER), DriverOptions(fd_step=None))
rs = [d.run(), *multistart(d, 2, 0)]
for i, r in enumerate(rs):
    print(
        i,
        r.converged,
        r.kkt_residual,
        r.objective,
        r.x["altitude_cruise_m"],
        r.active,
        r.message[:150],
    )
```

Output (start, converged, KKT residual, weighted trip fuel kg, cruise altitude m, active, message):

```text
[('altitude_cruise_m', 10058.4, 11887.2)]
0 False 0.0005425220237142373 3237.1494666449253 10999.998535806726 ('takeoff_field_length_m:upper', 'landing_field_length_m:upper', 'span_total_m:upper', 'block_time_s:upper', 'thrust_ceiling_ratio_requirement:lower', 'thickness_mean:lb') Optimization terminated successfully; multipliers differ from SLSQP by 1.618e-03
1 False 0.0013256237087886356 3237.1492898878514 10999.999994256446 ('takeoff_field_length_m:upper', 'landing_field_length_m:upper', 'span_total_m:upper', 'block_time_s:upper', 'thrust_ceiling_ratio_requirement:lower', 'thickness_mean:lb') Optimization terminated successfully; multipliers differ from SLSQP by 6.293e-02
2 False 0.00030824147660073447 3237.1492916333073 10999.999128439806 ('takeoff_field_length_m:upper', 'landing_field_length_m:upper', 'span_total_m:upper', 'block_time_s:upper', 'thrust_ceiling_ratio_requirement:lower', 'thickness_mean:lb') Optimization terminated successfully
```

## One-sided slopes at the tropopause (11 000 m, `mdo.common.atmosphere.H_TROPOPAUSE_M`)

At the design of `margin.json` `cases.lhs_01.full.design`, only the cruise altitude moved:

```python
import json
from pathlib import Path
from mdo.aircraft.calibration import load_knobs
from mdo.aircraft.mission_set import load_mission_mix
from mdo.aircraft import question3 as q3, question3_margin as m

ref = Path("config/reference")
cal = Path("config/calibration")
knobs = load_knobs(cal / "ceo.yaml", neo_path=cal / "neo.yaml")
mix = load_mission_mix(ref)
case = {c.name: c for c in m.margin_cases(q3.default_settings(knobs, ref))}["lhs_01"]
ms = q3._mission_set(knobs, mix, case.settings, ref)
design = json.load(open("results/q3_margin/margin.json"))["cases"]["lhs_01"]["full"]["design"]
f = {}
for h in (10980.0, 10990.0, 11000.0, 11010.0, 11020.0):
    v = ms.compute({**design, "altitude_cruise_m": h})
    f[h] = (
        float(v["weighted_trip_fuel_kg"]),
        float(v["thrust_ceiling_ratio_requirement"]),
        float(v["block_time_s"]),
    )
    print(h, f[h])
for i, name in enumerate(("fuel kg/m", "ceiling 1/m", "block s/m")):
    below = (f[11000.0][i] - f[10990.0][i]) / 10.0
    above = (f[11010.0][i] - f[11000.0][i]) / 10.0
    print(f"{name}: slope below {below:.6e}, above {above:.6e}")
```

Output (altitude m: fuel kg, ceiling ratio, block time s; then the slopes):

```text
10980.0 (3238.206051335292, 1.0017476802917507, 19611.26695517072)
10990.0 (3237.674121947949, 1.0008748351628673, 19614.207768641896)
11000.0 (3237.149390341599, 0.999999871733435, 19617.149905481696)
11010.0 (3236.6613699744585, 0.9985527043662011, 19617.149905481696)
11020.0 (3236.180305190548, 0.9971053271348944, 19617.149905481696)
fuel kg/m: slope below -5.247316e-02, above -4.880204e-02
ceiling 1/m: slope below -8.749634e-05, above -1.447167e-04
block s/m: slope below 2.942137e-01, above 0.000000e+00
```

Reading: the three starts end at 3 237.149 kg within 6e-8 relative, at 10 999.99 to 11 000.00 m,
inside the altitude bounds (10 058.4 to 11 887.2 m). There the slope of the ceiling ratio changes
from -8.7e-5 to -1.45e-4 per metre and that of the block time from 0.294 to 0 s/m, so the
objective and two active rows have a kink at the optimum. Hypothesis: the finite-difference
gradients across the kink are what keeps the KKT residual at 3e-4 to 1.3e-3; check: the KKT
residual with one-sided differences on the side of the final altitude (about one minute).

## Resolution (review of 21 Dec 2026, D-AH-20261221-1500-1)

The hypothesis holds. `question3.tropopause_optimum` solves each side of 11 000 m. Two hypercube
starts per side besides the first one (at the neo, its altitude moved to the side), on Linux:

```text
altitude <= 11 000 m: 3/3 converged, 3237.149290 kg at 11000.000000 m, KKT 3.5e-10 to 6.0e-9, multiplier of altitude_cruise_m:ub 4.139e-03
altitude >= 11 000 m: 3/3 converged, 3237.149290 kg at 11000.000000 m, KKT 1.2e-8 to 1.5e-8, multiplier of altitude_cruise_m:lb 6.103e-03
```

Both multipliers are positive and the other multipliers agree to 1e-6: climbing or descending from
11 000 m costs fuel once the active rows are met. The design is an optimum; only the residual of the
plain driver, which differentiates across the kink, was wrong. On Linux that residual is 1.4e-4,
1.8e-6 and 6.2e-6 for the three starts, against 5.4e-4, 1.3e-3 and 3.1e-4 on Windows: it measures
rounding at the kink, not the distance to the optimum.
