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

    def sdd(self, *args: str, env_extra: dict | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
        env = self.env.copy()
        if env_extra:
            env.update(env_extra)
        return run_cmd([sys.executable, str(SDD_PY), *args], env=env, stdin=stdin)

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

        # Phase 1: close creates summary template and exits with code 2 (must fill before archiving/tagging)
        rc1 = self.sdd("close", "1", "core", "--root", str(p))
        self.assertEqual(rc1.returncode, 2)
        sum_file = p / "docs/sdd-power/stages/1-core.md"
        self.assertTrue(sum_file.is_file())
        self.assertNotIn("## Состав этапа", sum_file.read_text(encoding="utf-8"))

        # Fill summary & run Phase 2 with --commit (archives, commits docs/sdd-power/, tags stage/1 on NEW HEAD)
        sum_file.write_text(
            "# Этап 1 — Ядро\n\n"
            "**Статус:** завершён 2026-12-08 · **Тег:** `stage/1` · **Коммиты:** `abc1234..def5678`\n\n"
            "## Что сделано\n\n- Ядро реализовано и покрыто тестами.\n\n"
            "## Решения этапа и их вердикт\n\n"
            "- Простой CLI — образец: `app.py` — вердикт: помогло — основание: pytest OK\n\n"
            "## Отклонения от документации\n\n- нет\n\n"
            "## Как проверить\n\n```\npytest\n```\n\nВсе тесты зелёные.\n\n"
            "## Верификация\n\n"
            "- **Полнота:** задача 1.1 закрыта, 1.2 отложена.\n"
            "- **Корректность:** отвечает SPEC §1.\n"
            "- **Когерентность:** решения WORKLOG в коде.\n",
            encoding="utf-8",
        )
        rc = self.sdd("close", "1", "core", "--commit", "--root", str(p))
        self.assertEqual(rc.returncode, 0, rc.stderr)
        self.assertIn("Создан git-тег: `stage/1`", rc.stdout)
        self.assertIn("ВЕРДИКТ: трекинг без ошибок и предупреждений.", rc.stdout)
        self.assertIn("## Состав этапа", sum_file.read_text(encoding="utf-8"))
        self.assertLessEqual(len(list(bak.glob("*"))), 5)

        # Delete git tag stage/1 -> validate MUST catch missing tag (summary is already committed in HEAD)!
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

    def test_09_v52_cli_aliases_done_disambiguation_and_commit_guardrails(self) -> None:
        p = self.make_git_proj("p9")
        self.sdd("setup", "--root", str(p), "--name", "CliGuard")
        (p / "docs/sdd-power/PLAN.md").write_text(
            "# PLAN — CliGuard\n\nПоследнее обновление: 2026-12-01\n\n"
            "## Этап 51. Массовые задачи\n**DoD этапа:** всё.\n\n"
            "- [ ] **51.1 Первая**\n  - Основание: §1\n  - Проверка: ок\n"
            "- [ ] **51.2 Вторая**\n  - Основание: §1\n  - Проверка: ок\n"
            "- [ ] **51.3 Третья**\n  - Основание: §1\n  - Проверка: ок\n"
            "- [ ] **51.4 Четвёртая**\n  - Основание: §1\n  - Проверка: ок\n"
            "- [ ] **51.5 Пятая**\n  - Основание: §1\n  - Проверка: ок\n",
            encoding="utf-8",
        )
        # Aliases: --summary, --checks, --closed, --task with range 51.1-51.5, --commit none
        r1 = self.sdd(
            "log",
            "--root", str(p),
            "--title", "51.1-51.5 Пакетное закрытие",
            "--summary", "Закрыли задачи диапазона.",
            "--checks", "pytest 12/12",
            "--closed", "51.1–51.5",
            "--task", "51.1-51.5",
            "--commit", "none",
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        plan_txt = (p / "docs/sdd-power/PLAN.md").read_text(encoding="utf-8")
        for n in range(1, 6):
            self.assertIn(f"- [x] **51.{n} ", plan_txt)
        wl_txt = (p / "docs/sdd-power/WORKLOG.md").read_text(encoding="utf-8")
        self.assertIn("Коммит:** не коммитилось", wl_txt)
        self.assertNotIn("Коммит:** none", wl_txt)
        self.assertIn("pytest 12/12", wl_txt)

        # Prose accidentally passed to --done (with empty --done-text) -> disambiguated cleanly!
        r2 = self.sdd(
            "log",
            "--root", str(p),
            "--title", "51.5 Дополнительная правка",
            "--done", "Исправлена валидация формы и добавлен тест регрессии.",
            "--checked", "unittest OK",
            "--commit", "with-code",
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("текст из --done принят как --done-text", r2.stdout)
        self.assertIn("Исправлена валидация формы", (p / "docs/sdd-power/WORKLOG.md").read_text(encoding="utf-8"))

        # Alias --what and invalid --commit foo -> exit 2!
        r_bad = self.sdd(
            "log",
            "--root", str(p),
            "--title", "51.5 Плохой коммит",
            "--what", "Тест",
            "--commit", "foo",
        )
        self.assertEqual(r_bad.returncode, 2)
        self.assertIn("невалидное значение --commit", r_bad.stderr)

    def test_10_v52_json_stdin_and_powershell_dollar_safety(self) -> None:
        p = self.make_git_proj("p10")
        self.sdd("setup", "--root", str(p), "--name", "DollarSafe")
        (p / "pay.py").write_text("MIN_DEPOSIT = 5\n", encoding="utf-8")

        # 1. decide via --json-stdin with $5, $40+, \$0, quotes & Cyrillic
        dec_json = json.dumps(
            {
                "topic": "Оплата СБП",
                "decision": 'Мин. пополнение $5, VIP-тариф $40+, комиссия \\$0 ("нулевая")',
                "lock": True,
                "source": "owner",
            },
            ensure_ascii=False,
        )
        rd = self.sdd("decide", "--root", str(p), "--json-stdin", stdin=dec_json)
        self.assertEqual(rd.returncode, 0, rd.stderr)
        dec_txt = (p / "docs/sdd-power/DECISIONS.md").read_text(encoding="utf-8")
        self.assertIn('Мин. пополнение $5, VIP-тариф $40+, комиссия \\$0 ("нулевая")', dec_txt)

        # 2. log via --from-file
        payload_file = self.tmp / "log_payload.json"
        payload_file.write_text(
            json.dumps(
                {
                    "title": "1.1 Биллинг $5",
                    "done_text": "Добавлена проверка $5 и $40+ с сохранением \\$0.",
                    "verified": "pytest billing OK",
                    "commit": "with-code",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        rl = self.sdd("log", "--root", str(p), "--from-file", str(payload_file))
        self.assertEqual(rl.returncode, 0, rl.stderr)
        wl_txt = (p / "docs/sdd-power/WORKLOG.md").read_text(encoding="utf-8")
        self.assertIn("Добавлена проверка $5 и $40+ с сохранением \\$0.", wl_txt)

        # 3. lesson via --json-stdin
        ls_json = json.dumps(
            {
                "rule": "Передавай тексты с $5 и $40+ через --json-stdin в PowerShell, чтобы не съело переменную.",
                "reason": "WORKLOG 2026-12-19: биллинг $5",
                "section": "PowerShell",
            },
            ensure_ascii=False,
        )
        rls = self.sdd("lesson", "--root", str(p), "--json-stdin", stdin=ls_json)
        self.assertEqual(rls.returncode, 0, rls.stderr)
        ls_txt = (p / "docs/sdd-power/LESSONS.md").read_text(encoding="utf-8")
        self.assertIn("## PowerShell", ls_txt)
        self.assertIn("тексты с $5 и $40+", ls_txt)

        # 4. pattern via --json-stdin (checks sample existence!)
        pt_json = json.dumps(
            {
                "signal": "Сумма с $5 в PowerShell",
                "solution": "Передавать через --json-stdin",
                "sample": "pay.py:1",
                "verified": "pytest billing OK",
                "section": "CLI",
            },
            ensure_ascii=False,
        )
        rpt = self.sdd("pattern", "--root", str(p), "--json-stdin", stdin=pt_json)
        self.assertEqual(rpt.returncode, 0, rpt.stderr)
        pt_txt = (p / "docs/sdd-power/PATTERNS.md").read_text(encoding="utf-8")
        self.assertIn("Сумма с $5 в PowerShell", pt_txt)
        self.assertIn("`pay.py:1`", pt_txt)

        # Missing sample MUST fail with exit 2
        pt_bad = json.dumps(
            {
                "signal": "Несуществующий файл",
                "solution": "Проверка",
                "sample": "missing_file.py:1",
                "verified": "pytest",
            },
            ensure_ascii=False,
        )
        rpt_bad = self.sdd("pattern", "--root", str(p), "--json-stdin", stdin=pt_bad)
        self.assertEqual(rpt_bad.returncode, 2)

    def test_11_v52_alphanumeric_stage_ids_and_nonzero_refusal(self) -> None:
        p = self.make_git_proj("p11")
        self.sdd("setup", "--root", str(p), "--name", "AlphaStage", "--git-mode", "local-only")
        td = dt.date.today().isoformat()
        (p / "docs/sdd-power/PLAN.md").write_text(
            f"# PLAN — AlphaStage\n\nПоследнее обновление: {td}\n\n"
            "## Этап 4B. Парсер ответов\n"
            "**DoD этапа:** тесты парсера зелёные.\n\n"
            "- [ ] **4B.1 Разобрать JSON**\n  - Основание: SPEC §4B\n  - Проверка: pytest\n"
            "- [ ] **4B.2 Обработать ошибки**\n  - Основание: SPEC §4B\n  - Проверка: pytest\n",
            encoding="utf-8",
        )
        (p / "docs/sdd-power/TIMELINE.md").write_text(
            "| Этап | Статус | Начат | Завершён | Саммари | Комментарий |\n"
            "|---|---|---|---|---|---|\n"
            f"| 4B. Парсер ответов | в работе | {td} | — | — | |\n\n"
            f"**Обновлено:** {td}\n**Текущее положение:** этап 4B\n",
            encoding="utf-8",
        )
        rn = self.sdd("next", "--root", str(p))
        self.assertIn("Этап 4B.", rn.stdout)
        self.assertIn("4B.1 Разобрать JSON", rn.stdout)

        rl = self.sdd(
            "log",
            "--root", str(p),
            "--title", "4B.1 и 4B.2 Парсер готов",
            "--done-text", "Реализованы обе задачи этапа 4B.",
            "--tasks", "4B.1,4B.2",
        )
        self.assertEqual(rl.returncode, 0, rl.stderr)
        rv = self.sdd("validate", "--root", str(p))
        self.assertIn("этап 4B: все задачи [x]", rv.stdout)
        self.assertNotIn("без номера", rv.stdout)
        self.assertNotIn("не связана ни с одним этапом", rv.stdout)

        # Non-existent stage refusal -> exit 2!
        r_missing = self.sdd("close", "9Z", "nope", "--root", str(p))
        self.assertEqual(r_missing.returncode, 2)
        self.assertFalse((p / "docs/sdd-power/stages/9Z-nope.md").exists())

        # Unfilled template refusal -> exit 2!
        r_ph = self.sdd("close", "4B", "parser", "--root", str(p))
        self.assertEqual(r_ph.returncode, 2)
        r_ph2 = self.sdd("close", "4B", "parser", "--root", str(p))
        self.assertEqual(r_ph2.returncode, 2)
        self.assertIn("заглушки", r_ph2.stderr)

        # Fill summary & close 4B cleanly
        (p / "docs/sdd-power/stages/4B-parser.md").write_text(
            f"# Этап 4B — Парсер ответов\n\n**Статус:** завершён {td}\n\n"
            "## Что сделано\n\n- Парсер и обработка ошибок готовы.\n",
            encoding="utf-8",
        )
        rc = self.sdd("close", "4B", "parser", "--root", str(p))
        self.assertEqual(rc.returncode, 0, rc.stderr)
        self.assertIn("Этап 4B. Парсер ответов — закрыт", (p / "docs/sdd-power/PLAN.md").read_text(encoding="utf-8"))
        self.assertIn("| 4B. Парсер ответов | завершён |", (p / "docs/sdd-power/TIMELINE.md").read_text(encoding="utf-8"))

    def test_12_v52_close_tag_lifecycle_and_commit_flag(self) -> None:
        p = self.make_git_proj("p12")
        self.sdd("setup", "--root", str(p), "--name", "TagFlow", "--docs", "SPEC.md")
        td = dt.date.today().isoformat()
        (p / "docs/sdd-power/PLAN.md").write_text(
            f"# PLAN — TagFlow\n\nИсточник требований: `SPEC.md` — снимок от {td}\n"
            f"Последнее обновление: {td}\n\n"
            "## Этап 1. База\n**DoD этапа:** ok.\n\n"
            "- [x] **1.1 Сделано**\n  - Основание: SPEC\n  - Проверка: ok\n\n"
            "## Этап 2. Вторая часть\n**DoD этапа:** ok.\n\n"
            "- [x] **2.1 Сделано**\n  - Основание: SPEC\n  - Проверка: ok\n",
            encoding="utf-8",
        )
        (p / "docs/sdd-power/TIMELINE.md").write_text(
            "| Этап | Статус | Начат | Завершён | Саммари | Комментарий |\n"
            "|---|---|---|---|---|---|\n"
            f"| 1. База | в работе | {td} | — | — | |\n"
            f"| 2. Вторая часть | в работе | {td} | — | — | |\n\n"
            f"**Обновлено:** {td}\n**Текущее положение:** 1 и 2 готовы\n",
            encoding="utf-8",
        )
        self.sdd("log", "--root", str(p), "--title", "1.1 и 2.1 Готово", "--done-text", "Обе задачи готовы.")
        run_cmd(["git", "-C", str(p), "add", "-A"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "work done"])
        old_head = run_cmd(["git", "-C", str(p), "rev-parse", "HEAD"]).stdout.strip()

        # Stage 1: two-step close WITHOUT --commit
        self.assertEqual(self.sdd("close", "1", "base", "--root", str(p)).returncode, 2)
        (p / "docs/sdd-power/stages/1-base.md").write_text(
            f"# Этап 1 — База\n\n**Статус:** завершён {td}\n\n## Что сделано\n\n- База готова.\n",
            encoding="utf-8",
        )
        rc1 = self.sdd("close", "1", "base", "--root", str(p))
        self.assertEqual(rc1.returncode, 0, rc1.stderr)
        # MUST NOT tag old HEAD!
        self.assertEqual(run_cmd(["git", "-C", str(p), "tag", "-l", "stage/1"]).stdout.strip(), "")
        # validate MUST NOT warn while locally closed (only hint!)
        rv_local = self.sdd("validate", "--root", str(p))
        self.assertNotIn("git-тега `stage/1` нет", rv_local.stdout)
        self.assertIn("закрыт локально", rv_local.stdout)
        # sdd.py tag 1 BEFORE commit MUST fail with exit 1
        rt_fail = self.sdd("tag", "1", "--root", str(p))
        self.assertEqual(rt_fail.returncode, 1)
        # Commit closing files -> sdd.py tag 1 succeeds and points to NEW commit WITH stages/1-base.md!
        run_cmd(["git", "-C", str(p), "add", "docs/sdd-power"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "chore(sdd): close stage 1"])
        rt_ok = self.sdd("tag", "1", "--root", str(p))
        self.assertEqual(rt_ok.returncode, 0, rt_ok.stderr)
        tag1_sha = run_cmd(["git", "-C", str(p), "rev-parse", "stage/1"]).stdout.strip()
        self.assertNotEqual(tag1_sha, old_head)
        self.assertIn("1-base.md", run_cmd(["git", "-C", str(p), "ls-tree", "-r", "--name-only", "stage/1"]).stdout)

        # Stage 2: close --commit refuses if extraneous code file is staged
        (p / "docs/sdd-power/stages/2-part2.md").write_text(
            f"# Этап 2 — Вторая часть\n\n**Статус:** завершён {td}\n\n## Что сделано\n\n- Часть 2 готова.\n",
            encoding="utf-8",
        )
        (p / "wip_code.py").write_text("wip = True\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "wip_code.py"])
        rc2_refuse = self.sdd("close", "2", "part2", "--commit", "--root", str(p))
        self.assertEqual(rc2_refuse.returncode, 2)
        self.assertIn("посторонние файлы", rc2_refuse.stderr)
        # Unstage wip_code.py -> close --commit succeeds, commits ONLY docs/sdd-power/, tags new HEAD!
        run_cmd(["git", "-C", str(p), "reset", "HEAD", "wip_code.py"])
        rc2_ok = self.sdd("close", "2", "part2", "--commit", "--root", str(p))
        self.assertEqual(rc2_ok.returncode, 0, rc2_ok.stderr)
        tag2_files = run_cmd(["git", "-C", str(p), "show", "--name-only", "--format=", "stage/2"]).stdout
        self.assertIn("docs/sdd-power/stages/2-part2.md", tag2_files)
        self.assertNotIn("wip_code.py", tag2_files)

    def test_13_v52_readonly_brief_and_worktree_per_branch_seen(self) -> None:
        p = self.make_git_proj("p13")
        self.sdd("setup", "--root", str(p), "--name", "ROBrief", "--docs", "SPEC.md")
        run_cmd(["git", "-C", str(p), "add", "-A"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "add tracking"])
        # Remove any legacy .seen-commit if present
        leg = p / "docs/sdd-power/.seen-commit"
        if leg.exists():
            leg.unlink()
        self.assertEqual(run_cmd(["git", "-C", str(p), "status", "--short"]).stdout.strip(), "")

        # brief --hook in clean repo MUST leave git status COMPLETELY empty!
        rb = self.sdd("brief", "--hook", "--root", str(p))
        self.assertEqual(rb.returncode, 0, rb.stderr)
        self.assertEqual(run_cmd(["git", "-C", str(p), "status", "--short"]).stdout.strip(), "")
        self.assertFalse((p / "docs/sdd-power/.seen-commit").exists())
        seen_files = list((p / ".git/sdd-power").glob("seen-*.txt"))
        self.assertTrue(seen_files, "bookmark must be stored inside .git/sdd-power/")

        # Create real git worktree on branch feat-wt -> bookmark lives in .git/worktrees/<name>/sdd-power/
        wt = self.tmp / "p13_wt"
        r_wt = run_cmd(["git", "-C", str(p), "worktree", "add", "-b", "feat-wt", str(wt)])
        self.assertEqual(r_wt.returncode, 0, r_wt.stderr)
        rb_wt = self.sdd("brief", "--hook", "--root", str(wt))
        self.assertEqual(rb_wt.returncode, 0, rb_wt.stderr)
        self.assertEqual(run_cmd(["git", "-C", str(wt), "status", "--short"]).stdout.strip(), "")
        wt_seen = list((p / ".git/worktrees/p13_wt/sdd-power").glob("seen-*.txt"))
        self.assertTrue(wt_seen, "worktree bookmark must be isolated inside .git/worktrees/<name>/sdd-power/")

        # Switching branches in main repo preserves original branch bookmark; amend/reset caught via merge-base
        orig_branch = run_cmd(["git", "-C", str(p), "branch", "--show-current"]).stdout.strip()
        run_cmd(["git", "-C", str(p), "checkout", "-qb", "side-branch"])
        (p / "side.py").write_text("s = 1\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "side.py"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "side commit"])
        self.sdd("brief", "--hook", "--root", str(p))
        # Amend commit on side-branch -> previous seen is no longer ancestor of HEAD -> detected!
        (p / "side.py").write_text("s = 2\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "side.py"])
        run_cmd(["git", "-C", str(p), "commit", "--amend", "-qm", "side commit amended"])
        rb_amend = self.sdd("brief", "--hook", "--root", str(p))
        self.assertIn("не является предком HEAD", rb_amend.stdout)

        # Back to original branch -> original branch bookmark still exists intact
        run_cmd(["git", "-C", str(p), "checkout", "-q", orig_branch])
        rb_back = self.sdd("brief", "--hook", "--root", str(p))
        self.assertNotIn("не является предком HEAD", rb_back.stdout)
        # Clean up worktree before tearDown
        run_cmd(["git", "-C", str(p), "worktree", "remove", "--force", str(wt)])

    def test_14_v52_git_modes_matrix(self) -> None:
        # 1) local-only via .git/info/exclude
        p_loc = self.make_git_proj("p14_local")
        r_s = self.sdd("setup", "--root", str(p_loc), "--name", "LocalOnly", "--git-mode", "local-only")
        self.assertEqual(r_s.returncode, 0, r_s.stderr)
        self.assertIn("docs/sdd-power/", (p_loc / ".git/info/exclude").read_text(encoding="utf-8"))
        # docs/sdd-power/ MUST NOT show up in git status!
        st_out = run_cmd(["git", "-C", str(p_loc), "status", "--short"]).stdout
        self.assertNotIn("docs/sdd-power", st_out)

        # Commit code WITHOUT logging -> commit_guard MUST block in local-only!
        (p_loc / "a.py").write_text("a = 1\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p_loc), "add", "a.py"])
        run_cmd(["git", "-C", str(p_loc), "commit", "-qm", "feat: a without log"])
        cg_block = run_cmd(
            [sys.executable, str(COMMIT_HOOK)],
            stdin=json.dumps({"cwd": str(p_loc), "terminationReason": "NO_TOOL_CALL"}),
        )
        self.assertIn('"decision": "continue"', cg_block.stdout)

        # Log BEFORE commit (records локальный трекинг (HEAD <prev_sha>)) -> commit_guard MUST allow!
        rl = self.sdd("log", "--root", str(p_loc), "--title", "1.1 Local work", "--done-text", "Added b.py")
        self.assertEqual(rl.returncode, 0, rl.stderr)
        self.assertIn("локальный трекинг (HEAD", (p_loc / "docs/sdd-power/WORKLOG.md").read_text(encoding="utf-8"))
        (p_loc / "b.py").write_text("b = 2\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p_loc), "add", "b.py"])
        run_cmd(["git", "-C", str(p_loc), "commit", "-qm", "feat: b with local log"])
        cg_ok = run_cmd(
            [sys.executable, str(COMMIT_HOOK)],
            stdin=json.dumps({"cwd": str(p_loc), "terminationReason": "NO_TOOL_CALL"}),
        )
        self.assertEqual(cg_ok.stdout.strip(), "{}")

        # 2) Auto-detect local-only from existing .gitignore (aipedant pattern)
        p_gi = self.make_git_proj("p14_gi")
        (p_gi / ".gitignore").write_text("docs/sdd-power/\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p_gi), "add", ".gitignore"])
        run_cmd(["git", "-C", str(p_gi), "commit", "-qm", "ignore sdd"])
        self.sdd("setup", "--root", str(p_gi), "--name", "GiAuto")
        td = dt.date.today().isoformat()
        (p_gi / "docs/sdd-power/PLAN.md").write_text(
            f"# PLAN — GiAuto\n\nПоследнее обновление: {td}\n\n"
            "## Этап 1. Авто\n**DoD этапа:** ok.\n\n- [x] **1.1 Задача**\n  - Основание: §1\n  - Проверка: ok\n",
            encoding="utf-8",
        )
        (p_gi / "docs/sdd-power/TIMELINE.md").write_text(
            "| Этап | Статус | Начат | Завершён | Саммари | Комментарий |\n"
            "|---|---|---|---|---|---|\n"
            f"| 1. Авто | в работе | {td} | — | — | |\n\n**Обновлено:** {td}\n",
            encoding="utf-8",
        )
        self.sdd("log", "--root", str(p_gi), "--title", "1.1 Сделано", "--done-text", "Готово.")
        (p_gi / "docs/sdd-power/stages/1-auto.md").write_text(
            f"# Этап 1 — Авто\n\n**Статус:** завершён {td}\n\n## Что сделано\n\n- Готово.\n",
            encoding="utf-8",
        )
        rc_gi = self.sdd("close", "1", "auto", "--root", str(p_gi))
        self.assertEqual(rc_gi.returncode, 0, rc_gi.stderr)
        self.assertIn("git_mode=local-only", rc_gi.stdout)
        self.assertEqual(run_cmd(["git", "-C", str(p_gi), "tag", "-l", "stage/1"]).stdout.strip(), "")
        self.assertNotIn("git-тега `stage/1` нет", self.sdd("validate", "--root", str(p_gi)).stdout)

        # 3) team-github: no stage/* tags required + merge-conflict warning on diverged branch
        p_tg = self.make_git_proj("p14_tg")
        self.sdd("setup", "--root", str(p_tg), "--name", "TeamGH", "--git-mode", "team-github")
        (p_tg / "docs/sdd-power/PLAN.md").write_text(
            f"# PLAN — TeamGH\n\nПоследнее обновление: {td}\n\n"
            "## Этап 1. PR\n**DoD этапа:** ok.\n\n- [x] **1.1 Фича**\n  - Основание: §1\n  - Проверка: ok\n",
            encoding="utf-8",
        )
        (p_tg / "docs/sdd-power/TIMELINE.md").write_text(
            "| Этап | Статус | Начат | Завершён | Саммари | Комментарий |\n"
            "|---|---|---|---|---|---|\n"
            f"| 1. PR | в работе | {td} | — | — | |\n\n**Обновлено:** {td}\n",
            encoding="utf-8",
        )
        self.sdd("log", "--root", str(p_tg), "--title", "1.1 База", "--done-text", "База в main.")
        run_cmd(["git", "-C", str(p_tg), "add", "-A"])
        run_cmd(["git", "-C", str(p_tg), "commit", "-qm", "base tracking"])
        main_br = run_cmd(["git", "-C", str(p_tg), "branch", "--show-current"]).stdout.strip()
        run_cmd(["git", "-C", str(p_tg), "checkout", "-qb", "feat/pr1"])
        self.sdd("log", "--root", str(p_tg), "--title", "1.1 В ветке", "--done-text", "Правка в ветке.", "--position", "ветка")
        run_cmd(["git", "-C", str(p_tg), "add", "-A"])
        run_cmd(["git", "-C", str(p_tg), "commit", "-qm", "branch work"])
        # Advance main too on WORKLOG.md to create real conflict risk
        run_cmd(["git", "-C", str(p_tg), "checkout", "-q", main_br])
        self.sdd("log", "--root", str(p_tg), "--title", "1.1 В main", "--done-text", "Правка в main.")
        run_cmd(["git", "-C", str(p_tg), "add", "-A"])
        run_cmd(["git", "-C", str(p_tg), "commit", "-qm", "main work"])
        run_cmd(["git", "-C", str(p_tg), "checkout", "-q", "feat/pr1"])
        rb_tg = self.sdd("brief", "--hook", "--root", str(p_tg))
        self.assertIn("merge-конфликт", rb_tg.stdout)
        self.assertIn("WORKLOG.md", rb_tg.stdout)

        # 4) none (no .git) & unborn git (git init, 0 commits)
        p_nogit = self.tmp / "p14_nogit"
        p_nogit.mkdir()
        self.sdd("setup", "--root", str(p_nogit), "--name", "NoGit")
        rl_ng = self.sdd("log", "--root", str(p_nogit), "--title", "1.1 Без git", "--done-text", "Работа на диске.")
        self.assertEqual(rl_ng.returncode, 0, rl_ng.stderr)
        self.assertIn("не коммитилось: проект без git", (p_nogit / "docs/sdd-power/WORKLOG.md").read_text(encoding="utf-8"))
        cg_ng = run_cmd(
            [sys.executable, str(COMMIT_HOOK)],
            stdin=json.dumps({"cwd": str(p_nogit), "terminationReason": "NO_TOOL_CALL"}),
        )
        self.assertEqual(cg_ng.returncode, 0)
        self.assertEqual(cg_ng.stdout.strip(), "{}")

        p_unborn = self.tmp / "p14_unborn"
        p_unborn.mkdir()
        run_cmd(["git", "-C", str(p_unborn), "init", "-q"])
        self.sdd("setup", "--root", str(p_unborn), "--name", "Unborn")
        cg_ub = run_cmd(
            [sys.executable, str(COMMIT_HOOK)],
            stdin=json.dumps({"cwd": str(p_unborn), "terminationReason": "NO_TOOL_CALL"}),
        )
        self.assertEqual(cg_ub.returncode, 0)
        self.assertEqual(cg_ub.stdout.strip(), "{}")
        pi_ub = run_cmd(
            [sys.executable, str(PRE_INV_HOOK)],
            stdin=json.dumps({"cwd": str(p_unborn), "invocationNum": 0, "conversationId": "ub-1"}),
        )
        self.assertEqual(pi_ub.returncode, 0)
        self.assertEqual(pi_ub.stdout.strip(), "{}")

    def test_15_v52_nested_subproject_scoping(self) -> None:
        p = self.make_git_proj("p15_mono")
        seo = p / "seo"
        seo.mkdir()
        (seo / "seo_plan.md").write_text("# SEO\n", encoding="utf-8")
        self.sdd("setup", "--root", str(seo), "--name", "NestedSEO", "--docs", "seo_plan.md")
        run_cmd(["git", "-C", str(p), "add", "-A"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "init nested seo"])

        # Initialize bookmark & PreInvocation baseline for nested subproject
        self.sdd("brief", "--hook", "--root", str(seo))
        art = self.tmp / "art_nested"
        base_pl = {"conversationId": "nested-1", "cwd": str(seo), "artifactDirectoryPath": str(art)}
        plug = self.tmp / "plug_nested"
        (plug / "skills/sdd-power/scripts").mkdir(parents=True)
        shutil.copy2(SDD_PY, plug / "skills/sdd-power/scripts/sdd.py")
        shutil.copytree(REPO / "assets", plug / "skills/sdd-power/assets")
        env = self.env.copy()
        env["PLUGIN_ROOT"] = str(plug)
        run_cmd([sys.executable, str(SESSION_HOOK)], env=env, stdin=json.dumps(base_pl))

        # Commit in PARENT app (outside seo/) -> MUST NOT trigger commit_guard, commits_report, or pre_invocation!
        (p / "app_root.py").write_text("root = 1\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "app_root.py"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "feat(root): unrelated parent change"])

        cg_parent = run_cmd(
            [sys.executable, str(COMMIT_HOOK)],
            stdin=json.dumps({**base_pl, "terminationReason": "NO_TOOL_CALL"}),
        )
        self.assertEqual(cg_parent.stdout.strip(), "{}")

        rb_parent = self.sdd("brief", "--hook", "--root", str(seo))
        self.assertNotIn("Коммиты без записи WORKLOG", rb_parent.stdout)

        pi_parent = run_cmd(
            [sys.executable, str(PRE_INV_HOOK)],
            env=env,
            stdin=json.dumps({**base_pl, "invocationNum": 0, "initialNumSteps": 2, "lastUserInput": "next"}),
        )
        self.assertEqual(pi_parent.stdout.strip(), "{}")

        # Commit INSIDE seo/ without WORKLOG -> MUST trigger commit_guard and commits_report!
        (seo / "audit.py").write_text("audit = 1\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "seo/audit.py"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "feat(seo): add audit"])
        cg_seo = run_cmd(
            [sys.executable, str(COMMIT_HOOK)],
            stdin=json.dumps({**base_pl, "terminationReason": "NO_TOOL_CALL"}),
        )
        self.assertIn('"decision": "continue"', cg_seo.stdout)
        rb_seo = self.sdd("brief", "--hook", "--root", str(seo))
        self.assertIn("feat(seo): add audit", rb_seo.stdout)

    def test_16_v52_ops_entries_strict_since_and_doctor_fix(self) -> None:
        p = self.make_git_proj("p16_doc")
        # Create >= 5 commits so --adopt / live-code detection triggers
        for i in range(5):
            (p / f"mod_{i}.py").write_text(f"x = {i}\n", encoding="utf-8")
            run_cmd(["git", "-C", str(p), "add", f"mod_{i}.py"])
            run_cmd(["git", "-C", str(p), "commit", "-qm", f"commit {i}"])
        rs = self.sdd("setup", "--root", str(p), "--name", "DocFix", "--adopt")
        self.assertEqual(rs.returncode, 0, rs.stderr)
        self.assertIn("Этап 0. Исходное состояние", rs.stdout)

        # Write PLAN/TIMELINE/WORKLOG with:
        # - old >22-line entry BEFORE strict_since (must NOT warn!)
        # - date inversion in WORKLOG
        # - stale PLAN & TIMELINE dates
        # - legacy .seen-commit & missing DECISIONS.md
        (p / "docs/sdd-power/config.yml").write_text(
            "project: DocFix\nstrict_since: 2026-12-01\nsnapshot_date: 2026-12-10\n",
            encoding="utf-8",
        )
        (p / "docs/sdd-power/PLAN.md").write_text(
            "# PLAN — DocFix\n\nИсточник требований: `SPEC.md` — снимок от 2026-12-01\n"
            "Последнее обновление: 2026-12-01\n\n"
            "## Этап 1. Работа\n**DoD этапа:** ok.\n\n"
            "- [ ] **1.1 Задача**\n  - Основание: SPEC\n  - Проверка: ok\n",
            encoding="utf-8",
        )
        (p / "docs/sdd-power/TIMELINE.md").write_text(
            "| Этап | Статус | Начат | Завершён | Саммари | Комментарий |\n"
            "|---|---|---|---|---|---|\n"
            "| 1. Работа | в работе | 2026-12-01 | — | — | |\n\n"
            "**Обновлено:** 2026-12-01\n**Текущее положение:** 1.1\n",
            encoding="utf-8",
        )
        long_old = "\n".join(f"- строка {i}" for i in range(28))
        (p / "docs/sdd-power/WORKLOG.md").write_text(
            "# WORKLOG — DocFix\n\n---\n\n"
            "## [2026-12-05 10:00] — 1.1 Ранняя запись\n- **Что сделано:** часть 1\n- **Коммит:** записывается с кодом\n\n"
            "## [2026-12-08 15:00] — 1.1 Более новая стоит ниже\n- **Что сделано:** часть 2\n- **Коммит:** записывается с кодом\n\n"
            f"## [2026-08-15 10:00] — Старая длинная запись\n{long_old}\n",
            encoding="utf-8",
        )
        (p / "docs/sdd-power/DECISIONS.md").unlink()
        (p / "docs/sdd-power/.seen-commit").write_text(
            run_cmd(["git", "-C", str(p), "rev-parse", "HEAD"]).stdout.strip() + "\n",
            encoding="utf-8",
        )

        # Log an --ops entry -> MUST NOT trigger "вне плана" warning!
        ro = self.sdd(
            "log",
            "--root", str(p),
            "--title", "Разовый аудит сервера",
            "--done-text", "Проверили логи nginx.",
            "--ops",
            "--date", "2026-12-10 12:00",
        )
        self.assertEqual(ro.returncode, 0, ro.stderr)
        self.assertIn("[ops] Разовый аудит сервера", (p / "docs/sdd-power/WORKLOG.md").read_text(encoding="utf-8"))

        # Check validate before doctor: old >22-line entry MUST NOT warn, --ops MUST NOT warn!
        rv_pre = self.sdd("validate", "--root", str(p))
        self.assertNotIn("Старая длинная запись", rv_pre.stdout)
        self.assertNotIn("не связана ни с одним этапом", rv_pre.stdout)
        self.assertIn("более новая запись стоит ниже", rv_pre.stdout)

        # brief --hook MUST NOT spam "Нет DECISIONS.md"
        rb_no_dec = self.sdd("brief", "--hook", "--root", str(p))
        self.assertNotIn("Нет DECISIONS.md", rb_no_dec.stdout)

        # Run doctor --fix -> fixes inversions, stale dates, snapshot mismatch, creates DECISIONS.md, moves .seen-commit!
        rdoc = self.sdd("doctor", "--fix", "--root", str(p))
        self.assertEqual(rdoc.returncode, 0, rdoc.stderr)
        self.assertTrue((p / "docs/sdd-power/DECISIONS.md").is_file())
        self.assertFalse((p / "docs/sdd-power/.seen-commit").exists())
        wl_fixed = (p / "docs/sdd-power/WORKLOG.md").read_text(encoding="utf-8")
        self.assertLess(wl_fixed.index("2026-12-10 12:00"), wl_fixed.index("2026-12-08 15:00"))
        self.assertLess(wl_fixed.index("2026-12-08 15:00"), wl_fixed.index("2026-12-05 10:00"))
        rv_post = self.sdd("validate", "--root", str(p))
        self.assertIn("ВЕРДИКТ: трекинг без ошибок и предупреждений.", rv_post.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
