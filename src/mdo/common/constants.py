"""Physical constants in SI, each with its source.

Examples
--------
>>> G0_M_S2
9.80665
"""

G0_M_S2: float = 9.80665  # standard gravity (ISO 2533:1975; U.S. Standard Atmosphere 1976)
R_AIR_J_KGK: float = 287.05287  # specific gas constant of dry air (ISO 2533:1975)
GAMMA_AIR: float = 1.4  # ratio of specific heats of air (TUM Flight Propulsion, cycle assumptions)
CP_AIR_J_KGK: float = (
    1004.5  # constant cp of the TUM real-cycle assumptions (TUM Flight Propulsion ch. 3)
)
LHV_KEROSENE_J_KG: float = 43.0e6  # kerosene lower heating value (TUM equation list)
