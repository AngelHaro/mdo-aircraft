# Study results

Each study of `studies/<study>/` writes to `results/<study>/`: small JSON or CSV files with the numbers
and the figures drawn from them. Every JSON records the commit of the code and a hash of the input data.
Intermediate files go to `results/<study>/raw/`, which Git ignores; run the study again to get them.

| Folder | What it answers |
|---|---|
| `q1_validation`, `q1_mission_mix` | Question 1: does the model predict the A320neo, and where does its gain come from? |
| `q2_bpr`, `q2_mission_mix` | Question 2: the best bypass ratio for the A320 airframe, on one route and on the mission mix |
| `q3_margin`, `q3_remodelled` | Question 3: uncertainty of the gain; exploration, optimum and split of the gain |
| `q3_mdf_idf`, `q3_pareto` | Question 3: two MDO architectures compared; front of fuel against time |
| `x_a321`, `x_openmdao`, `x_drag_law` | Checks: the A321, OpenMDAO and the two drag-divergence laws |
| `x_geometry`, `x_openvsp` | Drawings and 3D model of the three aircraft |
