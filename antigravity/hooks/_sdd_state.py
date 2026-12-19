#!/usr/bin/env python3
"""Shared state & snapshot helpers for sdd-power v5.1 Antigravity hooks.

Tracks per-conversation baseline state (git HEAD, WORKLOG/DECISIONS/PLAN hashes & entries)
so PreInvocation can detect:
  1. External edits / commits from parallel sessions on the same repo (cross-session sync).
  2. Context compaction (/compact) to automatically re-inject the fresh sdd.py brief.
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
    cur = start.resolve()
    for base in [cur, *cur.parents]:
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


def _extract_worklog_headers(text: str, limit: int = 20) -> list[str]:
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


def _extract_decisions_map(text: str) -> dict[str, dict]:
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


def get_git_mode(root: Path) -> str:
    cfg = root / "docs" / "sdd-power" / "config.yml"
    explicit = ""
    if cfg.is_file():
        try:
            m = re.search(r"^git_mode:\s*([a-z-]+)\s*$", cfg.read_text(encoding="utf-8", errors="replace"), re.M | re.I)
            if m:
                explicit = m.group(1).strip().lower()
        except Exception:
            pass
    if explicit == "none":
        return "none"
    inside = (run_git(root, "rev-parse", "--is-inside-work-tree") or "").strip()
    if inside != "true":
        return "none"
    if explicit in ("tracked", "local-only", "team-github"):
        return explicit
    # Auto-detect local-only when docs/sdd-power/PLAN.md is gitignored (and not tracked)
    if run_git(root, "ls-files", "--error-unmatch", "docs/sdd-power/PLAN.md") is None:
        if run_git(root, "check-ignore", "-q", "docs/sdd-power/PLAN.md") is not None or run_git(root, "check-ignore", "-q", "docs/sdd-power") is not None:
            return "local-only"
    return "tracked"


def rel_root_in_git(root: Path) -> tuple[Path | None, str]:
    top = run_git(root, "rev-parse", "--show-toplevel")
    if not top:
        return None, ""
    gtop = Path(top.strip()).resolve()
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
        "worklog_headers": _extract_worklog_headers(_read_text(wl_path)),
        "decisions_sha": file_sha256(dec_path),
        "decisions_map": _extract_decisions_map(_read_text(dec_path)),
        "plan_sha": file_sha256(plan_path),
        "captured_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def state_file_path(payload: dict) -> Path | None:
    conv_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(payload.get("conversationId") or ""))
    art_dir = payload.get("artifactDirectoryPath")
    if art_dir:
        base = Path(art_dir) / "scratch"
        name = f".sdd_sync_{conv_id}.json" if conv_id else ".sdd_sync_state.json"
        return base / name
    if conv_id:
        return Path(tempfile.gettempdir()) / f"sdd_power_sync_{conv_id}.json"
    return None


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
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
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
