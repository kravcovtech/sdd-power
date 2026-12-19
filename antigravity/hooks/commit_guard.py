#!/usr/bin/env python3
"""Antigravity Stop hook for sdd-power v5 (commit guard).

Improvements over v4:
- Walks up from cwd to git root to find nearest docs/sdd-power/WORKLOG.md (supports nested subprojects).
- Silent on archived tracking (config.yml: status: archived).
- Exempts tracking-only commits (all changed files inside docs/sdd-power/*, e.g. stage close).
- Expanded recency window from 5 min to 30 min (1800s) so long multi-step turns aren't missed.
- Checks both WORKLOG.md and archive/WORKLOG-*.md for SHA matches.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _sdd_state as st  # noqa: E402


def _save_end_of_turn_state(payload: dict, troot: Path | None) -> None:
    if not troot:
        return
    sf = st.state_file_path(payload)
    if not sf:
        return
    prev = st.load_state(sf) or {}
    snap = st.capture_snapshot(troot)
    snap["last_steps"] = prev.get("last_steps", 0)
    snap["post_compact_pending"] = bool(prev.get("post_compact_pending", False))
    st.save_state(sf, snap)


def run_git(root: Path, *args: str) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        if proc.returncode == 0:
            return proc.stdout
    except Exception:
        pass
    return None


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


def find_tracking_root(ws: Path, git_root: Path) -> Path | None:
    """Find nearest ancestor from ws up to git_root containing docs/sdd-power/WORKLOG.md."""
    g_res = git_root.resolve()
    for base in [ws.resolve(), *ws.resolve().parents]:
        if (base / "docs" / "sdd-power" / "WORKLOG.md").is_file():
            return base
        if base == g_res:
            break
    if (g_res / "docs" / "sdd-power" / "WORKLOG.md").is_file():
        return g_res
    return None


def is_archived(troot: Path) -> bool:
    cfg = troot / "docs" / "sdd-power" / "config.yml"
    if not cfg.is_file():
        return False
    try:
        return bool(re.search(r"^status:\s*archived\s*$", cfg.read_text(encoding="utf-8", errors="replace"), re.M | re.I))
    except Exception:
        return False


def find_stale_uncommitted(worklog_text: str, prev_ts: str) -> str:
    """Find WORKLOG entries newer than prev_ts still marked 'не коммитилось'."""
    in_comment = False
    header = ""
    ts = ""
    commit_line = ""
    stale: list[str] = []

    def flush() -> None:
        nonlocal header
        if not header:
            return
        if re.search(r"не коммит|not committed", commit_line, re.I) and not re.search(
            r"не коммитилось:|not committed:|сервер|server|вне git|outside git|без git|no git|gitignore|remote|локальн|local tracking",
            commit_line,
            re.I,
        ):
            if not prev_ts or ts >= prev_ts:
                stale.append(header)
        header = ""

    for line in worklog_text.splitlines():
        if in_comment or "<!--" in line:
            in_comment = "-->" not in line
            continue
        if line.startswith("## ["):
            flush()
            m = re.match(r"^## \[(\d{4}-\d{2}-\d{2}[^\]]*)\]", line)
            if m:
                ts = line[4:20]
                header = line[3:].replace('"', "").replace("\\", "")
                commit_line = ""
            continue
        if header and not commit_line and ("Коммит" in line or "Commit" in line):
            commit_line = line

    flush()
    if not stale:
        return ""
    shown = "; ".join(stale[:3])
    suffix = "; …" if len(stale) > 3 else ""
    return f"{len(stale)}: {shown}{suffix}"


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

    top = run_git(ws, "rev-parse", "--show-toplevel")
    if not top:
        troot_nogit = st.find_tracking_root(ws)
        if troot_nogit and not is_archived(troot_nogit):
            _save_end_of_turn_state(payload, troot_nogit)
        print("{}")
        return
    git_root = Path(top.strip()).resolve()
    troot = find_tracking_root(ws, git_root)
    if not troot or is_archived(troot):
        print("{}")
        return

    # Always record end-of-turn snapshot so THIS session's edits won't look like external drift on next turn
    _save_end_of_turn_state(payload, troot)

    # Only check commit guard on normal completion, and never loop on continuation.
    if payload.get("continuationActive"):
        print("{}")
        return
    term = payload.get("terminationReason", "")
    if term and term != "NO_TOOL_CALL":
        print("{}")
        return

    gmode = st.get_git_mode(troot)
    if gmode == "none":
        print("{}")
        return

    wl = troot / "docs" / "sdd-power" / "WORKLOG.md"
    ct_str = run_git(git_root, "log", "-1", "--format=%ct")
    if not ct_str:
        print("{}")
        return
    try:
        ct = int(ct_str.strip())
    except ValueError:
        print("{}")
        return

    # 30-minute window catches commits made earlier in long multi-step turns
    if time.time() - ct > 1800:
        print("{}")
        return

    body = run_git(git_root, "log", "-1", "--format=%B") or ""
    if "[skip-sdd]" in body:
        print("{}")
        return

    rel_prefix = ""
    if troot != git_root:
        try:
            rel_prefix = troot.relative_to(git_root).as_posix() + "/"
        except Exception:
            rel_prefix = ""
    sdd_prefix = rel_prefix + "docs/sdd-power/"
    wl_rel = sdd_prefix + "WORKLOG.md"

    changed_files = [
        f.strip()
        for f in (run_git(git_root, "show", "--name-only", "--format=", "HEAD") or "").splitlines()
        if f.strip()
    ]
    # Nested subproject scoping: ignore commits that didn't touch anything inside this subproject!
    if rel_prefix and not any(f.startswith(rel_prefix) for f in changed_files):
        print("{}")
        return

    sha_out = run_git(git_root, "rev-parse", "--short=7", "HEAD")
    if not sha_out:
        print("{}")
        return
    sha = sha_out.strip()

    try:
        wl_text = wl.read_text(encoding="utf-8", errors="replace")
    except Exception:
        print("{}")
        return

    prev_ts = (run_git(git_root, "log", "-1", "--skip=1", "--format=%cd", "--date=format:%Y-%m-%d %H:%M") or "").strip()
    if gmode != "local-only":
        stale = find_stale_uncommitted(wl_text, prev_ts)
        if stale:
            out = {
                "decision": "continue",
                "reason": (
                    f"sdd-power: коммит {sha} сделан, а записи WORKLOG после предыдущего коммита "
                    f"помечены «не коммитилось» ({stale}). Если их работа вошла в этот коммит — "
                    f"замени в поле «Коммит» на `{sha}` (единственная разрешённая правка старой записи). "
                    "Если работа правда вне git — поясни: «не коммитилось: <почему>»."
                ),
            }
            sys.stdout.write(json.dumps(out, ensure_ascii=True) + "\n")
            return

    # Accounted if WORKLOG.md was updated in the commit, OR commit only touches docs/sdd-power/* (e.g. stage close)
    if wl_rel in changed_files:
        print("{}")
        return
    if changed_files and all(f.startswith(sdd_prefix) for f in changed_files):
        print("{}")
        return

    # Check active WORKLOG + archived WORKLOGs for SHA
    if sha in wl_text:
        print("{}")
        return
    arch_dir = troot / "docs" / "sdd-power" / "archive"
    if arch_dir.is_dir():
        for ap in arch_dir.glob("WORKLOG-*.md"):
            try:
                if sha in ap.read_text(encoding="utf-8", errors="replace"):
                    print("{}")
                    return
            except Exception:
                pass

    # In local-only mode, WORKLOG.md is outside git: accept fresh WORKLOG entry written for this commit
    if gmode == "local-only":
        prev_sha = (run_git(git_root, "rev-parse", "--short=7", "HEAD~1") or "").strip().lower()
        prev_ct_raw = (run_git(git_root, "log", "-1", "--skip=1", "--format=%ct") or "").strip()
        prev_ct = int(prev_ct_raw) if prev_ct_raw.isdigit() else 0
        # 1) Entry logged right before commit carries `локальный трекинг (HEAD <prev_sha>)`
        if prev_sha and re.search(
            rf"(?:локальный трекинг|local tracking)\s*\(\s*HEAD\s+{re.escape(prev_sha)}",
            wl_text,
            re.I,
        ):
            print("{}")
            return
        # 2) Real dated entry (not setup) newer than previous commit
        real_headers = [
            h
            for h in st._extract_worklog_headers(wl_text, limit=10)
            if not re.search(r"трекинг развёрнут|tracking initialized", h, re.I)
        ]
        if real_headers:
            newest_ts = real_headers[0][4:20].rstrip("]").strip()
            try:
                wl_mtime = wl.stat().st_mtime
            except Exception:
                wl_mtime = 0.0
            if (not prev_ts or newest_ts > prev_ts) or (
                newest_ts >= prev_ts and (prev_ct == 0 or wl_mtime > prev_ct)
            ):
                print("{}")
                return
        out = {
            "decision": "continue",
            "reason": (
                f"sdd-power (local-only): коммит {sha} сделан, а свежей записи в {wl_rel} нет. "
                f'Добавь запись через `sdd.py log --title "..." --done-text "..." --commit {sha}`.'
            ),
        }
        sys.stdout.write(json.dumps(out, ensure_ascii=True) + "\n")
        return

    out = {
        "decision": "continue",
        "reason": (
            f"sdd-power: коммит {sha} сделан, а в {wl_rel} записи о нём нет. "
            f"Добавь запись через `sdd.py log --title \"...\" --commit {sha} ...` (обновит и даты в PLAN/TIMELINE). "
            "На будущее: обновляй трекинг ДО `git commit` с `Коммит: записывается с кодом` и коммить вместе с кодом одним коммитом."
        ),
    }
    sys.stdout.write(json.dumps(out, ensure_ascii=True) + "\n")


if __name__ == "__main__":
    main()
