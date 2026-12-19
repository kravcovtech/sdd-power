#!/usr/bin/env python3
"""Regression tests for sdd-power v5.4 audit fixes (sdd_core, quotepath, local-only, merge, EN templates, hooks_core)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SDD_PY = REPO / "scripts" / "sdd.py"

if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

from hooks_core import guard, state as st  # noqa: E402
from hooks_core.adapters import claude_code, codex  # noqa: E402
from sdd_core.common import parse_config_text, update_config_text  # noqa: E402
from sdd_core.parsers import parse_plan, parse_worklog_entries  # noqa: E402


def run_cmd(cmd: list[str], cwd: Path | None = None, env: dict | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def git(cwd: Path, *args: str) -> str:
    r = run_cmd(["git", "-c", "core.quotepath=false", "-C", str(cwd), *args])
    if r.returncode != 0:
        raise AssertionError(f"git {args} failed: {r.stderr}")
    return r.stdout.strip()


def init_git(cwd: Path) -> None:
    git(cwd, "init")
    git(cwd, "config", "user.email", "audit@sdd.local")
    git(cwd, "config", "user.name", "Audit")


class TestAuditV54(unittest.TestCase):
    def sdd(self, *args: str, env: dict | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
        return run_cmd([sys.executable, "-X", "utf8", str(SDD_PY), *args], env=env, stdin=stdin)

    def test_01_cyrillic_nested_subproject_quotepath(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            init_git(root)
            sub = root / "Проект"
            sub.mkdir()
            self.assertEqual(self.sdd("setup", "--root", str(sub), "--name", "Кириллица", "--mode", "tickets").returncode, 0)
            git(root, "add", ".")
            git(root, "commit", "-m", "init cyrillic subproject")
            self.sdd("brief", "--root", str(sub))

            # 1) Unlogged commit inside Cyrillic subproject MUST be caught by commit_guard
            (sub / "app.py").write_text("x = 1\n", encoding="utf-8")
            git(root, "add", ".")
            git(root, "commit", "-m", "feat: unlogged in cyrillic")
            _, reason = guard.check_commit_guard(sub)
            self.assertIsNotNone(reason, "commit_guard must block unlogged commit in Cyrillic subproject")

            # 2) Atomic commit WITH WORKLOG.md inside Cyrillic subproject MUST pass guard & commits_report
            self.assertEqual(
                self.sdd("log", "--root", str(sub), "--title", "[ops] update", "--done-text", "ok", "--commit", "with-code").returncode,
                0,
            )
            (sub / "app.py").write_text("x = 2\n", encoding="utf-8")
            git(root, "add", ".")
            git(root, "commit", "-m", "feat: atomic logged commit")
            _, reason2 = guard.check_commit_guard(sub)
            self.assertIsNone(reason2, f"atomic commit should pass guard, got: {reason2}")
            b = self.sdd("brief", "--root", str(sub))
            self.assertNotIn("feat: atomic logged commit", b.stdout)

    def test_02_local_only_strict_matching_guard_and_commits_report(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            init_git(root)
            (root / "f.txt").write_text("v1\n", encoding="utf-8")
            git(root, "add", ".")
            git(root, "commit", "-m", "c1")
            self.sdd("setup", "--root", str(root), "--name", "LocStrict", "--mode", "tickets", "--git-mode", "local-only")
            self.sdd("brief", "--root", str(root))
            sha1 = git(root, "rev-parse", "--short=7", "HEAD")

            # Log commit 1 explicitly by SHA (even with future ts)
            self.assertEqual(
                self.sdd(
                    "log", "--root", str(root), "--title", "[ops] c1", "--done-text", "c1 work", "--commit", sha1, "--date", "2099-01-01 00:01"
                ).returncode,
                0,
            )
            # Commit 2 WITHOUT logging MUST be blocked by commit_guard and reported by brief
            (root / "f.txt").write_text("v2\n", encoding="utf-8")
            git(root, "add", "f.txt")
            git(root, "commit", "-m", "c2 unlogged")
            _, reason = guard.check_commit_guard(root)
            self.assertIsNotNone(reason, "commit 2 without log must be blocked in local-only")
            b = self.sdd("brief", "--root", str(root))
            self.assertIn("c2 unlogged", b.stdout)

            # Log BEFORE commit 3 with default `локальный трекинг (HEAD <sha2>)` -> MUST pass guard
            self.assertEqual(
                self.sdd("log", "--root", str(root), "--title", "[ops] c3", "--done-text", "c3 work").returncode,
                0,
            )
            (root / "f.txt").write_text("v3\n", encoding="utf-8")
            git(root, "add", "f.txt")
            git(root, "commit", "-m", "c3 logged before")
            _, reason3 = guard.check_commit_guard(root)
            self.assertIsNone(reason3)

    def test_03_clean_merge_commit_exempt_in_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            init_git(root)
            self.sdd("setup", "--root", str(root), "--name", "Merge", "--mode", "tickets")
            (root / "base.txt").write_text("base\n", encoding="utf-8")
            git(root, "add", ".")
            git(root, "commit", "-m", "base")
            git(root, "checkout", "-b", "feat")
            self.sdd("log", "--root", str(root), "--title", "[ops] feat", "--done-text", "feat", "--commit", "with-code")
            (root / "feat.txt").write_text("feat\n", encoding="utf-8")
            git(root, "add", ".")
            git(root, "commit", "-m", "feat work")
            git(root, "checkout", "-")
            (root / "main.txt").write_text("main\n", encoding="utf-8")
            git(root, "add", ".")
            git(root, "commit", "-m", "main change [skip-sdd]")
            git(root, "merge", "--no-ff", "feat", "-m", "Merge branch feat")
            _, reason = guard.check_commit_guard(root)
            self.assertIsNone(reason, f"clean merge commit must not be blocked: {reason}")

    def test_04_setup_lang_en_from_ru_skill_uses_english_templates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            r = self.sdd("setup", "--root", str(root), "--name", "MyApp", "--lang", "en", "--mode", "tickets")
            self.assertEqual(r.returncode, 0, r.stderr)
            plan_txt = (root / "docs/sdd-power/PLAN.md").read_text(encoding="utf-8")
            self.assertIn("# PLAN — MyApp", plan_txt)
            self.assertIn("Last updated:", plan_txt)
            self.assertNotIn("<название проекта>", plan_txt)
            dec_txt = (root / "docs/sdd-power/DECISIONS.md").read_text(encoding="utf-8")
            self.assertIn("# DECISIONS — MyApp", dec_txt)
            self.assertIn("| ID | Date & Time |", dec_txt)

    def test_05_close_commit_no_tag_team_github_and_escaped_pipe(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            init_git(root)
            self.sdd("setup", "--root", str(root), "--name", "CloseTest", "--mode", "tickets")
            (root / "docs/sdd-power/PLAN.md").write_text(
                "# PLAN — CloseTest\nПоследнее обновление: 2026-12-19\n\n"
                "## Этап 1. Ядро\n**DoD этапа:** ok\n\n"
                "- [x] **1.1** Задача\n  - Основание: тест\n  - Проверка: ok\n",
                encoding="utf-8",
            )
            (root / "docs/sdd-power/TIMELINE.md").write_text(
                "# TIMELINE — CloseTest\n\n"
                "| Этап | Статус | Начат | Завершён | Саммари | Примечание |\n"
                "|---|---|---|---|---|---|\n"
                r"| 1. Ядро (A \| B) | в работе | 2026-12-19 | — | — | ok |" + "\n\n"
                "**Обновлено:** 2026-12-19\n**Текущее положение:** ок\n",
                encoding="utf-8",
            )
            (root / "docs/sdd-power/stages/1-core.md").write_text(
                "# Этап 1. Ядро\n\n**Дата:** 2026-12-19\n**Тег:** `stage/1` · **Коммиты:** `abc1234..def5678`\n\n## Что сделано\nГотово.\n",
                encoding="utf-8",
            )
            git(root, "add", ".")
            git(root, "commit", "-m", "init")
            before = git(root, "rev-parse", "HEAD")

            r = self.sdd("close", "1", "core", "--root", str(root), "--commit", "--no-tag")
            self.assertEqual(r.returncode, 0, r.stderr)
            after = git(root, "rev-parse", "HEAD")
            self.assertNotEqual(before, after, "--commit --no-tag must still create the closing commit")
            self.assertEqual(git(root, "tag", "-l", "stage/1"), "", "--no-tag must not create stage/1 tag")
            tl_txt = (root / "docs/sdd-power/TIMELINE.md").read_text(encoding="utf-8")
            self.assertIn(r"1. Ядро (A \| B) | завершён |", tl_txt)

    def test_06_promote_en_library_and_stack_sanitization(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            lib_dir = root / "lib"
            (lib_dir / "python").mkdir(parents=True)
            idx = lib_dir / "python" / "INDEX.md"
            idx.write_text("# sdd-power library — python\n\n---\n\n## Mistakes not to repeat\n\n## Verified solutions\n", encoding="utf-8")
            env = dict(os.environ, SDD_LIBRARY=str(lib_dir))
            r = self.sdd("promote", "--root", str(root), "--kind", "lesson", "--text", "always use utf-8", "--stack", "python", env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("always use utf-8", idx.read_text(encoding="utf-8"))

            bad = self.sdd("promote", "--root", str(root), "--kind", "lesson", "--text", "x", "--stack", "../../evil", env=env)
            self.assertEqual(bad.returncode, 2)

    def test_07_worklog_commit_field_strict_and_code_fence(self) -> None:
        wl = (
            "# WORKLOG — T\n\n---\n\n"
            "## [2026-12-19 10:00] — [ops] Fix hook\n\n"
            "- **Что сделано:** Поправил Commit guard и обработку Коммит-хука\n"
            "- **Коммит:** `a1b2c3d`\n\n"
            "```markdown\n"
            "## [2026-12-19 11:00] — Fake entry inside fence\n"
            "```\n"
        )
        entries = parse_worklog_entries(wl)
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0]["has_commit"])
        self.assertTrue(entries[0]["has_sha_or_tag"])
        self.assertIn("a1b2c3d", entries[0]["commit_line"])

    def test_08_config_yaml_quotes_comments_and_multiline_list_update(self) -> None:
        raw = '# cfg\ngit_mode: "local-only"  # fork\nstack:\n  - python\n  - postgres\nmode: docs # inline\n'
        parsed = parse_config_text(raw)
        self.assertEqual(parsed["git_mode"], "local-only")
        self.assertEqual(parsed["mode"], "docs")
        self.assertEqual(parsed["stack"], "python postgres")

        updated = update_config_text(raw, "stack", "go")
        self.assertIn("stack: go\n", updated)
        self.assertNotIn("- python", updated)
        self.assertNotIn("- postgres", updated)

    def test_09_claude_post_bash_quoted_flags_cd_and_fallback_root(self) -> None:
        self.assertTrue(claude_code._is_effective_git_commit('git commit -m "fix --dry-run flag"'))
        self.assertTrue(claude_code._is_effective_git_commit('git commit -m "document -h option"'))
        self.assertFalse(claude_code._is_effective_git_commit("git commit --dry-run -m 'test'"))
        self.assertFalse(claude_code._is_effective_git_commit("git commit --help"))
        self.assertTrue(claude_code._is_effective_git_commit("git status -h && git commit -m 'real'"))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sub = root / "subrepo"
            sub.mkdir()
            init_git(sub)
            self.sdd("setup", "--root", str(sub), "--name", "Sub", "--mode", "tickets")
            (sub / "a.py").write_text("x=1\n", encoding="utf-8")
            git(sub, "add", "a.py")
            git(sub, "commit", "-m", "unlogged in subrepo")

            res = claude_code.handle_post_bash(
                {"cwd": str(root), "tool_input": {"command": f'cd "{sub}" && git commit -m "unlogged in subrepo"'}}
            )
            self.assertEqual(res.get("decision"), "block")

            # Fallback state file path works when session_id is omitted
            sf = st.state_file_path({"cwd": str(sub)}, ide="codex", fallback_root=sub)
            self.assertIsNotNone(sf)
            self.assertIn("codex_ws_", sf.name)

    def test_10_hooks_cleanup_project_cleans_agents_and_settings_local(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".agents").mkdir()
            (root / ".agents/hooks.json").write_text(
                json.dumps({"sdd-power-session-start": {"SessionStart": []}, "other-plugin": {"Stop": []}}),
                encoding="utf-8",
            )
            (root / ".claude").mkdir()
            (root / ".claude/settings.local.json").write_text(
                json.dumps({"hooks": {"SessionStart": [{"hooks": [{"command": "python sdd-power"}]}]}, "keep": 1}),
                encoding="utf-8",
            )
            r = self.sdd("hooks", "cleanup-project", "--root", str(root))
            self.assertEqual(r.returncode, 0, r.stderr)
            ag_data = json.loads((root / ".agents/hooks.json").read_text(encoding="utf-8"))
            self.assertNotIn("sdd-power-session-start", ag_data)
            self.assertIn("other-plugin", ag_data)
            cl_data = json.loads((root / ".claude/settings.local.json").read_text(encoding="utf-8"))
            self.assertNotIn("hooks", cl_data)
            self.assertEqual(cl_data.get("keep"), 1)
            st_out = self.sdd("hooks", "status", "--root", str(root)).stdout
            self.assertIn("чисто (0 локальных дублей)", st_out)

    def test_11_plan_closed_title_and_dup_stage_detection(self) -> None:
        pl = parse_plan(
            "## Этап 1. Ядро\n**DoD этапа:** ok\n\n- [ ] **1.1** A\n\n"
            "## Этап 1. Дубль\n**DoD этапа:** ok\n\n- [ ] **1.2** B\n\n"
            "## Этап 2. Интеграция — closed-source API\n**DoD этапа:** ok\n\n- [ ] **2.1** C\n\n"
            "## Этап 3. Релиз — закрыт\n<!-- закрыт -->\n"
        )
        self.assertFalse(pl["stages"]["2"]["hclosed"])
        self.assertTrue(pl["stages"]["3"]["hclosed"])
        self.assertIn("1", pl["dup_stages"])

    def test_12_cli_flag_equals_int_validation_auto_closed_plan_and_pruned_walk(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # --flag=value support
            r = self.sdd("setup", f"--root={root}", "--name=EqTest", "--mode=tickets")
            self.assertEqual(r.returncode, 0, r.stderr)
            # Invalid --keep int gives exit 2 without traceback
            r_bad = self.sdd("compact", f"--root={root}", "--keep=abc")
            self.assertEqual(r_bad.returncode, 2)
            self.assertNotIn("Traceback", r_bad.stderr)
            # log --tasks auto-populates Закрыто в PLAN.md
            (root / "docs/sdd-power/PLAN.md").write_text(
                "# PLAN — EqTest\nПоследнее обновление: 2026-12-19\n\n"
                "## Этап 1. Core\n**DoD этапа:** ok\n\n"
                "- [ ] **1.1** Task\n  - Основание: d\n  - Проверка: ok\n",
                encoding="utf-8",
            )
            self.assertEqual(
                self.sdd("log", f"--root={root}", "--title=1.1 Task", "--done-text=Did it", "--tasks=1.1", "--no-validate").returncode,
                0,
            )
            wl = (root / "docs/sdd-power/WORKLOG.md").read_text(encoding="utf-8")
            self.assertIn("- **Закрыто в PLAN.md:** 1.1", wl)

    def test_13_bilingual_hooks_core_messages_en_project(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            init_git(root)
            self.assertEqual(self.sdd("setup", "--root", str(root), "--name", "EnProj", "--lang", "en", "--mode", "tickets").returncode, 0)
            (root / "app.py").write_text("x = 1\n", encoding="utf-8")
            git(root, "add", "app.py")
            git(root, "commit", "-m", "unlogged english commit")
            _, reason = guard.check_commit_guard(root)
            self.assertIsNotNone(reason)
            self.assertIn("has no entry for it", reason)

            alert = st.format_drift_alert(["New commits (aaaaaaa..bbbbbbb, 1):"], lang="en")
            self.assertIn("EXTERNAL PROJECT UPDATE", alert)


if __name__ == "__main__":
    unittest.main()
