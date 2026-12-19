#!/usr/bin/env python3
"""Pure commit-guard evaluation logic shared by all IDE adapters (sdd-power v5.4).

Supports:
- All 4 git_mode values: tracked, local-only, team-github, none.
- Nested subproject scoping via rel_prefix (with core.quotepath=false for Cyrillic paths).
- Clean merge-commit exemption (parity with commits_report --no-merges).
- Archived tracking silence (config.yml: status: archived).
- Tracking-only commit exemption (all changed files inside docs/sdd-power/*).
- Active WORKLOG.md + archive/WORKLOG-*.md SHA lookup (word-boundary matched).
- Stale 'не коммитилось' / 'not committed' detection via strict **Коммит:**/**Commit:** parser.
- Strict local-only matching (entries bound to an earlier explicit SHA cannot rubber-stamp later commits).
- Bilingual RU/EN messages based on project lang.
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from sdd_core.common import SHA_RE, is_date_prefix, is_merge_commit  # noqa: E402
from sdd_core.parsers import find_stale_uncommitted, parse_worklog_entries  # noqa: E402

from . import state as st  # noqa: E402


def _sha_present(sha: str, text: str) -> bool:
    return bool(re.search(rf"\b{re.escape(sha)}\b", text, re.I))


def evaluate_commit_guard(
    troot: Path,
    git_root: Path,
    git_mode: str,
    rel_prefix: str = "",
    now_ts: float | None = None,
    window_sec: int = 1800,
) -> str | None:
    """Evaluate whether the latest git commit is properly accounted for in WORKLOG.

    Returns a human-readable violation reason string (RU or EN), or None if everything is clean.
    """
    if git_mode == "none" or st.is_archived(troot):
        return None

    wl = troot / "docs" / "sdd-power" / "WORKLOG.md"
    if not wl.is_file():
        return None

    # Merge commits combine already-logged branch history (matches commits_report --no-merges)
    if is_merge_commit(git_root, "HEAD", timeout=5):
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
    # Nested subproject scoping: ignore commits that didn't touch anything inside this subproject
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

    is_en = st.get_project_lang(troot) == "en"
    prev_ts = (
        st.run_git(git_root, "log", "-1", "--skip=1", "--format=%cd", "--date=format:%Y-%m-%d %H:%M", timeout=5) or ""
    ).strip()

    if git_mode != "local-only":
        stale = find_stale_uncommitted(wl_text, prev_ts)
        if stale:
            if is_en:
                return (
                    f"sdd-power: commit {sha} was made, but WORKLOG entries since the previous commit "
                    f"are still marked 'not committed' ({stale}). If their work is in this commit, replace "
                    f"the Commit field with `{sha}` (the only allowed edit of an old entry). "
                    "If truly outside git, explain: 'not committed: <reason>'."
                )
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
    if _sha_present(sha, wl_text):
        return None
    arch_dir = troot / "docs" / "sdd-power" / "archive"
    if arch_dir.is_dir():
        for ap in arch_dir.glob("WORKLOG-*.md"):
            try:
                if _sha_present(sha, ap.read_text(encoding="utf-8", errors="replace")):
                    return None
            except Exception:
                pass

    # In local-only mode, WORKLOG.md is outside git: accept fresh WORKLOG entry written for THIS commit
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
        # 2) Real dated entry (not setup, and NOT already bound to another explicit commit SHA) newer than previous commit
        unbound_entries = [
            e
            for e in parse_worklog_entries(wl_text)
            if is_date_prefix(e["ts"])
            and not re.search(r"трекинг развёрнут|tracking initialized", e["title"], re.I)
            and not SHA_RE.search(e.get("commit_line", ""))
        ]
        if unbound_entries:
            newest_ts = max(e["ts"] for e in unbound_entries)
            try:
                wl_mtime = wl.stat().st_mtime
            except Exception:
                wl_mtime = 0.0
            if (not prev_ts or newest_ts > prev_ts) or (
                newest_ts >= prev_ts and (prev_ct == 0 or wl_mtime > prev_ct)
            ):
                return None
        if is_en:
            return (
                f"sdd-power (local-only): commit {sha} was made, but there is no matching entry in {wl_rel}. "
                f'Record it via `sdd.py log --title "..." --done-text "..." --commit {sha}`.'
            )
        return (
            f"sdd-power (local-only): коммит {sha} сделан, а свежей записи в {wl_rel} нет. "
            f'Добавь запись через `sdd.py log --title "..." --done-text "..." --commit {sha}`.'
        )

    if is_en:
        return (
            f"sdd-power: commit {sha} was made, but {wl_rel} has no entry for it. "
            f'Add one via `sdd.py log --title "..." --commit {sha} ...` (also updates PLAN/TIMELINE dates). '
            "Tip: update tracking BEFORE `git commit` with `Commit: committed with the code` and commit atomically."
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
