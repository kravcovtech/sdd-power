#!/usr/bin/env python3
"""Shared state, snapshot, drift detection, and in-process brief helpers for sdd-power v5.3.

Used across all three IDE adapters (Antigravity, Claude Code, Codex):
- Resolves workspace and nearest docs/sdd-power tracking root (including nested subprojects and Git Bash /c/... paths).
- Captures per-session snapshots (git HEAD, scoped HEAD, DECISIONS, WORKLOG, PLAN) for cross-IDE drift detection.
- Stores session snapshots in Antigravity artifact scratch dir (when provided) or ~/.claude/sdd-power/state/sessions/
  with automatic cleanup of stale session files (>14 days).
- Runs sdd.py brief --hook in-process with configurable hook_cap (env > config.yml > IDE default).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

DEFAULT_HOOK_CAP = 10500
CLAUDE_DEFAULT_HOOK_CAP = 9500
SESSION_MAX_AGE_DAYS = 14


def normalize_path_str(raw: str) -> str:
    """Normalize Git Bash / MSYS2 style Windows paths like /c/foo/bar -> C:/foo/bar."""
    s = (raw or "").strip()
    if os.name == "nt" and re.match(r"^/[a-zA-Z](?:/|$)", s):
        drive = s[1].upper()
        rest = s[2:] if len(s) > 2 else "/"
        return f"{drive}:{rest}"
    return s


def resolve_workspace(payload: dict) -> Path | None:
    candidates: list[str] = []
    for key in ("cwd", "workspace_dir", "project_dir", "projectDir"):
        val = payload.get(key)
        if val:
            candidates.append(str(val))
    for p in payload.get("workspacePaths") or []:
        if p:
            candidates.append(str(p))
    for c in candidates:
        norm = normalize_path_str(c)
        if not norm:
            continue
        p = Path(norm)
        if p.is_dir():
            return p
    return None


def find_tracking_root(start: Path) -> Path | None:
    """Walk up from start to git root looking for nearest docs/sdd-power."""
    cur = start.resolve()
    for base in [cur, *cur.parents]:
        sdd = base / "docs" / "sdd-power"
        if (sdd / "PLAN.md").is_file() or (sdd / "WORKLOG.md").is_file():
            return base
        if (base / ".git").exists():
            break
    return None


def find_tracking_root_in_git(ws: Path, git_root: Path) -> Path | None:
    """Find nearest ancestor from ws up to git_root containing docs/sdd-power/WORKLOG.md."""
    g_res = git_root.resolve()
    ws_res = ws.resolve()
    for base in [ws_res, *ws_res.parents]:
        if (base / "docs" / "sdd-power" / "WORKLOG.md").is_file():
            return base
        if base == g_res:
            break
    if (g_res / "docs" / "sdd-power" / "WORKLOG.md").is_file():
        return g_res
    return None


def get_config_value(root: Path, key: str) -> str:
    cfg = root / "docs" / "sdd-power" / "config.yml"
    if not cfg.is_file():
        return ""
    try:
        txt = cfg.read_text(encoding="utf-8", errors="replace")
        m = re.search(rf"^{re.escape(key)}:\s*([^\r\n#]+)", txt, re.M | re.I)
        if m:
            return m.group(1).strip()
    except Exception:
        pass
    return ""


def is_archived(root: Path) -> bool:
    return get_config_value(root, "status").lower() == "archived"


def get_hook_cap(root: Path, default_cap: int = DEFAULT_HOOK_CAP) -> int:
    """Determine effective brief --hook char cap: env SDD_HOOK_CAP > config.yml hook_cap > default_cap."""
    env_raw = os.environ.get("SDD_HOOK_CAP", "").strip()
    if env_raw.isdigit() and int(env_raw) >= 1000:
        return int(env_raw)
    cfg_raw = get_config_value(root, "hook_cap")
    if cfg_raw.isdigit() and int(cfg_raw) >= 2000:
        return int(cfg_raw)
    return default_cap


def run_git(root: Path, *args: str, timeout: int = 4) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        if proc.returncode == 0:
            return proc.stdout
    except Exception:
        pass
    return None


def file_sha256(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def _read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def extract_worklog_headers(text: str, limit: int = 20) -> list[str]:
    out: list[str] = []
    in_com = False
    for line in text.splitlines():
        if in_com or "<!--" in line:
            in_com = "-->" not in line
            continue
        if line.startswith("## [") and re.match(r"^## \[\d{4}-\d{2}-\d{2}", line):
            out.append(line.strip())
            if len(out) >= limit:
                break
    return out


# Backward-compatible alias
_extract_worklog_headers = extract_worklog_headers


def extract_decisions_map(text: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    hdr_seen = False
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        if re.match(r"^\s*\|[-:| ]+\|?\s*$", line):
            continue
        stripped = line.strip()
        if stripped.startswith("|"):
            stripped = stripped[1:]
        if stripped.endswith("|") and not stripped.endswith(r"\|"):
            stripped = stripped[:-1]
        cols = [c.replace(r"\|", "|").strip() for c in re.split(r"(?<!\\)\|", stripped)]
        if not hdr_seen:
            hdr_seen = True
            if cols and cols[0].lower() in ("id", "#", "№"):
                continue
        if len(cols) < 5:
            continue
        did = cols[0].strip().strip("`")
        if not re.match(r"^D-\d+$", did) or did == "D-000":
            continue
        if cols[1].startswith("<") or cols[3].startswith("<"):
            continue
        out[did] = {
            "ts": cols[1],
            "topic": cols[2],
            "decision": cols[3],
            "status": cols[4],
            "source": cols[5] if len(cols) > 5 else "",
        }
    return out


# Backward-compatible alias
_extract_decisions_map = extract_decisions_map


def get_git_mode(root: Path) -> str:
    explicit = get_config_value(root, "git_mode").lower()
    if explicit == "none":
        return "none"
    inside = (run_git(root, "rev-parse", "--is-inside-work-tree") or "").strip()
    if inside != "true":
        return "none"
    if explicit in ("tracked", "local-only", "team-github"):
        return explicit
    # Auto-detect local-only when docs/sdd-power/PLAN.md is gitignored (and not tracked)
    if run_git(root, "ls-files", "--error-unmatch", "docs/sdd-power/PLAN.md") is None:
        if (
            run_git(root, "check-ignore", "-q", "docs/sdd-power/PLAN.md") is not None
            or run_git(root, "check-ignore", "-q", "docs/sdd-power") is not None
        ):
            return "local-only"
    return "tracked"


def rel_root_in_git(root: Path) -> tuple[Path | None, str]:
    top = run_git(root, "rev-parse", "--show-toplevel")
    if not top:
        return None, ""
    gtop = Path(normalize_path_str(top.strip())).resolve()
    r_res = root.resolve()
    if gtop == r_res:
        return gtop, ""
    try:
        return gtop, r_res.relative_to(gtop).as_posix()
    except Exception:
        return gtop, ""


def capture_snapshot(root: Path) -> dict:
    sdd = root / "docs" / "sdd-power"
    wl_path = sdd / "WORKLOG.md"
    dec_path = sdd / "DECISIONS.md"
    plan_path = sdd / "PLAN.md"
    gmode = get_git_mode(root)
    head = ""
    scoped_head = ""
    if gmode != "none":
        head = (run_git(root, "rev-parse", "HEAD") or "").strip()
        gtop, rel_root = rel_root_in_git(root)
        if head and gtop and rel_root:
            scoped_head = (run_git(gtop, "log", "-1", "--format=%H", "--", rel_root) or "").strip()
    return {
        "root": str(root.resolve()),
        "git_mode": gmode,
        "head": head,
        "scoped_head": scoped_head,
        "worklog_sha": file_sha256(wl_path),
        "worklog_headers": extract_worklog_headers(_read_text(wl_path)),
        "decisions_sha": file_sha256(dec_path),
        "decisions_map": extract_decisions_map(_read_text(dec_path)),
        "plan_sha": file_sha256(plan_path),
        "captured_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def sessions_state_dir() -> Path:
    env_dir = os.environ.get("SDD_STATE_DIR", "").strip()
    if env_dir:
        return Path(normalize_path_str(env_dir))
    return Path.home() / ".claude" / "sdd-power" / "state" / "sessions"


def _sanitize_id(raw: object) -> str:
    s = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(raw or "")).strip("_")
    return s[:96]


def state_file_path(payload: dict, ide: str = "antigravity", fallback_root: Path | None = None) -> Path | None:
    ide_clean = _sanitize_id(ide) or "ide"
    conv_id = _sanitize_id(
        payload.get("conversationId")
        or payload.get("session_id")
        or payload.get("sessionId")
        or payload.get("thread_id")
        or payload.get("threadId")
        or ""
    )
    if ide_clean == "antigravity":
        art_dir = payload.get("artifactDirectoryPath")
        if art_dir:
            base = Path(normalize_path_str(str(art_dir))) / "scratch"
            name = f".sdd_sync_{conv_id}.json" if conv_id else ".sdd_sync_state.json"
            return base / name
        if conv_id:
            return sessions_state_dir() / f"antigravity_{conv_id}.json"
        return None

    if conv_id:
        return sessions_state_dir() / f"{ide_clean}_{conv_id}.json"
    if fallback_root is not None:
        h = hashlib.sha256(str(fallback_root.resolve()).encode("utf-8")).hexdigest()[:12]
        return sessions_state_dir() / f"{ide_clean}_ws_{h}.json"
    return None


def cleanup_old_session_files(state_dir: Path, max_age_days: int = SESSION_MAX_AGE_DAYS) -> int:
    """Remove stale session snapshot JSON files older than max_age_days."""
    if not state_dir.is_dir():
        return 0
    cutoff = time.time() - max_age_days * 86400
    removed = 0
    try:
        for p in state_dir.glob("*.json"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
                    removed += 1
            except Exception:
                pass
    except Exception:
        pass
    return removed


def load_state(path: Path | None) -> dict | None:
    if not path or not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None


def save_state(path: Path | None, data: dict) -> None:
    if not path:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        if path.parent.resolve() == sessions_state_dir().resolve():
            cleanup_old_session_files(path.parent)
    except Exception:
        pass


def diff_snapshots(prev: dict, curr: dict, root: Path) -> list[str]:
    """Return human-readable delta lines if repo/tracking changed externally."""
    lines: list[str] = []

    old_head = prev.get("head", "")
    new_head = curr.get("head", "")
    gmode = curr.get("git_mode") or get_git_mode(root)
    if gmode != "none" and old_head and new_head and old_head != new_head:
        gtop, rel_root = rel_root_in_git(root)
        if gtop and rel_root:
            # Nested subproject: only report commits touching rel_root (avoid false drift from parent app commits)
            log_out = run_git(gtop, "log", "--oneline", "-n", "10", f"{old_head}..{new_head}", "--", rel_root)
            if log_out and log_out.strip():
                commits = [c.strip() for c in log_out.splitlines() if c.strip()]
                lines.append(f"Новые коммиты в `{rel_root}/` ({old_head[:7]}..{new_head[:7]}, {len(commits)}):")
                for c in commits[:8]:
                    lines.append(f"  - {c}")
                if len(commits) > 8:
                    lines.append(f"  …и ещё {len(commits) - 8}")
            elif prev.get("scoped_head") and curr.get("scoped_head") and prev.get("scoped_head") != curr.get("scoped_head"):
                lines.append(
                    f"Ветка/HEAD подпроекта `{rel_root}/` сдвинулись: "
                    f"`{prev['scoped_head'][:7]}` → `{curr['scoped_head'][:7]}` (возможен rebase/switch)."
                )
        else:
            log_out = run_git(root, "log", "--oneline", "-n", "10", f"{old_head}..{new_head}")
            if log_out and log_out.strip():
                commits = [c.strip() for c in log_out.splitlines() if c.strip()]
                lines.append(f"Новые коммиты ({old_head[:7]}..{new_head[:7]}, {len(commits)}):")
                for c in commits[:8]:
                    lines.append(f"  - {c}")
                if len(commits) > 8:
                    lines.append(f"  …и ещё {len(commits) - 8}")
            else:
                lines.append(f"Ветка/HEAD сдвинулись: `{old_head[:7]}` → `{new_head[:7]}` (возможен rebase/switch).")

    old_dec = prev.get("decisions_map") or {}
    new_dec = curr.get("decisions_map") or {}
    dec_changes: list[str] = []
    for did, info in new_dec.items():
        if did not in old_dec:
            st = info.get("status", "")
            tag = "[LOCKED]" if "locked" in st.lower() else f"[{st or 'active'}]"
            dec_changes.append(
                f"  - НОВОЕ {tag} **{did}** ({info.get('ts', '')}) [{info.get('topic', '')}]: {info.get('decision', '')[:220]}"
            )
        elif old_dec[did].get("status") != info.get("status") or old_dec[did].get("decision") != info.get("decision"):
            dec_changes.append(
                f"  - ИЗМЕНЕНО **{did}**: `{old_dec[did].get('status', '')}` → `{info.get('status', '')}` "
                f"[{info.get('topic', '')}]: {info.get('decision', '')[:180]}"
            )
    if dec_changes:
        lines.append("Изменения в DECISIONS.md:")
        lines.extend(dec_changes[:8])

    old_wl = set(prev.get("worklog_headers") or [])
    new_wl_hdrs = [h for h in (curr.get("worklog_headers") or []) if h not in old_wl]
    if new_wl_hdrs:
        lines.append(f"Новые записи в WORKLOG.md ({len(new_wl_hdrs)}):")
        for h in new_wl_hdrs[:6]:
            lines.append(f"  - {h}")
    elif prev.get("worklog_sha") and curr.get("worklog_sha") and prev["worklog_sha"] != curr["worklog_sha"]:
        lines.append("WORKLOG.md изменён вне этой сессии — проверь верхние записи.")

    if prev.get("plan_sha") and curr.get("plan_sha") and prev["plan_sha"] != curr["plan_sha"]:
        lines.append("PLAN.md изменён вне этой сессии — перепроверь статусы задач/этапов.")

    return lines


def format_drift_alert(delta_lines: list[str]) -> str:
    return (
        "== sdd-power: ВНЕШНЕЕ ОБНОВЛЕНИЕ ПРОЕКТА (параллельная сессия / коммит вне этой беседы) ==\n"
        "Пока эта сессия ждала, состояние проекта на диске изменилось:\n"
        + "\n".join(delta_lines)
        + "\n\n"
        "ДЕЙСТВИЕ ДО ПРАВОК КОДА:\n"
        "1. НЕ затирай изменения и решения, внесённые параллельной сессией.\n"
        "2. Перечитай затронутые файлы и `docs/sdd-power/DECISIONS.md` / `WORKLOG.md`, сверь свой текущий план.\n"
        "3. LOCKED-решения не меняй и не откатывай без явного подтверждения владельца + `sdd.py decide --supersedes D-NNN`."
    )


def resolve_sdd_py(hint_paths: list[Path] | None = None) -> Path | None:
    """Locate scripts/sdd.py from explicit hints or relative to hooks_core/."""
    candidates: list[Path] = []
    if hint_paths:
        candidates.extend(hint_paths)
    # Canonical / installed sibling: <scripts>/hooks_core/state.py -> <scripts>/sdd.py
    candidates.append(Path(__file__).resolve().parents[1] / "sdd.py")
    for p in candidates:
        if p and p.is_file():
            return p
    return None


def run_brief_in_process(sdd_py: Path, root: Path, default_cap: int = DEFAULT_HOOK_CAP) -> str:
    spec = importlib.util.spec_from_file_location("sdd_power_engine", str(sdd_py))
    if not spec or not spec.loader:
        raise RuntimeError(f"cannot load {sdd_py}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]

    cap_val = str(get_hook_cap(root, default_cap=default_cap))
    old_cap = os.environ.get("SDD_HOOK_CAP")
    old_hooks = os.environ.get("SDD_PLUGIN_HOOKS")
    os.environ["SDD_HOOK_CAP"] = cap_val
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


def is_compact_command(text: str) -> bool:
    low = (text or "").strip().lower()
    return low == "/compact" or low.startswith("/compact ")


def configure_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def read_stdin_json() -> dict:
    try:
        raw = sys.stdin.read().lstrip("\ufeff")
        if not raw.strip():
            return {}
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


import sys  # noqa: E402
