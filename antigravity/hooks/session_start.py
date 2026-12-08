#!/usr/bin/env python3
"""Antigravity SessionStart hook for sdd-power v5.

Runs sdd.py brief --hook IN-PROCESS (no Git Bash subprocess fork overhead, ~0.3-0.5s,
zero ETIMEDOUT) with per-section budgets (SDD_HOOK_CAP=15000) so TIMELINE, PATTERNS,
and global stack libraries are never starved by a bloated task.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import sys
from pathlib import Path


def resolve_workspace(payload: dict) -> Path | None:
    candidates = []
    if payload.get("cwd"):
        candidates.append(payload["cwd"])
    for p in payload.get("workspacePaths") or []:
        if p:
            candidates.append(p)
    for c in candidates:
        p = Path(c)
        if p.is_dir():
            return p
    return None


def find_tracking_root(start: Path) -> Path | None:
    """Walk up from start to git root looking for nearest docs/sdd-power."""
    for base in [start, *start.parents]:
        sdd = base / "docs" / "sdd-power"
        if (sdd / "PLAN.md").is_file() or (sdd / "WORKLOG.md").is_file():
            return base
        if (base / ".git").exists():
            break
    return None


def is_archived(root: Path) -> bool:
    cfg = root / "docs" / "sdd-power" / "config.yml"
    if not cfg.is_file():
        return False
    try:
        txt = cfg.read_text(encoding="utf-8", errors="replace")
        return bool(re.search(r"^status:\s*archived\s*$", txt, re.M | re.I))
    except Exception:
        return False


def run_brief_in_process(sdd_py: Path, root: Path) -> str:
    spec = importlib.util.spec_from_file_location("sdd_power_engine", str(sdd_py))
    if not spec or not spec.loader:
        raise RuntimeError(f"cannot load {sdd_py}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]

    old_cap = os.environ.get("SDD_HOOK_CAP")
    old_hooks = os.environ.get("SDD_PLUGIN_HOOKS")
    os.environ["SDD_HOOK_CAP"] = os.environ.get("SDD_HOOK_CAP", "15000")
    os.environ["SDD_PLUGIN_HOOKS"] = "1"
    buf = io.StringIO()
    try:
        ctx = mod.SddContext(sdd_py, root_arg=str(root))
        with contextlib.redirect_stdout(buf):
            mod.cmd_brief(ctx, hook_mode=True)
    finally:
        if old_cap is None:
            os.environ.pop("SDD_HOOK_CAP", None)
        else:
            os.environ["SDD_HOOK_CAP"] = old_cap
        if old_hooks is None:
            os.environ.pop("SDD_PLUGIN_HOOKS", None)
        else:
            os.environ["SDD_PLUGIN_HOOKS"] = old_hooks
    return buf.getvalue().strip()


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

    ws = resolve_workspace(payload)
    if not ws:
        print("{}")
        return

    root = find_tracking_root(ws)
    if not root or is_archived(root):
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
            msg = run_brief_in_process(sdd_py, root)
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
