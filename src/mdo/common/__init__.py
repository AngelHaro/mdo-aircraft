"""Common utilities shared by every discipline.

Units (:mod:`mdo.common.units`), physical constants (:mod:`mdo.common.constants`), the ISA
atmosphere up to 20 km (:mod:`mdo.common.atmosphere`) and the loader of sourced reference data
(:mod:`mdo.common.data`). This package is the bottom of the dependency graph: it imports nothing
from :mod:`mdo`, holds no state and never touches the network.
"""
