#!/usr/bin/env python3
"""End-to-end parity tests for sdd-power v5.3 hooks_core, 3 IDE adapters, hooks CLI, and token optimization."""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SDD_PY = REPO / "scripts" / "sdd.py"
AG_ADAPTER = REPO / "scripts" / "hooks_core" / "adapters" / "antigravity.py"
CC_ADAPTER = REPO / "scripts" / "hooks_core" / "adapters" / "claude_code.py"
CX_ADAPTER = REPO / "scripts" / "hooks_core" / "adapters" / "codex.py"


def run_cmd(
    args: list[str],
    cwd: Path | None = None,
    env: dict | None = None,
    stdin: str | None = None,
) -> subprocess.CompletedProcess:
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


def to_msys_path(p: Path) -> str:
    s = str(p.resolve()).replace("\\", "/")
    if len(s) >= 2 and s[1] == ":":
        return f"/{s[0].lower()}{s[2:]}"
    return s


class TestHooksParityV53(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="sdd_v53_parity_"))
        self.state_dir = self.tmp / "state_sessions"
        self.claude_home = self.tmp / "claude_home"
        self.codex_home = self.tmp / "codex_home"
        self.ag_plugin = self.tmp / "ag_plugin"
        self.lib_dir = self.tmp / "library"
        self.claude_home.mkdir(parents=True, exist_ok=True)
        self.codex_home.mkdir(parents=True, exist_ok=True)
        self.ag_plugin.mkdir(parents=True, exist_ok=True)

        self.env = os.environ.copy()
        self.env["SDD_STATE_DIR"] = str(self.state_dir)
        self.env["SDD_CLAUDE_HOME"] = str(self.claude_home)
        self.env["SDD_CODEX_HOME"] = str(self.codex_home)
        self.env["SDD_AG_PLUGIN_DIR"] = str(self.ag_plugin)
        self.env["SDD_LIBRARY"] = str(self.lib_dir)
        self.env.pop("SDD_HOOK_CAP", None)
        self.env.pop("PLUGIN_ROOT", None)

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
        return run_cmd([sys.executable, "-X", "utf8", str(SDD_PY), *args], env=env, stdin=stdin)

    def run_adapter(
        self,
        adapter: Path,
        event: str,
        payload: dict,
        env_extra: dict | None = None,
    ) -> dict:
        env = self.env.copy()
        if env_extra:
            env.update(env_extra)
        r = run_cmd(
            [sys.executable, "-X", "utf8", str(adapter), event],
            env=env,
            stdin=json.dumps(payload, ensure_ascii=False),
        )
        self.assertEqual(r.returncode, 0, f"{adapter.name} {event} failed: {r.stderr}")
        return json.loads(r.stdout.strip() or "{}")

    def _assert_all_3_guard(self, ws: Path, expect_block: bool, label: str = "") -> None:
        ag = self.run_adapter(AG_ADAPTER, "stop", {"cwd": str(ws), "terminationReason": "NO_TOOL_CALL"})
        cc = self.run_adapter(
            CC_ADAPTER,
            "post-bash",
            {"cwd": str(ws), "session_id": "cc-guard", "tool_input": {"command": 'git commit -m "test"'}},
        )
        cx = self.run_adapter(
            CX_ADAPTER,
            "stop",
            {"cwd": str(ws), "session_id": "cx-guard", "stop_hook_active": False},
        )
        if expect_block:
            self.assertEqual(ag.get("decision"), "continue", f"AG expected continue ({label}): {ag}")
            self.assertEqual(cc.get("decision"), "block", f"CC expected block ({label}): {cc}")
            self.assertEqual(cx.get("decision"), "block", f"CX expected block ({label}): {cx}")
            self.assertEqual(ag.get("reason"), cc.get("reason"), f"AG/CC reason mismatch ({label})")
            self.assertEqual(cc.get("reason"), cx.get("reason"), f"CC/CX reason mismatch ({label})")
        else:
            self.assertEqual(ag, {}, f"AG expected allow ({label}): {ag}")
            self.assertEqual(cc, {}, f"CC expected allow ({label}): {cc}")
            self.assertEqual(cx, {}, f"CX expected allow ({label}): {cx}")

    def test_01_guard_parity_across_all_three_adapters(self) -> None:
        # 1) tracked mode: code commit without WORKLOG -> block; with WORKLOG -> allow; tracking-only -> allow; [skip-sdd] -> allow
        p = self.make_git_proj("p_tracked")
        self.sdd("setup", "--root", str(p), "--name", "Parity", "--docs", "SPEC.md")

        (p / "app.py").write_text("x = 1\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "app.py"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "feat: app without worklog"])
        self._assert_all_3_guard(p, expect_block=True, label="tracked no-worklog")

        # Codex stop_hook_active=True MUST NOT loop!
        cx_loop = self.run_adapter(
            CX_ADAPTER,
            "stop",
            {"cwd": str(p), "session_id": "cx-guard", "stop_hook_active": True},
        )
        self.assertEqual(cx_loop, {})

        # Claude non-commit bash command MUST NOT fire guard
        cc_noncommit = self.run_adapter(
            CC_ADAPTER,
            "post-bash",
            {"cwd": str(p), "session_id": "cc-guard", "tool_input": {"command": "git status"}},
        )
        self.assertEqual(cc_noncommit, {})

        # Commit WITH WORKLOG -> allow across all 3
        self.sdd("log", "--root", str(p), "--title", "1.1 App", "--done-text", "Added app.py", "--commit", "with-code")
        (p / "app.py").write_text("x = 2\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "-A"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "feat: app with worklog"])
        self._assert_all_3_guard(p, expect_block=False, label="tracked with-worklog")

        # Tracking-only commit -> allow across all 3
        (p / "docs/sdd-power/PLAN.md").write_text(
            (p / "docs/sdd-power/PLAN.md").read_text(encoding="utf-8") + "\n<!-- note -->\n",
            encoding="utf-8",
        )
        run_cmd(["git", "-C", str(p), "add", "docs/sdd-power/PLAN.md"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "chore: tracking only"])
        self._assert_all_3_guard(p, expect_block=False, label="tracked sdd-only")

        # [skip-sdd] commit -> allow across all 3
        (p / "fmt.py").write_text("y = 1\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "fmt.py"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "style: format [skip-sdd]"])
        self._assert_all_3_guard(p, expect_block=False, label="tracked skip-sdd")

        # 2) local-only mode: no fresh log -> block; with fresh log -> allow
        p_loc = self.make_git_proj("p_local")
        self.sdd("setup", "--root", str(p_loc), "--name", "LocalP", "--git-mode", "local-only")
        (p_loc / "a.py").write_text("a = 1\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p_loc), "add", "a.py"])
        run_cmd(["git", "-C", str(p_loc), "commit", "-qm", "feat: local no log"])
        self._assert_all_3_guard(p_loc, expect_block=True, label="local-only no-log")

        self.sdd("log", "--root", str(p_loc), "--title", "1.1 Local", "--done-text", "Added b.py")
        (p_loc / "b.py").write_text("b = 2\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p_loc), "add", "b.py"])
        run_cmd(["git", "-C", str(p_loc), "commit", "-qm", "feat: local with log"])
        self._assert_all_3_guard(p_loc, expect_block=False, label="local-only with-log")

        # 3) team-github & none modes
        p_tg = self.make_git_proj("p_tg")
        self.sdd("setup", "--root", str(p_tg), "--name", "TeamP", "--git-mode", "team-github")
        (p_tg / "t.py").write_text("t = 1\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p_tg), "add", "t.py"])
        run_cmd(["git", "-C", str(p_tg), "commit", "-qm", "feat: tg no log"])
        self._assert_all_3_guard(p_tg, expect_block=True, label="team-github no-log")

        p_none = self.tmp / "p_none"
        p_none.mkdir()
        self.sdd("setup", "--root", str(p_none), "--name", "NoneP")
        self._assert_all_3_guard(p_none, expect_block=False, label="none")

        # 4) Nested subproject seo/ scoping
        p_mono = self.make_git_proj("p_mono")
        seo = p_mono / "seo"
        seo.mkdir()
        (seo / "seo.md").write_text("# SEO\n", encoding="utf-8")
        self.sdd("setup", "--root", str(seo), "--name", "NestedSEO", "--docs", "seo.md")
        run_cmd(["git", "-C", str(p_mono), "add", "-A"])
        run_cmd(["git", "-C", str(p_mono), "commit", "-qm", "init seo"])

        (p_mono / "root_app.py").write_text("r = 1\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p_mono), "add", "root_app.py"])
        run_cmd(["git", "-C", str(p_mono), "commit", "-qm", "feat: parent app change"])
        self._assert_all_3_guard(seo, expect_block=False, label="nested parent-only commit")

        (seo / "seo_mod.py").write_text("s = 1\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p_mono), "add", "seo/seo_mod.py"])
        run_cmd(["git", "-C", str(p_mono), "commit", "-qm", "feat(seo): change without log"])
        self._assert_all_3_guard(seo, expect_block=True, label="nested seo commit no log")

    def test_02_cross_ide_drift_sync_and_no_false_positives(self) -> None:
        p = self.make_git_proj("p_drift")
        self.sdd("setup", "--root", str(p), "--name", "CrossSync", "--docs", "SPEC.md")
        run_cmd(["git", "-C", str(p), "add", "-A"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "init tracking"])

        art_ag = self.tmp / "ag_art"
        ag_pl = {"conversationId": "ag-1", "cwd": str(p), "artifactDirectoryPath": str(art_ag)}
        cc_pl = {"session_id": "cc-1", "cwd": str(p), "source": "startup"}
        cx_pl = {"session_id": "cx-1", "cwd": str(p), "source": "startup"}

        # All 3 IDEs start sessions on the same repo
        ag_s = self.run_adapter(AG_ADAPTER, "session-start", ag_pl)
        cc_s = self.run_adapter(CC_ADAPTER, "session-start", cc_pl)
        cx_s = self.run_adapter(CX_ADAPTER, "session-start", cx_pl)
        self.assertIn("== sdd-power: сводка p_drift", ag_s["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.assertIn("== sdd-power: сводка p_drift", cc_s["hookSpecificOutput"]["additionalContext"])
        self.assertIn("== sdd-power: сводка p_drift", cx_s["hookSpecificOutput"]["additionalContext"])

        # Immediate UserPromptSubmit on cold start -> ZERO drift noise!
        self.assertEqual(self.run_adapter(CC_ADAPTER, "user-prompt", {**cc_pl, "prompt": "hi"}), {})
        self.assertEqual(self.run_adapter(CX_ADAPTER, "user-prompt", {**cx_pl, "prompt": "hi"}), {})

        # Session A (Antigravity) locks D-001, logs WORKLOG, commits code, finishes turn (Stop)
        self.sdd(
            "decide",
            "--root", str(p),
            "--topic", "Auth",
            "--decision", "Use short-lived JWT + HttpOnly refresh cookie",
            "--lock",
            "--source", "ag-1",
        )
        self.sdd(
            "log",
            "--root", str(p),
            "--title", "1.1 Auth locked",
            "--done-text", "Implemented JWT auth.",
            "--commit", "with-code",
        )
        (p / "auth.py").write_text("JWT = True\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "-A"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "feat: JWT auth from Antigravity"])
        self.assertEqual(self.run_adapter(AG_ADAPTER, "stop", {**ag_pl, "terminationReason": "NO_TOOL_CALL"}), {})

        # Session B (Claude Code) & Session C (Codex) submit next prompt -> BOTH catch D-001 + new commit!
        cc_drift = self.run_adapter(CC_ADAPTER, "user-prompt", {**cc_pl, "prompt": "continue"})
        cc_ctx = cc_drift.get("hookSpecificOutput", {}).get("additionalContext", "")
        self.assertIn("ВНЕШНЕЕ ОБНОВЛЕНИЕ ПРОЕКТА", cc_ctx)
        self.assertIn("[LOCKED] **D-001**", cc_ctx)
        self.assertIn("feat: JWT auth from Antigravity", cc_ctx)

        cx_drift = self.run_adapter(CX_ADAPTER, "user-prompt", {**cx_pl, "prompt": "continue"})
        cx_ctx = cx_drift.get("hookSpecificOutput", {}).get("additionalContext", "")
        self.assertIn("ВНЕШНЕЕ ОБНОВЛЕНИЕ ПРОЕКТА", cx_ctx)
        self.assertIn("[LOCKED] **D-001**", cx_ctx)
        self.assertIn("feat: JWT auth from Antigravity", cx_ctx)

        # Session B (Claude Code) makes its OWN edit + commit + Stop -> next UserPromptSubmit MUST have 0 false drift!
        self.sdd(
            "log",
            "--root", str(p),
            "--title", "1.2 CC work",
            "--done-text", "Added billing.py from Claude Code.",
            "--commit", "with-code",
        )
        (p / "billing.py").write_text("BILL = 1\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "-A"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "feat: billing from Claude Code"])
        self.assertEqual(self.run_adapter(CC_ADAPTER, "stop", cc_pl), {})
        self.assertEqual(self.run_adapter(CC_ADAPTER, "user-prompt", {**cc_pl, "prompt": "next step"}), {})

        # Session A (Antigravity) PreInvocation(0) MUST catch Session B's commit!
        ag_drift = self.run_adapter(
            AG_ADAPTER,
            "pre-invocation",
            {**ag_pl, "invocationNum": 0, "initialNumSteps": 6, "lastUserInput": "continue"},
        )
        ag_msg = ag_drift["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("ВНЕШНЕЕ ОБНОВЛЕНИЕ ПРОЕКТА", ag_msg)
        self.assertIn("feat: billing from Claude Code", ag_msg)

        # Claude Code /compact recovery via SessionStart(source="compact")
        cc_cmp = self.run_adapter(CC_ADAPTER, "session-start", {"session_id": "cc-1", "cwd": str(p), "source": "compact"})
        cmp_ctx = cc_cmp["hookSpecificOutput"]["additionalContext"]
        self.assertIn("автоматически восстановлена после /compact", cmp_ctx)
        self.assertIn("[LOCKED] **D-001**", cmp_ctx)

    def test_03_claude_duplicate_protection_and_cleanup_project(self) -> None:
        p = self.make_git_proj("p_dup")
        self.sdd("setup", "--root", str(p), "--name", "DupProj", "--docs", "SPEC.md")

        # Install legacy vendored hooks explicitly (--vendored) + add unrelated project setting
        r_vend = self.sdd("setup", "--root", str(p), "--hooks", "--vendored")
        self.assertEqual(r_vend.returncode, 0, r_vend.stderr)
        self.assertTrue((p / ".claude/sdd-power/scripts/sdd.py").is_file())
        proj_cfg = p / ".claude/settings.json"
        data = json.loads(proj_cfg.read_text(encoding="utf-8"))
        data["permissions"] = {"allow": ["Bash(pytest:*)"]}
        data["hooks"].setdefault("PostToolUse", []).append(
            {"matcher": "Write", "hooks": [{"type": "command", "command": "echo custom-linter"}]}
        )
        proj_cfg.write_text(json.dumps(data, indent=2), encoding="utf-8")

        # Commit without WORKLOG
        (p / "x.py").write_text("x = 1\n", encoding="utf-8")
        run_cmd(["git", "-C", str(p), "add", "x.py"])
        run_cmd(["git", "-C", str(p), "commit", "-qm", "feat: unlogged"])

        # Global Claude Code adapter MUST NOT duplicate SessionStart brief or PostToolUse block!
        cc_ss = self.run_adapter(CC_ADAPTER, "session-start", {"session_id": "cc-dup", "cwd": str(p), "source": "startup"})
        ss_ctx = cc_ss["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("== sdd-power: сводка", ss_ctx)
        self.assertIn("cleanup-project", ss_ctx)

        cc_pb = self.run_adapter(
            CC_ADAPTER,
            "post-bash",
            {"session_id": "cc-dup", "cwd": str(p), "tool_input": {"command": 'git commit -m "x"'}},
        )
        self.assertEqual(cc_pb, {})

        # Cleanup project removes .claude/sdd-power/ and ONLY sdd-power hooks, preserving permissions & custom hook!
        rc = self.sdd("hooks", "cleanup-project", "--root", str(p))
        self.assertEqual(rc.returncode, 0, rc.stderr)
        self.assertFalse((p / ".claude/sdd-power").exists())
        cleaned = json.loads(proj_cfg.read_text(encoding="utf-8"))
        self.assertEqual(cleaned.get("permissions"), {"allow": ["Bash(pytest:*)"]})
        self.assertNotIn("SessionStart", cleaned.get("hooks", {}))
        ptu = cleaned.get("hooks", {}).get("PostToolUse", [])
        self.assertEqual(len(ptu), 1)
        self.assertEqual(ptu[0]["hooks"][0]["command"], "echo custom-linter")

        # Now global Claude Code adapter runs normally!
        cc_ss2 = self.run_adapter(CC_ADAPTER, "session-start", {"session_id": "cc-dup", "cwd": str(p), "source": "startup"})
        self.assertIn("== sdd-power: сводка p_dup", cc_ss2["hookSpecificOutput"]["additionalContext"])
        cc_pb2 = self.run_adapter(
            CC_ADAPTER,
            "post-bash",
            {"session_id": "cc-dup", "cwd": str(p), "tool_input": {"command": 'git commit -m "x"'}},
        )
        self.assertEqual(cc_pb2.get("decision"), "block")

    def test_04_hooks_cli_settings_safety_and_no_default_vendoring(self) -> None:
        # Seed realistic ~/.claude/settings.json with unrelated fields & custom hook
        cc_settings = self.claude_home / "settings.json"
        original = {
            "env": {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "50"},
            "permissions": {"defaultMode": "bypassPermissions"},
            "enabledPlugins": {"superpowers@claude-plugins-official": True},
            "modelSettings": {"claude-opus-5-5": {"autoCompactWindow": 400000}},
            "hooks": {
                "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo keep-me"}]}]
            },
        }
        cc_settings.write_text(json.dumps(original, indent=2), encoding="utf-8")

        # Install for both Claude Code and Codex
        ri = self.sdd("hooks", "install", "--ide", "all")
        self.assertEqual(ri.returncode, 0, ri.stderr)
        baks = list(self.claude_home.glob("settings.json.bak-sdd-*"))
        self.assertTrue(baks, "backup must be created before mutating ~/.claude/settings.json")

        installed_cc = json.loads(cc_settings.read_text(encoding="utf-8"))
        self.assertEqual(installed_cc["env"], original["env"])
        self.assertEqual(installed_cc["permissions"], original["permissions"])
        self.assertEqual(installed_cc["enabledPlugins"], original["enabledPlugins"])
        self.assertEqual(installed_cc["modelSettings"], original["modelSettings"])
        self.assertIn("PreToolUse", installed_cc["hooks"])
        for ev in ("SessionStart", "UserPromptSubmit", "PostToolUse", "Stop"):
            self.assertIn(ev, installed_cc["hooks"])

        cx_hooks = self.codex_home / "hooks.json"
        self.assertTrue(cx_hooks.is_file())
        installed_cx = json.loads(cx_hooks.read_text(encoding="utf-8"))
        for ev in ("SessionStart", "UserPromptSubmit", "Stop"):
            self.assertIn(ev, installed_cx["hooks"])

        # Idempotent re-install must not duplicate entries
        self.sdd("hooks", "install", "--ide", "all")
        installed_cc2 = json.loads(cc_settings.read_text(encoding="utf-8"))
        self.assertEqual(len(installed_cc2["hooks"]["SessionStart"]), 1)

        # setup --hooks when global hooks are active MUST NOT vendor .claude/sdd-power/
        p = self.make_git_proj("p_novend")
        rs = self.sdd("setup", "--root", str(p), "--name", "NoVend", "--hooks")
        self.assertEqual(rs.returncode, 0, rs.stderr)
        self.assertFalse((p / ".claude/sdd-power").exists())
        self.assertFalse((p / ".claude/settings.json").exists())
        self.assertIn("глобальные хуки Claude Code уже активны", rs.stdout)

        # hooks status shows ACTIVE for Claude Code and Codex
        rst = self.sdd("hooks", "status", "--root", str(p))
        self.assertEqual(rst.returncode, 0, rst.stderr)
        self.assertIn("Claude Code : ACTIVE", rst.stdout)
        self.assertIn("Codex       : ACTIVE", rst.stdout)

        # Uninstall removes ONLY sdd-power entries, preserving all user settings & custom hook
        ru = self.sdd("hooks", "uninstall", "--ide", "all")
        self.assertEqual(ru.returncode, 0, ru.stderr)
        after_cc = json.loads(cc_settings.read_text(encoding="utf-8"))
        self.assertEqual(after_cc["env"], original["env"])
        self.assertEqual(after_cc["permissions"], original["permissions"])
        self.assertEqual(after_cc["enabledPlugins"], original["enabledPlugins"])
        self.assertEqual(after_cc["modelSettings"], original["modelSettings"])
        self.assertEqual(after_cc["hooks"], original["hooks"])
        after_cx = json.loads(cx_hooks.read_text(encoding="utf-8"))
        self.assertNotIn("hooks", after_cx)

    def test_05_windows_git_bash_paths_and_stale_session_cleanup(self) -> None:
        p = self.make_git_proj("p_winpath")
        self.sdd("setup", "--root", str(p), "--name", "WinPath", "--docs", "SPEC.md")

        # Seed a stale session file (>15 days old)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        stale_file = self.state_dir / "claude_very_old.json"
        stale_file.write_text('{"root": "old"}', encoding="utf-8")
        old_mtime = time.time() - 16 * 86400
        os.utime(stale_file, (old_mtime, old_mtime))

        cwd_val = to_msys_path(p) if os.name == "nt" else str(p)
        cc_out = self.run_adapter(
            CC_ADAPTER,
            "session-start",
            {"session_id": "win-1", "cwd": cwd_val, "source": "startup"},
        )
        self.assertIn("== sdd-power: сводка p_winpath", cc_out["hookSpecificOutput"]["additionalContext"])
        self.assertTrue((self.state_dir / "claude_win-1.json").is_file())
        self.assertFalse(stale_file.exists(), "stale session file >14d must be pruned automatically")

    def test_06_token_optimization_brief_cap_empty_sections_and_auto_validate(self) -> None:
        p = self.make_git_proj("p_tok")
        self.sdd("setup", "--root", str(p), "--name", "TokOpt", "--docs", "SPEC.md", "--stack", "python")
        td = dt.date.today().isoformat()
        (p / "docs/sdd-power/PLAN.md").write_text(
            f"# PLAN — TokOpt\n\nИсточник требований: `SPEC.md` — снимок от {td}\n"
            f"Последнее обновление: {td}\n\n"
            "## Этап 1. Ядро\n**DoD этапа:** тесты зелёные.\n\n"
            "- [ ] **1.1 Задача один**\n  - Основание: SPEC §1\n  - Проверка: pytest\n",
            encoding="utf-8",
        )
        (p / "docs/sdd-power/TIMELINE.md").write_text(
            "| Этап | Статус | Начат | Завершён | Саммари | Комментарий |\n"
            "|---|---|---|---|---|---|\n"
            f"| 1. Ядро | в работе | {td} | — | — | |\n\n"
            f"**Обновлено:** {td}\n**Текущее положение:** этап 1\n**Следующий шаг:** 1.1\n",
            encoding="utf-8",
        )

        # 1) Empty LESSONS & PATTERNS MUST be omitted in brief --hook (zero empty noise!)
        rb_empty = self.sdd("brief", "--hook", "--root", str(p))
        self.assertEqual(rb_empty.returncode, 0, rb_empty.stderr)
        self.assertNotIn("пока пусто", rb_empty.stdout)

        # 2) decide & log auto-validate inline (1-line OK verdict) AND support --no-validate
        rd = self.sdd(
            "decide",
            "--root", str(p),
            "--topic", "Cache",
            "--decision", "Redis TTL 300s locked by owner",
            "--lock",
        )
        self.assertEqual(rd.returncode, 0, rd.stderr)
        self.assertIn("Валидатор: OK (0 ошибок, 0 предупреждений)", rd.stdout)

        rd_nv = self.sdd(
            "decide",
            "--root", str(p),
            "--topic", "Logs",
            "--decision", "JSON structured logs",
            "--no-validate",
        )
        self.assertEqual(rd_nv.returncode, 0, rd_nv.stderr)
        self.assertNotIn("Валидатор:", rd_nv.stdout)

        rl = self.sdd(
            "log",
            "--root", str(p),
            "--title", "1.1 Задача один готова",
            "--done-text", "Сделана 1.1.",
            "--done", "1.1",
            "--position", "1.1 готова",
        )
        self.assertEqual(rl.returncode, 0, rl.stderr)
        # Task 1.1 is the only task in stage 1 -> validator prints compact warning (stage ready to close)
        self.assertIn("Валидатор:", rl.stdout)

        rl_nv = self.sdd(
            "log",
            "--root", str(p),
            "--title", "1.1 Доп. тест",
            "--done-text", "Добавлен тест.",
            "--no-validate",
        )
        self.assertEqual(rl_nv.returncode, 0, rl_nv.stderr)
        self.assertNotIn("Валидатор:", rl_nv.stdout)

        # 3) Bloated LESSONS + PATTERNS + _common under default 10500 cap NEVER drops DECISIONS/TIMELINE/next!
        lessons_body = "\n".join(
            f"- **Правило:** Правило {i}: " + ("подробный текст правила для проверки квоты " * 14) + "\n  **Причина:** WORKLOG"
            for i in range(1, 20)
        )
        (p / "docs/sdd-power/LESSONS.md").write_text(f"# LESSONS — TokOpt\n\n---\n\n## Общее\n{lessons_body}\n", encoding="utf-8")
        patterns_body = "\n".join(
            f"- **Сигнал:** Сигнал {i} → **Решение:** Решение {i} " + ("детали паттерна " * 10) + " · **Образец:** `SPEC.md` · **Проверено:** pytest"
            for i in range(1, 18)
        )
        (p / "docs/sdd-power/PATTERNS.md").write_text(f"# PATTERNS — TokOpt\n\n---\n\n## Код\n{patterns_body}\n", encoding="utf-8")
        self.sdd("promote", "--root", str(p), "--kind", "lesson", "--stack", "_common", "--text", "Common rule → test")

        rb_big = self.sdd("brief", "--hook", "--root", str(p))
        self.assertEqual(rb_big.returncode, 0, rb_big.stderr)
        self.assertLessEqual(len(rb_big.stdout), 10700)
        self.assertIn("[LOCKED] **D-001**", rb_big.stdout)
        self.assertIn("## Текущий этап", rb_big.stdout)
        self.assertIn("## Открытое в плане и положение", rb_big.stdout)

        # 4) config.yml hook_cap override works
        with open(p / "docs/sdd-power/config.yml", "a", encoding="utf-8") as fh:
            fh.write("hook_cap: 6500\n")
        rb_cfg = self.sdd("brief", "--hook", "--root", str(p))
        self.assertEqual(rb_cfg.returncode, 0, rb_cfg.stderr)
        self.assertLessEqual(len(rb_cfg.stdout), 6700)
        self.assertIn("[LOCKED] **D-001**", rb_cfg.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
