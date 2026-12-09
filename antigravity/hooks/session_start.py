#!/usr/bin/env python3
"""Antigravity SessionStart hook for sdd-power v5.1.

Runs sdd.py brief --hook IN-PROCESS (zero subprocess fork overhead, ~0.3-0.5s,
per-section budgets with SDD_HOOK_CAP=15000 + guaranteed DECISIONS.md) and records
the conversation baseline snapshot so PreInvocation can detect parallel-session drift
and /compact recovery.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _sdd_state as st  # noqa: E402


def main() -> None:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        raw = sys.stdin.read().lstrip("\ufeff")
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        print("{}")
        return

    ws = st.resolve_workspace(payload)
    if not ws:
        print("{}")
        return

    root = st.find_tracking_root(ws)
    if not root or st.is_archived(root):
        print("{}")
        return

    plugin_root = Path(os.environ.get("PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
    sdd_py = plugin_root / "skills" / "sdd-power" / "scripts" / "sdd.py"

    if not sdd_py.is_file():
        msg = (
            "sdd-power: сводка НЕ построена (не найден scripts/sdd.py) — "
            "трекинг в проекте есть; запусти sdd.py brief вручную до работы."
        )
    else:
        try:
            msg = st.run_brief_in_process(sdd_py, root)
            if not msg:
                msg = (
                    "sdd-power: сводка НЕ построена (пустой вывод) — "
                    "трекинг в проекте есть; запусти sdd.py brief вручную до работы."
                )
        except Exception as exc:
            msg = (
                f"sdd-power: сводка НЕ построена ({exc}) — "
                "трекинг в проекте есть; запусти sdd.py brief вручную до работы."
            )

    # Save initial baseline snapshot for PreInvocation cross-session drift & /compact detection
    sf = st.state_file_path(payload)
    if sf:
        snap = st.capture_snapshot(root)
        snap["last_steps"] = 0
        snap["post_compact_pending"] = False
        st.save_state(sf, snap)

    out = {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": msg,
                }
            }
        ]
    }
    sys.stdout.write(json.dumps(out, ensure_ascii=True) + "\n")


if __name__ == "__main__":
    main()
