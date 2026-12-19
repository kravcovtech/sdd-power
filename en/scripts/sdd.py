#!/usr/bin/env python3
"""sdd-power v5.3 — fast zero-dependency Python engine for tracking, briefs, decisions, hooks, validation, and maintenance.

Commands:
  setup [--name N] [--docs "f1 f2"] [--stack S] [--code local|remote] [--mode docs|tickets] [--git-mode tracked|local-only|team-github|none] [--adopt] [--lang ru|en] [--hooks] [--vendored] [--gitignore]
  init [--name N] [--lang ru|en] [--git-mode ...] [--gitignore]
  brief [--hook]
  check [--strict]
  validate [--strict]
  next
  snapshot --docs "f1 f2 ..."
  stage <ID> <slug>
  archive-tasks <ID> [--force]
  tag <ID> [--force]
  log [--title "..."] --done-text "..." [--commit "..."] [--verified "..."] [--decisions "..."] [--closed-plan "..."] [--kb "..."] [--tasks "1.1,1.2"] [--position "..."] [--next-step "..."] [--ops] [--date "YYYY-MM-DD HH:MM"] [--no-validate] [--validate-verbose] [--json-stdin | --from-file FILE]
  decide --topic "..." --decision "..." [--lock] [--supersedes "D-001"] [--source "..."] [--date "YYYY-MM-DD HH:MM"] [--no-validate] [--validate-verbose] [--json-stdin | --from-file FILE]
  decisions [--all]
  lesson --rule "..." --reason "..." [--section "Общее"] [--force] [--json-stdin | --from-file FILE]
  pattern --signal "..." --solution "..." --sample "..." --verified "..." [--section "Код"] [--force] [--json-stdin | --from-file FILE]
  close <ID> <slug> [--commit] [--force] [--no-tag]
  doctor [--fix]
  compact [--keep 50] [--days 60] [--dry-run]
  hooks status|install|uninstall|cleanup-project [--ide claude|codex|all] [--root DIR]
  promote --kind lesson|pattern --text "..." [--stack S] [--json-stdin | --from-file FILE]
  library [--stack S]
"""

from __future__ import annotations

import datetime as dt
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterable

SDD_VERSION = "5.3.0"

ANCHOR_OPEN = "<!-- sdd-power -->"
ANCHOR_CLOSE = "<!-- /sdd-power -->"
TRACK_FILES = ("PLAN.md", "WORKLOG.md", "TIMELINE.md", "LESSONS.md")
VALID_GIT_MODES = ("tracked", "local-only", "team-github", "none")
DECISION_ID_RE = re.compile(r"^D-\d+$")

# Stage ID: digits with optional dots, YYYY-MM sprint IDs, or alphanumeric suffixes (e.g. 0.7, 12, 4B, 2026-12)
STAGE_ID_RE = re.compile(r"^## (?:Этап|Stage) ([0-9]+(?:[.-][0-9]+)*[A-Za-z]?)\.")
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
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)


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


class SddContext:
    def __init__(self, script_path: Path, root_arg: str = "") -> None:
        self.script_path = script_path.resolve()
        self.script_dir = self.script_path.parent
        self.skill_dir = self.script_dir.parent
        self.assets_dir = self.skill_dir / "assets"
        self.root = self._resolve_root(root_arg)
        self.sdd = self.root / "docs" / "sdd-power"
        self.plan = self.sdd / "PLAN.md"
        self.worklog = self.sdd / "WORKLOG.md"
        self.timeline = self.sdd / "TIMELINE.md"
        self.lessons = self.sdd / "LESSONS.md"
        self.patterns = self.sdd / "PATTERNS.md"
        self.decisions = self.sdd / "DECISIONS.md"
        self.stages = self.sdd / "stages"
        self.archive = self.sdd / "archive"
        self.config = self.sdd / "config.yml"
        self.lock = self.sdd / "docs.lock"
        self.seen_file = self.sdd / ".seen-commit"
        lib_env = os.environ.get("SDD_LIBRARY")
        self.lib_root = Path(lib_env) if lib_env else (Path.home() / ".claude" / "sdd-power" / "library")
        self._git_cache: bool | None = None
        self._git_top_cache: Path | None = None
        self._git_dir_cache: Path | None = None
        self._git_common_dir_cache: Path | None = None
        self._git_mode_cache: str | None = None
        self._conf_cache: dict[str, str] | None = None

    def _resolve_root(self, root_arg: str) -> Path:
        if root_arg:
            p = root_arg
            if re.match(r"^/[a-zA-Z]/", p) and os.name == "nt":
                p = f"{p[1].upper()}:{p[2:]}"
            return Path(p).resolve()
        # Walk up looking for docs/sdd-power before falling back to git toplevel
        cwd = Path.cwd().resolve()
        for base in [cwd, *cwd.parents]:
            if (base / "docs" / "sdd-power").is_dir():
                return base
            if (base / ".git").exists():
                return base
        top = self.run_git_at(cwd, "rev-parse", "--show-toplevel")
        if top:
            return Path(top.strip()).resolve()
        return cwd

    @staticmethod
    def run_git_at(cwd: Path, *args: str, timeout: int = 8) -> str | None:
        try:
            proc = subprocess.run(
                ["git", "-C", str(cwd), *args],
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

    def run_git(self, *args: str, timeout: int = 8) -> str | None:
        return self.run_git_at(self.root, *args, timeout=timeout)

    def is_git(self) -> bool:
        if self._git_cache is None:
            res = self.run_git("rev-parse", "--is-inside-work-tree")
            self._git_cache = bool(res and res.strip() == "true")
        return self._git_cache

    def git_toplevel(self) -> Path | None:
        if not self.is_git():
            return None
        if self._git_top_cache is None:
            top = self.run_git("rev-parse", "--show-toplevel")
            self._git_top_cache = Path(top.strip()).resolve() if top else None
        return self._git_top_cache

    def _resolve_git_path(self, raw: str) -> Path:
        s = raw.strip()
        if re.match(r"^/[a-zA-Z]/", s) and os.name == "nt":
            s = f"{s[1].upper()}:{s[2:]}"
        p = Path(s)
        if not p.is_absolute():
            p = self.root / p
        return p.resolve()

    def git_dir(self) -> Path | None:
        if not self.is_git():
            return None
        if self._git_dir_cache is None:
            raw = self.run_git("rev-parse", "--path-format=absolute", "--git-dir") or self.run_git("rev-parse", "--git-dir")
            self._git_dir_cache = self._resolve_git_path(raw) if raw and raw.strip() else None
        return self._git_dir_cache

    def git_common_dir(self) -> Path | None:
        if not self.is_git():
            return None
        if self._git_common_dir_cache is None:
            raw = (
                self.run_git("rev-parse", "--path-format=absolute", "--git-common-dir")
                or self.run_git("rev-parse", "--git-common-dir")
            )
            self._git_common_dir_cache = self._resolve_git_path(raw) if raw and raw.strip() else self.git_dir()
        return self._git_common_dir_cache

    def rel_root_in_git(self) -> str:
        gtop = self.git_toplevel()
        if not gtop or gtop == self.root:
            return ""
        try:
            return self.root.relative_to(gtop).as_posix()
        except Exception:
            return ""

    def sdd_rel_in_git(self) -> str:
        rr = self.rel_root_in_git()
        return f"{rr}/docs/sdd-power/" if rr else "docs/sdd-power/"

    def current_branch(self) -> str:
        if not self.is_git():
            return ""
        br = (self.run_git("symbolic-ref", "--short", "HEAD") or self.run_git("branch", "--show-current") or "").strip()
        return br or "detached"

    def seen_file_path(self) -> Path | None:
        gdir = self.git_dir()
        if not gdir:
            return None
        scope = hashlib.sha256((self.rel_root_in_git() or ".").encode("utf-8")).hexdigest()[:8]
        br_raw = self.current_branch() or "detached"
        safe_br = re.sub(r"[^A-Za-z0-9._-]+", "_", br_raw).strip("_")[:40] or "detached"
        if safe_br != br_raw or len(br_raw) > 40:
            br_tag = f"{safe_br}-{hashlib.sha256(br_raw.encode('utf-8')).hexdigest()[:6]}"
        else:
            br_tag = safe_br
        return gdir / "sdd-power" / f"seen-{scope}-{br_tag}.txt"

    def is_sdd_ignored_by_git(self) -> bool:
        if not self.is_git():
            return False
        # If PLAN.md or WORKLOG.md is tracked by git, it is not ignored
        if self.run_git("ls-files", "--error-unmatch", "docs/sdd-power/PLAN.md") is not None:
            return False
        if self.run_git("ls-files", "--error-unmatch", "docs/sdd-power/WORKLOG.md") is not None:
            return False
        for target in ("docs/sdd-power/PLAN.md", "docs/sdd-power"):
            if self.run_git("check-ignore", "-q", target) is not None:
                return True
        return False

    def git_mode(self) -> str:
        if self._git_mode_cache is not None:
            return self._git_mode_cache
        explicit = self.get_conf("git_mode").strip().lower()
        if explicit == "none":
            mode = "none"
        elif not self.is_git():
            mode = "none"
        elif explicit in ("tracked", "local-only", "team-github"):
            mode = explicit
        elif self.is_sdd_ignored_by_git():
            mode = "local-only"
        else:
            mode = "tracked"
        self._git_mode_cache = mode
        return mode

    def has_team_remote(self) -> str:
        if not self.is_git():
            return ""
        rem = self.run_git("remote", "-v") or ""
        for host in ("github.com", "gitlab.com", "bitbucket.org"):
            if host in rem.lower():
                return host
        return ""

    def rel(self, p: Path) -> str:
        try:
            return p.resolve().relative_to(self.root).as_posix()
        except Exception:
            return p.as_posix()

    def doc_abs(self, raw: str) -> Path:
        if re.match(r"^/[a-zA-Z]/", raw) and os.name == "nt":
            raw = f"{raw[1].upper()}:{raw[2:]}"
        p = Path(raw)
        if p.is_absolute():
            return p
        return self.root / raw

    def load_conf(self) -> dict[str, str]:
        if self._conf_cache is not None:
            return self._conf_cache
        data: dict[str, str] = {}
        if self.config.is_file():
            cur_list_key: str | None = None
            list_items: list[str] = []
            for raw in read_text(self.config).splitlines():
                stripped = raw.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if cur_list_key and re.match(r"^-\s+", stripped):
                    list_items.append(re.sub(r"^-\s+", "", stripped).strip())
                    data[cur_list_key] = " ".join(list_items)
                    continue
                cur_list_key = None
                list_items = []
                m = re.match(r"^([a-zA-Z0-9_-]+):\s*(.*)$", raw)
                if m:
                    k, v = m.group(1), m.group(2).strip()
                    if v == "":
                        cur_list_key = k
                    else:
                        data[k] = v
        self._conf_cache = data
        return data

    def get_conf(self, key: str, default: str = "") -> str:
        return self.load_conf().get(key, default)

    def set_conf(self, key: str, value: str) -> None:
        self.sdd.mkdir(parents=True, exist_ok=True)
        lines = read_text(self.config).splitlines() if self.config.is_file() else ["# sdd-power: настройки проекта"]
        out: list[str] = []
        done = False
        for line in lines:
            if line.startswith(f"{key}:"):
                if not done:
                    out.append(f"{key}: {value}")
                    done = True
                continue
            out.append(line)
        if not done:
            out.append(f"{key}: {value}")
        write_text_atomic(self.config, "\n".join(out) + "\n")
        self._conf_cache = None
        self._git_mode_cache = None

    def snap_key(self) -> str:
        if not self.get_conf("snapshot_date") and self.get_conf("snapshot"):
            return "snapshot"
        return "snapshot_date"

    def trk_lang(self, lang_arg: str = "") -> str:
        if lang_arg:
            return lang_arg
        c = self.get_conf("lang")
        if c:
            return c
        if self.plan.is_file():
            head = "\n".join(read_text(self.plan).splitlines()[:20])
            if re.search(r"^(?:Last updated:|## Stage )", head, re.M):
                return "en"
        if (self.assets_dir / "PLAN.template.md").is_file():
            head = "\n".join(read_text(self.assets_dir / "PLAN.template.md").splitlines()[:10])
            if re.search(r"^Last updated:", head, re.M):
                return "en"
        return "ru"

    def is_archived(self) -> bool:
        return self.get_conf("status").lower() == "archived"

    def stacks(self, stack_arg: str = "") -> list[str]:
        raw = stack_arg or self.get_conf("stack")
        if not raw:
            return []
        parts = [s.strip().lower() for s in re.split(r"[,;\s]+", raw) if s.strip()]
        seen: list[str] = []
        for s in parts:
            if s not in seen:
                seen.append(s)
        return seen

    def archive_worklog_files(self) -> list[Path]:
        if not self.archive.is_dir():
            return []
        return sorted(self.archive.glob("WORKLOG-*.md"), reverse=True)


# ---------------------------------------------------------------------------
# Parsing helpers (PLAN, TIMELINE, WORKLOG, LESSONS, PATTERNS)
# ---------------------------------------------------------------------------


def parse_worklog_entries(text: str) -> list[dict]:
    entries: list[dict] = []
    in_com = False
    in_ph = False
    cur: dict | None = None
    for idx, line in enumerate(text.splitlines(), 1):
        if in_com or "<!--" in line:
            in_com = "-->" not in line
            continue
        if line.startswith("## [") and not is_date_prefix(line[4:]):
            if cur is not None:
                entries.append(cur)
                cur = None
            in_ph = True
            continue
        if in_ph and not line.startswith("## "):
            continue
        in_ph = False
        if line.startswith("## ["):
            if cur is not None:
                entries.append(cur)
            ts = line[4:20].rstrip("]").strip()
            date = ts[:10]
            h_body = re.sub(r"^## \[[^\]]*\]\s*(?:—|–|-)?\s*", "", line)
            hnums: list[str] = []
            for tok in extract_tokens(h_body):
                pos = h_body.find(tok)
                if 0 <= pos <= 3:
                    hnums.append(tok)
            cur = {
                "line": idx,
                "hdr": line,
                "title": line[3:],
                "date": date,
                "ts": ts,
                "lines": 0,
                "bytes": 0,
                "commit_line": "",
                "decisions_line": "",
                "has_commit": False,
                "has_sha_or_tag": False,
                "hnums": hnums,
                "body_lines": [],
            }
            continue
        if cur is not None:
            cur["body_lines"].append(line)
            if line.strip() and not line.startswith("---"):
                cur["lines"] += 1
                cur["bytes"] += len(line.encode("utf-8")) + 1
            if not cur["decisions_line"] and re.search(
                r"\*\*(?:Решения и причины|Decisions and reasons|Решения|Decisions):\*\*", line
            ):
                cur["decisions_line"] = re.sub(
                    r"^(?:-\s*)?\*\*(?:Решения и причины|Decisions and reasons|Решения|Decisions):\*\*\s*",
                    "",
                    line.strip(),
                ).strip()
            if not cur["commit_line"] and ("Коммит" in line or "Commit" in line):
                cur["commit_line"] = line
                cur["has_commit"] = True
                if SHA_RE.search(line) or re.search(
                    r"не коммит|без коммита|с кодом|этим коммитом|в этом коммите|локальн|"
                    r"not committed|with the code|in this commit|no commit|local tracking",
                    line,
                    re.I,
                ):
                    cur["has_sha_or_tag"] = True
    if cur is not None:
        entries.append(cur)
    return entries


def parse_plan(text: str) -> dict:
    lines = text.splitlines()
    stages: dict[str, dict] = {}
    stage_order: list[str] = []
    tasks: list[dict] = []
    known: dict[str, int] = {}
    dup_nums: set[str] = set()
    ptk: dict[str, str] = {}
    plan_upd = ""
    cur: str | None = None
    last_t_idx: int | None = None

    for idx, line in enumerate(lines, 1):
        m = STAGE_ID_RE.match(line)
        if m:
            if cur is not None:
                stages[cur]["end_line"] = idx - 1
            sid = m.group(1)
            cur = sid
            last_t_idx = None
            if sid not in stages:
                stage_order.append(sid)
            title = re.sub(r"^## (?:Этап|Stage) [0-9]+(?:[.-][0-9]+)*[A-Za-z]?\.\s*", "", line)
            title = re.sub(r"\s*(?:—|–|-)\s*(?:закрыт|closed).*$", "", title)
            stages[sid] = {
                "id": sid,
                "head": line,
                "title": title,
                "start_line": idx,
                "end_line": len(lines),
                "hclosed": bool(re.search(r"(?:—|–|-)\s*(?:закрыт|closed)", line)),
                "mclosed": False,
                "dod": "",
                "dod_line": "",
                "sosn": False,
                "ntask": 0,
                "nph": 0,
                "tdone": 0,
                "tdeferred": 0,
                "tblocked": 0,
                "wip_idx": None,
                "todo_idx": None,
            }
            for tk in TICKET_ANY_RE.findall(line):
                ptk.setdefault(tk, sid)
            continue

        if not stage_order and re.match(r"^(?:Последнее обновление|Last updated):", line):
            plan_upd = first_date(line)
            continue

        if line.startswith("## ") or re.match(r"^---+$", line):
            if cur is not None:
                stages[cur]["end_line"] = idx - 1
                cur = None
                last_t_idx = None
            continue

        if cur is None:
            continue

        if re.match(r"^<!--\s*(?:закрыт|closed)", line):
            stages[cur]["mclosed"] = True
            continue
        if re.match(r"^\*\*(?:DoD этапа|Stage DoD):\*\*", line):
            v = re.sub(r"^\*\*(?:DoD этапа|Stage DoD):\*\*\s*", "", line)
            stages[cur]["dod"] = "ph" if is_placeholder(v) else "ok"
            stages[cur]["dod_line"] = line
            continue
        if re.match(r"^(?:\*\*)?(?:Основание|Basis)(?:\*\*)?\s*:", line):
            stages[cur]["sosn"] = True
            continue

        tm = TASK_LINE_RE.match(line)
        if tm:
            st = tm.group(1)
            raw_t = tm.group(2).replace("**", "")
            tnum = ""
            nm = TASK_NUM_RE.match(raw_t)
            if nm:
                tnum = nm.group(1)
                t_clean = raw_t[nm.end() :].strip()
            else:
                tkm = TICKET_NUM_RE.match(raw_t)
                if tkm:
                    tnum = tkm.group(1)
                    t_clean = raw_t[tkm.end() :].strip()
                    ptk.setdefault(tnum, cur)
                else:
                    t_clean = raw_t.strip()
            for tk in TICKET_ANY_RE.findall(line):
                ptk.setdefault(tk, cur)
            is_ph = is_placeholder(t_clean) or t_clean.startswith("<")
            t_rec = {
                "stage": cur,
                "status": st,
                "line": idx,
                "raw": line,
                "num": tnum,
                "title": t_clean,
                "ph": is_ph,
                "osn": bool(re.search(r"(?:Основание|Basis)(?:\*\*)?\s*:", line)),
                "prov": bool(re.search(r"(?:Проверка|Verification)(?:\*\*)?\s*:", line)),
                "sublines": [],
            }
            tasks.append(t_rec)
            t_idx = len(tasks) - 1
            last_t_idx = t_idx
            st_obj = stages[cur]
            st_obj["ntask"] += 1
            if is_ph:
                st_obj["nph"] += 1
            if st == "x":
                st_obj["tdone"] += 1
            elif st == "-":
                st_obj["tdeferred"] += 1
            elif st == "!":
                st_obj["tblocked"] += 1
            elif st == "~":
                if st_obj["wip_idx"] is None:
                    st_obj["wip_idx"] = t_idx
            else:
                if st_obj["todo_idx"] is None:
                    st_obj["todo_idx"] = t_idx
            if tnum:
                if tnum in known:
                    dup_nums.add(tnum)
                known[tnum] = t_idx
            continue

        if last_t_idx is not None:
            if line.strip() and not line.startswith("**"):
                tasks[last_t_idx]["sublines"].append(line)
            if re.match(r"^\s+(?:-\s*)?(?:\*\*)?(?:Основание|Basis)", line):
                tasks[last_t_idx]["osn"] = True
            if re.match(r"^\s+(?:-\s*)?(?:\*\*)?(?:Проверка|Verification)", line):
                tasks[last_t_idx]["prov"] = True

    return {
        "lines": lines,
        "stages": stages,
        "order": stage_order,
        "tasks": tasks,
        "known": known,
        "dup": dup_nums,
        "ptk": ptk,
        "updated": plan_upd,
    }


def parse_timeline(text: str) -> dict:
    tl: dict[str, str] = {}
    order: list[str] = []
    updated = ""
    pos_lines: list[str] = []
    pos_text = ""
    for line in text.splitlines():
        m = re.match(r"^\|\s*([0-9]+(?:[.-][0-9]+)*[A-Za-z]?)\.", line)
        if m:
            cols = line.split("|")
            sid = m.group(1)
            stt = cols[2].strip() if len(cols) > 2 else ""
            tl[sid] = stt
            order.append(sid)
        elif re.match(r"^\*\*(?:Обновлено|Updated):\*\*", line):
            updated = first_date(line)
        elif re.match(r"^\*\*(?:Текущее положение|Следующий шаг|Current position|Next step):\*\*", line):
            pos_lines.append(line)
            if re.match(r"^\*\*(?:Текущее положение|Current position):\*\*", line):
                pos_text = re.sub(r"^\*\*(?:Текущее положение|Current position):\*\*\s*", "", line)
    return {
        "status": tl,
        "order": order,
        "updated": updated,
        "pos_lines": pos_lines,
        "pos_text": pos_text,
    }


def link_header_to_stage(hdr: str, plan: dict) -> str:
    known = plan["known"]
    tasks = plan["tasks"]
    stages = plan["stages"]
    ptk = plan["ptk"]
    for tok in extract_tokens(hdr):
        if tok in known:
            return tasks[known[tok]]["stage"]
        if tok in stages:
            return tok
        p = parent_num(tok)
        if p in stages:
            return p
    for tk in TICKET_ANY_RE.findall(hdr):
        if tk in ptk:
            return ptk[tk]
    for sw in extract_stagewords(hdr):
        if sw in stages:
            return sw
    h_body = re.sub(r"^## \[[^\]]*\]\s*(?:—|–|-)?\s*", "", hdr)
    lm = re.match(r"^([0-9]+(?:[.-][0-9]+)*[A-Za-z]?)(?:[\s.):—–-]+|$)", h_body)
    if lm and lm.group(1) in stages:
        return lm.group(1)
    for sid in plan["order"]:
        t = stages[sid]["title"]
        if len(t.encode("utf-8")) >= 20 and t in hdr:
            return sid
    return ""


def _split_md_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith(r"\|"):
        stripped = stripped[:-1]
    return [c.replace(r"\|", "|").strip() for c in re.split(r"(?<!\\)\|", stripped)]


def parse_decisions(text: str) -> list[dict]:
    rows: list[dict] = []
    hdr_seen = False
    for idx, line in enumerate(text.splitlines(), 1):
        if not line.lstrip().startswith("|"):
            continue
        if re.match(r"^\s*\|[-:| ]+\|?\s*$", line):
            continue
        cols = _split_md_row(line)
        if not hdr_seen:
            hdr_seen = True
            if cols and cols[0].lower() in ("id", "#", "№"):
                continue
        if len(cols) < 5:
            continue
        did = cols[0].strip().strip("`")
        ts = cols[1].strip()
        topic = cols[2].strip()
        decision = cols[3].strip()
        status = cols[4].strip()
        source = cols[5].strip() if len(cols) > 5 else ""
        if did == "D-000" or ts.startswith("<") or decision.startswith("<"):
            continue
        if not DECISION_ID_RE.match(did):
            continue
        st_low = status.lower()
        sup_m = re.search(r"superseded\s+by\s+(D-\d+)", status, re.I)
        is_sup = bool(sup_m) or st_low.startswith(("superseded", "отменен", "отменён", "перекрыт"))
        is_locked = (not is_sup) and ("locked" in st_low or "закреп" in st_low)
        is_active = (not is_sup) and (is_locked or "active" in st_low or "действ" in st_low or not st_low)
        rows.append(
            {
                "line": idx,
                "id": did,
                "ts": ts,
                "topic": topic,
                "decision": decision,
                "status": status,
                "source": source,
                "is_locked": is_locked,
                "is_active": is_active,
                "is_superseded": is_sup,
                "superseded_by": sup_m.group(1) if sup_m else "",
            }
        )
    return rows


def render_decisions_brief(ctx: SddContext, hook_mode: bool = False) -> str:
    if not ctx.decisions.is_file():
        return ""
    rows = parse_decisions(read_text(ctx.decisions))
    active = [r for r in rows if r["is_active"]]
    if not active:
        return ""
    # Chronological desc (newest first), locked decisions prioritized when clipping
    active_sorted = sorted(active, key=lambda r: (r["ts"], r["id"]), reverse=True)
    has_locked = any(r["is_locked"] for r in active_sorted)
    out = ["## Активные решения и инварианты (DECISIONS.md)"]
    if has_locked:
        if hook_mode:
            out.append(
                "LOCKED: не менять и не откатывать без подтверждения владельца + `sdd.py decide --supersedes D-NNN`."
            )
        else:
            out.append(
                "LOCKED-решения утверждены владельцем: НЕ менять и НЕ откатывать в других сессиях/планах "
                "без его явного подтверждения с цитированием D-NNN и `sdd.py decide --supersedes D-NNN`."
            )
    max_chars = 3200 if hook_mode else 12000
    used = sum(len(l) + 1 for l in out)
    shown = 0
    # In hook mode, guarantee locked entries first, then newest active entries, preserving timestamp order among shown
    selected: list[dict] = []
    if hook_mode:
        locked_rows = [r for r in active_sorted if r["is_locked"]]
        other_rows = [r for r in active_sorted if not r["is_locked"]]
        ordered_candidates = locked_rows + other_rows
    else:
        ordered_candidates = active_sorted
    for r in ordered_candidates:
        tag = "[LOCKED]" if r["is_locked"] else "[active]"
        dec_txt = short_words(r["decision"], 38 if hook_mode else 70)
        src_part = f" ({r['source']})" if r["source"] else ""
        line = f"- {tag} **{r['id']}** ({r['ts']}) [{r['topic']}]: {dec_txt}{src_part}"
        if used + len(line) + 1 > max_chars - 90 and selected:
            continue
        selected.append(r)
        used += len(line) + 1
    selected.sort(key=lambda r: (r["ts"], r["id"]), reverse=True)
    for r in selected:
        tag = "[LOCKED]" if r["is_locked"] else "[active]"
        dec_txt = short_words(r["decision"], 38 if hook_mode else 70)
        src_part = f" ({r['source']})" if r["source"] else ""
        out.append(f"- {tag} **{r['id']}** ({r['ts']}) [{r['topic']}]: {dec_txt}{src_part}")
        shown += 1
    if shown < len(active_sorted):
        out.append(f"…показано {shown} из {len(active_sorted)} активных решений — остальные в docs/sdd-power/DECISIONS.md.")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Core checks & commands
# ---------------------------------------------------------------------------


def detect_stack(ctx: SddContext) -> str:
    root = ctx.root
    found: list[str] = []

    def add(s: str) -> None:
        if s not in found:
            found.append(s)

    # Check manage.py up to depth 2
    for p in [root / "manage.py", *root.glob("*/manage.py"), *root.glob("*/*/manage.py")]:
        if p.is_file() and "node_modules" not in p.parts and ".venv" not in p.parts:
            add("django")
            break
    # Chrome extension manifest
    for mp in (root / "manifest.json", root / "src" / "manifest.json", root / "public" / "manifest.json", root / "extension" / "manifest.json"):
        if mp.is_file() and '"manifest_version"' in read_text(mp):
            add("chrome-mv3")
            break
    if (root / "composer.json").is_file():
        add("php")
    # Node / TS (root or monorepo apps/packages)
    if (root / "package.json").is_file() or any(p.is_file() for p in root.glob("apps/*/package.json")) or any(p.is_file() for p in root.glob("packages/*/package.json")):
        add("node")
    if (
        (root / "pyproject.toml").is_file()
        or (root / "requirements.txt").is_file()
        or any(p.is_file() for p in root.glob("backend/pyproject.toml"))
        or any(p.is_file() for p in root.glob("backend/requirements.txt"))
    ):
        if "django" not in found:
            add("python")
    if (root / "go.mod").is_file():
        add("go")
    if (root / "Cargo.toml").is_file():
        add("rust")
    return ", ".join(found)


def find_legacy(ctx: SddContext, fname: str) -> tuple[str, Path] | None:
    stem = fname[:-3] if fname.endswith(".md") else fname
    for d in (ctx.root, ctx.root / "docs", ctx.root / ".sdd", ctx.root / "sdd-power"):
        cand = d / fname
        if not cand.is_file() or cand.resolve() == (ctx.sdd / fname).resolve():
            continue
        first_nonempty = ""
        for line in read_text(cand).splitlines():
            if line.strip():
                first_nonempty = line
                break
        if first_nonempty.startswith(f"# {stem} "):
            return ("ok", cand)
        return ("foreign", cand)
    return None


def anchor_block(lang: str) -> str:
    if lang == "en":
        return f"""{ANCHOR_OPEN}
## Development tracking (sdd-power)

Project state lives in `docs/sdd-power/`: PLAN · DECISIONS (active/locked invariants) · WORKLOG · TIMELINE · LESSONS · PATTERNS · stages/.
Start a session with `sdd.py brief` (if the SessionStart hook is active, it is already in context; do NOT re-read `docs/sdd-power/*` via `read_file` when `brief` already provided the section).

- Truth lives on disk in `docs/sdd-power/` (never only in chat or session artifacts).
- Lock owner-approved architectural/UX choices via `sdd.py decide --lock`; never change/revert a `locked` decision without explicit owner confirmation and `--supersedes D-NNN`.
- Batch step closeout in one turn: `sdd.py log --done ... --position ...` (runs built-in auto-validation — no separate `validate` turn needed) + `git commit`. Close stages via `sdd.py close <ID> <slug>`.
- Complex task plans (>40 lines) go to `docs/sdd-power/plans/<number>.md`; read only the active section.
{ANCHOR_CLOSE}"""
    return f"""{ANCHOR_OPEN}
## Трекинг разработки (sdd-power)

Состояние проекта — в `docs/sdd-power/`: PLAN · DECISIONS (активные/закреплённые решения) · WORKLOG · TIMELINE · LESSONS · PATTERNS · stages/.
Начинай сессию со сводки `sdd.py brief` (если активен хук SessionStart, она уже в контексте; НЕ перечитывай `docs/sdd-power/*` через `read_file`, если данные уже есть в `brief`).

- Истина только на диске в `docs/sdd-power/` (не только в чате или артефактах сессии).
- Утверждённые владельцем решения фиксируй через `sdd.py decide --lock`; не меняй и не откатывай `locked`-решение без подтверждения владельца и `--supersedes D-NNN`.
- Закрывай шаг батчем за один ход: `sdd.py log --done ... --position ...` (уже со встроенной авто-валидацией — отдельный ход `validate` не нужен) + `git commit`. Этапы закрывай через `sdd.py close <ID> <slug>`.
- Детальный план сложной задачи (>40 строк) — в `docs/sdd-power/plans/<номер>.md`; читай только нужный раздел.
{ANCHOR_CLOSE}"""


def put_anchor(ctx: SddContext, path: Path, lang: str) -> str:
    blk = anchor_block(lang)
    if path.is_file():
        old = read_text(path)
        if ANCHOR_OPEN in old and ANCHOR_CLOSE in old:
            new = re.sub(
                re.escape(ANCHOR_OPEN) + r"[\s\S]*?" + re.escape(ANCHOR_CLOSE),
                lambda _: blk,
                old,
                count=1,
            )
            if new == old:
                return f"  якорь актуален: {ctx.rel(path)}"
            write_text_atomic(path, new)
            return f"  якорь обновлён: {ctx.rel(path)}"
        sep = "\n\n" if old and not old.endswith("\n\n") else ("\n" if old and not old.endswith("\n") else "")
        write_text_atomic(path, old + sep + blk + "\n")
        return f"  якорь добавлен: {ctx.rel(path)}"
    write_text_atomic(path, blk + "\n")
    return f"  якорь добавлен: {ctx.rel(path)}"


def worktree_report(ctx: SddContext) -> list[str]:
    mode = ctx.git_mode()
    if mode in ("local-only", "none"):
        return []
    gdir = ctx.git_dir()
    gcdir = ctx.git_common_dir()
    git_f = ctx.root / ".git"
    is_wt = bool(
        (git_f.is_file() and "/worktrees/" in read_text(git_f))
        or (gdir and gcdir and gdir != gcdir)
    )
    if not is_wt and mode != "team-github":
        return []
    cur = (ctx.run_git("branch", "--show-current") or "").strip()
    def_b = (ctx.run_git("rev-parse", "--abbrev-ref", "origin/HEAD") or "").strip()
    if def_b.startswith("origin/"):
        def_b = def_b[7:]
    if def_b in ("", "HEAD"):
        def_b = ""
        for b in ("main", "master"):
            if ctx.run_git("show-ref", "-q", "--verify", f"refs/heads/{b}") is not None:
                def_b = b
                break
    if not def_b or not cur or cur == def_b:
        return []
    sdd_prefix = ctx.sdd_rel_in_git()
    sdd_dir = sdd_prefix.rstrip("/")
    plan_in_git = f"{sdd_prefix}PLAN.md"
    gtop = ctx.git_toplevel() or ctx.root
    if is_wt and ctx.run_git_at(gtop, "cat-file", "-e", f"{def_b}:{plan_in_git}") is None:
        return [
            f"Трекинг живёт только в worktree (ветка {cur}): в {def_b} его нет — "
            f"сессии из {def_b} и других worktree его не видят. Влей ветку или перенеси {sdd_dir} и якорь в {def_b}."
        ]
    out = ctx.run_git_at(gtop, "log", "--oneline", f"{def_b}..HEAD", "--", sdd_dir) or ""
    n = len([l for l in out.splitlines() if l.strip()])
    if mode == "team-github":
        hot_names = ("WORKLOG.md", "DECISIONS.md", "TIMELINE.md")
        br_changed = {
            Path(f.strip()).name
            for f in (ctx.run_git_at(gtop, "diff", "--name-only", f"{def_b}...HEAD", "--", sdd_dir) or "").splitlines()
            if f.strip()
        }
        base_changed = {
            Path(f.strip()).name
            for f in (ctx.run_git_at(gtop, "diff", "--name-only", f"HEAD...{def_b}", "--", sdd_dir) or "").splitlines()
            if f.strip()
        }
        both_hot = [fn for fn in hot_names if fn in br_changed and fn in base_changed]
        if both_hot:
            return [
                f"Риск merge-конфликта (team-github, ветка {cur} vs {def_b}): "
                f"файлы {', '.join(both_hot)} изменены в обеих ветках — синхронизируй до PR/merge."
            ]
        br_hot = [fn for fn in hot_names if fn in br_changed]
        if n > 0 and br_hot:
            return [
                f"Ветка {cur} (team-github) опережает {def_b} на {n} комм. в {sdd_dir}: "
                f"затронуты {', '.join(br_hot)} — проверь риск merge-конфликтов перед PR/merge."
            ]
        return []
    if n > 0:
        return [f"Трекинг в worktree (ветка {cur}) опережает {def_b} на {n} коммит(ов) — влей, иначе другие сессии работают по устаревшему плану."]
    return []


def infra_report(ctx: SddContext) -> tuple[bool, list[str]]:
    if ctx.is_archived():
        return True, ["Статус проекта: archived (архивный трекинг)"]
    ok = True
    lines: list[str] = []
    missing = [f for f in TRACK_FILES if not (ctx.sdd / f).is_file()]
    if not ctx.stages.is_dir():
        missing.append("stages/")
    if missing:
        ok = False
        lines.append(f"Инфраструктура: НЕПОЛНАЯ — нет: {' '.join(missing)} → sdd.py setup")
    if not ctx.patterns.is_file():
        lines.append("Нет PATTERNS.md (база проверенных решений) → sdd.py setup")

    has_anchor = False
    for af in ("AGENTS.md", "GEMINI.md", "CLAUDE.md"):
        p = ctx.root / af
        if p.is_file() and ANCHOR_OPEN in read_text(p):
            has_anchor = True
    if not has_anchor:
        ok = False
        lines.append("Якорь в AGENTS.md (или GEMINI.md/CLAUDE.md): ПОТЕРЯН — проект перестанет подхватываться → sdd.py setup")
    elif (ctx.root / "AGENTS.md").is_file() and ANCHOR_OPEN not in read_text(ctx.root / "AGENTS.md"):
        lines.append("Якорь в AGENTS.md: отсутствует → sdd.py setup")

    for f in TRACK_FILES:
        leg = find_legacy(ctx, f)
        if leg and leg[0] == "ok":
            lines.append(f"Трекинг вне docs/sdd-power: {ctx.rel(leg[1])} → sdd.py setup перенесёт")

    lines.extend(worktree_report(ctx))

    # Warn if vendored Claude scripts in .claude/sdd-power/scripts/ are stale or redundant
    vendored_dir = ctx.root / ".claude" / "sdd-power" / "scripts"
    vendored = vendored_dir / "sdd.py"
    vendored_sh = vendored_dir / "sdd.sh"
    ag_plugin = _antigravity_plugin_dir()
    cl_global = _claude_home() / "skills" / "sdd-power"
    cl_global_hooks = _claude_global_hooks_installed()
    if vendored_sh.is_file() and not vendored.is_file():
        lines.append(
            "Вендорные скрипты в .claude/sdd-power/scripts/ устарели (до v5, нет sdd.py) → "
            + ("`sdd.py hooks cleanup-project`" if cl_global_hooks else "`sdd.py hooks install --ide claude && sdd.py hooks cleanup-project`")
        )
    elif vendored_dir.is_dir() and (cl_global_hooks or (ag_plugin / "plugin.json").is_file() or (cl_global / "SKILL.md").is_file()):
        lines.append(
            "Подсказка: в проекте есть вендорная копия .claude/sdd-power/scripts/, но установлен глобальный "
            "скилл/хук sdd-power → убери дубль через `sdd.py hooks cleanup-project`."
        )

    # Warn if workspace-local .agents/ overrides global Antigravity sdd-power plugin
    local_skill = ctx.root / ".agents" / "skills" / "sdd-power" / "SKILL.md"
    if ag_plugin.is_dir() and local_skill.is_file():
        lines.append(
            "Конфликт скилла: .agents/skills/sdd-power/ перекрывает глобальный плагин sdd-power — "
            "удали локальную копию, чтобы сессии не работали по устаревшей версии."
        )
    local_hooks = ctx.root / ".agents" / "hooks.json"
    if (ag_plugin / "hooks.json").is_file() and local_hooks.is_file():
        lh_txt = read_text(local_hooks)
        if re.search(r'"sdd-power[^"]*"', lh_txt):
            lines.append(
                "Дубль хуков: .agents/hooks.json содержит sdd-power и запускает SessionStart/Stop повторно "
                "поверх глобального плагина — удали секцию sdd-power из .agents/hooks.json."
            )

    if (ctx.root / ".git").exists() and not ctx.is_git():
        lines.append("git: в проекте есть .git, но git не отвечает — проверки коммитов и SHA в этой сводке НЕ выполнены")

    if ok:
        lines.append("Инфраструктура: на месте")
    return ok, lines


def docs_drift(ctx: SddContext) -> list[str]:
    if ctx.is_archived():
        return []
    if not ctx.lock.is_file() or ctx.lock.stat().st_size == 0:
        if ctx.get_conf("mode") == "tickets":
            return []
        return ['Снимок документации: не зафиксирован → sdd.py snapshot --docs "<файлы доки>"']
    changed = 0
    missing = 0
    out: list[str] = []
    total = 0
    for raw in read_text(ctx.lock).splitlines():
        if "\t" not in raw:
            continue
        h, p = raw.split("\t", 1)
        p = p.strip()
        if not p:
            continue
        total += 1
        ap = ctx.doc_abs(p)
        if not ap.is_file():
            out.append(f"Документация: файл пропал — {p}")
            missing += 1
        elif sha256_file(ap) != h.strip():
            out.append(f"Документация ИЗМЕНИЛАСЬ с момента снимка: {p}")
            changed += 1
    if changed == 0 and missing == 0:
        return [f"Документация: совпадает со снимком ({total} файл(ов))"]
    out.append("→ сравни изменившиеся разделы с планом, обнови задачи, запиши ре-синхронизацию в WORKLOG, затем sdd.py snapshot")
    return out


def commits_report(ctx: SddContext) -> list[str]:
    mode = ctx.git_mode()
    if ctx.is_archived() or mode == "none" or not ctx.is_git():
        return []
    head = (ctx.run_git("rev-parse", "HEAD") or "").strip()
    if not head:
        return []
    seen_path = ctx.seen_file_path()
    if not seen_path:
        return []

    # Silent migration: read from new <git-dir>/sdd-power/seen-*, fallback to legacy docs/sdd-power/.seen-commit
    seen = ""
    if seen_path.is_file():
        seen = read_text(seen_path).strip()
    elif ctx.seen_file.is_file():
        seen = read_text(ctx.seen_file).strip()

    def set_seen(sha_val: str) -> None:
        # Strictly inside <git-dir>/sdd-power/ — NEVER modifies working tree!
        write_text_atomic(seen_path, sha_val + "\n")

    if not seen:
        set_seen(head)
        return [f"Закладка коммитов: поставлена на {head[:7]} — следующие коммиты без записи WORKLOG сводка покажет"]
    if seen == head:
        if not seen_path.is_file():
            set_seen(head)
        return []
    if (
        ctx.run_git("cat-file", "-e", f"{seen}^{{commit}}") is None
        or ctx.run_git("merge-base", "--is-ancestor", seen, "HEAD") is None
    ):
        set_seen(head)
        return [
            f"Закладка коммитов {seen[:7]} не является предком HEAD (rebase/reset/amend/смена ветки) — переставлена на {head[:7]}. "
            "Коммиты между ними сводка не проверила: сверь код с WORKLOG вручную."
        ]

    # Collect SHAs and entries from WORKLOG + archived worklogs
    wl_main_txt = read_text(ctx.worklog)
    wl_blobs = [wl_main_txt] + [read_text(p) for p in ctx.archive_worklog_files()]
    all_shas = set(m[:7] for blob in wl_blobs for m in SHA_RE.findall(blob))

    local_entries_ts: list[str] = []
    local_head_refs: set[str] = set()
    if mode == "local-only":
        for e in parse_worklog_entries(wl_main_txt):
            if is_date_prefix(e["ts"]) and not re.search(r"трекинг развёрнут|tracking initialized", e["title"], re.I):
                local_entries_ts.append(e["ts"])
                m_hl = re.search(r"(?:локальный трекинг|local tracking)\s*\(\s*HEAD\s+([0-9a-f]{7,40})\s*\)", e.get("commit_line", ""), re.I)
                if m_hl:
                    local_head_refs.add(m_hl.group(1)[:7].lower())

    gtop = ctx.git_toplevel() or ctx.root
    rel_root = ctx.rel_root_in_git()
    sdd_prefix = ctx.sdd_rel_in_git()
    wl_rel = sdd_prefix + "WORKLOG.md"
    scope_args = ("--", rel_root) if rel_root else ()

    skips_raw = ctx.run_git_at(gtop, "log", "--fixed-strings", "--grep=[skip-sdd]", "--format=%H", f"{seen}..HEAD", *scope_args) or ""
    skips = set(skips_raw.splitlines())

    log_raw = (
        ctx.run_git_at(
            gtop,
            "log",
            "--reverse",
            "--no-merges",
            "--name-only",
            "--date=format:%Y-%m-%d %H:%M",
            "--format=@@%H\t%P\t%cd\t%s",
            f"{seen}..HEAD",
            *scope_args,
        )
        or ""
    )
    seen_ts = (ctx.run_git_at(gtop, "log", "-1", "--date=format:%Y-%m-%d %H:%M", "--format=%cd", seen) or "").strip()

    untracked: list[tuple[str, str]] = []
    last_acc = ""
    bad = False
    prev_c_ts = seen_ts

    def flush(ch: str, parents: str, c_ts: str, subj: str, files: list[str]) -> None:
        nonlocal last_acc, bad, prev_c_ts
        if not ch:
            return
        wl_hit = wl_rel in files
        sdd_only = bool(files) and all(f.startswith(sdd_prefix) for f in files)
        local_ok = False
        if mode == "local-only":
            p_shas = [p[:7].lower() for p in parents.split() if len(p) >= 7]
            if any(ps in local_head_refs for ps in p_shas):
                local_ok = True
            elif local_entries_ts:
                # Fresh WORKLOG entry written between previous commit and this commit (+30m slack handled by ts >= prev_c_ts)
                if any(ets >= (prev_c_ts or c_ts) for ets in local_entries_ts):
                    local_ok = True
        acc = (ch[:7] in all_shas) or (ch in skips) or wl_hit or sdd_only or local_ok
        prev_c_ts = c_ts or prev_c_ts
        if acc and not bad:
            last_acc = ch
        elif not acc:
            bad = True
            untracked.append((ch[:7], subj))

    cur_h = ""
    cur_p = ""
    cur_ts = ""
    cur_s = ""
    cur_f: list[str] = []
    for line in log_raw.splitlines():
        if line.startswith("@@"):
            flush(cur_h, cur_p, cur_ts, cur_s, cur_f)
            parts = line[2:].split("\t", 3)
            cur_h = parts[0] if len(parts) > 0 else ""
            cur_p = parts[1] if len(parts) > 1 else ""
            cur_ts = parts[2] if len(parts) > 2 else ""
            cur_s = parts[3] if len(parts) > 3 else ""
            cur_f = []
        elif line.strip():
            cur_f.append(line.strip())
    flush(cur_h, cur_p, cur_ts, cur_s, cur_f)

    if not untracked:
        set_seen(head)
        return []
    if last_acc:
        set_seen(last_acc)
    shown = "; ".join(f"{h} {s}" for h, s in untracked[:5])
    more = "; …" if len(untracked) > 5 else ""
    return [
        f"Коммиты без записи WORKLOG (работа мимо трекинга): {len(untracked)} — {shown}{more}",
        "→ сверь код с планом, запиши в WORKLOG, что вошло в эти коммиты, с их SHA; до этого их сводка показывает каждый раз",
    ]


def run_validate(ctx: SddContext) -> tuple[int, int, list[str], list[str]]:
    """Return (n_err, n_warn, messages, hints)."""
    if ctx.is_archived():
        return 0, 0, [], ["Трекинг в архиве (status: archived) — проверки отключены."]

    for f in TRACK_FILES:
        if not (ctx.sdd / f).is_file():
            return 1, 0, [f"ОШИБКА: нет файла docs/sdd-power/{f} — запусти sdd.py setup"], []

    msgs: list[str] = []
    hints: list[str] = []

    plan_txt = read_text(ctx.plan)
    tl_txt = read_text(ctx.timeline)
    wl_txt = read_text(ctx.worklog)
    ls_txt = read_text(ctx.lessons)
    pt_txt = read_text(ctx.patterns) if ctx.patterns.is_file() else ""

    plan = parse_plan(plan_txt)
    tl = parse_timeline(tl_txt)
    entries = parse_worklog_entries(wl_txt)

    # Collect seen tokens from active WORKLOG + archived WORKLOGs
    seen_tokens: set[str] = set()
    seen_tickets: set[str] = set()
    for blob in [wl_txt] + [read_text(p) for p in ctx.archive_worklog_files()]:
        for tok in extract_tokens(blob):
            seen_tokens.add(tok)
        for tk in TICKET_ANY_RE.findall(blob):
            seen_tickets.add(tk)

    stage_files = [p.name for p in ctx.stages.glob("*.md")] if ctx.stages.is_dir() else []

    def find_stage_file(sid: str) -> str:
        pref = f"{sid}-"
        for fn in sorted(stage_files):
            if fn.startswith(pref):
                return fn
        return ""

    def has_stage_file(sid: str) -> bool:
        return bool(find_stage_file(sid))

    gmode = ctx.git_mode()
    is_git_repo = gmode != "none" and ctx.is_git()
    has_commits = bool(is_git_repo and ctx.run_git("rev-parse", "HEAD"))
    git_tags: set[str] = set()
    if has_commits and gmode == "tracked":
        tags_raw = ctx.run_git("tag", "-l", "stage/*") or ""
        git_tags = {t.strip()[6:] for t in tags_raw.splitlines() if t.strip().startswith("stage/")}

    real_tasks = sum(1 for t in plan["tasks"] if not t["ph"])
    closed_all = bool(plan["order"]) and all(
        plan["stages"][sid]["hclosed"] or plan["stages"][sid]["mclosed"] for sid in plan["order"]
    )
    if not plan["tasks"] and not closed_all:
        msgs.append("ПРЕДУПРЕЖДЕНИЕ: в PLAN.md нет ни одной задачи — план ещё не заполнен.")
    elif plan["tasks"] and real_tasks == 0 and not closed_all:
        msgs.append("ПРЕДУПРЕЖДЕНИЕ: PLAN.md остался шаблоном (все задачи — заглушки) — заполни план по документации.")

    # Stages
    nwork = 0
    wlist: list[str] = []
    for sid in plan["order"]:
        so = plan["stages"][sid]
        st = tl["status"].get(sid, "")
        strict = st in (ACTIVE_TL_STATUSES | CLOSED_TL_STATUSES)
        is_closed = so["hclosed"] or so["mclosed"] or (st in CLOSED_TL_STATUSES and has_stage_file(sid))
        is_tmpl = so["ntask"] > 0 and so["nph"] == so["ntask"]

        if sid not in tl["status"]:
            msgs.append(f"ОШИБКА: этап {sid} есть в PLAN.md, но нет строки в TIMELINE.md — положение дел врёт.")
        if not is_closed and not (is_tmpl and not strict) and (not so["dod"] or so["dod"] == "ph"):
            lvl = "ОШИБКА: " if strict else "ПРЕДУПРЕЖДЕНИЕ: "
            tail = "" if strict else " (этап ещё не в работе — детализируй при подходе)"
            msgs.append(f"{lvl}этап {sid} без DoD — нечем закрывать{tail}.")
        if is_tmpl and strict:
            msgs.append(f"ОШИБКА: этап {sid} «{st}», а его задачи — заглушки шаблона.")
        if st in CLOSED_TL_STATUSES and not has_stage_file(sid):
            msgs.append(f"ОШИБКА: этап {sid} помечен «завершён», но саммари stages/{sid}-<имя>.md нет.")
        if (so["hclosed"] or so["mclosed"]) and st and st not in (CLOSED_TL_STATUSES | CANCELLED_TL_STATUSES):
            msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: этап {sid} закрыт в PLAN.md, а в TIMELINE.md — «{st}».")
        if st and st not in ALL_TL_STATUSES:
            msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: этап {sid}: статус «{st}» вне набора TIMELINE.")
        effective_done = so["tdone"] + so["tdeferred"]
        if not is_closed and not is_tmpl and so["ntask"] > 0 and so["tdone"] > 0 and effective_done == so["ntask"]:
            cnt_s = f"{so['tdone']}/{so['ntask']}" if so["tdeferred"] > 0 else f"{so['ntask']}"
            msgs.append(
                f"ПРЕДУПРЕЖДЕНИЕ: этап {sid}: все задачи [x] ({cnt_s}), а этап не закрыт — "
                "выполни закрытие (sdd.py close), иначе PLAN.md растёт, а этап висит «в работе»."
            )
        if st in ACTIVE_TL_STATUSES:
            nwork += 1
            wlist.append(sid)
        # Missing git tag on closed stage (ONLY in git_mode == tracked AND when summary is already committed in HEAD)
        sf_name = find_stage_file(sid)
        if (
            gmode == "tracked"
            and has_commits
            and is_closed
            and st in CLOSED_TL_STATUSES
            and sf_name
            and sid not in git_tags
            and not os.environ.get("SDD_SKIP_TAG_CHECK")
            and ctx.git_toplevel() == ctx.root
        ):
            sf_rel = f"docs/sdd-power/stages/{sf_name}"
            in_head = bool((ctx.run_git("ls-tree", "HEAD", "--", sf_rel) or "").strip())
            is_dirty = bool((ctx.run_git("status", "--porcelain", "--", sf_rel) or "").strip())
            if in_head and not is_dirty:
                msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: этап {sid} закрыт, но git-тега `stage/{sid}` нет → `sdd.py tag {sid}`.")
            else:
                hints.append(
                    f"Подсказка: этап {sid} закрыт локально — закоммить docs/sdd-power/ и выполни `sdd.py tag {sid}`."
                )

    if nwork > 3:
        msgs.append(
            f"ПРЕДУПРЕЖДЕНИЕ: этапов «в работе» в TIMELINE.md: {nwork} ({', '.join(wlist)}) — "
            "закрой готовые, ждущие только срока задачи перенеси в «Наблюдения», отложенные пометь «отложен»."
        )
    for sid in tl["order"]:
        if sid not in plan["stages"]:
            msgs.append(f"ОШИБКА: этап {sid} есть в TIMELINE.md, но нет в PLAN.md — работа вне плана или потерянный этап: заведи его в PLAN.")

    # Tasks
    inprog = 0
    aosn: dict[str, int] = {}
    aprov: dict[str, int] = {}
    for t in plan["tasks"]:
        if t["ph"]:
            continue
        sid = t["stage"]
        st = tl["status"].get(sid, "")
        strict = st in (ACTIVE_TL_STATUSES | CLOSED_TL_STATUSES)
        lbl = f"задача «{short_words(t['title'], 6)}» (PLAN.md:{t['line']})"
        if t["status"] not in (" ", "~", "x", "!", "-"):
            msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: {lbl}: статус «{t['status']}» вне набора [ ] [~] [x] [!] [-].")
        if not t["num"]:
            msgs.append(f"ОШИБКА: {lbl} без номера вида <этап>.<N> (или тикета в --mode tickets) — по номеру её сверяют с WORKLOG.")
        elif t["status"] == "x" and t["num"] not in seen_tokens and t["num"] not in seen_tickets:
            msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: задача {t['num']} закрыта [x], но её номер не встречается в WORKLOG.md — за галочкой не видно работы.")
        if t["status"] != "-":
            if not strict:
                if not t["osn"] and not plan["stages"][sid]["sosn"]:
                    aosn[sid] = aosn.get(sid, 0) + 1
                if not t["prov"]:
                    aprov[sid] = aprov.get(sid, 0) + 1
            else:
                if not t["osn"] and not plan["stages"][sid]["sosn"]:
                    msgs.append(f"ОШИБКА: {lbl}: нет «Основание» — задача не привязана к документации или запросу.")
                if not t["prov"]:
                    msgs.append(f"ОШИБКА: {lbl}: нет «Проверка» — нечем подтвердить закрытие.")
        if t["status"] == "~":
            inprog += 1

    for sid in plan["order"]:
        ao = aosn.get(sid, 0)
        ap = aprov.get(sid, 0)
        if not ao and not ap:
            continue
        parts = []
        if ap:
            parts.append(f"у {ap} задач нет «Проверка»")
        if ao:
            parts.append(f"у {ao} задач нет «Основание»" if not ap else f"у {ao} нет «Основание»")
        st_lbl = tl["status"].get(sid) or "не начат"
        msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: этап {sid} ({st_lbl}): {', '.join(parts)} — детализируй, когда этап возьмёшь в работу.")

    for dn in sorted(plan["dup"]):
        msgs.append(f"ОШИБКА: номер задачи {dn} повторяется в PLAN.md — ссылки WORKLOG и LESSONS станут двусмысленными.")
    if inprog > 3:
        msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: задач в [~]: {inprog} — больше трёх «в работе» значит, что что-то брошено (или пометь отложенные как [-]).")

    # TIMELINE current position length guard
    if len(tl["pos_text"]) > 600:
        msgs.append(
            f"ПРЕДУПРЕЖДЕНИЕ: TIMELINE.md «Текущее положение» — {len(tl['pos_text'])} символов при норме ≤ 600: "
            "оставляй только актуальное состояние, историю не копируй («Ранее: ...» уходит в stages/)."
        )

    # WORKLOG checks
    since = ctx.get_conf("strict_since")
    newest = ""
    prevts = ""
    ninv = 0
    nun = 0
    ops_unlinked = 0
    lastlinked = ""
    entry_links: list[str] = []
    for e in entries:
        lnk = link_header_to_stage(e["hdr"], plan) if is_date_prefix(e["ts"]) else ""
        entry_links.append(lnk)
        if lnk and e["ts"] > lastlinked:
            lastlinked = e["ts"]

    for e, lnk in zip(entries, entry_links):
        h = e["title"]
        if is_date_prefix(e["ts"]):
            if e["ts"] > newest:
                newest = e["ts"]
            if not since or e["date"] >= since:
                if prevts and e["ts"] > prevts:
                    ninv += 1
                prevts = e["ts"]
                if not lnk and e["ts"] > lastlinked:
                    if OPS_TAG_RE.search(h):
                        ops_unlinked += 1
                    elif not re.search(
                        r"синхрониз|трекинг|sdd-power|миграци|skip-sdd|служебн|sync|tracking|migration|housekeeping",
                        h,
                        re.I,
                    ):
                        nun += 1
                        if nun <= 5:
                            msgs.append(
                                f"ПРЕДУПРЕЖДЕНИЕ: запись WORKLOG «{short_words(h, 8)}» не связана ни с одним этапом PLAN.md "
                                "(нет номера задачи, этапа или тикета из заголовка этапа) — работа вне плана: заведи этап с "
                                "«Основание: запрос пользователя от <дата>» и укажи его номер или тикет в заголовке записи."
                            )
        if since and e["date"] and e["date"] < since:
            continue
        if e["lines"] > 22:
            msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: запись WORKLOG «{short_words(h, 7)}» — {e['lines']} строк при бюджете ~20.")
        if not since or e["date"] < since:
            continue
        # Fixed threshold > 4608 bytes (4.5 KiB) so printed KB is strictly >= 5 (no absurd "4 КБ при бюджете ~4 КБ")
        if e["bytes"] > 4608:
            kb = int(e["bytes"] / 1024 + 0.5)
            msgs.append(
                f"ПРЕДУПРЕЖДЕНИЕ: запись WORKLOG «{short_words(h, 7)}» — {kb} КБ при бюджете ~4 КБ: "
                "в «Решения» только неочевидное из кода."
            )
        if is_git_repo and (not e["has_commit"] or not e["has_sha_or_tag"]):
            msgs.append(
                f"ПРЕДУПРЕЖДЕНИЕ: запись WORKLOG «{short_words(h, 7)}» — нет SHA в «Коммит» (или «записывается с кодом» / «не коммитилось»)."
            )
        for n in e["hnums"]:
            p = parent_num(n)
            if n in plan["known"] or n in plan["stages"]:
                continue
            if p in plan["stages"] and (
                plan["stages"][p]["hclosed"]
                or plan["stages"][p]["mclosed"]
                or tl["status"].get(p, "") in CLOSED_TL_STATUSES
            ):
                continue
            msgs.append(
                f"ПРЕДУПРЕЖДЕНИЕ: запись WORKLOG «{short_words(h, 7)}» ссылается на {n}, которого нет в PLAN.md — работа вне плана? Заведи задачу."
            )

    if nun > 5:
        msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: и ещё записей WORKLOG вне плана: {nun - 5}.")
    if ops_unlinked > 5:
        hints.append(
            f"Подсказка: накопилось {ops_unlinked} операционных записей [ops]/[audit] без привязки к плану — "
            "при регулярном потоке заведи период-этап (`sdd.py setup --mode tickets`)."
        )
    if ninv > 0:
        msgs.append(
            f"ПРЕДУПРЕЖДЕНИЕ: в WORKLOG.md {ninv} раз(а) более новая запись стоит ниже более старой — "
            "новые пишутся сверху; используй sdd.py log."
        )

    nd = newest[:10]
    if nd and plan["updated"] and plan["updated"] < nd:
        msgs.append(
            f"ПРЕДУПРЕЖДЕНИЕ: PLAN.md «Последнее обновление» {plan['updated']}, а в WORKLOG есть запись от {nd} — отметь задачи и обнови дату в шапке."
        )
    if nd and tl["order"] and real_tasks > 0:
        if not tl["updated"]:
            msgs.append("ПРЕДУПРЕЖДЕНИЕ: в TIMELINE.md нет строки «**Обновлено:** <дата>» над «Текущее положение» — без неё устаревшее положение не видно.")
        elif tl["updated"] < nd:
            msgs.append(
                f"ПРЕДУПРЕЖДЕНИЕ: TIMELINE.md обновлён {tl['updated']}, а в WORKLOG есть запись от {nd} — обнови статусы этапов и «Текущее положение»."
            )

    # Stale 'не коммитилось' check (only when strict_since is configured, ignoring initial setup entry and local-only/none modes)
    if has_commits and since and gmode in ("tracked", "team-github"):
        last_commit_ts = (ctx.run_git("log", "-1", "--format=%cd", "--date=format:%Y-%m-%d %H:%M") or "").strip()
        if last_commit_ts:
            stale_uncom: list[str] = []
            for e in entries:
                if e["date"] < since or not e["ts"] or e["ts"] >= last_commit_ts:
                    continue
                if re.search(r"трекинг развёрнут|tracking initialized", e["title"], re.I):
                    continue
                cl = e["commit_line"]
                if re.search(r"не коммит|not committed", cl, re.I) and not re.search(
                    r"не коммитилось:|not committed:|сервер|server|вне git|outside git|без git|no git|gitignore|remote|локальн|local tracking",
                    cl,
                    re.I,
                ):
                    stale_uncom.append(e["title"])
            if stale_uncom:
                shown = "; ".join(stale_uncom[:3]) + ("; …" if len(stale_uncom) > 3 else "")
                msgs.append(
                    f"ПРЕДУПРЕЖДЕНИЕ: записей WORKLOG с «не коммитилось», после которых был коммит (последний — {last_commit_ts}): "
                    f"{len(stale_uncom)} — {shown}. Впиши SHA коммита, куда ушла работа; работа правда вне git — поясни: «не коммитилось: <почему>»."
                )

    # LESSONS checks (budget + evidence + mega-rule + broken rule)
    lbytes = len(ls_txt.encode("utf-8"))
    lrules = 0
    lastr = 0
    ltext: dict[int, str] = {}
    lline: dict[int, int] = {}
    lev: dict[int, bool] = {}
    for idx, line in enumerate(ls_txt.splitlines(), 1):
        m = re.search(r"\*\*(?:Правило|Rule):\*\*\s*(.*)$", line)
        if m:
            r = m.group(1).strip()
            if r.startswith("<"):
                lastr = 0
                continue
            lrules += 1
            lastr = lrules
            ltext[lrules] = r
            lline[lrules] = idx
            lev[lrules] = bool(
                re.search(r"\*\*(?:Причин[аы]|Основание|Reason|Basis)[^*]*:\*\*|WORKLOG|Расхожден|iscrepanc", line)
            )
            if len(r) < 15 or (r.count("`") % 2 == 1):
                msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: LESSONS.md:{idx} — правило выглядит оборванным или сломанным («{short_words(r, 6)}»).")
            elif len(r) > 650:
                msgs.append(
                    f"ПРЕДУПРЕЖДЕНИЕ: LESSONS.md:{idx} «{short_words(r, 6)}» — {len(r)} символов в одном правиле "
                    "(норма ≤ 650): не склеивай разные правила в один мега-пункт, консолидируй или подними общие в библиотеку (`promote`)."
                )
            continue
        if lastr and line.startswith("## "):
            lastr = 0
        elif lastr and re.search(r"\*\*(?:Причин[аы]|Основание|Reason|Basis)[^*]*:\*\*", line):
            lev[lastr] = True

    if lrules > 20:
        msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: в LESSONS.md правил {lrules} при бюджете 20 — консолидируй, потом добавляй.")
    if lbytes > 20480:
        msgs.append(
            f"ПРЕДУПРЕЖДЕНИЕ: LESSONS.md — {int(lbytes / 1024 + 0.5)} КБ при бюджете 20 КБ (~10 тыс. символов): файл читается целиком каждую сессию."
        )
    miss = 0
    for r in range(1, lrules + 1):
        if not lev.get(r):
            miss += 1
            if miss <= 5:
                msgs.append(
                    f"ПРЕДУПРЕЖДЕНИЕ: LESSONS.md:{lline[r]} «{short_words(ltext[r], 6)}» — нет «Причина» со ссылкой на WORKLOG/расхождение: правило без доказательства."
                )
    if miss > 5:
        msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: и ещё правил без «Причина»: {miss - 5}.")

    # PATTERNS checks
    pbytes = len(pt_txt.encode("utf-8"))
    pn = 0
    remote_code = ctx.get_conf("code") == "remote"
    started = False
    for idx, line in enumerate(pt_txt.splitlines(), 1):
        if re.match(r"^---+$", line):
            started = True
            continue
        m = re.match(r"^- \*\*(?:Сигнал|Signal):\*\*\s*(.*)$", line)
        if m and not m.group(1).lstrip().startswith("<"):
            pn += 1
            s = m.group(1)
            if not re.search(r"Образец|Sample", line) or not re.search(r"Проверено|Verified", line):
                msgs.append(
                    f"ПРЕДУПРЕЖДЕНИЕ: PATTERNS.md:{idx} «{short_words(s, 6)}» — нет «Образец» или «Проверено»: решение без ссылки на код и проверки — мнение, а не база."
                )
            if started:
                sm = re.search(r"\*\*(?:Образец|Sample):\*\*(.*?)(?:·|$)", line)
                if sm:
                    seg = sm.group(1)
                    if re.search(r"scratchpad|/tmp/|[\\/]Temp[\\/]|AppData", seg, re.I):
                        msgs.append(
                            f"ПРЕДУПРЕЖДЕНИЕ: PATTERNS.md:{idx} — образец во временной папке (scratchpad/Temp): она исчезнет вместе с сессией — перенеси образец в проект."
                        )
                    else:
                        for tok in re.findall(r"`([^`]+)`", seg):
                            if re.fullmatch(r"[0-9a-f]{7,40}", tok):
                                if has_commits and ctx.run_git("cat-file", "-e", f"{tok}^{{commit}}") is None:
                                    msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: PATTERNS.md:{idx} — коммит-образец {tok} не найден в репозитории.")
                                continue
                            if remote_code:
                                continue
                            p_cand = re.split(r":[0-9]| ", tok)[0]
                            if "/" not in p_cand and "." not in p_cand:
                                continue
                            if not ctx.doc_abs(p_cand).exists():
                                msgs.append(
                                    f"ПРЕДУПРЕЖДЕНИЕ: PATTERNS.md:{idx} — образец `{p_cand}` не найден в проекте (код только на сервере — укажи code: remote в config.yml)."
                                )

    if pn > 25:
        msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: в PATTERNS.md решений {pn} при бюджете 25 — консолидируй или подними общие в библиотеку стека.")
    if pbytes > 10240:
        msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: PATTERNS.md — {int(pbytes / 1024 + 0.5)} КБ при бюджете 10 КБ.")

    # DECISIONS.md checks (chronological order, unique IDs, valid supersedes links)
    if ctx.decisions.is_file():
        dec_rows = parse_decisions(read_text(ctx.decisions))
        seen_dids: set[str] = set()
        dup_dids: set[str] = set()
        prev_dts = ""
        dec_inv = 0
        for dr in dec_rows:
            if dr["id"] in seen_dids:
                dup_dids.add(dr["id"])
            seen_dids.add(dr["id"])
            if is_date_prefix(dr["ts"]):
                if prev_dts and dr["ts"] > prev_dts:
                    dec_inv += 1
                prev_dts = dr["ts"]
        for dd in sorted(dup_dids):
            msgs.append(f"ОШИБКА: DECISIONS.md — повторяющийся ID решения {dd}.")
        for dr in dec_rows:
            if dr["superseded_by"] and dr["superseded_by"] not in seen_dids:
                msgs.append(
                    f"ПРЕДУПРЕЖДЕНИЕ: DECISIONS.md:{dr['line']} ({dr['id']}) ссылается на `superseded by {dr['superseded_by']}`, "
                    "но такого решения нет в файле."
                )
        if dec_inv > 0:
            msgs.append(
                f"ПРЕДУПРЕЖДЕНИЕ: в DECISIONS.md {dec_inv} раз(а) более новое решение стоит ниже более старого — "
                "новые пишутся сверху; используй `sdd.py decide`."
            )
        active_dec_cnt = sum(1 for dr in dec_rows if dr["is_active"])
        if active_dec_cnt > 40:
            hints.append(
                f"Подсказка: в DECISIONS.md активных решений {active_dec_cnt} (> 40) — "
                "пометь устаревшие через `sdd.py decide --supersedes`."
            )
    else:
        hints.append(
            "Подсказка: нет DECISIONS.md (создастся автоматически при первом `sdd.py decide` или через `sdd.py setup`)."
        )

    # Snapshot date mismatch check
    pm = re.search(r"(?:снимок от|snapshot of)\s+([^ ,;)\n]+)", plan_txt)
    pdate = pm.group(1).strip() if pm else ""
    cdate = ctx.get_conf(ctx.snap_key())
    if pdate and cdate and pdate != cdate and not pdate.startswith("<"):
        msgs.append(f"ПРЕДУПРЕЖДЕНИЕ: дата снимка в шапке PLAN.md ({pdate}) не совпадает с config.yml ({cdate})")

    # Non-error scaling / promotion hints
    wl_kb = len(wl_txt.encode("utf-8")) / 1024
    if wl_kb > 150:
        hints.append(f"Подсказка: WORKLOG.md вырос до {wl_kb:.0f} КБ ({len(entries)} записей) — выполни `sdd.py compact`, чтобы вынести старые записи в archive/.")
    if lrules >= 16:
        hints.append(f"Подсказка: в LESSONS.md уже {lrules}/20 правил — общие для стека/Windows правила подними через `sdd.py promote --stack _common|<стек>`.")

    n_err = sum(1 for m in msgs if m.startswith("ОШИБКА:"))
    n_warn = sum(1 for m in msgs if m.startswith("ПРЕДУПРЕЖДЕНИЕ:"))
    return n_err, n_warn, msgs, hints


def render_next(ctx: SddContext, hook_mode: bool = False) -> str:
    if ctx.is_archived():
        return "Трекинг в архиве (status: archived) — открытой работы нет."
    plan = parse_plan(read_text(ctx.plan))
    tl = parse_timeline(read_text(ctx.timeline))
    entries = parse_worklog_entries(read_text(ctx.worklog))
    if not plan["order"]:
        return "В PLAN.md нет этапов — план ещё не заполнен."

    closed: dict[str, bool] = {}
    deferred_stage: dict[str, bool] = {}
    for sid in plan["order"]:
        so = plan["stages"][sid]
        st = tl["status"].get(sid, "")
        closed[sid] = so["hclosed"] or so["mclosed"] or (st in CLOSED_TL_STATUSES) or (st in CANCELLED_TL_STATUSES)
        deferred_stage[sid] = st in DEFERRED_TL_STATUSES

    if all(closed[s] for s in plan["order"]):
        return (
            f"Все этапы PLAN.md ({len(plan['order'])}) закрыты — открытой работы в плане нет.\n"
            "Новая работа начинается с нового этапа в PLAN.md и строки в TIMELINE.md: "
            "«Основание» — раздел доки или «запрос пользователя от <дата>»; затем код."
        )

    last_ts = ""
    last_stage = ""
    newest_any_ts = ""
    stage_last_ts: dict[str, str] = {}
    for e in entries:
        if is_date_prefix(e["ts"]):
            if e["ts"] > newest_any_ts:
                newest_any_ts = e["ts"]
            s = link_header_to_stage(e["hdr"], plan)
            if s:
                if e["ts"] > stage_last_ts.get(s, ""):
                    stage_last_ts[s] = e["ts"]
                if e["ts"] > last_ts:
                    last_ts = e["ts"]
                    last_stage = s

    def has_open(sid: str) -> bool:
        so = plan["stages"][sid]
        return so["wip_idx"] is not None or so["todo_idx"] is not None

    chosen = ""
    if last_stage and not closed.get(last_stage) and not deferred_stage.get(last_stage) and has_open(last_stage):
        chosen = last_stage
    if not chosen:
        for sid in plan["order"]:
            if tl["status"].get(sid) in ACTIVE_TL_STATUSES and not closed[sid] and has_open(sid):
                chosen = sid
                break
    if not chosen:
        for sid in plan["order"]:
            if tl["status"].get(sid) in ACTIVE_TL_STATUSES and not closed[sid]:
                chosen = sid
                break
    if not chosen:
        for sid in plan["order"]:
            if not closed[sid] and not deferred_stage[sid] and has_open(sid):
                chosen = sid
                break
    if not chosen:
        for sid in plan["order"]:
            if not closed[sid] and not deferred_stage[sid] and plan["stages"][sid]["tblocked"] > 0:
                chosen = sid
                break
    if not chosen:
        for sid in reversed(plan["order"]):
            if not closed[sid]:
                chosen = sid
                break

    so = plan["stages"][chosen]
    st_lbl = tl["status"].get(chosen) or "нет строки в TIMELINE"
    out: list[str] = [f"{so['head']}   [{st_lbl}]"]
    prog = f"Прогресс: закрыто {so['tdone']} из {so['ntask']}"
    if so["tdeferred"]:
        prog += f" · отложено {so['tdeferred']}"
    if so["tblocked"]:
        prog += f" · заблокировано {so['tblocked']}"
    out.append(prog)
    if so["dod_line"]:
        dod = so["dod_line"]
        if hook_mode and len(dod) > 360:
            dod = dod[:357] + "…"
        out.append(dod)
    out.append("")

    t_idx = so["wip_idx"] if so["wip_idx"] is not None else so["todo_idx"]
    if t_idx is not None:
        t = plan["tasks"][t_idx]
        out.append(
            ("Следующая задача ([~] — сверь с кодом):" if hook_mode else "Следующая задача (была в [~] — сверь с кодом, статусу не верь):")
            if so["wip_idx"] is not None
            else "Следующая задача:"
        )
        raw_line = t["raw"]
        if hook_mode and len(raw_line) > 300:
            raw_line = raw_line[:297] + "…"
        out.append(raw_line)
        subs = t["sublines"]
        if hook_mode:
            used_c = 0
            shown_s = 0
            for sl in subs:
                if shown_s >= 5 or used_c + len(sl) > 650:
                    break
                out.append(sl if len(sl) <= 240 else sl[:237] + "…")
                used_c += min(len(sl), 240)
                shown_s += 1
            if shown_s < len(subs):
                out.append(f"  … (ещё {len(subs) - shown_s} строк деталей — см. PLAN.md)")
        else:
            out.extend(subs)
        rest = [
            plan["tasks"][i]["num"] or "?"
            for i in range(len(plan["tasks"]))
            if i != t_idx and plan["tasks"][i]["stage"] == chosen and plan["tasks"][i]["status"] in (" ", "~")
        ]
        if rest:
            out.append("Дальше в этапе: " + ", ".join(rest[:12]) + ("…" if len(rest) > 12 else ""))
    elif so["tblocked"]:
        out.append(
            f"Открытых задач нет, заблокировано {so['tblocked']} — разбери блокеры («Открытые вопросы» в PLAN.md) или бери задачи другого этапа."
        )
    else:
        tag_note = f" + тег stage/{chosen}" if ctx.git_mode() == "tracked" else ""
        out.append(f"Все активные задачи этапа {chosen} закрыты → закрытие этапа: `sdd.py close {chosen} <slug>` (DoD → верификация → саммари → архив{tag_note} → TIMELINE → validate).")

    other = []
    ready = []
    for sid in plan["order"]:
        if sid == chosen or closed[sid] or deferred_stage[sid]:
            continue
        s_obj = plan["stages"][sid]
        if s_obj["ntask"] > 0 and s_obj["tdone"] > 0 and (s_obj["tdone"] + s_obj["tdeferred"]) == s_obj["ntask"]:
            ready.append(sid)
        elif tl["status"].get(sid) in ACTIVE_TL_STATUSES:
            other.append(sid)
    if other:
        out.append("Также в работе: этапы " + ", ".join(other))
    if ready:
        out.append("Все задачи [x], а этап не закрыт: " + ", ".join(ready) + " → `sdd.py close`")
    if newest_any_ts and chosen != last_stage:
        ch_ts = stage_last_ts.get(chosen, "")
        try:
            d_new = dt.date.fromisoformat(newest_any_ts[:10])
            d_ch = dt.date.fromisoformat(ch_ts[:10]) if ch_ts else dt.date(2000, 1, 1)
            if (d_new - d_ch).days >= 7:
                out.append(
                    f"Примечание: этап {chosen} не обновлялся с {ch_ts[:10] or 'давнего времени'}, "
                    f"а последние записи WORKLOG от {newest_any_ts[:10]} — уточни актуальный фокус перед работой."
                )
        except Exception:
            pass
    return "\n".join(out)


def render_open_and_position(ctx: SddContext, hook_mode: bool = False) -> str:
    today = today_str()
    tl = parse_timeline(read_text(ctx.timeline))
    sec = ""
    hdr_seen = False
    cnt: dict[str, int] = {}
    more: dict[str, int] = {}
    rows: list[str] = []

    for line in read_text(ctx.plan).splitlines():
        if line.startswith("## "):
            sec = line[3:].strip()
            hdr_seen = False
            continue
        if not line.startswith("|"):
            continue
        if re.match(r"^\|[-:| ]+\|?\s*$", line):
            continue
        if not hdr_seen:
            hdr_seen = True
            continue
        if re.search(r"\|\s*<", line):
            continue
        cols = [c.strip() for c in line.strip().strip("|").split("|")]
        st = cols[-1] if cols else ""
        kind = ""
        if re.match(r"^(?:Открытые вопросы|Open questions)", sec) and not re.search(
            r"реш[её]н[аоы]?|снят[аоы]?|закрыт[аоы]?|отвечен[аоы]?|не актуал|resolved|dropped|closed|answered|obsolete",
            st,
            re.I,
        ):
            kind = "Вопрос"
        elif re.match(r"^(?:Расхождения|Documentation discrepancies)", sec) and not re.search(
            r"(?:^|\*\*|\s)(?:исправлен[аоы]?|учтен[аоы]?|вне объёма|закрыт[аоы]?|снят[аоы]?|fixed|accounted|out of scope|closed|resolved)",
            st,
            re.I,
        ):
            kind = "Расхождение"
        elif re.match(r"^(?:Найдено попутно|Noticed along the way)", sec) and re.search(
            r"высок|high", line, re.I
        ) and not (
            (len(cols) >= 2 and cols[1].lstrip().startswith("~~"))
            or re.search(r"сделан[аоы]?|исправлен[аоы]?|закрыт[аоы]?|снят[аоы]?|в задаче|done|fixed|closed|in task", st, re.I)
        ):
            kind = "Попутно (высокий)"
        elif re.match(r"^(?:Наблюдения|Observations)", sec) and not re.search(
            r"проверен[аоы]?|снят[аоы]?|закрыт[аоы]?|отменен[аоы]?|отменён[аоы]?|в задаче|checked|dropped|closed|cancelled|in task",
            st,
            re.I,
        ):
            d = first_date(cols[3]) if len(cols) >= 4 else ""
            kind = "Наблюдение — СРОК НАСТУПИЛ" if (d and d <= today) else "Наблюдение"
        if not kind:
            continue
        joined = " · ".join(cols)
        if "СРОК" in kind:
            joined += " → заведи задачу по нему в открытом или новом этапе"
        cnt[kind] = cnt.get(kind, 0) + 1
        limit = 4 if hook_mode else 6
        if cnt[kind] <= limit:
            rows.append(f"- {kind}: {short_words(joined, 26 if hook_mode else 35)}")
        else:
            more[kind] = more.get(kind, 0) + 1

    if not rows and not tl["pos_lines"]:
        return ""
    out = ["## Открытое в плане и положение"]
    for pl in tl["pos_lines"]:
        if hook_mode and len(pl) > 480:
            pl = pl[:477] + "…"
        out.append(pl)
    out.extend(rows)
    for k, m in more.items():
        out.append(f"- …ещё «{k}»: {m} (см. PLAN.md)")
    return "\n".join(out)


def body_after_rule(path: Path) -> str:
    if not path.is_file():
        return ""
    started = False
    out: list[str] = []
    prev_blank = False
    for line in read_text(path).splitlines():
        if not started:
            if re.match(r"^---+$", line):
                started = True
            continue
        if BRIEF_PH_LINE_RE.search(line):
            continue
        blank = not line.strip()
        if blank and prev_blank:
            continue
        prev_blank = blank
        out.append(line)
    return "\n".join(out).strip()


def rules_only(path: Path) -> str:
    if not path.is_file():
        return ""
    started = False
    out: list[str] = []
    for line in read_text(path).splitlines():
        if not started:
            if re.match(r"^---+$", line):
                started = True
            continue
        if (line.startswith("## ") or re.search(r"\*\*(?:Правило|Rule):\*\*", line)) and not BRIEF_PH_LINE_RE.search(line):
            out.append(line)
    return "\n".join(out).strip()


def clip_kb_block(text: str, limit: int, prefer_newest: bool = False) -> str:
    if len(text) <= limit:
        return text
    lines = text.splitlines()
    total_items = sum(1 for l in lines if l.startswith("- "))
    if prefer_newest and total_items > 0:
        # Keep the top title header(s) + newest bullet items from the bottom (preserving section headers & order)
        top_hdr: list[str] = []
        idx = 0
        while idx < len(lines) and not lines[idx].startswith("- ") and not (idx > 0 and lines[idx].startswith("## ")):
            top_hdr.append(lines[idx])
            idx += 1
        # Parse remaining lines into (section_hdr, bullet_line) entries
        cur_sec = ""
        entries: list[tuple[str, str]] = []
        for l in lines[idx:]:
            if l.startswith("## ") or l.startswith("### "):
                cur_sec = l
            elif l.startswith("- "):
                entries.append((cur_sec, l))
        budget = limit - sum(len(l) + 1 for l in top_hdr) - 120
        picked: list[tuple[str, str]] = []
        used = 0
        seen_secs: set[str] = set()
        for sec, item in reversed(entries):
            sec_cost = (len(sec) + 1) if (sec and sec not in seen_secs) else 0
            cost = len(item) + 1 + sec_cost
            if used + cost > budget and picked:
                break
            picked.append((sec, item))
            used += cost
            if sec:
                seen_secs.add(sec)
        picked.reverse()
        out = list(top_hdr)
        skipped_old = total_items - len(picked)
        if skipped_old > 0:
            out.append(f"…пропущено {skipped_old} более ранних из {total_items} записей (показаны новейшие — полная база в файле).")
        last_sec = ""
        for sec, item in picked:
            if sec and sec != last_sec:
                out.append(sec)
                last_sec = sec
            out.append(item)
        return "\n".join(out)

    out = []
    used = 0
    shown = 0
    for l in lines:
        c = len(l) + 1
        if used + c > limit - 90:
            break
        out.append(l)
        used += c
        if l.startswith("- "):
            shown += 1
    out.append(f"…показано {shown} из {total_items} записей — остальные прочитай в файле перед кодом.")
    return "\n".join(out)


def render_libraries(ctx: SddContext, stack_arg: str = "") -> str:
    parts: list[str] = []
    targets: list[str] = ["_common"] + [s for s in ctx.stacks(stack_arg) if s != "_common"]
    for st in targets:
        lf = ctx.lib_root / st / "INDEX.md"
        if lf.is_file():
            body = body_after_rule(lf)
            if body:
                label = "общие правила" if st == "_common" else st
                parts.append(f"### Библиотека ({label})\n{body}")
    if not parts:
        return ""
    return "## Общая библиотека\n" + "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def _ensure_git_exclude(ctx: SddContext) -> str:
    """Add docs/sdd-power/ (scoped to subproject if nested) to <git-common-dir>/info/exclude."""
    gcdir = ctx.git_common_dir()
    if not gcdir:
        return "  .git/info/exclude: пропущено (проект без git)"
    excl = gcdir / "info" / "exclude"
    excl.parent.mkdir(parents=True, exist_ok=True)
    entry = ctx.sdd_rel_in_git()
    txt = read_text(excl) if excl.is_file() else ""
    pat = re.compile(rf"^/?{re.escape(entry.rstrip('/'))}/?$", re.M)
    if pat.search(txt):
        return f"  .git/info/exclude: запись {entry} уже есть"
    new_txt = (txt.rstrip("\n") + f"\n{entry}\n").lstrip("\n")
    write_text_atomic(excl, new_txt)
    return f"  .git/info/exclude: добавлено {entry} (0 следов в .gitignore и PR)"


def cmd_init(
    ctx: SddContext,
    name: str = "",
    lang: str = "",
    gitignore: bool = False,
    git_mode: str = "",
) -> None:
    if not ctx.assets_dir.is_dir():
        die(f"не найден каталог шаблонов: {ctx.assets_dir} (команда доступна из скилла, а не из копии в проекте)")
    print(f"Корень проекта: {ctx.root}")
    ctx.stages.mkdir(parents=True, exist_ok=True)
    gk = ctx.stages / ".gitkeep"
    if not gk.exists():
        gk.touch()
    gi = ctx.sdd / ".gitignore"
    if not gi.is_file():
        write_text_atomic(gi, ".bak/\n*.tmp\n")

    nm = name or ctx.get_conf("project") or ctx.root.name
    eff_lang = ctx.trk_lang(lang)
    ph_name = "<project name>" if eff_lang == "en" else "<название проекта>"

    for f in (*TRACK_FILES, "PATTERNS.md", "DECISIONS.md"):
        dst = ctx.sdd / f
        if dst.is_file():
            print(f"  на месте: docs/sdd-power/{f}")
            continue
        if f not in ("PATTERNS.md", "DECISIONS.md"):
            leg = find_legacy(ctx, f)
            if leg:
                kind, src = leg
                if kind == "ok":
                    shutil.move(str(src), str(dst))
                    print(f"  подобран {ctx.rel(src)} → docs/sdd-power/{f}  [старая версия трекинга: отметь миграцию в WORKLOG]")
                    continue
                print(f"  {ctx.rel(src)} не похож на трекинг sdd-power — не тронут")
        tpl = ctx.assets_dir / f"{f[:-3]}.template.md"
        if not tpl.is_file():
            die(f"нет шаблона {tpl}")
        content = read_text(tpl).replace(ph_name, nm)
        write_text_atomic(dst, content)
        print(f"  создан из шаблона: docs/sdd-power/{f}")

    # Put anchor into CLAUDE.md and AGENTS.md (and GEMINI.md if present) so all IDEs pick up sdd-power
    print(put_anchor(ctx, ctx.root / "CLAUDE.md", eff_lang))
    print(put_anchor(ctx, ctx.root / "AGENTS.md", eff_lang))
    if (ctx.root / "GEMINI.md").is_file():
        print(put_anchor(ctx, ctx.root / "GEMINI.md", eff_lang))

    if gitignore:
        rgi = ctx.root / ".gitignore"
        txt = read_text(rgi) if rgi.is_file() else ""
        if re.search(r"^/?docs/sdd-power/?$", txt, re.M):
            print("  .gitignore: запись уже есть")
        else:
            write_text_atomic(rgi, (txt.rstrip("\n") + "\ndocs/sdd-power/\n").lstrip("\n"))
            print("  .gitignore: добавлено docs/sdd-power/ — файлы не переживут клон и не видны команде")
        if not git_mode:
            ctx.set_conf("git_mode", "local-only")
    elif git_mode == "local-only":
        print(_ensure_git_exclude(ctx))
        ctx.set_conf("git_mode", "local-only")
    elif git_mode:
        if git_mode not in VALID_GIT_MODES:
            die(f"--git-mode: допустимо {', '.join(VALID_GIT_MODES)}")
        ctx.set_conf("git_mode", git_mode)


def cmd_snapshot(ctx: SddContext, docs_args: list[str], lang: str = "") -> None:
    if not ctx.sdd.is_dir():
        print("Нет docs/sdd-power/ — запусти: sdd.py setup")
        return
    if not docs_args:
        die('нужен список файлов документации: sdd.py snapshot --docs "docs/ТЗ.md docs/api.md"')
    rows: list[str] = []
    for item in docs_args:
        cand_list: list[Path] = []
        direct = ctx.doc_abs(item)
        if direct.is_file():
            cand_list = [direct]
        else:
            for word in item.split():
                wpath = ctx.doc_abs(word)
                matches = [Path(m) for m in glob.glob(str(wpath))]
                cand_list.extend(matches if matches else [wpath])
        for ap in cand_list:
            if not ap.is_file():
                print(f"  не найден: {ctx.rel(ap)}")
                continue
            r = ctx.rel(ap)
            rows.append(f"{sha256_file(ap)}\t{r}")
            print(f"  зафиксирован: {r}")
            if r == ap.as_posix():
                print("    вне проекта: снимок привязан к этой машине и пути")
    if not rows:
        die(f"ни одного файла документации не найдено по: {' '.join(docs_args)} — прежний снимок сохранён")
    write_text_atomic(ctx.lock, "\n".join(rows) + "\n")
    td = today_str()
    ctx.set_conf(ctx.snap_key(), td)
    print(f"Снимок: {len(rows)} файл(ов), дата {td} → docs/sdd-power/docs.lock")
    if ctx.trk_lang(lang) == "en":
        print(f"Поставь ту же дату в шапке PLAN.md («snapshot of {td}»).")
    else:
        print(f"Поставь ту же дату в шапке PLAN.md («снимок от {td}»).")


def cmd_validate(ctx: SddContext, strict: bool = False) -> None:
    print(f"== Валидация трекинга: {ctx.sdd}")
    n_err, n_warn, msgs, hints = run_validate(ctx)
    for m in msgs:
        print(m)
    for h in hints:
        print(h)
    if n_err == 0 and n_warn == 0:
        print("ВЕРДИКТ: трекинг без ошибок и предупреждений.")
    else:
        print(f"ВЕРДИКТ: ошибок — {n_err}, предупреждений — {n_warn}.")
        if n_err > 0:
            print("Ошибки чини до кода. Предупреждения разбери: исправь или заведи задачу.")
    if strict and n_err > 0:
        sys.exit(1)


def cmd_check(ctx: SddContext, strict: bool = False) -> None:
    print(f"== Проверка сессии: {ctx.root}")
    ok, ilines = infra_report(ctx)
    for l in ilines:
        print(l)
    print()
    for l in docs_drift(ctx):
        print(l)
    print()
    if ok:
        n_err, n_warn, msgs, hints = run_validate(ctx)
        for m in msgs:
            print(m)
        for h in hints:
            print(h)
        if n_err == 0 and n_warn == 0:
            print("ВЕРДИКТ: трекинг без ошибок и предупреждений.")
        else:
            print(f"ВЕРДИКТ: ошибок — {n_err}, предупреждений — {n_warn}.")
            if n_err > 0:
                print("Ошибки чини до кода. Предупреждения разбери: исправь или заведи задачу.")
        if strict and n_err > 0:
            sys.exit(1)
    else:
        print("Содержание не проверялось: сначала почини инфраструктуру.")


def cmd_next(ctx: SddContext) -> None:
    if not ctx.plan.is_file():
        print("Нет docs/sdd-power/PLAN.md — запусти: sdd.py setup")
        return
    print(f"== Где остановились: {ctx.root}")
    print(render_next(ctx, hook_mode=False))
    print()
    if ctx.trk_lang() == "en":
        print("WORKLOG entry template (or use: sdd.py log --title \"...\" --done-text \"...\"):")
        print(
            f"""
## [{now_str()}] — <task number> <short title>

- **Done:**
- **Commit:** `committed with the code` (or `<short SHA>` / `not committed: <why>`)
- **Verified:**
- **Decisions and reasons:**
- **Closed in PLAN.md:** none
- **Lesson / pattern for KB:** none"""
        )
    else:
        print("Заготовка записи WORKLOG (или сразу через `sdd.py log --title \"...\" --done-text \"...\"`):")
        print(
            f"""
## [{now_str()}] — <номер задачи> <краткий заголовок>

- **Что сделано:**
- **Коммит:** записывается с кодом (или `<короткий SHA>` / `не коммитилось: <почему>`)
- **Проверено:**
- **Решения и причины:**
- **Закрыто в PLAN.md:** нет
- **Урок / решение для базы:** нет"""
        )


def cmd_brief(ctx: SddContext, hook_mode: bool = False, stack_arg: str = "") -> None:
    if not ctx.sdd.is_dir():
        print("Трекинга sdd-power здесь нет. Инициализация проекта: sdd.py setup")
        return
    if ctx.is_archived():
        print(f"== sdd-power: сводка {ctx.root.name} ({now_str()})")
        print("Статус: archived (архивный трекинг — работа перенесена или завершена).")
        return
    missing = [f for f in TRACK_FILES if not (ctx.sdd / f).is_file()]
    if missing:
        print("== sdd-power: трекинг неполный")
        _, ilines = infra_report(ctx)
        for l in ilines:
            print(l)
        print("→ sdd.py setup восстановит недостающее")
        return

    # Part 1: Status, drift, errors, commits
    p1: list[str] = []
    ok, ilines = infra_report(ctx)
    p1.extend(l for l in ilines if l != "Инфраструктура: на месте")
    p1.extend(l for l in docs_drift(ctx) if not l.startswith("Документация: совпадает"))
    if ok:
        n_err, n_warn, msgs, hints = run_validate(ctx)
        lim = 5 if hook_mode else 8
        errs = [m for m in msgs if m.startswith("ОШИБКА:")]
        p1.extend(errs[:lim])
        if len(errs) > lim:
            p1.append(f"…и ещё ошибок: {len(errs) - lim}")
        warn_hint = " (разбор: sdd.py validate)" if n_warn > 0 else ""
        p1.append(f"Валидатор: ошибок {n_err}, предупреждений {n_warn}{warn_hint}")
        if hook_mode:
            p1.extend(h for h in hints if not h.startswith("Подсказка: нет DECISIONS.md"))
        else:
            p1.extend(hints)
        p1.extend(commits_report(ctx))
    if not hook_mode and not os.environ.get("SDD_PLUGIN_HOOKS"):
        ag_hooks = _antigravity_plugin_dir() / "hooks.json"
        if not ag_hooks.is_file() and not _claude_global_hooks_installed() and ctx.get_conf("hooks") != "on":
            p1.append("Хуки не установлены: предложи пользователю `sdd.py hooks install --ide claude`")
    part1 = "\n".join(p1).strip()

    # Part 1.5: Active & locked architectural/UX decisions (NEVER dropped!)
    part_dec = render_decisions_brief(ctx, hook_mode=hook_mode)

    # Part 2: Current stage & next task (capped in hook_mode!)
    part2 = "## Текущий этап\n" + render_next(ctx, hook_mode=hook_mode)

    # Part 3: Open items + TIMELINE position (NEVER dropped!)
    part3 = render_open_and_position(ctx, hook_mode=hook_mode)

    # Part 4: Last 5 WORKLOG entries sorted by timestamp desc (with Decisions snippet)
    entries = parse_worklog_entries(read_text(ctx.worklog))
    dated = sorted([e for e in entries if is_date_prefix(e["ts"])], key=lambda x: x["ts"], reverse=True)
    if dated:
        p4_lines: list[str] = []
        dec_lim = 160 if hook_mode else 360
        for e in dated[:5]:
            p4_lines.append(e["hdr"])
            if e.get("decisions_line"):
                dl = e["decisions_line"]
                if len(dl) > dec_lim:
                    dl = dl[: dec_lim - 1] + "…"
                p4_lines.append(f"  Решения: {dl}")
        p4_body = "\n".join(p4_lines)
    elif re.search(r"^## \[", re.sub(r"<!--[\s\S]*?-->", "", read_text(ctx.worklog)), re.M):
        p4_body = "НЕ ПРОЧИТАНО: заголовки записей есть, но не в формате «## [ГГГГ-ММ-ДД ЧЧ:ММ] — …» — журнал смотри в WORKLOG.md сам"
    else:
        p4_body = "записей пока нет"
    part4 = "## Последние записи WORKLOG\n" + p4_body

    # Part 5: LESSONS (omit empty noise in hook_mode)
    ls_body = rules_only(ctx.lessons) if hook_mode else body_after_rule(ctx.lessons)
    if ls_body:
        hdr5 = (
            "## LESSONS (правила; причины в LESSONS.md)"
            if hook_mode
            else "## LESSONS — ошибки, которые не повторяем"
        )
        part5 = f"{hdr5}\n{ls_body}"
    else:
        part5 = "" if hook_mode else "LESSONS — ошибки, которые не повторяем: пока пусто"

    # Part 6: PATTERNS (omit empty noise in hook_mode)
    pt_body = body_after_rule(ctx.patterns) if ctx.patterns.is_file() else ""
    if pt_body:
        part6 = f"## PATTERNS — проверенные решения\n{pt_body}"
    else:
        part6 = "" if (hook_mode or not ctx.patterns.is_file()) else "PATTERNS — проверенные решения: пока пусто"

    # Part 7: Global libraries (_common + project stacks)
    part7 = render_libraries(ctx, stack_arg)

    head = f"== sdd-power: сводка {ctx.root.name} ({now_str()})\nДвижок: python \"{ctx.script_path}\" <команда>"

    if not hook_mode:
        blocks = [b for b in (head, part1, part_dec, part2, part3, part4, part5, part6, part7) if b]
        full = "\n\n".join(blocks)
        print(full)
        print(f"\nbrief: {len(full)} символов. PLAN.md целиком читай при планировании, ре-синхронизации и закрытии этапа.")
        return

    # Hook mode with FAIR PER-SECTION QUOTAS (Parts 1, DECISIONS, 2-4 ALWAYS included; 5-7 share remaining budget!)
    env_cap = os.environ.get("SDD_HOOK_CAP", "").strip()
    cfg_cap = ctx.get_conf("hook_cap").strip()
    if env_cap.isdigit() and int(env_cap) >= 1000:
        cap = int(env_cap)
    elif cfg_cap.isdigit() and int(cfg_cap) >= 2000:
        cap = int(cfg_cap)
    else:
        cap = 10500
    core_blocks = [b for b in (head, part1, part_dec, part2, part3, part4) if b]
    out = "\n\n".join(core_blocks)
    rem = max(0, cap - len(out) - 120)

    kb_items = [(5, "LESSONS", part5, 0.45), (6, "PATTERNS", part6, 0.35), (7, "Библиотека", part7, 0.20)]
    kb_active = [(idx, lbl, txt, w) for idx, lbl, txt, w in kb_items if txt]
    total_kb = sum(len(txt) + 2 for _, _, txt, _ in kb_active)

    skipped: list[str] = []
    if total_kb <= rem:
        for _, _, txt, _ in kb_active:
            out += "\n\n" + txt
    else:
        # Fair-share with spillover from sections smaller than their share
        quotas: dict[int, int] = {}
        left_rem = rem
        remaining_items = list(kb_active)
        while remaining_items:
            w_sum = sum(w for _, _, _, w in remaining_items)
            settled = False
            for item in list(remaining_items):
                idx, _, txt, w = item
                share = int(left_rem * (w / w_sum))
                if len(txt) + 2 <= share:
                    quotas[idx] = len(txt) + 2
                    left_rem -= len(txt) + 2
                    remaining_items.remove(item)
                    settled = True
            if not settled:
                for idx, _, _, w in remaining_items:
                    quotas[idx] = int(left_rem * (w / w_sum))
                break

        for idx, lbl, txt, _ in kb_active:
            q = quotas.get(idx, 0)
            if q >= len(txt):
                out += "\n\n" + txt
            elif q >= 350:
                out += "\n\n" + clip_kb_block(txt, q, prefer_newest=(idx in (5, 6)))
            else:
                skipped.append(lbl)

    print(out)
    if skipped:
        print(f"\nНе влезло (лимит {cap}): {' '.join(skipped)} — см. файлы.")


def cmd_stage(ctx: SddContext, stage_id: str, slug: str) -> Path:
    if not stage_id or not slug:
        die("нужно: sdd.py stage <ID> <slug>")
    tpl = ctx.assets_dir / "STAGE.template.md"
    if not tpl.is_file():
        die(f"нет шаблона {tpl}")
    ctx.stages.mkdir(parents=True, exist_ok=True)
    out = ctx.stages / f"{stage_id}-{slug}.md"
    if out.is_file():
        print(f"Уже существует: {ctx.rel(out)} — заполняй его, а не пересоздавай.")
        return out
    plan = parse_plan(read_text(ctx.plan)) if ctx.plan.is_file() else {"stages": {}}
    title = plan["stages"][stage_id]["title"] if stage_id in plan["stages"] else ""
    eff_lang = ctx.trk_lang()
    gmode = ctx.git_mode()
    txt = read_text(tpl)
    if eff_lang == "en":
        tagline = "**Tag:** `stage/<ID>` · **Commits:** `<sha>..<sha>`"
        if gmode == "none":
            txt = txt.replace(tagline, "**Tag:** none (no git) · **Code reference:** <backups, task reports>")
        elif gmode == "local-only":
            txt = txt.replace(tagline, "**Mode:** local-only (no tags) · **Commits:** `<sha>..<sha>`")
        elif gmode == "team-github":
            txt = txt.replace(tagline, "**Mode:** team-github (no stage/* tags) · **Commits:** `<sha>..<sha>`")
        txt = (
            txt.replace("<ID>", stage_id)
            .replace("<name>", title or "<name>")
            .replace("<YYYY-MM-DD>", today_str())
        )
    else:
        tagline = "**Тег:** `stage/<ID>` · **Коммиты:** `<sha>..<sha>`"
        if gmode == "none":
            txt = txt.replace(tagline, "**Тег:** нет (проект без git) · **Связь с кодом:** <бэкапы, отчёты задач>")
        elif gmode == "local-only":
            txt = txt.replace(tagline, "**Режим:** local-only (без тегов) · **Коммиты:** `<sha>..<sha>`")
        elif gmode == "team-github":
            txt = txt.replace(tagline, "**Режим:** team-github (без тегов stage/*) · **Коммиты:** `<sha>..<sha>`")
        txt = (
            txt.replace("<ID>", stage_id)
            .replace("<название>", title or "<название>")
            .replace("<ГГГГ-ММ-ДД>", today_str())
        )
    write_text_atomic(out, txt)
    print(f"Создан {ctx.rel(out)} — заполни: что сделано, решения с вердиктом, отклонения, как проверить, важно знать дальше.")
    print(f"Затем: sdd.py close {stage_id} {slug} (или sdd.py archive-tasks {stage_id})")
    return out


_SUMMARY_PH_CHECKS: list[tuple[str, str]] = [
    ("<название>", "название этапа (<название>)"),
    ("<name>", "stage name (<name>)"),
    ("<итог по существу:", "раздел «Что сделано»"),
    ("<the outcome,", "section «What was done»"),
    ("<что сделано>", "раздел «Что сделано»"),
    ("<what was done>", "section «What was done»"),
    ("<решение>", "раздел «Решения этапа»"),
    ("<decision>", "section «Stage decisions»"),
    ("<вердикт>", "вердикт решения"),
    ("<verdict>", "decision verdict"),
    ("<путь или sha>", "образец решения (<путь или sha>)"),
    ("<path or sha>", "decision sample (<path or sha>)"),
    ("<sha>..<sha>", "диапазон коммитов (<sha>..<sha>)"),
    ("<бэкапы, отчёты задач>", "связь с кодом (<бэкапы, отчёты задач>)"),
    ("<backups, task reports>", "code reference (<backups, task reports>)"),
    ("<команды DoD", "раздел «Как проверить»"),
    ("<the stage DoD", "section «How to verify»"),
    ("<все задачи и требования", "раздел «Верификация: Полнота»"),
    ("<all tasks and documentation", "section «Verification: Completeness»"),
    ("<поведение отвечает", "раздел «Верификация: Корректность»"),
    ("<behaviour answers", "section «Verification: Correctness»"),
    ("<решения из WORKLOG", "раздел «Верификация: Когерентность»"),
    ("<the decisions from WORKLOG", "section «Verification: Coherence»"),
]


def _summary_placeholders(path: Path) -> list[str]:
    txt = read_text(path)
    # Ignore anything after archived Stage composition
    for marker in ("## Состав этапа", "## Stage composition"):
        if marker in txt:
            txt = txt.split(marker, 1)[0]
    found: list[str] = []
    seen_lbl: set[str] = set()
    for needle, label in _SUMMARY_PH_CHECKS:
        if needle in txt and label not in seen_lbl:
            found.append(label)
            seen_lbl.add(label)
    return found


def prune_backups(ctx: SddContext, keep: int = 5) -> int:
    bak_dir = ctx.sdd / ".bak"
    if not bak_dir.is_dir():
        return 0
    files = sorted(bak_dir.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
    removed = 0
    for old in files[keep:]:
        try:
            old.unlink()
            removed += 1
        except Exception:
            pass
    return removed


def cmd_archive_tasks(ctx: SddContext, stage_id: str, force: bool = False) -> bool:
    if not stage_id:
        die("нужно: sdd.py archive-tasks <ID>")
    if not ctx.plan.is_file():
        die(f"нет {ctx.plan}")
    sums = sorted(ctx.stages.glob(f"{stage_id}-*.md")) if ctx.stages.is_dir() else []
    if not sums:
        print(f"Нет саммари для этапа {stage_id} — сначала: sdd.py stage {stage_id} <slug>")
        return False
    sum_path = sums[0]
    sum_txt = read_text(sum_path)
    if "## Состав этапа" in sum_txt or "## Stage composition" in sum_txt:
        print(f"Состав этапа {stage_id} уже перенесён в {ctx.rel(sum_path)} — PLAN.md не тронут.")
        return True

    plan_txt = read_text(ctx.plan)
    plan = parse_plan(plan_txt)
    if stage_id not in plan["stages"]:
        print(f"В PLAN.md нет этапа {stage_id} — проверь номер.")
        return False

    open_cnt = sum(
        1 for t in plan["tasks"] if t["stage"] == stage_id and t["status"] not in ("x", "-")
    )
    if open_cnt > 0 and not force:
        print(
            f"Отказ: в этапе {stage_id} незакрытых задач: {open_cnt}. "
            "Закрытого этапа с открытыми задачами не бывает — доделай, перенеси или отмени их. Осознанно архивировать как есть: --force."
        )
        return False

    bak_dir = ctx.sdd / ".bak"
    bak_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ctx.plan, bak_dir / f"PLAN.{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.md")

    eff_lang = ctx.trk_lang()
    gmode = ctx.git_mode()
    if eff_lang == "en":
        tag_map = {
            "tracked": f"tag stage/{stage_id}",
            "local-only": "local-only — no tag",
            "team-github": "team-github — no tag",
            "none": "no git — no tag",
        }
        tag_note = tag_map.get(gmode, "no tag")
        closed_mark = "— closed"
        closed_cmt = f"<!-- closed: see stages/{sum_path.name}, {tag_note} -->"
        comp_hdr = "\n## Stage composition\n\nArchived stage tasks from PLAN.md — numbers preserved verbatim as referenced by WORKLOG and LESSONS.\n\n"
    else:
        tag_map = {
            "tracked": f"тег stage/{stage_id}",
            "local-only": "режим local-only — без тега",
            "team-github": "режим team-github — без тега",
            "none": "без git — тега нет",
        }
        tag_note = tag_map.get(gmode, "без тега")
        closed_mark = "— закрыт"
        closed_cmt = f"<!-- закрыт: см. stages/{sum_path.name}, {tag_note} -->"
        comp_hdr = "\n## Состав этапа\n\nАрхив задач этапа из PLAN.md — номера сохранены дословно, на них ссылаются WORKLOG и LESSONS.\n\n"

    new_plan_lines: list[str] = []
    body_lines: list[str] = []
    in_block = False
    for line in plan_txt.splitlines():
        m = STAGE_ID_RE.match(line)
        if m and m.group(1) == stage_id:
            hdr = line if re.search(r"закрыт|closed", line) else f"{line} {closed_mark}"
            new_plan_lines.append(hdr)
            new_plan_lines.append(closed_cmt)
            new_plan_lines.append("")
            in_block = True
            continue
        if in_block and (line.startswith("## ") or re.match(r"^---+$", line)):
            in_block = False
        if in_block:
            body_lines.append(line)
        else:
            new_plan_lines.append(line)

    # Collapse consecutive blank lines in archived body
    clean_body: list[str] = []
    prev_b = False
    for bl in body_lines:
        is_b = not bl.strip()
        if is_b and prev_b:
            continue
        prev_b = is_b
        clean_body.append(bl)

    write_text_atomic(sum_path, sum_txt.rstrip("\n") + "\n" + comp_hdr + "\n".join(clean_body).strip() + "\n")
    write_text_atomic(ctx.plan, "\n".join(new_plan_lines).rstrip("\n") + "\n")
    if open_cnt > 0:
        print(f"ПРЕДУПРЕЖДЕНИЕ: архивировано с открытыми задачами ({open_cnt}) по --force — отметь причину в WORKLOG.")
    print(f"Состав этапа {stage_id} перенесён в {ctx.rel(sum_path)}; копия плана — docs/sdd-power/.bak/.")
    return True


def update_plan_and_timeline_dates(
    ctx: SddContext,
    date_val: str,
    ts_val: str,
    done_ids: list[str] | None = None,
    update_timeline: bool = False,
    position: str = "",
    next_step: str = "",
) -> bool:
    if ctx.plan.is_file():
        ptxt = read_text(ctx.plan)
        lines = ptxt.splitlines()
        changed = False
        for i, line in enumerate(lines):
            if line.startswith("Последнее обновление:"):
                lines[i] = f"Последнее обновление: {ts_val}"
                changed = True
                break
            if line.startswith("Last updated:"):
                lines[i] = f"Last updated: {ts_val}"
                changed = True
                break
        if done_ids:
            done_set = {d.strip() for d in done_ids if d.strip()}
            for i, line in enumerate(lines):
                tm = TASK_LINE_RE.match(line)
                if not tm:
                    continue
                raw_t = tm.group(2).replace("**", "")
                nm = TASK_NUM_RE.match(raw_t) or TICKET_NUM_RE.match(raw_t)
                if nm and nm.group(1) in done_set and tm.group(1) != "x":
                    lines[i] = "- [x]" + line[5:]
                    changed = True
        if changed:
            write_text_atomic(ctx.plan, "\n".join(lines) + "\n")

    tl_updated = False
    if ctx.timeline.is_file() and (update_timeline or position or next_step):
        ttxt = read_text(ctx.timeline)
        lines = ttxt.splitlines()
        changed = False
        eff_lang = ctx.trk_lang()
        pos_key = "**Current position:**" if eff_lang == "en" else "**Текущее положение:**"
        next_key = "**Next step:**" if eff_lang == "en" else "**Следующий шаг:**"
        upd_key = "**Updated:**" if eff_lang == "en" else "**Обновлено:**"
        saw_upd = False
        saw_pos = False
        saw_next = False
        for i, line in enumerate(lines):
            if line.startswith(("**Обновлено:**", "**Updated:**")):
                lines[i] = f"{upd_key} {date_val}"
                changed = True
                saw_upd = True
            elif position and line.startswith(("**Текущее положение:**", "**Current position:**")):
                lines[i] = f"{pos_key} {position}"
                changed = True
                saw_pos = True
            elif next_step and line.startswith(("**Следующий шаг:**", "**Next step:**")):
                lines[i] = f"{next_key} {next_step}"
                changed = True
                saw_next = True
        if not saw_upd:
            lines.append(f"{upd_key} {date_val}")
            changed = True
        if position and not saw_pos:
            lines.append(f"{pos_key} {position}")
            changed = True
        if next_step and not saw_next:
            lines.append(f"{next_key} {next_step}")
            changed = True
        if changed:
            write_text_atomic(ctx.timeline, "\n".join(lines) + "\n")
            tl_updated = True
    return tl_updated


_TASK_ID_SINGLE_RE = re.compile(r"^[0-9]+[A-Za-z]?(?:\.[0-9]+[A-Za-z]?)+$")
_TASK_ID_RANGE_RE = re.compile(
    r"^([0-9]+[A-Za-z]?(?:\.[0-9]+[A-Za-z]?)*)\.(\d+)\s*[-–]\s*(?:([0-9]+[A-Za-z]?(?:\.[0-9]+[A-Za-z]?)*)\.)?(\d+)$"
)
_TICKET_SINGLE_RE = re.compile(r"^[A-Z][A-Z0-9]*-[0-9]+$")


def _looks_like_task_id_list(raw: str) -> bool:
    s = raw.strip()
    if not s:
        return False
    # Split by commas/semicolons first; if single item with spaces and short, try whitespace split
    parts = [p.strip() for p in re.split(r"[,;]+", s) if p.strip()]
    if len(parts) == 1 and " " in parts[0]:
        if len(s) > 40:
            return False
        parts = [p.strip() for p in parts[0].split() if p.strip()]
    if not parts:
        return False
    for tok in parts:
        if _TASK_ID_SINGLE_RE.fullmatch(tok) or _TICKET_SINGLE_RE.fullmatch(tok):
            continue
        rm = _TASK_ID_RANGE_RE.fullmatch(tok)
        if rm:
            p1, s_i, p2, e_i = rm.group(1), int(rm.group(2)), rm.group(3), int(rm.group(4))
            if (not p2 or p2 == p1) and 0 <= e_i - s_i <= 50:
                continue
        return False
    return True


def _expand_task_ids(raw: str | list[str] | None) -> list[str]:
    if not raw:
        return []
    tokens: list[str] = []
    items = raw if isinstance(raw, list) else re.split(r"[,;]+", raw)
    for item in items:
        s = str(item).strip()
        if not s:
            continue
        rm = _TASK_ID_RANGE_RE.fullmatch(s)
        if rm:
            p1, s_i, p2, e_i = rm.group(1), int(rm.group(2)), rm.group(3), int(rm.group(4))
            if (not p2 or p2 == p1) and 0 <= e_i - s_i <= 50:
                for n in range(s_i, e_i + 1):
                    tokens.append(f"{p1}.{n}")
                continue
        tokens.append(s)
    # Deduplicate preserving order
    out: list[str] = []
    for t in tokens:
        if t not in out:
            out.append(t)
    return out


def _normalize_commit_arg(ctx: SddContext, commit: str, eff_lang: str) -> str:
    mode = ctx.git_mode()
    c_raw = commit.strip()
    c_low = c_raw.lower()
    if not c_raw or c_low == "with-code":
        if mode == "none":
            return "not committed: project without git" if eff_lang == "en" else "не коммитилось: проект без git"
        if mode == "local-only":
            h7 = (ctx.run_git("rev-parse", "--short=7", "HEAD") or "").strip()
            if h7:
                return f"local tracking (HEAD {h7})" if eff_lang == "en" else f"локальный трекинг (HEAD {h7})"
            return "local tracking" if eff_lang == "en" else "локальный трекинг"
        return "committed with the code" if eff_lang == "en" else "записывается с кодом"
    if c_low in ("none", "no", "skip", "uncommitted"):
        if mode == "none":
            return "not committed: project without git" if eff_lang == "en" else "не коммитилось: проект без git"
        return "not committed" if eff_lang == "en" else "не коммитилось"
    if re.fullmatch(r"[0-9a-fA-F]{7,40}", c_raw):
        return f"`{c_raw.lower()[:7]}`"
    if re.match(
        r"^(?:не коммитилось(?:\s*:.*)?|not committed(?:\s*:.*)?|локальный(?:\s+.*)?|local(?:\s+.*)?|"
        r"записывается с кодом|committed with the code)$",
        c_raw,
        re.I,
    ):
        return c_raw
    if SHA_RE.search(c_raw):
        return c_raw
    die(
        f'невалидное значение --commit: "{c_raw}". '
        'Допустимо: with-code (дефолт), <sha 7–40 hex>, none/uncommitted, '
        '"не коммитилось: <причина>", "not committed: <reason>", "локальный трекинг".'
    )
    return c_raw


def _print_compact_validate(ctx: SddContext, verbose: bool = False) -> None:
    """Print compact 1-line (or top-3 findings) validation verdict right after log/decide."""
    n_err, n_warn, msgs, hints = run_validate(ctx)
    if n_err == 0 and n_warn == 0:
        print("Валидатор: OK (0 ошибок, 0 предупреждений)")
        return
    if verbose:
        for m in msgs:
            print(m)
        for h in hints:
            print(h)
        print(f"Валидатор: ошибок {n_err}, предупреждений {n_warn}.")
        return
    ordered = [m for m in msgs if m.startswith("ОШИБКА:")] + [m for m in msgs if not m.startswith("ОШИБКА:")]
    print(f"Валидатор: ошибок {n_err}, предупреждений {n_warn} (разбор: sdd.py validate):")
    for m in ordered[:3]:
        print(f"  - {m}")
    if len(ordered) > 3:
        print(f"  …и ещё {len(ordered) - 3} (см. sdd.py validate)")


def cmd_log(
    ctx: SddContext,
    title: str,
    done_text: str = "",
    commit: str = "",
    verified: str = "",
    decisions: str = "",
    closed_plan: str = "",
    kb: str = "",
    done_ids: list[str] | None = None,
    done_raw: str = "",
    ops: bool = False,
    date_override: str = "",
    position: str = "",
    next_step: str = "",
    no_validate: bool = False,
    validate_verbose: bool = False,
) -> None:
    if not ctx.worklog.is_file():
        die("Нет docs/sdd-power/WORKLOG.md — запусти sdd.py setup")

    # Smart disambiguation: if prose was passed into --done and --done-text is empty, treat it as done_text
    if not done_text.strip() and done_raw.strip() and not _looks_like_task_id_list(done_raw):
        done_text = done_raw.strip()
        done_ids = None
        print('Подсказка: текст из --done принят как --done-text; для ID задач используй --tasks "1.1,1.2".')
    elif done_ids is None and done_raw.strip():
        done_ids = _expand_task_ids(done_raw)

    if not title:
        die('нужен заголовок: sdd.py log --title "12.1 Что сделано" --done-text "..."')
    if not done_text.strip():
        die(
            'нужно описание сделанного (--done-text "..." или --did "..."): '
            "пустые записи-заглушки в WORKLOG запрещены."
        )
    if ops and not OPS_TAG_RE.search(title):
        title = f"[ops] {title}"
    ts = date_override or now_str()
    d = ts[:10]
    eff_lang = ctx.trk_lang()
    c_val = _normalize_commit_arg(ctx, commit, eff_lang)

    if eff_lang == "en":
        entry_lines = [
            f"## [{ts}] — {title}",
            "",
            f"- **Done:** {done_text}",
            f"- **Commit:** {c_val}",
            f"- **Verified:** {verified or 'see output'}",
        ]
        if decisions:
            entry_lines.append(f"- **Decisions and reasons:** {decisions}")
        entry_lines.append(f"- **Closed in PLAN.md:** {closed_plan or 'none'}")
        entry_lines.append(f"- **Lesson / pattern for KB:** {kb or 'none'}")
    else:
        entry_lines = [
            f"## [{ts}] — {title}",
            "",
            f"- **Что сделано:** {done_text}",
            f"- **Коммит:** {c_val}",
            f"- **Проверено:** {verified or 'см. вывод проверки'}",
        ]
        if decisions:
            entry_lines.append(f"- **Решения и причины:** {decisions}")
        entry_lines.append(f"- **Закрыто в PLAN.md:** {closed_plan or 'нет'}")
        entry_lines.append(f"- **Урок / решение для базы:** {kb or 'нет'}")

    block = "\n".join(entry_lines) + "\n"
    old_txt = read_text(ctx.worklog)
    old_bytes = len(old_txt.encode("utf-8"))

    # Insert in descending timestamp order (no chronological inversions even with --date or concurrent sessions)
    lines = old_txt.splitlines()
    insert_idx: int | None = None
    in_com = False
    for idx, line in enumerate(lines):
        if in_com or "<!--" in line:
            in_com = "-->" not in line
            continue
        if line.startswith("## [") and is_date_prefix(line[4:]):
            cur_ts = line[4:20].rstrip("]").strip()
            if ts >= cur_ts:
                insert_idx = idx
                break
    if insert_idx is None:
        # Either no dated entries yet, or ts is older than every existing entry
        first_dated: int | None = None
        in_com = False
        for idx, line in enumerate(lines):
            if in_com or "<!--" in line:
                in_com = "-->" not in line
                continue
            if line.startswith("## [") and is_date_prefix(line[4:]):
                first_dated = idx
                break
        if first_dated is None:
            for idx, line in enumerate(lines):
                if re.match(r"^---+$", line):
                    insert_idx = idx + 1
                    break
        else:
            insert_idx = len(lines)
    if insert_idx is None:
        new_txt = old_txt.rstrip("\n") + "\n\n" + block
    else:
        before = "\n".join(lines[:insert_idx]).rstrip("\n")
        after = "\n".join(lines[insert_idx:]).lstrip("\n")
        new_txt = before + "\n\n" + block + ("\n" + after if after else "")
        if not new_txt.endswith("\n"):
            new_txt += "\n"

    new_bytes = len(new_txt.encode("utf-8"))
    if new_bytes <= old_bytes:
        die(f"Аварийная защита: новый WORKLOG.md ({new_bytes} Б) не больше старого ({old_bytes} Б) — запись отменена!")

    write_text_atomic(ctx.worklog, new_txt)
    tl_upd = update_plan_and_timeline_dates(
        ctx, d, ts, done_ids=done_ids, update_timeline=False, position=position, next_step=next_step
    )
    done_note = f"; отмечены [x]: {', '.join(done_ids)}" if done_ids else ""
    tl_note = " и TIMELINE.md" if tl_upd else " (TIMELINE.md не тронут — обнови «Текущее положение» или передай --position)"
    print(f"Запись добавлена в docs/sdd-power/WORKLOG.md ({ts}){done_note}; PLAN.md обновлён{tl_note}.")
    if not no_validate:
        _print_compact_validate(ctx, verbose=validate_verbose)


def _escape_md_cell(s: str) -> str:
    return s.replace("\r", " ").replace("\n", " ").replace("|", r"\|").strip()


def cmd_decide(
    ctx: SddContext,
    topic: str,
    decision: str,
    lock: bool = False,
    supersedes: list[str] | None = None,
    source: str = "",
    date_override: str = "",
    no_validate: bool = False,
    validate_verbose: bool = False,
) -> None:
    if not ctx.sdd.is_dir():
        die("Нет docs/sdd-power/ — запусти sdd.py setup")
    if not topic.strip():
        die('нужна область решения: sdd.py decide --topic "Affiliate /go/" --decision "..." [--lock]')
    if not decision.strip():
        die('нужен текст решения: sdd.py decide --topic "..." --decision "..." [--lock]')

    eff_lang = ctx.trk_lang()
    if not ctx.decisions.is_file():
        tpl = ctx.assets_dir / "DECISIONS.template.md"
        nm = ctx.get_conf("project") or ctx.root.name
        if tpl.is_file():
            ph_name = "<project name>" if eff_lang == "en" else "<название проекта>"
            write_text_atomic(ctx.decisions, read_text(tpl).replace(ph_name, nm))
        else:
            hdr = (
                f"# DECISIONS — {nm}\n\n---\n\n"
                "| ID | Date & Time | Area | Decision & Invariant | Status | Source |\n"
                "|---|---|---|---|---|---|\n"
                if eff_lang == "en"
                else f"# DECISIONS — {nm}\n\n---\n\n"
                "| ID | Дата и время | Область | Решение и инвариант | Статус | Источник |\n"
                "|---|---|---|---|---|---|\n"
            )
            write_text_atomic(ctx.decisions, hdr)

    old_txt = read_text(ctx.decisions)
    existing = parse_decisions(old_txt)
    max_num = 0
    existing_ids: set[str] = set()
    for r in existing:
        existing_ids.add(r["id"])
        try:
            max_num = max(max_num, int(r["id"].split("-")[1]))
        except Exception:
            pass
    new_id = f"D-{max_num + 1:03d}"

    sup_list = [s.strip().upper() for s in (supersedes or []) if s.strip()]
    missing_sup = [s for s in sup_list if s not in existing_ids]
    if missing_sup:
        die(f"Не найдены решения для --supersedes: {', '.join(missing_sup)} (проверь `sdd.py decisions --all`)")

    ts = date_override or now_str()
    status_val = "locked" if lock else "active"
    src_val = source.strip() or ("owner" if lock and eff_lang == "en" else ("владелец" if lock else "session"))
    new_row = (
        f"| {new_id} | {_escape_md_cell(ts)} | {_escape_md_cell(topic)} | "
        f"{_escape_md_cell(decision)} | {status_val} | {_escape_md_cell(src_val)} |"
    )

    lines = old_txt.splitlines()
    # Update superseded rows in-place & drop template placeholder row D-000
    cleaned: list[str] = []
    for line in lines:
        if line.lstrip().startswith("|"):
            cols = _split_md_row(line)
            if cols and cols[0].strip().strip("`") == "D-000":
                continue
            if cols and len(cols) >= 5 and cols[0].strip().strip("`") in sup_list:
                cols[4] = f"superseded by {new_id}"
                while len(cols) < 6:
                    cols.append("")
                line = "| " + " | ".join(_escape_md_cell(c) for c in cols[:6]) + " |"
        cleaned.append(line)

    # Find insertion spot inside table (descending by timestamp, right after separator row)
    sep_idx: int | None = None
    insert_idx: int | None = None
    for i, line in enumerate(cleaned):
        if sep_idx is None and re.match(r"^\s*\|[-:| ]+\|?\s*$", line):
            sep_idx = i
            continue
        if sep_idx is not None:
            if not line.lstrip().startswith("|"):
                insert_idx = i
                break
            cols = _split_md_row(line)
            row_ts = cols[1].strip() if len(cols) > 1 else ""
            if not row_ts or ts >= row_ts:
                insert_idx = i
                break
    if sep_idx is None:
        cleaned.extend(
            [
                "",
                "| ID | Дата и время | Область | Решение и инвариант | Статус | Источник |",
                "|---|---|---|---|---|---|",
                new_row,
            ]
        )
    elif insert_idx is None:
        cleaned.append(new_row)
    else:
        cleaned.insert(insert_idx, new_row)

    write_text_atomic(ctx.decisions, "\n".join(cleaned).rstrip("\n") + "\n")
    sup_note = f" (перекрыты: {', '.join(sup_list)})" if sup_list else ""
    print(f"Решение {new_id} [{status_val}] записано в docs/sdd-power/DECISIONS.md ({ts}){sup_note}.")
    if not no_validate:
        _print_compact_validate(ctx, verbose=validate_verbose)


def cmd_decisions(ctx: SddContext, show_all: bool = False) -> None:
    if not ctx.decisions.is_file():
        print("Нет docs/sdd-power/DECISIONS.md — создай через `sdd.py setup` или `sdd.py decide`.")
        return
    rows = parse_decisions(read_text(ctx.decisions))
    if not rows:
        print("В docs/sdd-power/DECISIONS.md пока нет записей.")
        return
    filtered = rows if show_all else [r for r in rows if r["is_active"]]
    filtered.sort(key=lambda r: (r["ts"], r["id"]), reverse=True)
    hdr = "Все решения" if show_all else "Активные и закреплённые решения"
    print(f"== {hdr} ({len(filtered)} из {len(rows)}): {ctx.decisions}")
    for r in filtered:
        tag = "[LOCKED]" if r["is_locked"] else (f"[{r['status']}]" if r["is_superseded"] else "[active]")
        src = f" ({r['source']})" if r["source"] else ""
        print(f"- {tag} {r['id']} ({r['ts']}) [{r['topic']}]: {r['decision']}{src}")


def _insert_into_md_section(text: str, section: str, entry_block: str, placeholder_re: re.Pattern) -> str:
    """Insert entry_block at the end of '## <section>' (creating it if missing), removing template placeholders."""
    lines = text.splitlines()
    # Strip template placeholder sections/lines after '---'
    cleaned: list[str] = []
    started = False
    skip_ph_sec = False
    for line in lines:
        if not started:
            cleaned.append(line)
            if re.match(r"^---+$", line):
                started = True
            continue
        if line.startswith("## <"):
            skip_ph_sec = True
            continue
        if skip_ph_sec:
            if line.startswith("## "):
                skip_ph_sec = False
            else:
                continue
        if placeholder_re.search(line):
            continue
        cleaned.append(line)

    sec_hdr = f"## {section}"
    sec_low = sec_hdr.lower()
    sec_idx: int | None = None
    next_sec_idx: int | None = None
    for i, line in enumerate(cleaned):
        if line.strip().lower() == sec_low:
            sec_idx = i
            continue
        if sec_idx is not None and line.startswith("## "):
            next_sec_idx = i
            break

    entry_lines = entry_block.rstrip("\n").splitlines()
    if sec_idx is None:
        while cleaned and not cleaned[-1].strip():
            cleaned.pop()
        cleaned.extend(["", sec_hdr, "", *entry_lines])
    else:
        ins = next_sec_idx if next_sec_idx is not None else len(cleaned)
        while ins > sec_idx + 1 and not cleaned[ins - 1].strip():
            ins -= 1
        # Insert entry right after last non-blank line in section
        prefix = cleaned[:ins]
        suffix = cleaned[ins:]
        if prefix and prefix[-1] == sec_hdr:
            prefix.append("")
        cleaned = prefix + entry_lines + ([""] + suffix if suffix and suffix[0].strip() else suffix)

    return "\n".join(cleaned).rstrip("\n") + "\n"


def cmd_lesson(
    ctx: SddContext,
    rule: str,
    reason: str,
    section: str = "",
    force: bool = False,
) -> None:
    if not ctx.sdd.is_dir():
        die("Нет docs/sdd-power/ — запусти sdd.py setup")
    r_txt = rule.strip()
    rs_txt = reason.strip()
    if not r_txt:
        die('нужно правило: sdd.py lesson --rule "..." --reason "..." [--section "Общее"]')
    if not rs_txt:
        die('нужна причина со ссылкой на WORKLOG/коммит/расхождение: sdd.py lesson --rule "..." --reason "..."')
    if len(r_txt) < 15:
        die(f"Правило слишком короткое ({len(r_txt)} символов, минимум 15): сформулируй конкретное действие.")
    if len(r_txt) > 650:
        die(
            f"Правило слишком длинное ({len(r_txt)} символов при норме ≤ 650): "
            "разбей на отдельные правила или подними общее в библиотеку (`sdd.py promote`)."
        )
    if r_txt.count("`") % 2 == 1:
        die("Непарные обратные кавычки (`) в тексте --rule — исправь форматирование.")

    eff_lang = ctx.trk_lang()
    if not ctx.lessons.is_file():
        tpl = ctx.assets_dir / "LESSONS.template.md"
        nm = ctx.get_conf("project") or ctx.root.name
        if tpl.is_file():
            ph_name = "<project name>" if eff_lang == "en" else "<название проекта>"
            write_text_atomic(ctx.lessons, read_text(tpl).replace(ph_name, nm))
        else:
            write_text_atomic(ctx.lessons, f"# LESSONS — {nm}\n\n---\n")

    old_txt = read_text(ctx.lessons)
    cur_rules = sum(
        1
        for line in old_txt.splitlines()
        if (m := re.search(r"\*\*(?:Правило|Rule):\*\*\s*(.*)$", line)) and not m.group(1).strip().startswith("<")
    )
    sec_name = section.strip() or ("General" if eff_lang == "en" else "Общее")
    if eff_lang == "en":
        entry = f"- **Rule:** {r_txt}\n  **Reason:** {rs_txt}"
    else:
        entry = f"- **Правило:** {r_txt}\n  **Причина:** {rs_txt}"

    new_txt = _insert_into_md_section(
        old_txt,
        sec_name,
        entry,
        re.compile(r"\*\*(?:Правило|Причина|Rule|Reason):\*\*\s*<"),
    )
    new_bytes = len(new_txt.encode("utf-8"))
    if not force:
        if cur_rules + 1 > 20:
            die(
                f"Бюджет LESSONS.md исчерпан ({cur_rules}/20 правил) — консолидируй или подними общие правила "
                "через `sdd.py promote` (или передай --force)."
            )
        if new_bytes > 20480:
            die(
                f"Бюджет LESSONS.md превышен ({new_bytes // 1024} КБ > 20 КБ) — консолидируй или передай --force."
            )
    write_text_atomic(ctx.lessons, new_txt)
    print(f"Урок добавлен в docs/sdd-power/LESSONS.md (раздел «{sec_name}», правил: {cur_rules + 1}/20).")


def cmd_pattern(
    ctx: SddContext,
    signal: str,
    solution: str,
    sample: str,
    verified: str,
    section: str = "",
    force: bool = False,
) -> None:
    if not ctx.sdd.is_dir():
        die("Нет docs/sdd-power/ — запусти sdd.py setup")
    sig = signal.strip()
    sol = solution.strip()
    smp = sample.strip()
    ver = verified.strip()
    if not sig or not sol or not smp or not ver:
        die('нужны все поля: sdd.py pattern --signal "..." --solution "..." --sample "path:line|sha" --verified "..." [--section "Код"]')

    # Validate sample existence unless code: remote or --force
    if ctx.get_conf("code") != "remote" and not force:
        raw_tokens = re.findall(r"`([^`]+)`", smp) or [smp]
        has_commits = bool(ctx.is_git() and ctx.run_git("rev-parse", "HEAD"))
        for tok in raw_tokens:
            if re.search(r"scratchpad|/tmp/|[\\/]Temp[\\/]|AppData", tok, re.I):
                die(f"Образец `{tok}` указывает во временную папку — перенеси образец в проект.")
            if re.fullmatch(r"[0-9a-fA-F]{7,40}", tok):
                if has_commits and ctx.run_git("cat-file", "-e", f"{tok}^{{commit}}") is None:
                    die(f"Коммит-образец `{tok}` не найден в репозитории (или передай --force).")
                continue
            p_cand = re.split(r":[0-9]| ", tok)[0]
            if ("/" in p_cand or "." in p_cand) and not ctx.doc_abs(p_cand).exists():
                die(f"Образец `{p_cand}` не найден в проекте (для удалённого кода укажи code: remote или --force).")

    eff_lang = ctx.trk_lang()
    if not ctx.patterns.is_file():
        tpl = ctx.assets_dir / "PATTERNS.template.md"
        nm = ctx.get_conf("project") or ctx.root.name
        if tpl.is_file():
            ph_name = "<project name>" if eff_lang == "en" else "<название проекта>"
            write_text_atomic(ctx.patterns, read_text(tpl).replace(ph_name, nm))
        else:
            write_text_atomic(ctx.patterns, f"# PATTERNS — {nm}\n\n---\n")

    old_txt = read_text(ctx.patterns)
    cur_cnt = sum(
        1
        for line in old_txt.splitlines()
        if (m := re.match(r"^- \*\*(?:Сигнал|Signal):\*\*\s*(.*)$", line)) and not m.group(1).lstrip().startswith("<")
    )
    sec_name = section.strip() or ("Code" if eff_lang == "en" else "Код")
    smp_fmt = smp if "`" in smp else f"`{smp}`"
    if eff_lang == "en":
        entry = f"- **Signal:** {sig} → **Solution:** {sol} · **Sample:** {smp_fmt} · **Verified:** {ver}"
    else:
        entry = f"- **Сигнал:** {sig} → **Решение:** {sol} · **Образец:** {smp_fmt} · **Проверено:** {ver}"

    new_txt = _insert_into_md_section(
        old_txt,
        sec_name,
        entry,
        re.compile(r"\*\*(?:Сигнал|Signal):\*\*\s*<"),
    )
    new_bytes = len(new_txt.encode("utf-8"))
    if not force:
        if cur_cnt + 1 > 25:
            die(
                f"Бюджет PATTERNS.md исчерпан ({cur_cnt}/25 решений) — консолидируй или подними общие "
                "через `sdd.py promote` (или передай --force)."
            )
        if new_bytes > 10240:
            die(
                f"Бюджет PATTERNS.md превышен ({new_bytes // 1024} КБ > 10 КБ) — консолидируй или передай --force."
            )
    write_text_atomic(ctx.patterns, new_txt)
    print(f"Паттерн добавлен в docs/sdd-power/PATTERNS.md (раздел «{sec_name}», решений: {cur_cnt + 1}/25).")


def cmd_tag(ctx: SddContext, stage_id: str, force: bool = False) -> None:
    if not stage_id:
        die("нужно: sdd.py tag <ID> [--force]")
    gmode = ctx.git_mode()
    if gmode != "tracked":
        print(f"Тег `stage/{stage_id}` не требуется в режиме git_mode={gmode}.")
        return
    if not ctx.run_git("rev-parse", "HEAD"):
        print("Отказ: в репозитории ещё нет коммитов (HEAD отсутствует).", file=sys.stderr)
        sys.exit(1)
    sums = sorted(ctx.stages.glob(f"{stage_id}-*.md")) if ctx.stages.is_dir() else []
    if not sums:
        print(f"Отказ: не найдено саммари docs/sdd-power/stages/{stage_id}-*.md.", file=sys.stderr)
        sys.exit(1)
    sum_path = sums[0]
    sum_rel = ctx.rel(sum_path)
    in_head = bool((ctx.run_git("ls-tree", "HEAD", "--", sum_rel) or "").strip())
    dirty = bool((ctx.run_git("status", "--porcelain", "--", sum_rel) or "").strip())
    if not in_head or dirty:
        print(
            f"Отказ: саммари {sum_rel} не закоммичено в HEAD (или имеет незакоммиченные правки). "
            f'Сначала выполни: git add docs/sdd-power/ && git commit -m "chore(sdd): close stage {stage_id}"',
            file=sys.stderr,
        )
        sys.exit(1)
    existing = (ctx.run_git("tag", "-l", f"stage/{stage_id}") or "").strip()
    if existing and not force:
        print(f"Git-тег `stage/{stage_id}` уже существует (для перевешивания используй --force).")
        return
    args = ("tag", "-f", f"stage/{stage_id}") if force else ("tag", f"stage/{stage_id}")
    res = ctx.run_git(*args)
    if res is None:
        print(f"Отказ: не удалось создать git-тег `stage/{stage_id}`.", file=sys.stderr)
        sys.exit(1)
    head7 = (ctx.run_git("rev-parse", "--short=7", "HEAD") or "").strip()
    print(f"Создан git-тег: `stage/{stage_id}` (на HEAD {head7}).")


def cmd_close(
    ctx: SddContext,
    stage_id: str,
    slug: str,
    force: bool = False,
    no_tag: bool = False,
    commit: bool = False,
) -> None:
    if not stage_id:
        die("нужно: sdd.py close <ID> <slug> [--commit] [--force] [--no-tag]")
    if not ctx.plan.is_file():
        die(f"нет {ctx.plan}")

    plan = parse_plan(read_text(ctx.plan))
    if stage_id not in plan["stages"]:
        print(f"Отказ: в PLAN.md нет этапа {stage_id} — проверь номер.", file=sys.stderr)
        sys.exit(2)

    sums = sorted(ctx.stages.glob(f"{stage_id}-*.md")) if ctx.stages.is_dir() else []
    if not sums:
        if not slug:
            die("нужно: sdd.py close <ID> <slug> [--commit] [--force] [--no-tag]")
        sum_path = cmd_stage(ctx, stage_id, slug)
        print(
            f"Этап {stage_id} НЕ закрыт: создан шаблон саммари {ctx.rel(sum_path)}. "
            f"Заполни саммари и повтори: sdd.py close {stage_id} {slug}"
        )
        sys.exit(2)

    sum_path = sums[0]
    if not slug:
        slug = sum_path.stem[len(stage_id) + 1 :] if sum_path.stem.startswith(f"{stage_id}-") else sum_path.stem

    phs = _summary_placeholders(sum_path)
    if phs:
        if not force:
            print(
                f"Отказ: саммари {ctx.rel(sum_path)} содержит незаполненные заглушки шаблона: "
                f"{', '.join(phs)}. Заполни разделы саммари и повтори `sdd.py close {stage_id} {slug}` "
                "(или передай --force).",
                file=sys.stderr,
            )
            sys.exit(2)
        print(f"ПРЕДУПРЕЖДЕНИЕ: закрытие по --force с незаполненными заглушками в {ctx.rel(sum_path)}: {', '.join(phs)}.")

    # If --commit requested, verify no extraneous staged files BEFORE mutating files!
    gmode = ctx.git_mode()
    if commit and gmode == "tracked":
        gtop = ctx.git_toplevel() or ctx.root
        sdd_prefix = ctx.sdd_rel_in_git()
        staged = [
            f.strip()
            for f in (ctx.run_git_at(gtop, "diff", "--cached", "--name-only") or "").splitlines()
            if f.strip()
        ]
        extra = [f for f in staged if not f.startswith(sdd_prefix)]
        if extra:
            print(
                f"Отказ --commit: в git-индексе (staged) лежат посторонние файлы вне {sdd_prefix}: "
                f"{', '.join(extra[:5])}. Сначала закоммить или сними их с индекса (`git reset`).",
                file=sys.stderr,
            )
            sys.exit(2)

    ok = cmd_archive_tasks(ctx, stage_id, force=force)
    if not ok:
        sys.exit(2)

    # Update TIMELINE.md row + dates
    td = today_str()
    eff_lang = ctx.trk_lang()
    done_word = "completed" if eff_lang == "en" else "завершён"
    if ctx.timeline.is_file():
        lines = read_text(ctx.timeline).splitlines()
        row_re = re.compile(rf"^\|\s*{re.escape(stage_id)}\.")
        for i, line in enumerate(lines):
            if row_re.match(line):
                cols = [c.strip() for c in line.strip().strip("|").split("|")]
                while len(cols) < 6:
                    cols.append("")
                cols[1] = done_word
                if not cols[2] or cols[2] in ("—", "-"):
                    cols[2] = td
                cols[3] = td
                cols[4] = f"`stages/{sum_path.name}`"
                lines[i] = "| " + " | ".join(cols) + " |"
            elif line.startswith("**Обновлено:**"):
                lines[i] = f"**Обновлено:** {td}"
            elif line.startswith("**Updated:**"):
                lines[i] = f"**Updated:** {td}"
        write_text_atomic(ctx.timeline, "\n".join(lines) + "\n")
        print(f"TIMELINE.md обновлён: этап {stage_id} → `{done_word}`, саммари `stages/{sum_path.name}`.")

    update_plan_and_timeline_dates(ctx, td, now_str(), update_timeline=True)
    pruned = prune_backups(ctx, keep=5)
    if pruned:
        print(f"Очищено старых бэкапов в .bak/: {pruned} (оставлены последние 5).")

    if gmode == "tracked" and not no_tag and ctx.git_toplevel() == ctx.root:
        if commit:
            ctx.run_git("add", "docs/sdd-power")
            st_sdd = (ctx.run_git("diff", "--cached", "--name-only") or "").strip()
            if st_sdd:
                res_c = ctx.run_git("commit", "-m", f"chore(sdd): close stage {stage_id} ({slug})")
                if res_c is None:
                    die("Отказ --commit: не удалось выполнить `git commit` для docs/sdd-power/.")
                head7 = (ctx.run_git("rev-parse", "--short=7", "HEAD") or "").strip()
                print(f"Закрытие закоммичено ({head7}): chore(sdd): close stage {stage_id} ({slug}).")
            cmd_tag(ctx, stage_id, force=force)
        else:
            print(
                f"Git-тег `stage/{stage_id}` НЕ поставлен на старый HEAD. "
                "Закоммить закрытие и поставь тег на новый HEAD:"
            )
            print(
                f'  git add docs/sdd-power/ && git commit -m "chore(sdd): close stage {stage_id} ({slug})" '
                f'&& python "{ctx.script_path}" tag {stage_id}'
            )
    elif gmode != "tracked":
        print(f"Режим git_mode={gmode}: git-тег `stage/{stage_id}` не требуется.")

    print()
    cmd_validate(ctx)


def cmd_doctor(ctx: SddContext, fix: bool = False) -> None:
    if not ctx.sdd.is_dir():
        die("Нет docs/sdd-power/ — запусти sdd.py setup")
    print(f"== sdd-power doctor ({'fix' if fix else 'check'}): {ctx.root}")
    issues: list[str] = []
    fixed: list[str] = []
    bak_dir = ctx.sdd / ".bak"
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")

    # 1. WORKLOG date inversions
    if ctx.worklog.is_file():
        wl_txt = read_text(ctx.worklog)
        lines = wl_txt.splitlines()
        preamble: list[str] = []
        blocks: list[tuple[str, int, list[str]]] = []
        cur_ts = ""
        cur_lines: list[str] = []
        in_com = False
        seen_dated = False
        for line in lines:
            if in_com or "<!--" in line:
                in_com = "-->" not in line
                (cur_lines if seen_dated else preamble).append(line)
                continue
            if line.startswith("## [") and is_date_prefix(line[4:]):
                if seen_dated:
                    blocks.append((cur_ts, len(blocks), cur_lines))
                seen_dated = True
                cur_ts = line[4:20].rstrip("]").strip()
                cur_lines = [line]
                continue
            (cur_lines if seen_dated else preamble).append(line)
        if seen_dated:
            blocks.append((cur_ts, len(blocks), cur_lines))

        inv_cnt = sum(1 for i in range(1, len(blocks)) if blocks[i][0] > blocks[i - 1][0])
        if inv_cnt > 0:
            issues.append(f"WORKLOG.md: инверсий хронологии — {inv_cnt}")
            if fix:
                bak_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ctx.worklog, bak_dir / f"WORKLOG.doctor-{stamp}.md")
                # Sort descending by ts, preserving original relative order on ties
                sorted_blocks = sorted(blocks, key=lambda b: b[0], reverse=True)
                pre_txt = "\n".join(preamble).rstrip("\n")
                body_txt = "\n\n".join("\n".join(b[2]).strip() for b in sorted_blocks)
                new_wl = (pre_txt + "\n\n" + body_txt + "\n") if pre_txt else (body_txt + "\n")
                write_text_atomic(ctx.worklog, new_wl)
                fixed.append(f"WORKLOG.md: пересортировано записей ({len(blocks)}), устранено инверсий: {inv_cnt} (бэкап в .bak/)")

    # 2. Stale PLAN.md / TIMELINE.md header dates vs newest WORKLOG entry
    entries = parse_worklog_entries(read_text(ctx.worklog)) if ctx.worklog.is_file() else []
    newest_ts = max((e["ts"] for e in entries if is_date_prefix(e["ts"])), default="")
    nd = newest_ts[:10] if newest_ts else ""
    if nd and ctx.plan.is_file():
        plan = parse_plan(read_text(ctx.plan))
        if plan["updated"] and plan["updated"] < nd:
            issues.append(f"PLAN.md: устаревшая дата шапки ({plan['updated']} < {nd})")
            if fix:
                update_plan_and_timeline_dates(ctx, nd, newest_ts, update_timeline=False)
                fixed.append(f"PLAN.md: дата шапки обновлена до {newest_ts}")
    if nd and ctx.timeline.is_file():
        tl = parse_timeline(read_text(ctx.timeline))
        if tl["order"] and (not tl["updated"] or tl["updated"] < nd):
            issues.append(f"TIMELINE.md: устаревшая/отсутствующая дата шапки ({tl['updated'] or 'нет'} < {nd})")
            if fix:
                update_plan_and_timeline_dates(ctx, nd, newest_ts, update_timeline=True)
                fixed.append(f"TIMELINE.md: дата «Обновлено» синхронизирована до {nd}")

    # 3. Snapshot date mismatch between PLAN.md and config.yml
    if ctx.plan.is_file():
        ptxt = read_text(ctx.plan)
        pm = re.search(r"((?:снимок от|snapshot of)\s+)([^ ,;)\n]+)", ptxt)
        cdate = ctx.get_conf(ctx.snap_key())
        if pm and cdate and pm.group(2).strip() != cdate and not pm.group(2).strip().startswith("<"):
            issues.append(f"PLAN.md: дата снимка ({pm.group(2).strip()}) != config.yml ({cdate})")
            if fix:
                new_ptxt = ptxt[: pm.start(2)] + cdate + ptxt[pm.end(2) :]
                write_text_atomic(ctx.plan, new_ptxt)
                fixed.append(f"PLAN.md: дата снимка синхронизирована с config.yml ({cdate})")

    # 4. Missing DECISIONS.md
    if not ctx.decisions.is_file():
        issues.append("DECISIONS.md: файл отсутствует")
        if fix:
            eff_lang = ctx.trk_lang()
            tpl = ctx.assets_dir / "DECISIONS.template.md"
            nm = ctx.get_conf("project") or ctx.root.name
            if tpl.is_file():
                ph_name = "<project name>" if eff_lang == "en" else "<название проекта>"
                write_text_atomic(ctx.decisions, read_text(tpl).replace(ph_name, nm))
            else:
                hdr = (
                    f"# DECISIONS — {nm}\n\n---\n\n"
                    "| ID | Date & Time | Area | Decision & Invariant | Status | Source |\n"
                    "|---|---|---|---|---|---|\n"
                    if eff_lang == "en"
                    else f"# DECISIONS — {nm}\n\n---\n\n"
                    "| ID | Дата и время | Область | Решение и инвариант | Статус | Источник |\n"
                    "|---|---|---|---|---|---|\n"
                )
                write_text_atomic(ctx.decisions, hdr)
            fixed.append("DECISIONS.md: создан")

    # 5. Legacy docs/sdd-power/.seen-commit inside working tree
    if ctx.seen_file.is_file() and ctx.is_git():
        issues.append("docs/sdd-power/.seen-commit: устаревшая закладка внутри рабочего дерева")
        if fix:
            sp = ctx.seen_file_path()
            if sp and not sp.is_file():
                sha_old = read_text(ctx.seen_file).strip()
                if sha_old:
                    write_text_atomic(sp, sha_old + "\n")
            try:
                ctx.seen_file.unlink()
            except Exception:
                pass
            fixed.append(f"Закладка перенесена в {sp} и удалена из docs/sdd-power/.seen-commit")

    # 6. Excess .bak/ files (> 5)
    if bak_dir.is_dir():
        bak_files = list(bak_dir.glob("*"))
        if len(bak_files) > 5:
            issues.append(f".bak/: накопилось {len(bak_files)} резервных копий (лимит 5)")
            if fix:
                pruned = prune_backups(ctx, keep=5)
                fixed.append(f".bak/: удалено {pruned} старых копий (оставлены 5)")

    if not issues:
        print("Проблем для doctor не обнаружено.")
        return
    for it in issues:
        print(f"  [!] {it}")
    if fix:
        print("\nИсправлено:")
        for fx in fixed:
            print(f"  [ok] {fx}")
        n_err, n_warn, _, _ = run_validate(ctx)
        print(f"\nВалидатор после doctor --fix: ошибок {n_err}, предупреждений {n_warn}.")
    else:
        print("\nЗапусти `sdd.py doctor --fix` для автоматического исправления (с бэкапами в .bak/).")


def cmd_compact(ctx: SddContext, keep: int = 50, days: int = 60, dry_run: bool = False) -> None:
    if not ctx.sdd.is_dir():
        die("Нет docs/sdd-power/")
    cutoff = (dt.datetime.now() - dt.timedelta(days=days)).strftime("%Y-%m-%d")
    bak_dir = ctx.sdd / ".bak"

    # 1. Rotate old WORKLOG.md entries
    wl_txt = read_text(ctx.worklog)
    lines = wl_txt.splitlines()
    # Split WORKLOG into preamble + blocks starting at dated '## ['
    blocks: list[tuple[str, str, list[str]]] = []  # (date, hdr, block_lines)
    preamble: list[str] = []
    cur_date = ""
    cur_hdr = ""
    cur_lines: list[str] = []
    in_com = False
    seen_first_dated = False
    for line in lines:
        if in_com or "<!--" in line:
            in_com = "-->" not in line
            (cur_lines if seen_first_dated else preamble).append(line)
            continue
        if line.startswith("## [") and is_date_prefix(line[4:]):
            if seen_first_dated:
                blocks.append((cur_date, cur_hdr, cur_lines))
            seen_first_dated = True
            cur_date = line[4:14]
            cur_hdr = line
            cur_lines = [line]
            continue
        (cur_lines if seen_first_dated else preamble).append(line)
    if seen_first_dated:
        blocks.append((cur_date, cur_hdr, cur_lines))

    kept_blocks: list[tuple[str, str, list[str]]] = []
    archived_by_year: dict[str, list[tuple[str, str, list[str]]]] = {}
    for idx, blk in enumerate(blocks):
        d, hdr, bl = blk
        if idx < keep or d >= cutoff:
            kept_blocks.append(blk)
        else:
            yr = d[:4] if len(d) >= 4 else "old"
            archived_by_year.setdefault(yr, []).append(blk)

    archived_wl_count = sum(len(v) for v in archived_by_year.values())
    if archived_wl_count > 0:
        if dry_run:
            print(f"[dry-run] WORKLOG.md: к переносу в archive/WORKLOG-*.md — {archived_wl_count} записей (останется {len(kept_blocks)}).")
        else:
            bak_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ctx.worklog, bak_dir / f"WORKLOG.{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.md")
            ctx.archive.mkdir(parents=True, exist_ok=True)
            for yr, yblocks in sorted(archived_by_year.items()):
                ap = ctx.archive / f"WORKLOG-{yr}.md"
                chunk = "\n\n".join("\n".join(b[2]).strip() for b in yblocks)
                if ap.is_file():
                    old_a = read_text(ap)
                    parts = old_a.split("\n---\n", 1)
                    if len(parts) == 2:
                        new_a = parts[0] + "\n---\n\n" + chunk + "\n\n" + parts[1].lstrip("\n")
                    else:
                        new_a = old_a.rstrip("\n") + "\n\n" + chunk + "\n"
                else:
                    new_a = f"# WORKLOG Archive ({yr})\n\n---\n\n{chunk}\n"
                write_text_atomic(ap, new_a)
            new_wl = "\n".join(preamble).rstrip("\n") + "\n\n" + "\n\n".join("\n".join(b[2]).strip() for b in kept_blocks) + "\n"
            write_text_atomic(ctx.worklog, new_wl)
            print(f"WORKLOG.md: перенесено {archived_wl_count} старых записей в archive/WORKLOG-*.md; осталось {len(kept_blocks)} ({len(new_wl.encode('utf-8'))//1024} КБ).")
    else:
        print(f"WORKLOG.md: ротация не требуется ({len(blocks)} записей, порог keep={keep}, days={days}).")

    # 2. Compact resolved rows in PLAN.md tables
    plan_txt = read_text(ctx.plan)
    p_lines = plan_txt.splitlines()
    new_p_lines: list[str] = []
    moved_rows: list[tuple[str, str]] = []
    sec = ""
    hdr_seen = False
    for line in p_lines:
        if line.startswith("## "):
            sec = line[3:].strip()
            hdr_seen = False
            new_p_lines.append(line)
            continue
        if line.startswith("|"):
            if re.match(r"^\|[-:| ]+\|?\s*$", line) or not hdr_seen or re.search(r"\|\s*<", line):
                if not re.match(r"^\|[-:| ]+\|?\s*$", line) and not hdr_seen:
                    hdr_seen = True
                new_p_lines.append(line)
                continue
            cols = [c.strip() for c in line.strip().strip("|").split("|")]
            st = cols[-1] if cols else ""
            is_resolved = False
            if re.match(r"^(?:Открытые вопросы|Open questions)", sec) and re.search(
                r"реш[её]н[аоы]?|снят[аоы]?|закрыт[аоы]?|отвечен[аоы]?|не актуал|resolved|dropped|closed|answered|obsolete",
                st,
                re.I,
            ):
                is_resolved = True
            elif re.match(r"^(?:Расхождения|Documentation discrepancies)", sec) and re.search(
                r"(?:^|\*\*|\s)(?:исправлен[аоы]?|учтен[аоы]?|вне объёма|закрыт[аоы]?|снят[аоы]?|fixed|accounted|out of scope|closed|resolved)",
                st,
                re.I,
            ):
                is_resolved = True
            elif re.match(r"^(?:Найдено попутно|Noticed along the way)", sec) and (
                (len(cols) >= 2 and cols[1].lstrip().startswith("~~"))
                or re.search(r"сделан[аоы]?|исправлен[аоы]?|закрыт[аоы]?|снят[аоы]?|в задаче|done|fixed|closed|in task", st, re.I)
            ):
                is_resolved = True
            elif re.match(r"^(?:Наблюдения|Observations)", sec) and re.search(
                r"проверен[аоы]?|снят[аоы]?|закрыт[аоы]?|отменен[аоы]?|отменён[аоы]?|в задаче|checked|dropped|closed|cancelled|in task",
                st,
                re.I,
            ):
                is_resolved = True
            if is_resolved:
                moved_rows.append((sec, line))
                continue
        new_p_lines.append(line)

    if moved_rows:
        if dry_run:
            print(f"[dry-run] PLAN.md: к переносу в archive/PLAN-closed.md — {len(moved_rows)} закрытых строк таблиц.")
        else:
            bak_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ctx.plan, bak_dir / f"PLAN.{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.md")
            ctx.archive.mkdir(parents=True, exist_ok=True)
            cp = ctx.archive / "PLAN-closed.md"
            old_c = read_text(cp) if cp.is_file() else "# PLAN Archive — закрытые строки таблиц\n"
            grouped: dict[str, list[str]] = {}
            for s, r in moved_rows:
                grouped.setdefault(s, []).append(r)
            add_chunks = [f"\n## Архив от {today_str()}"]
            for s, rlist in grouped.items():
                add_chunks.append(f"\n### {s}\n" + "\n".join(rlist))
            write_text_atomic(cp, old_c.rstrip("\n") + "\n" + "\n".join(add_chunks) + "\n")
            write_text_atomic(ctx.plan, "\n".join(new_p_lines) + "\n")
            print(f"PLAN.md: перенесено {len(moved_rows)} закрытых строк таблиц в archive/PLAN-closed.md (осталось {len(new_p_lines)} строк).")
    else:
        print("PLAN.md: закрытых строк таблиц для переноса нет.")

    # 3. Prune .bak/
    if dry_run:
        bak_cnt = len(list(bak_dir.glob("*"))) if bak_dir.is_dir() else 0
        print(f"[dry-run] .bak/: файлов сейчас {bak_cnt} (оставим 5).")
    else:
        pruned = prune_backups(ctx, keep=5)
        if pruned:
            print(f".bak/: удалено {pruned} старых резервных копий (оставлены последние 5).")


def cmd_library(ctx: SddContext, stack_arg: str = "") -> None:
    targets = [stack_arg] if stack_arg else (["_common"] + ctx.stacks())
    if not targets:
        print("Стек проекта не задан: sdd.py setup --stack <имя> (или --stack _common|<имя>).")
        return
    shown = False
    for st in targets:
        lf = ctx.lib_root / st / "INDEX.md"
        if lf.is_file():
            print(read_text(lf).rstrip("\n"))
            print()
            shown = True
    if not shown:
        print(f"Библиотека пуста: {ctx.lib_root}")


def cmd_promote(ctx: SddContext, kind: str, text: str, stack_arg: str = "") -> None:
    st_list = [stack_arg] if stack_arg else ctx.stacks()
    st = st_list[0] if st_list else "_common"
    if kind == "lesson":
        sec = "## Ошибки, которые не повторяем"
    elif kind == "pattern":
        sec = "## Проверенные решения"
    else:
        die("нужно --kind lesson|pattern")
    if not text:
        die('нужно --text "одна строка: сигнал → правило/решение"')
    lf = ctx.lib_root / st / "INDEX.md"
    lf.parent.mkdir(parents=True, exist_ok=True)
    if not lf.is_file():
        write_text_atomic(
            lf,
            f"# Библиотека sdd-power — {st}\n\n"
            "Общее для проектов этого стека: одна строка на запись, источник в конце.\n"
            "Читается сводкой brief. Бюджет — 40 строк на раздел.\n\n---\n\n"
            "## Ошибки, которые не повторяем\n\n## Проверенные решения\n",
        )
    old = read_text(lf)
    if f"- {text} —" in old:
        print(f"Уже есть в библиотеке ({st}): {text}")
        return
    proj = ctx.get_conf("project") or ctx.root.name
    new_line = f"- {text} — {proj}, {today_str()}"
    out_lines: list[str] = []
    for line in old.splitlines():
        out_lines.append(line)
        if line == sec:
            out_lines.append(new_line)
    write_text_atomic(lf, "\n".join(out_lines) + "\n")
    # Count items in section
    in_s = False
    cnt = 0
    for line in out_lines:
        if line == sec:
            in_s = True
            continue
        if in_s and line.startswith("## "):
            in_s = False
        if in_s and line.startswith("- "):
            cnt += 1
    print(f"Добавлено в {lf} ({sec}: {cnt})")
    if cnt > 40:
        print(f"ПРЕДУПРЕЖДЕНИЕ: в разделе {cnt} записей при бюджете 40 — консолидируй.")


# ---------------------------------------------------------------------------
# Cross-IDE global hooks management (Antigravity / Claude Code / Codex)
# ---------------------------------------------------------------------------


def _claude_home() -> Path:
    env_dir = os.environ.get("SDD_CLAUDE_HOME", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".claude"


def _codex_home() -> Path:
    env_dir = os.environ.get("SDD_CODEX_HOME", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".codex"


def _antigravity_plugin_dir() -> Path:
    env_dir = os.environ.get("SDD_AG_PLUGIN_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".gemini" / "config" / "plugins" / "sdd-power"


def _is_sdd_hook_cmd(cmd: str) -> bool:
    c = (cmd or "").lower()
    return (
        "sdd-power" in c
        or "commit-guard.sh" in c
        or "hooks_core/adapters/" in c
        or "hooks_core\\adapters\\" in c
    )


def _entry_has_sdd_hook(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    if _is_sdd_hook_cmd(str(entry.get("command") or "")):
        return True
    for h in entry.get("hooks") or []:
        if isinstance(h, dict) and _is_sdd_hook_cmd(str(h.get("command") or "")):
            return True
    return False


def _read_json_dict(path: Path) -> tuple[dict | None, str]:
    if not path.is_file():
        return {}, ""
    try:
        raw = path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, dict):
            return None, f"{path}: корневой JSON не является объектом"
        return data, ""
    except Exception as exc:
        return None, f"{path}: ошибка разбора JSON ({exc})"


def _backup_json_file(path: Path) -> Path | None:
    if not path.is_file():
        return None
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = path.with_name(f"{path.name}.bak-sdd-{stamp}")
    idx = 1
    while bak.exists():
        bak = path.with_name(f"{path.name}.bak-sdd-{stamp}-{idx}")
        idx += 1
    shutil.copy2(path, bak)
    return bak


def _atomic_write_json(path: Path, data: dict) -> None:
    serialized = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    # Validate round-trip before replacing user config
    json.loads(serialized)
    write_text_atomic(path, serialized)


def _configured_events_in_hooks_file(path: Path) -> set[str]:
    data, err = _read_json_dict(path)
    if err or not data:
        return set()
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return set()
    found: set[str] = set()
    for ev, lst in hooks.items():
        if isinstance(lst, list) and any(_entry_has_sdd_hook(item) for item in lst):
            found.add(ev)
    return found


def _claude_global_hooks_installed() -> bool:
    evs = _configured_events_in_hooks_file(_claude_home() / "settings.json")
    return {"SessionStart", "UserPromptSubmit", "PostToolUse", "Stop"}.issubset(evs)


def _codex_global_hooks_installed() -> bool:
    evs = _configured_events_in_hooks_file(_codex_home() / "hooks.json")
    return {"SessionStart", "UserPromptSubmit", "Stop"}.issubset(evs)


def _resolve_adapter_script(ctx: SddContext, ide: str) -> Path:
    if ide == "claude":
        cand = _claude_home() / "skills" / "sdd-power" / "scripts" / "hooks_core" / "adapters" / "claude_code.py"
        if cand.is_file():
            return cand
        return ctx.script_dir / "hooks_core" / "adapters" / "claude_code.py"
    cand = _codex_home() / "skills" / "sdd-power" / "scripts" / "hooks_core" / "adapters" / "codex.py"
    if cand.is_file():
        return cand
    return ctx.script_dir / "hooks_core" / "adapters" / "codex.py"


def _upsert_hook_event(hooks_dict: dict, event: str, matcher: str | None, cmd: str, timeout: int) -> str:
    lst = hooks_dict.setdefault(event, [])
    if not isinstance(lst, list):
        lst = []
        hooks_dict[event] = lst
    for item in lst:
        if not isinstance(item, dict):
            continue
        if matcher and item.get("matcher") != matcher and not _entry_has_sdd_hook(item):
            continue
        for h in item.get("hooks") or []:
            if isinstance(h, dict) and _is_sdd_hook_cmd(str(h.get("command") or "")):
                h.update({"type": "command", "command": cmd, "timeout": timeout})
                if matcher:
                    item["matcher"] = matcher
                return "обновлён"
    entry: dict = {"hooks": [{"type": "command", "command": cmd, "timeout": timeout}]}
    if matcher:
        entry = {"matcher": matcher, **entry}
    lst.append(entry)
    return "добавлен"


def _strip_sdd_hooks(data: dict) -> int:
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return 0
    removed = 0
    for ev in list(hooks.keys()):
        lst = hooks.get(ev)
        if not isinstance(lst, list):
            continue
        new_lst: list = []
        for item in lst:
            if not isinstance(item, dict):
                new_lst.append(item)
                continue
            sub = item.get("hooks")
            if isinstance(sub, list):
                kept_sub = [h for h in sub if not (isinstance(h, dict) and _is_sdd_hook_cmd(str(h.get("command") or "")))]
                removed += len(sub) - len(kept_sub)
                if kept_sub:
                    new_item = dict(item)
                    new_item["hooks"] = kept_sub
                    new_lst.append(new_item)
            elif _entry_has_sdd_hook(item):
                removed += 1
            else:
                new_lst.append(item)
        if new_lst:
            hooks[ev] = new_lst
        else:
            del hooks[ev]
    if not hooks:
        data.pop("hooks", None)
    return removed


def _install_claude_global_hooks(ctx: SddContext) -> None:
    cfg_path = _claude_home() / "settings.json"
    adapter = _resolve_adapter_script(ctx, "claude")
    if not adapter.is_file():
        die(f"Не найден адаптер Claude Code: {adapter} (сначала выполни sync_install.py)")
    data, err = _read_json_dict(cfg_path)
    if err or data is None:
        die(f"Отказ: {err} — файл не изменён.")
    bak = _backup_json_file(cfg_path)
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        die(f"Отказ: поле 'hooks' в {cfg_path} не является объектом.")

    base = f'python -X utf8 "{adapter.resolve().as_posix()}"'
    specs = [
        ("SessionStart", None, f"{base} session-start", 20),
        ("UserPromptSubmit", None, f"{base} user-prompt", 15),
        ("PostToolUse", "Bash", f"{base} post-bash", 15),
        ("Stop", None, f"{base} stop", 15),
    ]
    results = [(ev, _upsert_hook_event(hooks, ev, m, cmd, t)) for ev, m, cmd, t in specs]
    _atomic_write_json(cfg_path, data)
    print(f"Claude Code глобальные хуки установлены в {cfg_path}:")
    if bak:
        print(f"  бэкап: {bak.name}")
    for ev, st_lbl in results:
        print(f"  - {ev}: {st_lbl}")


def _uninstall_claude_global_hooks() -> None:
    cfg_path = _claude_home() / "settings.json"
    if not cfg_path.is_file():
        print(f"Claude Code: {cfg_path} не найден — удалять нечего.")
        return
    data, err = _read_json_dict(cfg_path)
    if err or data is None:
        die(f"Отказ: {err} — файл не изменён.")
    bak = _backup_json_file(cfg_path)
    removed = _strip_sdd_hooks(data)
    if removed == 0:
        if bak and bak.is_file():
            bak.unlink()
        print(f"Claude Code: записей sdd-power в {cfg_path} не найдено.")
        return
    _atomic_write_json(cfg_path, data)
    print(f"Claude Code: удалено записей sdd-power — {removed} из {cfg_path} (бэкап: {bak.name if bak else 'нет'}).")


def _install_codex_global_hooks(ctx: SddContext) -> None:
    cfg_path = _codex_home() / "hooks.json"
    adapter = _resolve_adapter_script(ctx, "codex")
    if not adapter.is_file():
        die(f"Не найден адаптер Codex: {adapter} (сначала выполни sync_install.py)")
    data, err = _read_json_dict(cfg_path)
    if err or data is None:
        die(f"Отказ: {err} — файл не изменён.")
    bak = _backup_json_file(cfg_path)
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        die(f"Отказ: поле 'hooks' в {cfg_path} не является объектом.")

    base = f'python -X utf8 "{adapter.resolve().as_posix()}"'
    specs = [
        ("SessionStart", None, f"{base} session-start", 20),
        ("UserPromptSubmit", None, f"{base} user-prompt", 15),
        ("Stop", None, f"{base} stop", 15),
    ]
    results = [(ev, _upsert_hook_event(hooks, ev, m, cmd, t)) for ev, m, cmd, t in specs]
    _atomic_write_json(cfg_path, data)
    print(f"Codex глобальные хуки установлены в {cfg_path}:")
    if bak:
        print(f"  бэкап: {bak.name}")
    for ev, st_lbl in results:
        print(f"  - {ev}: {st_lbl}")
    print("  Важно: при первом запуске Codex подтверди доверие (trust) к ~/.codex/hooks.json в меню `/hooks`.")


def _uninstall_codex_global_hooks() -> None:
    cfg_path = _codex_home() / "hooks.json"
    if not cfg_path.is_file():
        print(f"Codex: {cfg_path} не найден — удалять нечего.")
        return
    data, err = _read_json_dict(cfg_path)
    if err or data is None:
        die(f"Отказ: {err} — файл не изменён.")
    bak = _backup_json_file(cfg_path)
    removed = _strip_sdd_hooks(data)
    if removed == 0:
        if bak and bak.is_file():
            bak.unlink()
        print(f"Codex: записей sdd-power в {cfg_path} не найдено.")
        return
    _atomic_write_json(cfg_path, data)
    print(f"Codex: удалено записей sdd-power — {removed} из {cfg_path} (бэкап: {bak.name if bak else 'нет'}).")


def _cleanup_project_hooks(ctx: SddContext) -> None:
    print(f"== Очистка устаревшего вендоринга sdd-power: {ctx.root}")
    changed = False

    vend_dir = ctx.root / ".claude" / "sdd-power"
    if vend_dir.is_dir():
        shutil.rmtree(vend_dir)
        print("  удалён каталог: .claude/sdd-power/")
        changed = True

    proj_settings = ctx.root / ".claude" / "settings.json"
    if proj_settings.is_file():
        data, err = _read_json_dict(proj_settings)
        if err or data is None:
            die(f"Отказ: {err} — .claude/settings.json не изменён.")
        removed = _strip_sdd_hooks(data)
        if removed > 0:
            _atomic_write_json(proj_settings, data)
            print(f"  очищено записей sdd-power в .claude/settings.json: {removed} (остальные настройки сохранены, валидный JSON)")
            changed = True

    if ctx.config.is_file() and ctx.get_conf("hooks") == "on" and _claude_global_hooks_installed():
        ctx.set_conf("hooks", "global")
        print("  docs/sdd-power/config.yml: hooks: on → global")
        changed = True

    if not changed:
        print("  устаревших проектных хуков или вендоринга не обнаружено.")


def _print_hooks_status(ctx: SddContext) -> None:
    print(f"== sdd-power hooks status (v{SDD_VERSION})")
    # 1. Antigravity
    ag_dir = _antigravity_plugin_dir()
    ag_json = ag_dir / "hooks.json"
    ag_core = ag_dir / "skills" / "sdd-power" / "scripts" / "hooks_core" / "adapters" / "antigravity.py"
    if ag_json.is_file():
        ag_txt = read_text(ag_json)
        ag_evs = [ev for ev in ("SessionStart", "PreInvocation", "Stop") if f'"{ev}"' in ag_txt]
        core_tag = "hooks_core" if ag_core.is_file() else "legacy"
        ag_state = f"ACTIVE ({', '.join(ag_evs)}; {core_tag})"
    else:
        ag_state = "NOT INSTALLED (нет плагина ~/.gemini/config/plugins/sdd-power/hooks.json)"

    # 2. Claude Code
    cl_json = _claude_home() / "settings.json"
    cl_evs = sorted(_configured_events_in_hooks_file(cl_json))
    cl_adapter = _claude_home() / "skills" / "sdd-power" / "scripts" / "hooks_core" / "adapters" / "claude_code.py"
    if cl_evs:
        miss = [e for e in ("SessionStart", "UserPromptSubmit", "PostToolUse", "Stop") if e not in cl_evs]
        if not miss:
            cl_state = f"ACTIVE ({', '.join(cl_evs)}; {'adapter OK' if cl_adapter.is_file() else 'adapter via repo'})"
        else:
            cl_state = f"PARTIAL ({', '.join(cl_evs)}; не хватает: {', '.join(miss)})"
    else:
        cl_state = "NOT INSTALLED → `sdd.py hooks install --ide claude`"

    # 3. Codex
    cx_json = _codex_home() / "hooks.json"
    cx_evs = sorted(_configured_events_in_hooks_file(cx_json))
    cx_adapter = _codex_home() / "skills" / "sdd-power" / "scripts" / "hooks_core" / "adapters" / "codex.py"
    if cx_evs:
        miss = [e for e in ("SessionStart", "UserPromptSubmit", "Stop") if e not in cx_evs]
        if not miss:
            cx_state = f"ACTIVE ({', '.join(cx_evs)}; {'adapter OK' if cx_adapter.is_file() else 'adapter via repo'})"
        else:
            cx_state = f"PARTIAL ({', '.join(cx_evs)}; не хватает: {', '.join(miss)})"
    else:
        cx_state = "NOT INSTALLED → `sdd.py hooks install --ide codex`"

    print(f"  Antigravity : {ag_state}")
    print(f"  Claude Code : {cl_state}")
    print(f"  Codex       : {cx_state}")

    # Project-level duplicate / vendoring check
    dups: list[str] = []
    if (ctx.root / ".claude" / "sdd-power").is_dir():
        dups.append(".claude/sdd-power/ (вендорная копия)")
    proj_cl_evs = sorted(_configured_events_in_hooks_file(ctx.root / ".claude" / "settings.json"))
    if proj_cl_evs:
        dups.append(f".claude/settings.json ({', '.join(proj_cl_evs)})")
    proj_ag = ctx.root / ".agents" / "hooks.json"
    if proj_ag.is_file() and re.search(r'"sdd-power[^"]*"', read_text(proj_ag)):
        dups.append(".agents/hooks.json (дубль Antigravity)")
    print(f"  Проект ({ctx.root.name}): " + (", ".join(dups) + " → `sdd.py hooks cleanup-project`" if dups else "чисто (0 локальных дублей)"))


def cmd_hooks(ctx: SddContext, action: str, ide: str = "") -> None:
    act = (action or "status").strip().lower()
    if act == "status":
        _print_hooks_status(ctx)
        return
    if act == "cleanup-project":
        _cleanup_project_hooks(ctx)
        return
    if act in ("install", "uninstall"):
        target = (ide or "").strip().lower()
        if target not in ("claude", "codex", "all"):
            die("нужно: sdd.py hooks install|uninstall --ide claude|codex|all")
        if act == "install":
            if target in ("claude", "all"):
                _install_claude_global_hooks(ctx)
            if target in ("codex", "all"):
                _install_codex_global_hooks(ctx)
        else:
            if target in ("claude", "all"):
                _uninstall_claude_global_hooks()
            if target in ("codex", "all"):
                _uninstall_codex_global_hooks()
        return
    die("неизвестное действие для hooks: допустимо status | install | uninstall | cleanup-project")


def install_claude_hooks(ctx: SddContext, vendored: bool = False) -> None:
    if not vendored and _claude_global_hooks_installed():
        print(
            "  глобальные хуки Claude Code уже активны (~/.claude/settings.json: "
            "SessionStart + UserPromptSubmit + PostToolUse + Stop) — вендоринг в .claude/sdd-power/ не требуется."
        )
        print("  (для принудительного проектного вендоринга в чужом CI-окружении передай `--vendored`)")
        ctx.set_conf("hooks", "global")
        return

    dst = ctx.root / ".claude" / "sdd-power" / "scripts"
    (dst / "hooks").mkdir(parents=True, exist_ok=True)
    for fn in ("sdd.py", "sdd.sh", "common.awk", "validate.awk", "next.awk", "brief.awk"):
        src = ctx.script_dir / fn
        if src.is_file():
            shutil.copy2(src, dst / fn)
    cg_src = ctx.script_dir / "hooks" / "commit-guard.sh"
    if cg_src.is_file():
        shutil.copy2(cg_src, dst / "hooks" / "commit-guard.sh")
    print("  скрипты скопированы в .claude/sdd-power/scripts (v5: sdd.py + fallback sdd.sh)")

    settings = ctx.root / ".claude" / "settings.json"
    c1 = (
        'python "$CLAUDE_PROJECT_DIR/.claude/sdd-power/scripts/sdd.py" brief --hook --root "$CLAUDE_PROJECT_DIR" '
        '|| bash "$CLAUDE_PROJECT_DIR/.claude/sdd-power/scripts/sdd.sh" brief --hook --root "$CLAUDE_PROJECT_DIR" '
        '|| echo "sdd-power: сводка НЕ построена (код $?) — трекинг в проекте есть; запусти sdd.py brief вручную до работы"'
    )
    c2 = 'bash "$CLAUDE_PROJECT_DIR/.claude/sdd-power/scripts/hooks/commit-guard.sh"'
    try:
        data = json.loads(read_text(settings)) if settings.is_file() else {}
    except Exception as e:
        print(f"  ОШИБКА: .claude/settings.json не разобран ({e}) — хуки не установлены")
        return
    hooks = data.setdefault("hooks", {})

    def ensure(event: str, matcher: str | None, cmd: str) -> str:
        lst = hooks.setdefault(event, [])
        for m in lst:
            for h in m.get("hooks", []):
                if "sdd-power" in h.get("command", ""):
                    h.update({"type": "command", "command": cmd, "timeout": 30})
                    return "обновлён"
        entry: dict = {"hooks": [{"type": "command", "command": cmd, "timeout": 30}]}
        if matcher:
            entry = {"matcher": matcher, **entry}
        lst.append(entry)
        return "добавлен"

    r1 = ensure("SessionStart", None, c1)
    r2 = ensure("PostToolUse", "Bash", c2) if ctx.git_mode() != "none" else None
    settings.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(settings, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(f"  хук SessionStart (сводка brief): {r1}")
    if r2:
        print(f"  хук PostToolUse/Bash (запись WORKLOG после коммита): {r2}")
    else:
        print("  git_mode=none — хук на коммит не ставится, только сводка SessionStart")
    ctx.set_conf("hooks", "on")


def docs_candidates(ctx: SddContext) -> list[str]:
    skip_dirs = {"node_modules", ".git", ".claude", ".agents", ".gemini", ".venv", "venv", "__pycache__"}
    skip_names = {"claude.md", "agents.md", "gemini.md"}
    cands: list[tuple[int, str]] = []
    for p in ctx.root.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ctx.root)
        if len(rel.parts) > 3:
            continue
        if any(part in skip_dirs for part in rel.parts):
            continue
        rel_s = rel.as_posix()
        if rel_s.startswith("docs/sdd-power/"):
            continue
        low = p.name.lower()
        if low in skip_names or low.startswith(("changelog", "license")):
            continue
        if p.suffix.lower() not in (".md", ".txt"):
            continue
        prio = 0 if rel.parts[0].lower() in ("docs", "doc", "documentation", "spec", "specs") else 1
        cands.append((prio, rel_s))
    cands.sort()
    return [r for _, r in cands[:15]]


def _detect_live_code_stats(ctx: SddContext) -> tuple[int, int, list[str]]:
    """Return (commit_count, code_file_count, top_dirs) for --adopt detection."""
    commit_cnt = 0
    if ctx.is_git():
        raw_cnt = (ctx.run_git("rev-list", "--count", "HEAD") or "").strip()
        if raw_cnt.isdigit():
            commit_cnt = int(raw_cnt)
    skip_dirs = {"node_modules", ".git", ".claude", ".agents", ".gemini", ".venv", "venv", "__pycache__", "dist", "build", ".next"}
    code_exts = {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".php", ".rb", ".java", ".kt", ".cs", ".c", ".cpp", ".h", ".vue", ".svelte", ".sql", ".sh"}
    code_cnt = 0
    top_dirs: set[str] = set()
    for p in ctx.root.rglob("*"):
        if not p.is_file():
            continue
        try:
            rel = p.relative_to(ctx.root)
        except Exception:
            continue
        if any(part in skip_dirs for part in rel.parts):
            continue
        if rel.as_posix().startswith("docs/sdd-power/"):
            continue
        if p.suffix.lower() in code_exts:
            code_cnt += 1
            if len(rel.parts) > 1:
                top_dirs.add(rel.parts[0])
        if code_cnt >= 50 and len(top_dirs) >= 8:
            break
    return commit_cnt, code_cnt, sorted(top_dirs)[:10]


def _print_adopt_summary(ctx: SddContext, commit_cnt: int, code_cnt: int, top_dirs: list[str]) -> None:
    print("== Сводка входа в существующий проект (--adopt / Этап 0. Исходное состояние) ==")
    if ctx.is_git() and commit_cnt > 0:
        print(f"  Git: коммитов {commit_cnt}, ветка `{ctx.current_branch()}`")
        recent = (ctx.run_git("log", "-n", "5", "--oneline") or "").strip()
        if recent:
            print("  Последние коммиты:")
            for line in recent.splitlines():
                print(f"    - {line}")
    else:
        print(f"  Файлы кода: ≥{code_cnt} (git без коммитов или отсутствует)")
    if top_dirs:
        print(f"  Директории кода: {', '.join(top_dirs)}")

    # Detect fork/migration artifacts
    artifacts: list[str] = []
    if ctx.is_git():
        stags = [t.strip() for t in (ctx.run_git("tag", "-l", "stage/*") or "").splitlines() if t.strip()]
        if stags:
            artifacts.append(f"существующие теги stage/* ({len(stags)}: {', '.join(stags[:5])})")
    if (ctx.root / ".claude" / "sdd-power").is_dir():
        artifacts.append("вендорный каталог .claude/sdd-power/")
    nested = [
        ctx.rel(p.parent)
        for p in ctx.root.glob("*/docs/sdd-power")
        if p.is_dir() and p.resolve() != ctx.sdd.resolve()
    ]
    if nested:
        artifacts.append(f"вложенные трекинги: {', '.join(nested[:5])}")
    if artifacts:
        print("  Обнаружены артефакты форка/прежних установок:")
        for a in artifacts:
            print(f"    - {a}")

    rem = ctx.has_team_remote()
    cur_mode = ctx.git_mode()
    if rem:
        print(
            f"  Remote ({rem}), текущий git_mode={cur_mode}: для работы без следов в PR/форке выбери "
            "`--git-mode local-only`; для командного трекинга в ветках без stage/* тегов — `--git-mode team-github`."
        )
    else:
        print(f"  Режим Git: git_mode={cur_mode}")
    print("  Рекомендация: создай в PLAN.md «Этап 0. Исходное состояние» (см. references/init.md) с верифицированными фактами кода.\n")


def cmd_setup(
    ctx: SddContext,
    name: str = "",
    docs_args: list[str] | None = None,
    stack: str = "",
    code: str = "",
    mode: str = "",
    lang: str = "",
    git_mode: str = "",
    adopt: bool = False,
    hooks: bool = False,
    vendored: bool = False,
    gitignore: bool = False,
) -> None:
    if not ctx.assets_dir.is_dir():
        die("setup запускается из скилла (нужны шаблоны assets/), а не из копии в проекте")
    if git_mode and git_mode not in VALID_GIT_MODES:
        die(f"--git-mode: допустимо {', '.join(VALID_GIT_MODES)}")
    had_plan = ctx.plan.is_file()
    if had_plan:
        m_lbl = "продолжение (трекинг есть — обновление до текущей версии скилла)"
    elif find_legacy(ctx, "PLAN.md") and find_legacy(ctx, "PLAN.md")[0] == "ok":
        m_lbl = "миграция (трекинг старой версии вне docs/sdd-power)"
    else:
        m_lbl = "вход в существующий проект (--adopt)" if adopt else "новый проект"
    print(f"== sdd-power setup (v{SDD_VERSION}): {ctx.root}")
    print(f"Режим: {m_lbl}\n")

    cmd_init(ctx, name=name, lang=lang, gitignore=gitignore, git_mode=git_mode)
    print()

    nm = name or ctx.get_conf("project") or ctx.root.name
    ctx.set_conf("project", nm)
    if lang:
        ctx.set_conf("lang", lang)
    elif ctx.trk_lang() == "en":
        ctx.set_conf("lang", "en")

    st = stack or ctx.get_conf("stack") or detect_stack(ctx)
    if st:
        ctx.set_conf("stack", st)
        print(f"  стек: {st} (библиотеки: _common + {st} в {ctx.lib_root})")
    else:
        print("  стек не определён — задай: sdd.py setup --stack <django|chrome-mv3|php|node|python|…>")

    if code in ("local", "remote"):
        ctx.set_conf("code", code)
    elif code:
        die("--code: local или remote")
    if ctx.get_conf("code") == "remote":
        print("  код: на сервере — существование путей «Образец» в PATTERNS не проверяется")

    eff_gmode = ctx.git_mode()
    print(f"  git_mode: {eff_gmode}")
    if eff_gmode == "none":
        print("  git: нет (или git_mode=none) — теги этапов и проверка SHA отключены; связь с кодом — бэкапы и отчёты задач")
    elif not git_mode and not gitignore and not ctx.get_conf("git_mode"):
        rem_host = ctx.has_team_remote()
        if rem_host and eff_gmode == "tracked":
            print(
                f"  Подсказка (remote {rem_host}): по умолчанию используется `tracked`. "
                "Для форков/PR без следов трекинга — `sdd.py setup --git-mode local-only` (пишет в .git/info/exclude); "
                "для командного трекинга в ветках без тегов stage/* — `sdd.py setup --git-mode team-github`."
            )

    if mode in ("docs", "tickets"):
        ctx.set_conf("mode", mode)
    elif mode:
        die("--mode: docs или tickets")
    if ctx.get_conf("mode") == "tickets":
        print("  режим: по тикетам — мелкие тикеты группируются в период-этап (## Этап 2026-12. Поддержка), крупные — отдельный этап; снимок доки необязателен")

    if not ctx.get_conf("strict_since"):
        td = today_str()
        ctx.set_conf("strict_since", td)
        print(f"  strict_since: {td} — новые проверки WORKLOG действуют с этой даты, старые не трогаются")

    # Live project adoption summary & HEAD bookmark initialization
    commit_cnt, code_cnt, top_dirs = _detect_live_code_stats(ctx)
    is_live_new = (not had_plan) and (commit_cnt >= 5 or code_cnt >= 10)
    if adopt or is_live_new:
        if eff_gmode != "none" and ctx.is_git():
            head = (ctx.run_git("rev-parse", "HEAD") or "").strip()
            sp = ctx.seen_file_path()
            if head and sp and not sp.is_file():
                write_text_atomic(sp, head + "\n")
                print(f"  закладка коммитов инициализирована на HEAD ({head[:7]}) в {sp.parent.name}/{sp.name}")
        print()
        _print_adopt_summary(ctx, commit_cnt, code_cnt, top_dirs)

    print()
    if docs_args:
        cmd_snapshot(ctx, docs_args, lang=lang)
    elif not ctx.lock.is_file() or ctx.lock.stat().st_size == 0:
        if ctx.get_conf("mode") != "tickets":
            print("Снимок документации не зафиксирован. Кандидаты (выбери источник требований):")
            for c in docs_candidates(ctx):
                print(f"  {c}")
            print('→ sdd.py snapshot --docs "<файлы>" (или setup --docs …)')
    else:
        for l in docs_drift(ctx):
            print(l)

    ag_hooks = _antigravity_plugin_dir() / "hooks.json"
    cl_global_hooks = _claude_global_hooks_installed()
    cx_global_hooks = _codex_global_hooks_installed()
    if hooks or vendored or (ctx.get_conf("hooks") == "on" and not cl_global_hooks):
        print("\nХуки (Claude Code):")
        install_claude_hooks(ctx, vendored=vendored)
    elif ag_hooks.is_file() or cl_global_hooks or cx_global_hooks:
        active_ides = []
        if ag_hooks.is_file():
            active_ides.append("Antigravity")
        if cl_global_hooks:
            active_ides.append("Claude Code")
        if cx_global_hooks:
            active_ides.append("Codex")
        print(f"\nГлобальные хуки активны: {', '.join(active_ides)} (статус: `sdd.py hooks status`).")
    else:
        print("\nГлобальные хуки не установлены. Рекомендуется: `sdd.py hooks install --ide claude` (или `--ide all`).")

    print()
    cmd_brief(ctx, hook_mode=False, stack_arg=st)


# ---------------------------------------------------------------------------
# CLI entrypoint & JSON payload loader
# ---------------------------------------------------------------------------


def _load_json_payload(opts: dict) -> dict:
    raw = ""
    if opts.get("from_file"):
        fp = Path(opts["from_file"])
        if not fp.is_file():
            die(f"файл --from-file не найден: {fp}")
        raw = fp.read_text(encoding="utf-8")
    elif opts.get("json_stdin"):
        raw = sys.stdin.read()
    else:
        return {}
    raw = raw.lstrip("\ufeff").strip()
    if not raw:
        die("пустой JSON-ввод (--json-stdin / --from-file)")
    try:
        data = json.loads(raw)
    except Exception as exc:
        die(f"ошибка разбора JSON (--json-stdin / --from-file): {exc}")
    if not isinstance(data, dict):
        die("JSON-ввод должен быть объектом `{...}`")
    return data


def _merge_json_into_opts(opts: dict, payload: dict) -> None:
    if not payload:
        return
    str_aliases: dict[str, tuple[str, ...]] = {
        "root": ("root",),
        "title": ("title",),
        "done_text": ("done_text", "done-text", "did", "summary", "what"),
        "commit": ("commit",),
        "verified": ("verified", "verify", "checks", "checked", "check"),
        "decisions": ("decisions",),
        "reason": ("reason",),
        "closed_plan": ("closed_plan", "closed-plan", "closed"),
        "kb": ("kb",),
        "done": ("done", "tasks", "task", "done_ids"),
        "date": ("date",),
        "position": ("position",),
        "next_step": ("next_step", "next-step"),
        "topic": ("topic", "area"),
        "decision": ("decision",),
        "supersedes": ("supersedes", "replaces"),
        "source": ("source",),
        "rule": ("rule",),
        "section": ("section",),
        "signal": ("signal",),
        "solution": ("solution",),
        "sample": ("sample",),
        "kind": ("kind",),
        "text": ("text",),
        "stack": ("stack",),
    }
    for dest, keys in str_aliases.items():
        if opts.get(dest):
            continue
        for k in keys:
            if k in payload and payload[k] is not None:
                v = payload[k]
                if isinstance(v, list):
                    opts[dest] = ",".join(str(x) for x in v)
                else:
                    opts[dest] = str(v)
                break
    for dest, keys in (
        ("lock", ("lock", "locked")),
        ("ops", ("ops",)),
        ("force", ("force",)),
    ):
        if not opts.get(dest):
            for k in keys:
                if k in payload:
                    opts[dest] = bool(payload[k])
                    break


def parse_args(argv: list[str]) -> tuple[str, dict, list[str]]:
    if not argv or argv[0] in ("-h", "--help", "help"):
        return "help", {}, []
    cmd = argv[0]
    opts: dict = {
        "root": "",
        "name": "",
        "stack": "",
        "kind": "",
        "text": "",
        "code": "",
        "mode": "",
        "lang": "",
        "git_mode": "",
        "ide": "",
        "from_file": "",
        "docs": [],
        "gitignore": False,
        "hooks": False,
        "vendored": False,
        "no_validate": False,
        "validate_verbose": False,
        "force": False,
        "strict": False,
        "hook": False,
        "no_tag": False,
        "dry_run": False,
        "lock": False,
        "all": False,
        "ops": False,
        "adopt": False,
        "fix": False,
        "json_stdin": False,
        "commit_flag": False,
        "keep": 50,
        "days": 60,
        "title": "",
        "done_text": "",
        "commit": "",
        "verified": "",
        "decisions": "",
        "reason": "",
        "closed_plan": "",
        "kb": "",
        "done": "",
        "date": "",
        "position": "",
        "next_step": "",
        "topic": "",
        "decision": "",
        "supersedes": "",
        "source": "",
        "rule": "",
        "section": "",
        "signal": "",
        "solution": "",
        "sample": "",
    }
    pos: list[str] = []
    val_flags = {
        "--root": "root",
        "--name": "name",
        "--stack": "stack",
        "--kind": "kind",
        "--text": "text",
        "--code": "code",
        "--mode": "mode",
        "--lang": "lang",
        "--git-mode": "git_mode",
        "--ide": "ide",
        "--from-file": "from_file",
        "--title": "title",
        "--done-text": "done_text",
        "--did": "done_text",
        "--summary": "done_text",
        "--what": "done_text",
        "--commit": "commit",
        "--verified": "verified",
        "--verify": "verified",
        "--checks": "verified",
        "--checked": "verified",
        "--check": "verified",
        "--decisions": "decisions",
        "--reason": "reason",
        "--closed-plan": "closed_plan",
        "--closed": "closed_plan",
        "--kb": "kb",
        "--done": "done",
        "--tasks": "done",
        "--task": "done",
        "--date": "date",
        "--position": "position",
        "--next-step": "next_step",
        "--topic": "topic",
        "--area": "topic",
        "--decision": "decision",
        "--supersedes": "supersedes",
        "--replaces": "supersedes",
        "--source": "source",
        "--rule": "rule",
        "--section": "section",
        "--signal": "signal",
        "--solution": "solution",
        "--sample": "sample",
    }
    bool_flags = {
        "--gitignore": "gitignore",
        "--hooks": "hooks",
        "--vendored": "vendored",
        "--no-validate": "no_validate",
        "--validate-verbose": "validate_verbose",
        "--force": "force",
        "--strict": "strict",
        "--hook": "hook",
        "--no-tag": "no_tag",
        "--dry-run": "dry_run",
        "--lock": "lock",
        "--locked": "lock",
        "--all": "all",
        "--ops": "ops",
        "--adopt": "adopt",
        "--fix": "fix",
        "--json-stdin": "json_stdin",
    }
    i = 1
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            return "help", opts, pos
        if cmd == "close" and a == "--commit":
            opts["commit_flag"] = True
            i += 1
            continue
        if a in val_flags:
            if i + 1 >= len(argv):
                die(f"флаг {a} требует значение. Справка: sdd.py --help")
            opts[val_flags[a]] = argv[i + 1]
            i += 2
        elif a == "--docs":
            if i + 1 >= len(argv):
                die("флаг --docs требует значение. Справка: sdd.py --help")
            opts["docs"].append(argv[i + 1])
            i += 2
        elif a == "--keep":
            if i + 1 >= len(argv):
                die("флаг --keep требует число.")
            opts["keep"] = int(argv[i + 1])
            i += 2
        elif a == "--days":
            if i + 1 >= len(argv):
                die("флаг --days требует число.")
            opts["days"] = int(argv[i + 1])
            i += 2
        elif a in bool_flags:
            opts[bool_flags[a]] = True
            i += 1
        elif a.startswith("-") and a != "-":
            valid = sorted(set(val_flags.keys()) | set(bool_flags.keys()) | {"--docs", "--keep", "--days"})
            die(f"неизвестный флаг: {a}\nДопустимые флаги: {' '.join(valid)}\nСправка: sdd.py --help")
        else:
            pos.append(a)
            i += 1
    return cmd, opts, pos


def main(argv: list[str] | None = None) -> None:
    configure_stdio()
    cmd, opts, pos = parse_args(sys.argv[1:] if argv is None else argv)
    if cmd == "help":
        print(__doc__.strip())
        return
    if cmd in ("log", "decide", "lesson", "pattern", "promote") and (opts["json_stdin"] or opts["from_file"]):
        _merge_json_into_opts(opts, _load_json_payload(opts))
    ctx = SddContext(Path(__file__), root_arg=opts["root"])
    if cmd == "setup":
        cmd_setup(
            ctx,
            name=opts["name"],
            docs_args=opts["docs"],
            stack=opts["stack"],
            code=opts["code"],
            mode=opts["mode"],
            lang=opts["lang"],
            git_mode=opts["git_mode"],
            adopt=opts["adopt"],
            hooks=opts["hooks"],
            vendored=opts["vendored"],
            gitignore=opts["gitignore"],
        )
    elif cmd == "init":
        cmd_init(
            ctx,
            name=opts["name"],
            lang=opts["lang"],
            gitignore=opts["gitignore"],
            git_mode=opts["git_mode"],
        )
        print("\nДальше: sdd.py setup (стек, снимок доки, хуки) или заполни PLAN.md по документации.")
    elif cmd == "brief":
        cmd_brief(ctx, hook_mode=opts["hook"], stack_arg=opts["stack"])
    elif cmd == "check":
        cmd_check(ctx, strict=opts["strict"])
    elif cmd == "validate":
        cmd_validate(ctx, strict=opts["strict"])
    elif cmd == "next":
        cmd_next(ctx)
    elif cmd == "snapshot":
        cmd_snapshot(ctx, opts["docs"], lang=opts["lang"])
    elif cmd == "stage":
        cmd_stage(ctx, pos[0] if len(pos) > 0 else "", pos[1] if len(pos) > 1 else "")
    elif cmd == "archive-tasks":
        ok = cmd_archive_tasks(ctx, pos[0] if pos else "", force=opts["force"])
        if not ok:
            sys.exit(2)
    elif cmd == "tag":
        cmd_tag(ctx, pos[0] if pos else "", force=opts["force"])
    elif cmd == "log":
        eff_title = opts["title"] or (pos[0] if pos else "")
        eff_decisions = opts["decisions"] or opts["reason"] or opts["decision"]
        cmd_log(
            ctx,
            title=eff_title,
            done_text=opts["done_text"],
            commit=opts["commit"],
            verified=opts["verified"],
            decisions=eff_decisions,
            closed_plan=opts["closed_plan"],
            kb=opts["kb"],
            done_raw=opts["done"],
            ops=opts["ops"],
            date_override=opts["date"],
            position=opts["position"],
            next_step=opts["next_step"],
            no_validate=opts["no_validate"],
            validate_verbose=opts["validate_verbose"],
        )
    elif cmd == "decide":
        sup_list = [x.strip() for x in opts["supersedes"].split(",") if x.strip()] if opts["supersedes"] else None
        eff_decision = opts["decision"] or opts["decisions"] or opts["text"] or (pos[1] if len(pos) > 1 else "")
        eff_topic = opts["topic"] or opts["title"] or (pos[0] if pos else "")
        cmd_decide(
            ctx,
            topic=eff_topic,
            decision=eff_decision,
            lock=opts["lock"],
            supersedes=sup_list,
            source=opts["source"],
            date_override=opts["date"],
            no_validate=opts["no_validate"],
            validate_verbose=opts["validate_verbose"],
        )
    elif cmd == "decisions":
        cmd_decisions(ctx, show_all=opts["all"])
    elif cmd == "lesson":
        eff_rule = opts["rule"] or opts["text"] or (pos[0] if pos else "")
        eff_reason = opts["reason"] or opts["decisions"] or (pos[1] if len(pos) > 1 else "")
        cmd_lesson(
            ctx,
            rule=eff_rule,
            reason=eff_reason,
            section=opts["section"],
            force=opts["force"],
        )
    elif cmd == "pattern":
        cmd_pattern(
            ctx,
            signal=opts["signal"],
            solution=opts["solution"],
            sample=opts["sample"],
            verified=opts["verified"],
            section=opts["section"],
            force=opts["force"],
        )
    elif cmd == "close":
        cmd_close(
            ctx,
            stage_id=pos[0] if len(pos) > 0 else "",
            slug=pos[1] if len(pos) > 1 else "",
            force=opts["force"],
            no_tag=opts["no_tag"],
            commit=opts["commit_flag"],
        )
    elif cmd == "doctor":
        cmd_doctor(ctx, fix=opts["fix"])
    elif cmd == "compact":
        cmd_compact(ctx, keep=opts["keep"], days=opts["days"], dry_run=opts["dry_run"])
    elif cmd == "hooks":
        cmd_hooks(ctx, action=pos[0] if pos else "status", ide=opts["ide"])
    elif cmd == "promote":
        cmd_promote(ctx, kind=opts["kind"], text=opts["text"], stack_arg=opts["stack"])
    elif cmd == "library":
        cmd_library(ctx, stack_arg=opts["stack"])
    else:
        print(f"неизвестная команда: {cmd}", file=sys.stderr)
        print(__doc__.strip(), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
