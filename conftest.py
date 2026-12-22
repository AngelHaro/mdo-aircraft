"""Leave ``mdo.omdao`` out of the collection when its optional extra is not installed.

``--doctest-modules`` imports every module of ``src/``; those of ``mdo.omdao`` need ``openmdao``.
"""

import importlib.util

collect_ignore_glob = [] if importlib.util.find_spec("openmdao") else ["src/mdo/omdao/*"]
