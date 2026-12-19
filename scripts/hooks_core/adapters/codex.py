#!/usr/bin/env python3
"""OpenAI Codex global hooks adapter for sdd-power v5.4 (~/.codex/hooks.json).

Verified live against Codex Desktop App runtime (codex-cli 0.179+, `hooks` stable=true):
  - session-start (SessionStart): injects `sdd.py brief --hook` via hookSpecificOutput.additionalContext + saves S0.
  - user-prompt   (UserPromptSubmit): detects external cross-IDE/parallel drift vs S_prev -> injects additionalContext.
  - stop          (Stop): saves end-of-turn S_prev AND enforces commit_guard via {"decision": "block", "reason": ...}
                  (skips blocking when stop_hook_active is true to prevent infinite continuation loops).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[2]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from hooks_core import guard, state as st  # noqa: E402


def handle_session_start(payload: dict) -> dict:
    ws = st.resolve_workspace(payload)
    if not ws:
        return {}
    root = st.find_tracking_root(ws)
    if not root or st.is_archived(root):
        return {}

    is_en = st.get_project_lang(root) == "en"
    sf = st.state_file_path(payload, ide="codex", fallback_root=root)
    if sf:
        st.save_state(sf, st.capture_snapshot(root))

    sdd_py = st.resolve_sdd_py()
    if not sdd_py:
        msg = (
            "sdd-power: digest NOT built (scripts/sdd.py not found) — "
            "tracking exists in this project; run `sdd.py brief` manually before working."
            if is_en
            else "sdd-power: сводка НЕ построена (не найден scripts/sdd.py) — "
            "трекинг в проекте есть; запусти sdd.py brief вручную до работы."
        )
    else:
        try:
            msg = st.run_brief_in_process(sdd_py, root, default_cap=st.DEFAULT_HOOK_CAP)
            if not msg:
                msg = (
                    "sdd-power: digest NOT built (empty output) — "
                    "tracking exists in this project; run `sdd.py brief` manually before working."
                    if is_en
                    else "sdd-power: сводка НЕ построена (пустой вывод) — "
                    "трекинг в проекте есть; запусти sdd.py brief вручную до работы."
                )
        except Exception as exc:
            msg = (
                f"sdd-power: digest NOT built ({exc}) — "
                "tracking exists in this project; run `sdd.py brief` manually before working."
                if is_en
                else f"sdd-power: сводка НЕ построена ({exc}) — "
                "трекинг в проекте есть; запусти sdd.py brief вручную до работы."
            )

    source = str(payload.get("source") or "").strip().lower()
    if source == "compact":
        banner = (
            "== sdd-power: digest automatically restored after /compact ==\n\n"
            if is_en
            else "== sdd-power: сводка автоматически восстановлена после /compact ==\n\n"
        )
        msg = banner + msg

    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": msg,
        }
    }


def handle_user_prompt(payload: dict) -> dict:
    ws = st.resolve_workspace(payload)
    if not ws:
        return {}
    root = st.find_tracking_root(ws)
    if not root or st.is_archived(root):
        return {}

    lang = st.get_project_lang(root)
    sf = st.state_file_path(payload, ide="codex", fallback_root=root)
    prev = st.load_state(sf)
    curr = st.capture_snapshot(root)
    st.save_state(sf, curr)

    if prev and prev.get("root") == str(root.resolve()):
        delta = st.diff_snapshots(prev, curr, root, lang=lang)
        if delta:
            return {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": st.format_drift_alert(delta, lang=lang),
                }
            }
    return {}


def handle_stop(payload: dict) -> dict:
    ws = st.resolve_workspace(payload)
    if not ws:
        return {}

    troot, reason = guard.check_commit_guard(ws)
    if not troot:
        return {}

    sf = st.state_file_path(payload, ide="codex", fallback_root=troot)
    if sf:
        st.save_state(sf, st.capture_snapshot(troot))

    if payload.get("stop_hook_active"):
        return {}

    if reason:
        return {"decision": "block", "reason": reason}
    return {}


def main(argv: list[str] | None = None) -> None:
    st.configure_stdio()
    args = sys.argv[1:] if argv is None else argv
    event = args[0].strip().lower() if args else ""
    payload = st.read_stdin_json()
    if event == "session-start":
        out = handle_session_start(payload)
    elif event == "user-prompt":
        out = handle_user_prompt(payload)
    elif event in ("stop", "commit-guard"):
        out = handle_stop(payload)
    else:
        out = {}
    sys.stdout.write(json.dumps(out, ensure_ascii=True) + "\n")


if __name__ == "__main__":
    main()
