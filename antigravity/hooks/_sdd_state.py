#!/usr/bin/env python3
"""Backward-compatible re-export shim for scripts/hooks_core/state.py (sdd-power v5.3)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve()
for _cand in (
    Path(os.environ["PLUGIN_ROOT"]) / "skills" / "sdd-power" / "scripts" if os.environ.get("PLUGIN_ROOT") else None,
    _HERE.parent.parent / "skills" / "sdd-power" / "scripts",
    _HERE.parents[2] / "scripts",
):
    if _cand and (_cand / "hooks_core").is_dir():
        if str(_cand) not in sys.path:
            sys.path.insert(0, str(_cand))
        break

from hooks_core.state import *  # noqa: F401,F403,E402
