"""Phantom-name check for Ask (H-063): the one implementation lives in the core script
`bin/agent-spec-phantoms.py`, which the reply hook also runs (H-065); this loads it.

Core scripts may not import this package (test_platform_guard), so the dependency runs this way.
"""

from __future__ import annotations

import importlib.util
import os

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("agent_spec_phantoms", os.path.join(_HERE, "agent-spec-phantoms.py"))
_core = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_core)

check = _core.check
extract_names = _core.extract_names
