"""Exact conversion factors from common non-SI units to SI.

Everything inside the package is SI; these factors are used only at the edges (reading data,
labelling figures). Each name reads ``<SI unit>_PER_<other unit>``, so a value in the other unit
is multiplied by the factor to get SI: ``span_m = span_ft * M_PER_FT``.

Examples
--------
>>> 2.0 * KG_PER_T
2000.0
"""

import math

M_PER_FT: float = 0.3048  # international foot (international yard and pound agreement, 1959), exact
M_PER_IN: float = 0.0254  # international inch (1959), exact
M_PER_NM: float = 1852.0  # international nautical mile (IHO, 1929), exact
M_PER_FL: float = 30.48  # flight level = 100 ft (ICAO Annex 5)
M2_PER_FT2: float = M_PER_FT**2
M3_PER_L: float = 1.0e-3  # litre = 1 dm^3 (CGPM 1964), exact
KG_PER_LB: float = 0.45359237  # international avoirdupois pound (1959), exact
KG_PER_T: float = 1000.0  # tonne (SI brochure, non-SI unit accepted for use with SI), exact
N_PER_LBF: float = KG_PER_LB * 9.80665  # pound-force = 1 lb x standard gravity (CGPM 1901), exact
N_PER_DAN: float = 10.0  # decanewton, SI prefix deca, exact
N_PER_KN: float = 1000.0  # kilonewton, SI prefix kilo, exact
MPS_PER_KT: float = 1852.0 / 3600.0  # knot = 1 NM per hour, exact
RAD_PER_DEG: float = math.pi / 180.0  # definition of the degree
S_PER_MIN: float = 60.0  # exact
S_PER_H: float = 3600.0  # exact
