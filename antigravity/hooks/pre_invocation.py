#!/usr/bin/env python3
"""Antigravity PreInvocation hook for sdd-power v5.1 (cross-session sync & /compact recovery).

Fires ONLY on invocationNum == 0 (start of each user turn; ~15-30ms when unchanged):
1. Detects /compact -> automatically re-injects fresh sdd.py brief (including DECISIONS.md).
2. Detects external changes from parallel sessions (git HEAD, DECISIONS.md, WORKLOG.md, PLAN.md)
   compared to this conversation's baseline saved at SessionStart / previous Stop -> injects exact delta
   BEFORE the model runs so it cannot accidentally overwrite or revert newer decisions.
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

    # Only run at the start of a user turn, never on intermediate tool-result rounds
    if int(payload.get("invocationNum") or 0) != 0:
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

    sf = st.state_file_path(payload)
    prev = st.load_state(sf)
    init_steps = int(payload.get("initialNumSteps") or 0)
    last_input = str(payload.get("lastUserInput") or "").strip()

    # If the user just invoked /compact, mark pending so the NEXT turn gets fresh brief
    if re_is_compact(last_input):
        snap = st.capture_snapshot(root)
        snap["last_steps"] = init_steps
        snap["post_compact_pending"] = True
        st.save_state(sf, snap)
        print("{}")
        return

    plugin_root = Path(os.environ.get("PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
    sdd_py = plugin_root / "skills" / "sdd-power" / "scripts" / "sdd.py"

    # Case 1: Recovery immediately after /compact (explicit flag OR trajectory step count dropped)
    compacted = False
    if prev and prev.get("root") == str(root.resolve()):
        if prev.get("post_compact_pending"):
            compacted = True
        elif int(prev.get("last_steps") or 0) > 4 and init_steps < int(prev.get("last_steps") or 0):
            compacted = True

    if compacted:
        curr = st.capture_snapshot(root)
        delta_lines = st.diff_snapshots(prev, curr, root) if prev else []
        curr["last_steps"] = init_steps
        curr["post_compact_pending"] = False
        st.save_state(sf, curr)

        parts: list[str] = []
        if delta_lines:
            parts.append(
                "== sdd-power: ВНЕШНЕЕ ОБНОВЛЕНИЕ ПРОЕКТА (пока шла сессия / до /compact) ==\n"
                + "\n".join(delta_lines)
            )
        if sdd_py.is_file():
            try:
                brief_txt = st.run_brief_in_process(sdd_py, root)
                if brief_txt:
                    parts.append("== sdd-power: сводка автоматически восстановлена после /compact ==\n\n" + brief_txt)
            except Exception as exc:
                parts.append(f"sdd-power: сводка после /compact НЕ построена ({exc}) — запусти sdd.py brief вручную.")
        if parts:
            out = {"injectSteps": [{"systemMessage": {"systemMessage": "\n\n".join(parts)}}]}
            sys.stdout.write(json.dumps(out, ensure_ascii=True) + "\n")
            return
        print("{}")
        return

    # Case 2: Normal turn — compare against baseline saved at SessionStart or end of previous turn (Stop)
    curr = st.capture_snapshot(root)
    if prev and prev.get("root") == str(root.resolve()):
        delta_lines = st.diff_snapshots(prev, curr, root)
        curr["last_steps"] = init_steps
        curr["post_compact_pending"] = False
        st.save_state(sf, curr)
        if delta_lines:
            msg = (
                "== sdd-power: ВНЕШНЕЕ ОБНОВЛЕНИЕ ПРОЕКТА (параллельная сессия / коммит вне этой беседы) ==\n"
                "Пока эта сессия ждала, состояние проекта на диске изменилось:\n"
                + "\n".join(delta_lines)
                + "\n\n"
                "ДЕЙСТВИЕ ДО ПРАВОК КОДА:\n"
                "1. НЕ затирай изменения и решения, внесённые параллельной сессией.\n"
                "2. Перечитай затронутые файлы и `docs/sdd-power/DECISIONS.md` / `WORKLOG.md`, сверь свой текущий план.\n"
                "3. LOCKED-решения не меняй и не откатывай без явного подтверждения владельца + `sdd.py decide --supersedes D-NNN`."
            )
            out = {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}
            sys.stdout.write(json.dumps(out, ensure_ascii=True) + "\n")
            return
    else:
        curr["last_steps"] = init_steps
        curr["post_compact_pending"] = False
        st.save_state(sf, curr)

    print("{}")


def re_is_compact(text: str) -> bool:
    low = text.strip().lower()
    return low == "/compact" or low.startswith("/compact ")


if __name__ == "__main__":
    main()
