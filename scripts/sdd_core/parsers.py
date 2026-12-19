#!/usr/bin/env python3
"""Shared Markdown parsers for WORKLOG, PLAN, TIMELINE, and DECISIONS (sdd-power v5.4)."""

from __future__ import annotations

import re

from .common import (
    CLOSED_STAGE_TITLE_RE,
    COMMIT_FIELD_RE,
    DECISION_ID_RE,
    SHA_RE,
    STAGE_ID_RE,
    TASK_LINE_RE,
    TASK_NUM_RE,
    TICKET_ANY_RE,
    TICKET_NUM_RE,
    extract_stagewords,
    extract_tokens,
    first_date,
    is_date_prefix,
    is_placeholder,
    parent_num,
    split_md_row,
)

_FENCE_RE = re.compile(r"^\s*(?:```|~~~)")


def parse_worklog_entries(text: str) -> list[dict]:
    entries: list[dict] = []
    in_com = False
    in_fence = False
    in_ph = False
    cur: dict | None = None
    for idx, line in enumerate(text.splitlines(), 1):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            if cur is not None:
                cur["body_lines"].append(line)
                cur["lines"] += 1
                cur["bytes"] += len(line.encode("utf-8")) + 1
            continue
        if in_fence:
            if cur is not None:
                cur["body_lines"].append(line)
                cur["lines"] += 1
                cur["bytes"] += len(line.encode("utf-8")) + 1
            continue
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
            if not cur["commit_line"] and COMMIT_FIELD_RE.match(line.strip()):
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


def extract_worklog_headers(text: str, limit: int = 20) -> list[str]:
    out: list[str] = []
    in_com = False
    in_fence = False
    for line in text.splitlines():
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if in_com or "<!--" in line:
            in_com = "-->" not in line
            continue
        if line.startswith("## [") and re.match(r"^## \[\d{4}-\d{2}-\d{2}", line):
            out.append(line.strip())
            if len(out) >= limit:
                break
    return out


def find_stale_uncommitted(worklog_text: str, prev_ts: str) -> str:
    """Find WORKLOG entries newer than prev_ts still marked 'не коммитилось' / 'not committed'."""
    stale: list[str] = []
    for e in parse_worklog_entries(worklog_text):
        if not is_date_prefix(e["ts"]):
            continue
        cl = e["commit_line"]
        if re.search(r"не коммит|not committed", cl, re.I) and not re.search(
            r"не коммитилось:|not committed:|сервер|server|вне git|outside git|без git|no git|gitignore|remote|локальн|local tracking",
            cl,
            re.I,
        ):
            if not prev_ts or e["ts"] >= prev_ts:
                stale.append(e["title"].replace('"', "").replace("\\", ""))
    if not stale:
        return ""
    shown = "; ".join(stale[:3])
    suffix = "; …" if len(stale) > 3 else ""
    return f"{len(stale)}: {shown}{suffix}"


def parse_plan(text: str) -> dict:
    lines = text.splitlines()
    stages: dict[str, dict] = {}
    stage_order: list[str] = []
    dup_stages: set[str] = set()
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
            if sid in stages:
                dup_stages.add(sid)
            else:
                stage_order.append(sid)
            title = re.sub(r"^## (?:Этап|Stage) [0-9]+(?:[.-][0-9]+)*[A-Za-z]?\.\s*", "", line)
            title = CLOSED_STAGE_TITLE_RE.sub("", title).strip()
            stages[sid] = {
                "id": sid,
                "head": line,
                "title": title,
                "start_line": idx,
                "end_line": len(lines),
                "hclosed": bool(CLOSED_STAGE_TITLE_RE.search(line)),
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
        "dup_stages": dup_stages,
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
            cols = split_md_row(line)
            sid = m.group(1)
            stt = cols[1].strip() if len(cols) > 1 else ""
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


def parse_decisions(text: str) -> list[dict]:
    rows: list[dict] = []
    hdr_seen = False
    in_fence = False
    for idx, line in enumerate(text.splitlines(), 1):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if not line.lstrip().startswith("|"):
            continue
        if re.match(r"^\s*\|[-:| ]+\|?\s*$", line):
            continue
        cols = split_md_row(line)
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


def extract_decisions_map(text: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in parse_decisions(text):
        out[r["id"]] = {
            "ts": r["ts"],
            "topic": r["topic"],
            "decision": r["decision"],
            "status": r["status"],
            "source": r["source"],
        }
    return out
