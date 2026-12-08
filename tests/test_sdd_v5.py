#!/usr/bin/env python3
"""Comprehensive regression tests for sdd-power v5 (sdd.py, hooks, quotas, write helpers, validator fixes)."""

from __future__ import annotations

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
        body_4200 = "a" * 4100
        body_5200 = "b" * 5100
        (p / "docs/sdd-power/WORKLOG.md").write_text(
            "# WORKLOG — Fix\n\n---\n\n"
            f"## [2026-12-08 12:00] — DP-039 аудит\n- **Что сделано:** {body_4200}\n- **Коммит:** записывается с кодом\n\n"
            f"## [2026-12-08 11:00] — DP-039 черновик\n- **Что сделано:** {body_5200}\n- **Коммит:** записывается с кодом\n",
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
        self.assertNotIn("сводка НЕ построена", msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
