#!/usr/bin/env python3
"""Claude Code global hooks adapter for sdd-power v5.3.

Events handled (registered in ~/.claude/settings.json):
  - session-start  (SessionStart): injects `sdd.py brief --hook` (covers startup/resume/compact) + records baseline S0.
  - user-prompt    (UserPromptSubmit): detects external cross-IDE/parallel drift vs S_prev -> injects additionalContext.
  - post-bash      (PostToolUse, matcher="Bash"): checks commit_guard after `git ... commit` -> returns decision: block.
  - stop           (Stop): silently updates S_prev at end of assistant turn so own edits never trigger false drift.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[2]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from hooks_core import guard, state as st  # noqa: E402

_GIT_COMMIT_RE = re.compile(r"(?:^|[\s;&|()])git(?:\.exe)?\b[^\n;&|]*\bcommit\b", re.I)
_GIT_COMMIT_SKIP_RE = re.compile(r"(?:--help|\s-h\b|--dry-run)", re.I)


def has_project_sdd_hook(root: Path, event: str) -> bool:
    """Detect legacy project-level .claude/settings(.local).json hooks for sdd-power to prevent duplicates."""
    for fname in ("settings.json", "settings.local.json"):
        cfg = root / ".claude" / fname
        if not cfg.is_file():
            continue
        try:
            data = json.loads(cfg.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        entries = (data.get("hooks") or {}).get(event)
        if not isinstance(entries, list):
            continue
        for item in entries:
            if not isinstance(item, dict):
                continue
            for h in item.get("hooks") or []:
                if not isinstance(h, dict):
                    continue
                cmd = str(h.get("command") or "")
                if "sdd-power" in cmd or "commit-guard.sh" in cmd or "sdd.py brief" in cmd:
                    return True
    return False


def _extract_bash_command(payload: dict) -> str:
    ti = payload.get("tool_input")
    if isinstance(ti, dict):
        return str(ti.get("command") or "")
    if isinstance(ti, str):
        return ti
    return str(payload.get("command") or "")


def _bash_failed(payload: dict) -> bool:
    tr = payload.get("tool_response")
    if isinstance(tr, dict):
        if tr.get("is_error") or tr.get("interrupted"):
            return True
        code = tr.get("exitCode")
        if isinstance(code, int) and code != 0:
            return True
    return False


def handle_session_start(payload: dict) -> dict:
    ws = st.resolve_workspace(payload)
    if not ws:
        return {}
    root = st.find_tracking_root(ws)
    if not root or st.is_archived(root):
        return {}

    # Always capture baseline snapshot S0 so cross-IDE drift detection works even if project still has legacy hooks
    sf = st.state_file_path(payload, ide="claude")
    if sf:
        st.save_state(sf, st.capture_snapshot(root))

    # Avoid duplicating SessionStart brief when project still has legacy .claude/settings.json hook
    if has_project_sdd_hook(root, "SessionStart"):
        return {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": (
                    "sdd-power: в проекте найден устаревший локальный хук SessionStart (.claude/settings.json) — "
                    "глобальный дубль сводки пропущен. Для очистки вендоринга выполни `sdd.py hooks cleanup-project`."
                ),
            }
        }

    sdd_py = st.resolve_sdd_py()
    if not sdd_py:
        msg = (
            "sdd-power: сводка НЕ построена (не найден scripts/sdd.py) — "
            "трекинг в проекте есть; запусти sdd.py brief вручную до работы."
        )
    else:
        try:
            msg = st.run_brief_in_process(sdd_py, root, default_cap=st.CLAUDE_DEFAULT_HOOK_CAP)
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

    source = str(payload.get("source") or "").strip().lower()
    if source == "compact":
        msg = "== sdd-power: сводка автоматически восстановлена после /compact ==\n\n" + msg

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

    sf = st.state_file_path(payload, ide="claude")
    prev = st.load_state(sf)
    curr = st.capture_snapshot(root)
    st.save_state(sf, curr)

    if prev and prev.get("root") == str(root.resolve()):
        delta = st.diff_snapshots(prev, curr, root)
        if delta:
            return {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": st.format_drift_alert(delta),
                }
            }
    return {}


def handle_post_bash(payload: dict) -> dict:
    cmd = _extract_bash_command(payload)
    if not cmd or not _GIT_COMMIT_RE.search(cmd) or _GIT_COMMIT_SKIP_RE.search(cmd):
        return {}
    if _bash_failed(payload):
        return {}

    ws = st.resolve_workspace(payload)
    if not ws:
        return {}

    troot, reason = guard.check_commit_guard(ws)
    if not troot:
        return {}

    # Avoid duplicating PostToolUse commit guard when legacy project hook is still configured
    if has_project_sdd_hook(troot, "PostToolUse"):
        return {}

    if reason:
        return {"decision": "block", "reason": reason}
    return {}


def handle_stop(payload: dict) -> dict:
    ws = st.resolve_workspace(payload)
    if not ws:
        return {}
    root = st.find_tracking_root(ws)
    if not root or st.is_archived(root):
        return {}

    sf = st.state_file_path(payload, ide="claude")
    if sf:
        st.save_state(sf, st.capture_snapshot(root))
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
    elif event == "post-bash":
        out = handle_post_bash(payload)
    elif event == "stop":
        out = handle_stop(payload)
    else:
        out = {}
    sys.stdout.write(json.dumps(out, ensure_ascii=True) + "\n")


if __name__ == "__main__":
    main()
