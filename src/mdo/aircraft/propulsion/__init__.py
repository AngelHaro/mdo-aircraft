"""Propulsion discipline.

:mod:`mdo.aircraft.propulsion.cycle` is the separate-flow turbofan design-point cycle of primer
§3.4: specific thrust, TSFC and efficiencies for a flight condition and an engine design.
:mod:`mdo.aircraft.propulsion.sizing` sizes the fan by continuity from the top-of-climb flow;
:mod:`mdo.aircraft.propulsion.weight` holds Drela's engine, nacelle and pylon weights;
:mod:`mdo.aircraft.propulsion.engine` chains them with the run-time calibration and the
equal-corrected-flow thrust lapse; :mod:`mdo.aircraft.propulsion.discipline` wraps one engine as
a discipline of the MDO core.
"""
