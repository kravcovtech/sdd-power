#!/usr/bin/env python3
"""Comprehensive regression tests for sdd-power v5 (sdd.py, hooks, quotas, write helpers, validator fixes)."""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SDD_PY = REPO / "scripts" / "sdd.py"
SESSION_HOOK = REPO / "antigravity" / "hooks" / "session_start.py"
PRE_INV_HOOK = REPO / "antigravity" / "hooks" / "pre_invocation.py"
COMMIT_HOOK = REPO / "antigravity" / "hooks" / "commit_guard.py"


def run_cmd(args: list[str], cwd: Path | None = None, env: dict | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        cwd=str(cwd) if cwd else None,
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )


class TestSddV5(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="sdd_v5_test_"))
        self.lib_dir = self.tmp / "library"
        self.env = os.environ.copy()
        self.env["SDD_LIBRARY"] = str(self.lib_dir)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_git_proj(self, name: str) -> Path:
        p = self.tmp / name
        p.mkdir(parents=True, exist_ok=True)
        run_cmd(["git", "-C", str(p), "init", "-q"])
        run_cmd(["git", "-C", str(p), "config", "core.autocrlf", "false"])
        run_cmd(["git", "-C", str(p), "config", "user.email", "t@t"])
        run_cmd(["git", "-C", str(p), "config", "user.name", "t"])
        (p / "SPEC.md").write_text("# Spec\nRequirements.\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "-A"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "init"])
        return p

    def sdd(self, *args: str, env_extra: dict | None = None) -> subprocess.CompletedProcess:
        env = self.env.copy()
        if env_extra:
            env.update(env_extra)
        return run_cmd([sys.executable, str(SDD_PY), *args], env=env)

    def test_01_setup_log_close_full_lifecycle(self) -> None:
        p = self.make_git_proj("p1")
        r = self.sdd("setup", "--root", str(p), "--name", "Demo", "--docs", "SPEC.md", "--stack", "python, postgres")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((p / "CLAUDE.md").is_file())
        self.assertTrue((p / "AGENTS.md").is_file())
        self.assertIn("<!-- sdd-power -->", (p / "AGENTS.md").read_text(encoding="utf-8"))

        # Populate PLAN & TIMELINE with 2 tasks (1 active, 1 deferred [-])
        (p / "docs/sdd-power/PLAN.md").write_text(
            "# PLAN — Demo\n\n"
            "Источник требований: `SPEC.md` — снимок от 2026-12-08\n"
            "Последнее обновление: 2026-12-01\n\n"
            "## Этап 1. Ядро\n"
            "**DoD этапа:** тесты зелёные.\n\n"
            "- [ ] **1.1 Сделать ядро**\n"
            "  - Основание: SPEC §1\n"
            "  - Проверка: pytest\n"
            "- [-] **1.2 Отложенная фича**\n"
            "  - Основание: SPEC §2\n\n"
            "## Этап 2. Отложенный этап\n"
            "**DoD этапа:** позже.\n\n"
            "- [~] **2.1 Старая задача**\n"
            "  - Основание: SPEC §3\n"
            "  - Проверка: тест\n",
            encoding="utf-8",
        )
        (p / "docs/sdd-power/TIMELINE.md").write_text(
            "# TIMELINE — Demo\n\n"
            "| Этап | Статус | Начат | Завершён | Саммари | Комментарий |\n"
            "|---|---|---|---|---|---|\n"
            "| 1. Ядро | в работе | 2026-12-01 | — | — | |\n"
            "| 2. Отложенный этап | отложен | 2026-12-01 | — | — | |\n\n"
            "**Обновлено:** 2026-12-01\n"
            "**Текущее положение:** этап 1\n"
            "**Следующий шаг:** 1.1\n",
            encoding="utf-8",
        )
        # Ensure snapshot date matches PLAN
        (p / "docs/sdd-power/config.yml").write_text(
            "project: Demo\nstack: python, postgres\nstrict_since: 2026-12-01\nsnapshot_date: 2026-12-08\n",
            encoding="utf-8",
        )

        # next must pick 1.1 (not deferred 1.2 or deferred stage 2)
        rn = self.sdd("next", "--root", str(p))
        self.assertIn("1.1 Сделать ядро", rn.stdout)

        # Atomic log with --done 1.1
        rl = self.sdd(
            "log",
            "--root", str(p),
            "--title", "1.1 Ядро готово",
            "--done-text", "Реализовано ядро.",
            "--verified", "pytest OK",
            "--done", "1.1",
            "--commit", "with-code",
        )
        self.assertEqual(rl.returncode, 0, rl.stderr)
        self.assertIn("- [x] **1.1 Сделать ядро**", (p / "docs/sdd-power/PLAN.md").read_text(encoding="utf-8"))
        self.assertIn("записывается с кодом", (p / "docs/sdd-power/WORKLOG.md").read_text(encoding="utf-8"))

        # Commit code + tracking together (single-commit pattern)
        (p / "app.py").write_text("print('ok')\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "-A"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "1.1 core"])

        # Seed 8 .bak files to verify pruning
        bak = p / "docs/sdd-power/.bak"
        bak.mkdir(exist_ok=True)
        for i in range(8):
            (bak / f"PLAN.old{i}.md").write_text("old", encoding="utf-8")

        # Unified close (allows deferred [-] task 1.2, creates summary, archives, tags stage/1, updates TIMELINE, prunes .bak)
        rc = self.sdd("close", "1", "core", "--root", str(p))
        self.assertEqual(rc.returncode, 0, rc.stderr)
        self.assertIn("Создан git-тег: `stage/1`", rc.stdout)
        self.assertIn("ВЕРДИКТ: трекинг без ошибок и предупреждений.", rc.stdout)
        self.assertTrue((p / "docs/sdd-power/stages/1-core.md").is_file())
        self.assertIn("## Состав этапа", (p / "docs/sdd-power/stages/1-core.md").read_text(encoding="utf-8"))
        self.assertLessEqual(len(list(bak.glob("*"))), 5)

        # Delete git tag stage/1 -> validate MUST catch missing tag!
        run_cmd(["git", "-C", str(p), "tag", "-d", "stage/1"])
        rv = self.sdd("validate", "--root", str(p))
        self.assertIn("git-тега `stage/1` нет", rv.stdout)

    def test_02_brief_hook_quotas_never_drop_timeline_or_patterns(self) -> None:
        p = self.make_git_proj("p2")
        self.sdd("setup", "--root", str(p), "--name", "Big", "--stack", "python")
        # Create bloated 5000-char [~] task in PLAN.md
        long_sub = "\n".join(f"  - Детали шага {i}: " + ("а" * 450) for i in range(12))
        (p / "docs/sdd-power/PLAN.md").write_text(
            "# PLAN — Big\n\nПоследнее обновление: 2026-12-08\n\n"
            "## Этап 1. Большой\n**DoD этапа:** всё работает.\n\n"
            f"- [~] **1.1 Огромная задача**\n{long_sub}\n"
            "  - Основание: SPEC\n  - Проверка: pytest\n",
            encoding="utf-8",
        )
        (p / "docs/sdd-power/TIMELINE.md").write_text(
            "| Этап | Статус | Начат | Завершён | Саммари | Комментарий |\n"
            "|---|---|---|---|---|---|\n"
            "| 1. Большой | в работе | 2026-12-08 | — | — | |\n\n"
            "**Обновлено:** 2026-12-08\n**Текущее положение:** этап 1 в работе\n**Следующий шаг:** завершить 1.1\n",
            encoding="utf-8",
        )
        # Create large LESSONS (14KB) + PATTERNS + _common library
        lessons_body = "\n".join(
            f"- **Правило:** Правило номер {i}: " + ("текст правила " * 25) + "\n  **Причина:** WORKLOG 2026-12-08"
            for i in range(1, 19)
        )
        (p / "docs/sdd-power/LESSONS.md").write_text(f"# LESSONS — Big\n\n---\n\n## Общее\n{lessons_body}\n", encoding="utf-8")
        (p / "docs/sdd-power/PATTERNS.md").write_text(
            "# PATTERNS — Big\n\n---\n\n## Код\n"
            "- **Сигнал:** Нужен ретрай → **Решение:** exponential backoff · **Образец:** `SPEC.md` · **Проверено:** pytest\n",
            encoding="utf-8",
        )
        self.sdd("promote", "--root", str(p), "--kind", "lesson", "--stack", "_common", "--text", "Windows UTF-8 → пиши с newline='\\n'")

        # Even under Claude Code's strict 9500 cap, TIMELINE, PATTERNS, and _common MUST ALL appear!
        rb = self.sdd("brief", "--hook", "--root", str(p), env_extra={"SDD_HOOK_CAP": "9500"})
        self.assertEqual(rb.returncode, 0, rb.stderr)
        self.assertIn("## Открытое в плане и положение", rb.stdout)
        self.assertIn("## PATTERNS — проверенные решения", rb.stdout)
        self.assertIn("Библиотека (общие правила)", rb.stdout)
        self.assertIn("ещё", rb.stdout)  # long task sublines clipped
        self.assertLessEqual(len(rb.stdout), 9800)

    def test_03_validator_fixes_4kb_mega_rule_timeline_tickets_archived(self) -> None:
        p = self.make_git_proj("p3")
        self.sdd("setup", "--root", str(p), "--name", "Fix", "--mode", "tickets")
        # Ticket Mode v2: sprint container stage 2026-12 with ticket tasks DP-039
        (p / "docs/sdd-power/PLAN.md").write_text(
            "# PLAN — Fix\n\nПоследнее обновление: 2026-12-08\n\n"
            "## Этап 2026-12. Поддержка (декабрь)\n"
            "Основание: поток тикетов клиента\n"
            "**DoD этапа:** тикеты декабря закрыты.\n\n"
            "- [x] **DP-039** Аудит YML-фида\n"
            "  - Проверка: валидатор Яндекса\n",
            encoding="utf-8",
        )
        (p / "docs/sdd-power/TIMELINE.md").write_text(
            "| Этап | Статус | Начат | Завершён | Саммари | Комментарий |\n"
            "|---|---|---|---|---|---|\n"
            "| 2026-12. Поддержка | в работе | 2026-12-01 | — | — | |\n\n"
            "**Обновлено:** 2026-12-08\n"
            "**Текущее положение:** " + ("очень длинная история " * 40) + "\n",
            encoding="utf-8",
        )
        # 4200-byte entry MUST NOT warn "4 КБ при бюджете ~4 КБ"; 5200-byte entry MUST warn "5 КБ"
        td = dt.date.today().isoformat()
        body_4200 = "a" * 4100
        body_5200 = "b" * 5100
        (p / "docs/sdd-power/WORKLOG.md").write_text(
            "# WORKLOG — Fix\n\n---\n\n"
            f"## [{td} 12:00] — DP-039 аудит\n- **Что сделано:** {body_4200}\n- **Коммит:** записывается с кодом\n\n"
            f"## [{td} 11:00] — DP-039 черновик\n- **Что сделано:** {body_5200}\n- **Коммит:** записывается с кодом\n",
            encoding="utf-8",
        )
        # Mega-rule (>650 chars) + broken rule (<15 chars / unclosed backtick)
        (p / "docs/sdd-power/LESSONS.md").write_text(
            "# LESSONS — Fix\n\n---\n\n## Тест\n"
            "- **Правило:** " + ("Очень длинное склеенное правило из пяти разных тем. " * 16) + "\n  **Причина:** WORKLOG\n"
            "- **Правило:** сломано с `\n  **Причина:** WORKLOG\n",
            encoding="utf-8",
        )
        rv = self.sdd("validate", "--root", str(p))
        self.assertNotIn("4 КБ при бюджете ~4 КБ", rv.stdout)
        self.assertIn("5 КБ при бюджете ~4 КБ", rv.stdout)
        self.assertNotIn("без номера", rv.stdout)  # DP-039 accepted as task ID!
        self.assertNotIn("не связана ни с одним этапом", rv.stdout)
        self.assertIn("мега-пункт", rv.stdout)
        self.assertIn("оборванным или сломанным", rv.stdout)
        self.assertIn("Текущее положение", rv.stdout)

        # status: archived -> completely clean!
        with open(p / "docs/sdd-power/config.yml", "a", encoding="utf-8") as fh:
            fh.write("status: archived\n")
        ra = self.sdd("validate", "--root", str(p))
        self.assertIn("status: archived", ra.stdout)
        self.assertIn("без ошибок и предупреждений", ra.stdout)

    def test_04_compact_preserves_references(self) -> None:
        p = self.make_git_proj("p4")
        self.sdd("setup", "--root", str(p), "--name", "Compact")
        (p / "docs/sdd-power/PLAN.md").write_text(
            "# PLAN — Compact\n\nПоследнее обновление: 2026-12-08\n\n"
            "## Этап 1. Старт\n**DoD этапа:** ок.\n\n"
            "- [x] **1.1 Старая задача**\n  - Основание: §1\n  - Проверка: ок\n"
            "- [ ] **1.2 Новая задача**\n  - Основание: §2\n  - Проверка: ок\n\n"
            "## Открытые вопросы\n\n"
            "| # | Вопрос | Блокирует | Статус |\n|---|---|---|---|\n"
            "| 1 | Старый вопрос | 1.1 | решён |\n"
            "| 2 | Открытый вопрос | 1.2 | ожидает ответа |\n",
            encoding="utf-8",
        )
        (p / "docs/sdd-power/TIMELINE.md").write_text(
            "| Этап | Статус | Начат | Завершён | Саммари | Комментарий |\n"
            "|---|---|---|---|---|---|\n"
            "| 1. Старт | в работе | 2025-01-01 | — | — | |\n\n"
            "**Обновлено:** 2026-12-08\n**Текущее положение:** 1.2\n",
            encoding="utf-8",
        )
        (p / "docs/sdd-power/WORKLOG.md").write_text(
            "# WORKLOG — Compact\n\n---\n\n"
            "## [2026-12-08 10:00] — 1.2 Прогресс\n- **Коммит:** записывается с кодом\n\n"
            "## [2025-01-10 10:00] — 1.1 Старая задача закрыта\n- **Коммит:** `abcdef1`\n",
            encoding="utf-8",
        )
        rc = self.sdd("compact", "--root", str(p), "--keep", "1", "--days", "30")
        self.assertEqual(rc.returncode, 0, rc.stderr)
        self.assertTrue((p / "docs/sdd-power/archive/WORKLOG-2025.md").is_file())
        self.assertTrue((p / "docs/sdd-power/archive/PLAN-closed.md").is_file())
        self.assertNotIn("Старый вопрос", (p / "docs/sdd-power/PLAN.md").read_text(encoding="utf-8"))
        self.assertIn("Открытый вопрос", (p / "docs/sdd-power/PLAN.md").read_text(encoding="utf-8"))
        # validate MUST still find 1.1 in archive/WORKLOG-2025.md -> 0 warnings!
        rv = self.sdd("validate", "--root", str(p))
        self.assertIn("без ошибок и предупреждений", rv.stdout)

    def test_05_antigravity_hooks_commit_guard_and_session_start(self) -> None:
        p = self.make_git_proj("p5")
        self.sdd("setup", "--root", str(p), "--name", "Hooks")
        # Make a code commit WITHOUT WORKLOG -> commit_guard MUST return decision=continue
        (p / "code.py").write_text("x = 1\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "code.py"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "feat: add code"])
        payload = json.dumps({"cwd": str(p), "terminationReason": "NO_TOOL_CALL"})
        r1 = run_cmd([sys.executable, str(COMMIT_HOOK)], stdin=payload)
        self.assertIn('"decision": "continue"', r1.stdout)

        # Make a tracking-only commit (PLAN.md only, NO WORKLOG.md, NO [skip-sdd]) -> MUST NOT block!
        (p / "docs/sdd-power/PLAN.md").write_text(
            (p / "docs/sdd-power/PLAN.md").read_text(encoding="utf-8") + "\n<!-- stage close -->\n",
            encoding="utf-8",
        )
        run_cmd(["git", "-C", str(p), "add", "docs/sdd-power/PLAN.md"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "docs: close stage 1"])
        r2 = run_cmd([sys.executable, str(COMMIT_HOOK)], stdin=payload)
        self.assertEqual(r2.stdout.strip(), "{}")

        # Test SessionStart hook runs in-process and injects brief
        # Stage a mini plugin dir so session_start finds scripts/sdd.py
        plug = self.tmp / "plug"
        (plug / "skills/sdd-power/scripts").mkdir(parents=True)
        shutil.copy2(SDD_PY, plug / "skills/sdd-power/scripts/sdd.py")
        shutil.copytree(REPO / "assets", plug / "skills/sdd-power/assets")
        env = self.env.copy()
        env["PLUGIN_ROOT"] = str(plug)
        r3 = run_cmd([sys.executable, str(SESSION_HOOK)], env=env, stdin=json.dumps({"cwd": str(p)}))
        self.assertEqual(r3.returncode, 0, r3.stderr)
        data = json.loads(r3.stdout)
        msg = data["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("== sdd-power: сводка p5", msg)
        self.assertIn("Движок:", msg)
        self.assertNotIn("сводка НЕ построена", msg)

    def test_06_decisions_ledger_supersedes_and_brief_priority(self) -> None:
        p = self.make_git_proj("p6")
        r = self.sdd("setup", "--root", str(p), "--name", "DecProj", "--docs", "SPEC.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((p / "docs/sdd-power/DECISIONS.md").is_file())

        r1 = self.sdd(
            "decide",
            "--root", str(p),
            "--topic", "Affiliate /go/",
            "--decision", "Вариант A: 0 прямых /go/ на первых страницах, только HTMX-модалка -> POST /go/ -> /redirect/",
            "--lock",
            "--source", "Этап 11",
            "--date", "2026-12-09 15:53",
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertIn("D-001 [locked]", r1.stdout)

        r2 = self.sdd(
            "decide",
            "--root", str(p),
            "--topic", "Affiliate /go/",
            "--decision", "Вариант A + benchmark UTM: все внешние переходы строго через POST /go/ -> /redirect/ (DELAY=500ms)",
            "--lock",
            "--supersedes", "D-001",
            "--source", "Этап 12",
            "--date", "2026-12-09 16:00",
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("D-002 [locked]", r2.stdout)
        self.assertIn("перекрыты: D-001", r2.stdout)

        # Broken supersede target MUST fail
        r_bad = self.sdd("decide", "--root", str(p), "--topic", "X", "--decision", "Y", "--supersedes", "D-999")
        self.assertEqual(r_bad.returncode, 2)

        # Active listing hides D-001; --all shows both
        rd_act = self.sdd("decisions", "--root", str(p))
        self.assertIn("D-002", rd_act.stdout)
        self.assertNotIn("D-001", rd_act.stdout)
        rd_all = self.sdd("decisions", "--all", "--root", str(p))
        self.assertIn("D-002", rd_all.stdout)
        self.assertIn("D-001", rd_all.stdout)
        self.assertIn("superseded by D-002", rd_all.stdout)

        # Even with bloated LESSONS and strict hook cap, DECISIONS.md LOCKED invariant MUST appear in brief!
        lessons_body = "\n".join(
            f"- **Правило:** Правило номер {i}: " + ("длинный текст правила " * 18) + "\n  **Причина:** WORKLOG 2026-12-09"
            for i in range(1, 19)
        )
        (p / "docs/sdd-power/LESSONS.md").write_text(f"# LESSONS — DecProj\n\n---\n\n## Общее\n{lessons_body}\n", encoding="utf-8")
        rb = self.sdd("brief", "--hook", "--root", str(p), env_extra={"SDD_HOOK_CAP": "9500"})
        self.assertEqual(rb.returncode, 0, rb.stderr)
        self.assertIn("Активные решения и инварианты (DECISIONS.md)", rb.stdout)
        self.assertIn("[LOCKED] **D-002**", rb.stdout)
        self.assertNotIn("D-001", rb.stdout)
        # Newest LESSONS rule (#18) MUST be kept instead of dropped!
        self.assertIn("Правило номер 18:", rb.stdout)

        # Validate catches duplicate D-ID
        dec_txt = (p / "docs/sdd-power/DECISIONS.md").read_text(encoding="utf-8")
        (p / "docs/sdd-power/DECISIONS.md").write_text(
            dec_txt + "| D-002 | 2026-12-09 16:05 | Dup | Duplicate | active | test |\n",
            encoding="utf-8",
        )
        rv = self.sdd("validate", "--root", str(p))
        self.assertIn("повторяющийся ID решения D-002", rv.stdout)

    def test_07_strict_parse_args_no_stubs_timeline_honesty_and_filters(self) -> None:
        p = self.make_git_proj("p7")
        self.sdd("setup", "--root", str(p), "--name", "Strict")
        (p / "docs/sdd-power/PLAN.md").write_text(
            "# PLAN — Strict\n\nПоследнее обновление: 2026-12-01\n\n"
            "## Этап 1. Ядро\n**DoD этапа:** тесты.\n\n"
            "- [ ] **1.1 Первая**\n  - Основание: SPEC\n  - Проверка: pytest\n"
            "- [ ] **1.2 Вторая**\n  - Основание: SPEC\n  - Проверка: pytest\n\n"
            "## Открытые вопросы\n\n"
            "| # | Вопрос | Блокирует | Статус |\n|---|---|---|---|\n"
            "| 1 | Вопрос закрыт с буквой е | 1.1 | **решено 2026-11-01:** вариант A |\n"
            "| 2 | Реально открытый | 1.2 | ожидает ответа |\n\n"
            "## Найдено попутно\n\n"
            "| # | Что замечено | Где | Приоритет |\n|---|---|---|---|\n"
            "| 1 | ~~Зачёркнутая старая находка~~ | `a.py` | высокий |\n"
            "| 2 | Актуальная проблема | `b.py` | высокий |\n",
            encoding="utf-8",
        )
        (p / "docs/sdd-power/TIMELINE.md").write_text(
            "| Этап | Статус | Начат | Завершён | Саммари | Комментарий |\n"
            "|---|---|---|---|---|---|\n"
            "| 1. Ядро | в работе | 2026-12-01 | — | — | |\n\n"
            "**Обновлено:** 2026-12-01\n"
            "**Текущее положение:** старое положение\n"
            "**Следующий шаг:** 1.1\n",
            encoding="utf-8",
        )

        # 1. Unknown CLI flag MUST fail with exit 2 (never silently swallowed!)
        r_unk = self.sdd("log", "--root", str(p), "--title", "1.1 X", "--bogus", "val")
        self.assertEqual(r_unk.returncode, 2)
        self.assertIn("неизвестный флаг: --bogus", r_unk.stderr)

        # 2. Missing --done-text MUST fail (no stub WORKLOG entries!)
        r_stub = self.sdd("log", "--root", str(p), "--title", "1.1 X")
        self.assertEqual(r_stub.returncode, 2)
        self.assertIn("пустые записи-заглушки", r_stub.stderr)

        # 3. Positional title + aliases (--did, --tasks, --reason) work AND do NOT fake TIMELINE date!
        r_ok = self.sdd(
            "log",
            "1.1 Первая задача",
            "--root", str(p),
            "--did", "Реализован модуль А.",
            "--tasks", "1.1",
            "--reason", "Выбрали стриминг вместо буферизации.",
            "--date", "2026-12-09 15:00",
        )
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr)
        self.assertIn("**Обновлено:** 2026-12-01", (p / "docs/sdd-power/TIMELINE.md").read_text(encoding="utf-8"))
        self.assertIn("- [x] **1.1 Первая**", (p / "docs/sdd-power/PLAN.md").read_text(encoding="utf-8"))

        # 4. Earlier --date inserts chronologically BELOW 15:00 (0 inversions!)
        r_old = self.sdd(
            "log",
            "--root", str(p),
            "--title", "1.1 Подготовка",
            "--done-text", "Сделан каркас.",
            "--date", "2026-12-09 10:00",
        )
        self.assertEqual(r_old.returncode, 0, r_old.stderr)
        wl = (p / "docs/sdd-power/WORKLOG.md").read_text(encoding="utf-8")
        self.assertLess(wl.index("15:00"), wl.index("10:00"))

        # 5. --position updates TIMELINE honestly
        r_pos = self.sdd(
            "log",
            "--root", str(p),
            "--title", "1.2 Вторая задача",
            "--done-text", "Сделана 1.2.",
            "--done", "1.2",
            "--position", "Этап 1 готов к закрытию",
            "--date", "2026-12-09 16:00",
        )
        self.assertEqual(r_pos.returncode, 0, r_pos.stderr)
        tl_txt = (p / "docs/sdd-power/TIMELINE.md").read_text(encoding="utf-8")
        self.assertIn("**Обновлено:** 2026-12-09", tl_txt)
        self.assertIn("**Текущее положение:** Этап 1 готов к закрытию", tl_txt)

        # 6. Brief filters out 'решено' and '~~struck~~' AND includes Decisions snippet in WORKLOG
        rb = self.sdd("brief", "--hook", "--root", str(p))
        self.assertNotIn("Вопрос закрыт с буквой е", rb.stdout)
        self.assertIn("Реально открытый", rb.stdout)
        self.assertNotIn("Зачёркнутая старая находка", rb.stdout)
        self.assertIn("Актуальная проблема", rb.stdout)
        self.assertIn("Решения: Выбрали стриминг вместо буферизации.", rb.stdout)

    def test_08_pre_invocation_parallel_session_drift_and_compact_recovery(self) -> None:
        p = self.make_git_proj("p8")
        self.sdd("setup", "--root", str(p), "--name", "SyncProj", "--docs", "SPEC.md")

        # Stage mini plugin dir
        plug = self.tmp / "plug_v51"
        (plug / "skills/sdd-power/scripts").mkdir(parents=True)
        shutil.copy2(SDD_PY, plug / "skills/sdd-power/scripts/sdd.py")
        shutil.copytree(REPO / "assets", plug / "skills/sdd-power/assets")
        env = self.env.copy()
        env["PLUGIN_ROOT"] = str(plug)

        art_dir = self.tmp / "artifacts_convA"
        base_payload = {
            "conversationId": "conv-A",
            "cwd": str(p),
            "artifactDirectoryPath": str(art_dir),
        }

        # 1. SessionStart establishes baseline
        r_start = run_cmd([sys.executable, str(SESSION_HOOK)], env=env, stdin=json.dumps(base_payload))
        self.assertEqual(r_start.returncode, 0, r_start.stderr)
        start_msg = json.loads(r_start.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("== sdd-power: сводка p8", start_msg)
        self.assertIn("записей пока нет", start_msg)

        # 2. First user turn PreInvocation(0) immediately after SessionStart -> zero noise ({})
        r_p0 = run_cmd(
            [sys.executable, str(PRE_INV_HOOK)],
            env=env,
            stdin=json.dumps({**base_payload, "invocationNum": 0, "initialNumSteps": 2, "lastUserInput": "Начинай"}),
        )
        self.assertEqual(r_p0.stdout.strip(), "{}")

        # 3. Intermediate tool round PreInvocation(1) -> zero noise ({})
        r_p1 = run_cmd(
            [sys.executable, str(PRE_INV_HOOK)],
            env=env,
            stdin=json.dumps({**base_payload, "invocationNum": 1, "initialNumSteps": 5, "lastUserInput": "Начинай"}),
        )
        self.assertEqual(r_p1.stdout.strip(), "{}")

        # 4. Simulate PARALLEL SESSION B: records locked decision, logs WORKLOG, commits code!
        self.sdd(
            "decide",
            "--root", str(p),
            "--topic", "Redirects",
            "--decision", "Variant A locked by owner",
            "--lock",
            "--source", "conv-B",
        )
        self.sdd(
            "log",
            "--root", str(p),
            "--title", "Stage 11 Variant A",
            "--done-text", "Implemented Variant A.",
            "--commit", "with-code",
        )
        (p / "variant_a.py").write_text("MODE = 'A'\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "-A"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "feat: Stage 11 Variant A"])

        # 5. Next turn in conv-A: PreInvocation(0) MUST catch external drift!
        r_drift = run_cmd(
            [sys.executable, str(PRE_INV_HOOK)],
            env=env,
            stdin=json.dumps({**base_payload, "invocationNum": 0, "initialNumSteps": 10, "lastUserInput": "Продолжай план"}),
        )
        self.assertEqual(r_drift.returncode, 0, r_drift.stderr)
        drift_data = json.loads(r_drift.stdout)
        drift_msg = drift_data["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("ВНЕШНЕЕ ОБНОВЛЕНИЕ ПРОЕКТА", drift_msg)
        self.assertIn("feat: Stage 11 Variant A", drift_msg)
        self.assertIn("[LOCKED] **D-001**", drift_msg)
        self.assertIn("Stage 11 Variant A", drift_msg)

        # 6. conv-A makes its OWN commit + Stop hook saves end-of-turn state -> next turn MUST NOT false-trigger!
        self.sdd(
            "log",
            "--root", str(p),
            "--title", "Own work in conv-A",
            "--done-text", "Updated docs.",
            "--commit", "with-code",
        )
        (p / "own.py").write_text("x = 2\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "-A"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "feat: own work"])
        r_stop = run_cmd(
            [sys.executable, str(COMMIT_HOOK)],
            env=env,
            stdin=json.dumps({**base_payload, "terminationReason": "NO_TOOL_CALL"}),
        )
        self.assertEqual(r_stop.stdout.strip(), "{}")

        r_after_own = run_cmd(
            [sys.executable, str(PRE_INV_HOOK)],
            env=env,
            stdin=json.dumps({**base_payload, "invocationNum": 0, "initialNumSteps": 20, "lastUserInput": "Дальше"}),
        )
        self.assertEqual(r_after_own.stdout.strip(), "{}")

        # 7. Simulate /compact -> next turn MUST auto-reinject fresh brief with D-001!
        r_cmp = run_cmd(
            [sys.executable, str(PRE_INV_HOOK)],
            env=env,
            stdin=json.dumps({**base_payload, "invocationNum": 0, "initialNumSteps": 22, "lastUserInput": "/compact"}),
        )
        self.assertEqual(r_cmp.stdout.strip(), "{}")

        r_after_cmp = run_cmd(
            [sys.executable, str(PRE_INV_HOOK)],
            env=env,
            stdin=json.dumps({**base_payload, "invocationNum": 0, "initialNumSteps": 3, "lastUserInput": "Приступай"}),
        )
        self.assertEqual(r_after_cmp.returncode, 0, r_after_cmp.stderr)
        cmp_data = json.loads(r_after_cmp.stdout)
        cmp_msg = cmp_data["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("автоматически восстановлена после /compact", cmp_msg)
        self.assertIn("[LOCKED] **D-001**", cmp_msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
