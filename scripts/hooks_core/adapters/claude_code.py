#!/usr/bin/env python3
"""Claude Code global hooks adapter for sdd-power v5.4.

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
_GIT_COMMIT_SKIP_RE = re.compile(r"(?:^|\s)(?:--help|-h|--dry-run)(?=\s|$)", re.I)


def _strip_quoted_strings(cmd: str) -> str:
    """Replace single/double quoted strings so flags inside commit messages don't spoof skip checks."""
    out: list[str] = []
    i = 0
    n = len(cmd)
    while i < n:
        ch = cmd[i]
        if ch == "\\" and i + 1 < n:
            out.append("  ")
            i += 2
            continue
        if ch in ("'", '"'):
            q = ch
            out.append(" ")
            i += 1
            while i < n:
                if q == '"' and cmd[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if cmd[i] == q:
                    i += 1
                    break
                i += 1
            out.append(" ")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _is_effective_git_commit(cmd: str) -> bool:
    """Return True if any command segment in cmd runs a real `git commit` (not --help/-h/--dry-run)."""
    stripped = _strip_quoted_strings(cmd)
    # Split on command separators ; && || | newline
    segments = re.split(r"(?:&&|\|\||[;|\n])", stripped)
    for seg in segments:
        if _GIT_COMMIT_RE.search(seg) and not _GIT_COMMIT_SKIP_RE.search(seg):
            return True
    return False


def _resolve_commit_target_dir(cmd: str, base_ws: Path) -> Path:
    """Resolve effective repo directory if command uses `git -C <dir> commit` or `cd <dir> && git commit`."""
    # 1) Check `git -C <path> ... commit`
    m_c = re.search(r"git(?:\.exe)?\s+-C\s+(\"[^\"]+\"|'[^']+'|\S+)\b[^\n;&|]*\bcommit\b", cmd, re.I)
    if m_c:
        raw_p = m_c.group(1).strip("\"'")
        cand = Path(st.normalize_path_str(raw_p))
        if not cand.is_absolute():
            cand = (base_ws / cand).resolve()
        if cand.is_dir():
            return cand

    # 2) Track `cd <dir>` appearing before `git ... commit`
    cur = base_ws
    for seg in re.split(r"(?:&&|\|\||[;\n])", cmd):
        s = seg.strip()
        if not s:
            continue
        if _GIT_COMMIT_RE.search(_strip_quoted_strings(s)):
            return cur
        m_cd = re.match(r"^(?:cd|Set-Location)\s+(?:-Path\s+)?(\"[^\"]+\"|'[^']+'|\S+)", s, re.I)
        if m_cd:
            raw_p = m_cd.group(1).strip("\"'")
            if raw_p and raw_p != "-":
                cand = Path(st.normalize_path_str(raw_p))
                if not cand.is_absolute():
                    cand = (cur / cand).resolve()
                if cand.is_dir():
                    cur = cand
    return base_ws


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

    is_en = st.get_project_lang(root) == "en"
    sf = st.state_file_path(payload, ide="claude", fallback_root=root)
    if sf:
        st.save_state(sf, st.capture_snapshot(root))

    if has_project_sdd_hook(root, "SessionStart"):
        dup_msg = (
            "sdd-power: legacy project SessionStart hook found (.claude/settings.json) — "
            "global duplicate skipped. Clean up vendoring via `sdd.py hooks cleanup-project`."
            if is_en
            else "sdd-power: в проекте найден устаревший локальный хук SessionStart (.claude/settings.json) — "
            "глобальный дубль сводки пропущен. Для очистки вендоринга выполни `sdd.py hooks cleanup-project`."
        )
        return {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": dup_msg,
            }
        }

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
            msg = st.run_brief_in_process(sdd_py, root, default_cap=st.CLAUDE_DEFAULT_HOOK_CAP)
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
    sf = st.state_file_path(payload, ide="claude", fallback_root=root)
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


def handle_post_bash(payload: dict) -> dict:
    cmd = _extract_bash_command(payload)
    if not cmd or not _is_effective_git_commit(cmd):
        return {}
    if _bash_failed(payload):
        return {}

    ws = st.resolve_workspace(payload)
    if not ws:
        return {}

    target_dir = _resolve_commit_target_dir(cmd, ws)
    troot, reason = guard.check_commit_guard(target_dir)
    if not troot:
        return {}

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

    sf = st.state_file_path(payload, ide="claude", fallback_root=root)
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
