#!/usr/bin/env python3
"""Antigravity IDE adapter for sdd-power v5.4 hooks (SessionStart / PreInvocation / Stop)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[2]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from hooks_core import guard, state as st  # noqa: E402


def _resolve_antigravity_sdd_py() -> Path | None:
    hints: list[Path] = []
    plug_env = os.environ.get("PLUGIN_ROOT", "").strip()
    if plug_env:
        hints.append(Path(st.normalize_path_str(plug_env)) / "skills" / "sdd-power" / "scripts" / "sdd.py")
    return st.resolve_sdd_py(hints)


def _save_end_of_turn_state(payload: dict, troot: Path | None) -> None:
    if not troot:
        return
    sf = st.state_file_path(payload, ide="antigravity", fallback_root=troot)
    if not sf:
        return
    prev = st.load_state(sf) or {}
    snap = st.capture_snapshot(troot)
    snap["last_steps"] = prev.get("last_steps", 0)
    snap["post_compact_pending"] = bool(prev.get("post_compact_pending", False))
    st.save_state(sf, snap)


def handle_session_start(payload: dict) -> dict:
    ws = st.resolve_workspace(payload)
    if not ws:
        return {}
    root = st.find_tracking_root(ws)
    if not root or st.is_archived(root):
        return {}

    is_en = st.get_project_lang(root) == "en"
    sdd_py = _resolve_antigravity_sdd_py()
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

    sf = st.state_file_path(payload, ide="antigravity", fallback_root=root)
    if sf:
        snap = st.capture_snapshot(root)
        snap["last_steps"] = 0
        snap["post_compact_pending"] = False
        st.save_state(sf, snap)

    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": msg,
                }
            }
        ]
    }


def handle_pre_invocation(payload: dict) -> dict:
    if int(payload.get("invocationNum") or 0) != 0:
        return {}

    ws = st.resolve_workspace(payload)
    if not ws:
        return {}
    root = st.find_tracking_root(ws)
    if not root or st.is_archived(root):
        return {}

    lang = st.get_project_lang(root)
    is_en = lang == "en"
    sf = st.state_file_path(payload, ide="antigravity", fallback_root=root)
    prev = st.load_state(sf)
    init_steps = int(payload.get("initialNumSteps") or 0)
    last_input = str(payload.get("lastUserInput") or "").strip()

    if st.is_compact_command(last_input):
        snap = st.capture_snapshot(root)
        snap["last_steps"] = init_steps
        snap["post_compact_pending"] = True
        st.save_state(sf, snap)
        return {}

    sdd_py = _resolve_antigravity_sdd_py()

    compacted = False
    if prev and prev.get("root") == str(root.resolve()):
        if prev.get("post_compact_pending"):
            compacted = True
        elif int(prev.get("last_steps") or 0) > 4 and init_steps < int(prev.get("last_steps") or 0):
            compacted = True

    if compacted:
        curr = st.capture_snapshot(root)
        delta_lines = st.diff_snapshots(prev, curr, root, lang=lang) if prev else []
        curr["last_steps"] = init_steps
        curr["post_compact_pending"] = False
        st.save_state(sf, curr)

        parts: list[str] = []
        if delta_lines:
            hdr = (
                "== sdd-power: EXTERNAL PROJECT UPDATE (during session / before /compact) ==\n"
                if is_en
                else "== sdd-power: ВНЕШНЕЕ ОБНОВЛЕНИЕ ПРОЕКТА (пока шла сессия / до /compact) ==\n"
            )
            parts.append(hdr + "\n".join(delta_lines))
        if sdd_py:
            try:
                brief_txt = st.run_brief_in_process(sdd_py, root, default_cap=st.DEFAULT_HOOK_CAP)
                if brief_txt:
                    banner = (
                        "== sdd-power: digest automatically restored after /compact ==\n\n"
                        if is_en
                        else "== sdd-power: сводка автоматически восстановлена после /compact ==\n\n"
                    )
                    parts.append(banner + brief_txt)
            except Exception as exc:
                err_msg = (
                    f"sdd-power: digest after /compact NOT built ({exc}) — run `sdd.py brief` manually."
                    if is_en
                    else f"sdd-power: сводка после /compact НЕ построена ({exc}) — запусти sdd.py brief вручную."
                )
                parts.append(err_msg)
        if parts:
            return {"injectSteps": [{"systemMessage": {"systemMessage": "\n\n".join(parts)}}]}
        return {}

    curr = st.capture_snapshot(root)
    if prev and prev.get("root") == str(root.resolve()):
        delta_lines = st.diff_snapshots(prev, curr, root, lang=lang)
        curr["last_steps"] = init_steps
        curr["post_compact_pending"] = False
        st.save_state(sf, curr)
        if delta_lines:
            return {"injectSteps": [{"systemMessage": {"systemMessage": st.format_drift_alert(delta_lines, lang=lang)}}]}
    else:
        curr["last_steps"] = init_steps
        curr["post_compact_pending"] = False
        st.save_state(sf, curr)

    return {}


def handle_stop(payload: dict) -> dict:
    ws = st.resolve_workspace(payload)
    if not ws:
        return {}

    troot, reason = guard.check_commit_guard(ws)
    if not troot:
        return {}

    _save_end_of_turn_state(payload, troot)

    if payload.get("continuationActive"):
        return {}
    term = payload.get("terminationReason", "")
    if term and term != "NO_TOOL_CALL":
        return {}

    if reason:
        return {"decision": "continue", "reason": reason}
    return {}


def main(argv: list[str] | None = None) -> None:
    st.configure_stdio()
    args = sys.argv[1:] if argv is None else argv
    event = args[0].strip().lower() if args else ""
    payload = st.read_stdin_json()
    if event == "session-start":
        out = handle_session_start(payload)
    elif event == "pre-invocation":
        out = handle_pre_invocation(payload)
    elif event in ("stop", "commit-guard"):
        out = handle_stop(payload)
    else:
        out = {}
    sys.stdout.write(json.dumps(out, ensure_ascii=True) + "\n")


if __name__ == "__main__":
    main()
