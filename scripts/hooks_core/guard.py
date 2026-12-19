#!/usr/bin/env python3
"""Pure commit-guard evaluation logic shared by all IDE adapters (sdd-power v5.3).

Supports:
- All 4 git_mode values: tracked, local-only, team-github, none.
- Nested subproject scoping via rel_prefix (ignores commits outside subproject).
- Archived tracking silence (config.yml: status: archived).
- Tracking-only commit exemption (all changed files inside docs/sdd-power/*).
- Active WORKLOG.md + archive/WORKLOG-*.md SHA lookup.
- Stale 'не коммитилось' / 'not committed' entry detection (non local-only modes).
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from . import state as st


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


def evaluate_commit_guard(
    troot: Path,
    git_root: Path,
    git_mode: str,
    rel_prefix: str = "",
    now_ts: float | None = None,
    window_sec: int = 1800,
) -> str | None:
    """Evaluate whether the latest git commit is properly accounted for in WORKLOG.

    Returns a human-readable violation reason string, or None if everything is clean.
    """
    if git_mode == "none" or st.is_archived(troot):
        return None

    wl = troot / "docs" / "sdd-power" / "WORKLOG.md"
    if not wl.is_file():
        return None

    ct_str = st.run_git(git_root, "log", "-1", "--format=%ct", timeout=5)
    if not ct_str:
        return None
    try:
        ct = int(ct_str.strip())
    except ValueError:
        return None

    cur_now = time.time() if now_ts is None else now_ts
    if cur_now - ct > window_sec:
        return None

    body = st.run_git(git_root, "log", "-1", "--format=%B", timeout=5) or ""
    if "[skip-sdd]" in body:
        return None

    norm_prefix = rel_prefix
    if norm_prefix and not norm_prefix.endswith("/"):
        norm_prefix += "/"
    sdd_prefix = norm_prefix + "docs/sdd-power/"
    wl_rel = sdd_prefix + "WORKLOG.md"

    changed_files = [
        f.strip()
        for f in (st.run_git(git_root, "show", "--name-only", "--format=", "HEAD", timeout=5) or "").splitlines()
        if f.strip()
    ]
    # Nested subproject scoping: ignore commits that didn't touch anything inside this subproject!
    if norm_prefix and not any(f.startswith(norm_prefix) for f in changed_files):
        return None

    sha_out = st.run_git(git_root, "rev-parse", "--short=7", "HEAD", timeout=5)
    if not sha_out:
        return None
    sha = sha_out.strip()

    try:
        wl_text = wl.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None

    prev_ts = (
        st.run_git(git_root, "log", "-1", "--skip=1", "--format=%cd", "--date=format:%Y-%m-%d %H:%M", timeout=5) or ""
    ).strip()

    if git_mode != "local-only":
        stale = find_stale_uncommitted(wl_text, prev_ts)
        if stale:
            return (
                f"sdd-power: коммит {sha} сделан, а записи WORKLOG после предыдущего коммита "
                f"помечены «не коммитилось» ({stale}). Если их работа вошла в этот коммит — "
                f"замени в поле «Коммит» на `{sha}` (единственная разрешённая правка старой записи). "
                "Если работа правда вне git — поясни: «не коммитилось: <почему>»."
            )

    # Accounted if WORKLOG.md was updated in the commit, OR commit only touches docs/sdd-power/* (e.g. stage close)
    if wl_rel in changed_files:
        return None
    if changed_files and all(f.startswith(sdd_prefix) for f in changed_files):
        return None

    # Check active WORKLOG + archived WORKLOGs for SHA
    if sha in wl_text:
        return None
    arch_dir = troot / "docs" / "sdd-power" / "archive"
    if arch_dir.is_dir():
        for ap in arch_dir.glob("WORKLOG-*.md"):
            try:
                if sha in ap.read_text(encoding="utf-8", errors="replace"):
                    return None
            except Exception:
                pass

    # In local-only mode, WORKLOG.md is outside git: accept fresh WORKLOG entry written for this commit
    if git_mode == "local-only":
        prev_sha = (st.run_git(git_root, "rev-parse", "--short=7", "HEAD~1", timeout=5) or "").strip().lower()
        prev_ct_raw = (st.run_git(git_root, "log", "-1", "--skip=1", "--format=%ct", timeout=5) or "").strip()
        prev_ct = int(prev_ct_raw) if prev_ct_raw.isdigit() else 0
        # 1) Entry logged right before commit carries `локальный трекинг (HEAD <prev_sha>)`
        if prev_sha and re.search(
            rf"(?:локальный трекинг|local tracking)\s*\(\s*HEAD\s+{re.escape(prev_sha)}",
            wl_text,
            re.I,
        ):
            return None
        # 2) Real dated entry (not setup) newer than previous commit
        real_headers = [
            h
            for h in st.extract_worklog_headers(wl_text, limit=10)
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
                return None
        return (
            f"sdd-power (local-only): коммит {sha} сделан, а свежей записи в {wl_rel} нет. "
            f'Добавь запись через `sdd.py log --title "..." --done-text "..." --commit {sha}`.'
        )

    return (
        f"sdd-power: коммит {sha} сделан, а в {wl_rel} записи о нём нет. "
        f'Добавь запись через `sdd.py log --title "..." --commit {sha} ...` (обновит и даты в PLAN/TIMELINE). '
        "На будущее: обновляй трекинг ДО `git commit` с `Коммит: записывается с кодом` и коммить вместе с кодом одним коммитом."
    )


def check_commit_guard(
    ws: Path,
    now_ts: float | None = None,
    window_sec: int = 1800,
) -> tuple[Path | None, str | None]:
    """Resolve git_root and tracking root from workspace and run evaluate_commit_guard.

    Returns (tracking_root, violation_reason_or_None).
    """
    top = st.run_git(ws, "rev-parse", "--show-toplevel", timeout=5)
    if not top:
        troot_nogit = st.find_tracking_root(ws)
        if troot_nogit and not st.is_archived(troot_nogit):
            return troot_nogit, None
        return None, None

    git_root = Path(st.normalize_path_str(top.strip())).resolve()
    troot = st.find_tracking_root_in_git(ws, git_root)
    if not troot or st.is_archived(troot):
        return None, None

    gmode = st.get_git_mode(troot)
    rel_prefix = ""
    if troot != git_root:
        try:
            rel_prefix = troot.relative_to(git_root).as_posix() + "/"
        except Exception:
            rel_prefix = ""

    reason = evaluate_commit_guard(
        troot=troot,
        git_root=git_root,
        git_mode=gmode,
        rel_prefix=rel_prefix,
        now_ts=now_ts,
        window_sec=window_sec,
    )
    return troot, reason
