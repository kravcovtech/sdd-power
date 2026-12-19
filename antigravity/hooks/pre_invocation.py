#!/usr/bin/env python3
"""Antigravity PreInvocation thin shim -> scripts/hooks_core/adapters/antigravity.py."""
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
        sys.path.insert(0, str(_cand))
        break

from hooks_core.adapters.antigravity import main  # noqa: E402

if __name__ == "__main__":
    main(["pre-invocation"])
