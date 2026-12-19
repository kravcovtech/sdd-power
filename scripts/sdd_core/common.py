#!/usr/bin/env python3
"""Shared constants, I/O, Git, YAML config, and Markdown table helpers for sdd-power v5.4."""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

SDD_VERSION = "5.4.0"

ANCHOR_OPEN = "<!-- sdd-power -->"
ANCHOR_CLOSE = "<!-- /sdd-power -->"
TRACK_FILES = ("PLAN.md", "WORKLOG.md", "TIMELINE.md", "LESSONS.md")
VALID_GIT_MODES = ("tracked", "local-only", "team-github", "none")
DECISION_ID_RE = re.compile(r"^D-\d+$")

# Stage ID: digits with optional dots, YYYY-MM sprint IDs, or alphanumeric suffixes (e.g. 0.7, 12, 4B, 2026-12)
STAGE_ID_RE = re.compile(r"^## (?:Этап|Stage) ([0-9]+(?:[.-][0-9]+)*[A-Za-z]?)\.")
CLOSED_STAGE_TITLE_RE = re.compile(r"(?:—|–|-)\s*(?:закрыт|closed)\s*(?:\([^)]*\))?\s*$", re.I)
TASK_LINE_RE = re.compile(r"^- \[(.)\]\s*(.*)$")
TASK_NUM_RE = re.compile(r"^([0-9]+[A-Za-z]?(?:\.[0-9]+[A-Za-z]?)+)(?:[\s.):]+|$)")
TICKET_NUM_RE = re.compile(r"^([A-Z][A-Z0-9]*-[0-9]+)(?:[\s.):—–-]+|$)")
TICKET_ANY_RE = re.compile(r"\b([A-Z][A-Z0-9]*-[0-9]+)\b")
TOKEN_RE = re.compile(r"\b[0-9]+[A-Za-z]?(?:\.[0-9]+[A-Za-z]?)+\b")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
SHA_RE = re.compile(r"\b[0-9a-f]{7,40}\b")
PH_RE = re.compile(r"^(?:$|<.*>$|<[^>]*>[*\s]*$)")
BRIEF_PH_LINE_RE = re.compile(r"^## <|\*\*(?:Правило|Причина|Сигнал|Rule|Reason|Signal):\*\*\s*<")
OPS_TAG_RE = re.compile(r"\[(?:ops|audit|content|hotfix|support)\]", re.I)
COMMIT_FIELD_RE = re.compile(r"^(?:-\s*)?(?:\*\*)?(?:Коммит|Commit)(?:\*\*)?:\s*(.*)$")

CLOSED_TL_STATUSES = {"завершён", "completed"}
ACTIVE_TL_STATUSES = {"в работе", "in progress"}
DEFERRED_TL_STATUSES = {"отложен", "пауза", "deferred", "paused"}
CANCELLED_TL_STATUSES = {"отменён", "cancelled"}
ALL_TL_STATUSES = (
    {"не начат", "not started", "заблокирован", "blocked"}
    | ACTIVE_TL_STATUSES
    | CLOSED_TL_STATUSES
    | DEFERRED_TL_STATUSES
    | CANCELLED_TL_STATUSES
)


def configure_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def normalize_path_str(raw: str) -> str:
    """Normalize Git Bash / MSYS2 style Windows paths like /c/foo/bar or /c -> C:/foo/bar."""
    s = (raw or "").strip()
    if os.name == "nt" and re.match(r"^/[a-zA-Z](?:/|$)", s):
        drive = s[1].upper()
        rest = s[2:] if len(s) > 2 else "/"
        return f"{drive}:{rest}"
    return s


def resolve_python_cmd() -> str:
    """Return portable Python executable name ('python' on Windows, 'python3' on POSIX when available)."""
    if os.name == "nt":
        return "python"
    if shutil.which("python3"):
        return "python3"
    return "python"


def today_str() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d")


def now_str() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def die(msg: str) -> None:
    print(msg, file=sys.stderr)
    sys.exit(2)


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def write_text_atomic(path: Path, text: str) -> None:
    """Atomically write UTF-8 LF text using a PID+UUID temp file safe under concurrent sessions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:
            pass
        raise


def short_words(s: str, n: int) -> str:
    parts = s.split()
    if len(parts) <= n:
        return s
    return " ".join(parts[:n]) + "…"


def first_date(s: str) -> str:
    m = DATE_RE.search(s)
    return m.group(0) if m else ""


def is_date_prefix(s: str) -> bool:
    return bool(re.match(r"^\d{4}-\d{2}-\d{2}", s))


def is_placeholder(s: str) -> bool:
    return bool(PH_RE.match(s.strip()))


def extract_tokens(line: str) -> list[str]:
    out: list[str] = []
    for m in TOKEN_RE.finditer(line):
        start = m.start()
        if start >= 1 and line[start - 1] in "§":
            continue
        if start >= 2 and line[start - 2 : start] == "§ ":
            continue
        if start >= 1 and re.match(r"[0-9A-Za-z_.]", line[start - 1]):
            continue
        out.append(m.group(0))
    return out


def parent_num(n: str) -> str:
    return re.sub(r"\.[0-9]+[A-Za-z]?$", "", n)


def extract_stagewords(s: str) -> list[str]:
    out: list[str] = []
    for pat in (
        re.compile(
            r"(?:[Ээ]тап[а-я]*)\s+([0-9]+(?:[.-][0-9]+)*[A-Za-z]?(?:\s*(?:,|и|–|-)\s*[0-9]+(?:[.-][0-9]+)*[A-Za-z]?)*)"
        ),
        re.compile(
            r"(?:[Ss]tage[s]?)\s+([0-9]+(?:[.-][0-9]+)*[A-Za-z]?(?:\s*(?:,|and|–|-)\s*[0-9]+(?:[.-][0-9]+)*[A-Za-z]?)*)"
        ),
    ):
        for m in pat.finditer(s):
            for num in re.findall(r"[0-9]+(?:[.-][0-9]+)*[A-Za-z]?", m.group(1)):
                out.append(num)
    return out


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def split_md_row(line: str) -> list[str]:
    """Split a Markdown table row on unescaped '|' characters."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith(r"\|"):
        stripped = stripped[:-1]
    return [c.replace(r"\|", "|").strip() for c in re.split(r"(?<!\\)\|", stripped)]


def run_git_at(cwd: Path, *args: str, timeout: int = 8) -> str | None:
    """Run git with core.quotepath=false so non-ASCII (Cyrillic) paths are never octal-escaped."""
    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=false", "-C", str(cwd), *args],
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


def is_merge_commit(cwd: Path, ref: str = "HEAD", timeout: int = 5) -> bool:
    """Return True if ref has 2 or more parents (merge commit)."""
    out = run_git_at(cwd, "rev-list", "--parents", "-n", "1", ref, timeout=timeout)
    if not out:
        return False
    return len(out.strip().split()) > 2


def _strip_yaml_scalar(raw: str) -> str:
    """Strip inline YAML comments outside quotes and unquote matching single/double quotes."""
    s = raw.strip()
    if not s:
        return ""
    if s[0] in ("'", '"'):
        q = s[0]
        end = s.find(q, 1)
        if end != -1:
            return s[1:end].strip()
        return s.strip(q).strip()
    # Unquoted value: drop inline comment preceded by whitespace
    s = re.sub(r"\s+#.*$", "", s).strip()
    return s


def parse_config_text(text: str) -> dict[str, str]:
    """Parse simple flat/list YAML config.yml supporting quotes, inline comments, and multiline lists."""
    data: dict[str, str] = {}
    cur_list_key: str | None = None
    list_items: list[str] = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if cur_list_key and re.match(r"^-\s+", stripped):
            item_val = _strip_yaml_scalar(re.sub(r"^-\s+", "", stripped))
            if item_val:
                list_items.append(item_val)
                data[cur_list_key] = " ".join(list_items)
            continue
        cur_list_key = None
        list_items = []
        m = re.match(r"^([a-zA-Z0-9_-]+):\s*(.*)$", raw)
        if m:
            k = m.group(1)
            v = _strip_yaml_scalar(m.group(2))
            if v == "":
                cur_list_key = k
            else:
                data[k] = v
    return data


def get_config_value(root: Path, key: str, default: str = "") -> str:
    cfg = root / "docs" / "sdd-power" / "config.yml"
    if not cfg.is_file():
        return default
    data = parse_config_text(read_text(cfg))
    if key in data:
        return data[key]
    kl = key.lower()
    for k, v in data.items():
        if k.lower() == kl:
            return v
    return default


def update_config_text(text: str, key: str, value: str) -> str:
    """Update or append a key in config.yml, removing any old multiline list items under that key."""
    lines = text.splitlines() if text.strip() else ["# sdd-power: настройки проекта"]
    out: list[str] = []
    done = False
    skip_list_for_key = False
    key_re = re.compile(rf"^{re.escape(key)}:\s*(.*)$")
    for line in lines:
        if skip_list_for_key:
            stripped = line.strip()
            if not stripped:
                continue
            if re.match(r"^\s+-\s+", line):
                continue
            skip_list_for_key = False
        m = key_re.match(line)
        if m:
            if not done:
                out.append(f"{key}: {value}")
                done = True
            # If the old line started a multiline list (empty scalar), drop its indented '- ...' children
            if _strip_yaml_scalar(m.group(1)) == "":
                skip_list_for_key = True
            continue
        out.append(line)
    if not done:
        out.append(f"{key}: {value}")
    return "\n".join(out) + "\n"


def detect_project_lang(root: Path, lang_arg: str = "", assets_dir: Path | None = None) -> str:
    if lang_arg:
        return lang_arg.strip().lower()
    c = get_config_value(root, "lang").strip().lower()
    if c in ("en", "ru"):
        return c
    plan = root / "docs" / "sdd-power" / "PLAN.md"
    if plan.is_file():
        head = "\n".join(read_text(plan).splitlines()[:20])
        if re.search(r"^(?:Last updated:|## Stage )", head, re.M):
            return "en"
    if assets_dir and (assets_dir / "PLAN.template.md").is_file():
        head = "\n".join(read_text(assets_dir / "PLAN.template.md").splitlines()[:10])
        if re.search(r"^Last updated:", head, re.M):
            return "en"
    return "ru"
