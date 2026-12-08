#!/usr/bin/env python3
"""Sync sdd-power from canonical repo (C:/claude/gitpublisher/sdd-power) to all IDEs and en/scripts.

Targets:
  - en/scripts/ (byte-for-byte mirror inside repo)
  - ~/.gemini/config/plugins/sdd-power/ (Antigravity plugin: plugin.json, hooks.json, hooks/, skills/sdd-power/)
  - ~/.claude/skills/sdd-power/ (Claude Code global skill)
  - ~/.codex/skills/sdd-power/ (Codex global skill)
  - Optional: --projects <dir1> <dir2> ... to refresh stale vendored .claude/sdd-power/scripts/
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path


def copy_tree_clean(src: Path, dst: Path) -> int:
    dst.mkdir(parents=True, exist_ok=True)
    count = 0
    for item in src.rglob("*"):
        if "__pycache__" in item.parts:
            continue
        rel = item.relative_to(src)
        target = dst / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
            count += 1
    return count


def sync_repo(repo_root: Path, project_dirs: list[Path]) -> None:
    home = Path.home()
    scripts_src = repo_root / "scripts"
    en_scripts = repo_root / "en" / "scripts"

    # 1. Mirror scripts/ -> en/scripts/ (excluding sync_install.py)
    if en_scripts.is_dir():
        n = copy_tree_clean(scripts_src, en_scripts)
        si_en = en_scripts / "sync_install.py"
        if si_en.is_file():
            si_en.unlink()
            n -= 1
        print(f"en/scripts/: synced {n} files")

    # 2. Sync Antigravity plugin (~/.gemini/config/plugins/sdd-power)
    ag_dst = home / ".gemini" / "config" / "plugins" / "sdd-power"
    ag_src = repo_root / "antigravity"
    if ag_src.is_dir():
        n_ag = copy_tree_clean(ag_src, ag_dst)
        ag_skill = ag_dst / "skills" / "sdd-power"
        ag_skill.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo_root / "SKILL.md", ag_skill / "SKILL.md")
        n_ag += 1
        for sub in ("assets", "references", "scripts"):
            n_ag += copy_tree_clean(repo_root / sub, ag_skill / sub)
        print(f"Antigravity plugin ({ag_dst}): synced {n_ag} files")

    # 3. Sync Claude Code skill (~/.claude/skills/sdd-power)
    cl_dst = home / ".claude" / "skills" / "sdd-power"
    if cl_dst.parent.is_dir():
        cl_dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo_root / "SKILL.md", cl_dst / "SKILL.md")
        n_cl = 1
        for sub in ("assets", "references", "scripts", "tests"):
            if (repo_root / sub).is_dir():
                n_cl += copy_tree_clean(repo_root / sub, cl_dst / sub)
        print(f"Claude Code skill ({cl_dst}): synced {n_cl} files")

    # 4. Sync Codex skill (~/.codex/skills/sdd-power)
    cx_dst = home / ".codex" / "skills" / "sdd-power"
    if cx_dst.parent.is_dir():
        cx_dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo_root / "SKILL.md", cx_dst / "SKILL.md")
        n_cx = 1
        for sub in ("assets", "references", "scripts"):
            if (repo_root / sub).is_dir():
                n_cx += copy_tree_clean(repo_root / sub, cx_dst / sub)
        print(f"Codex skill ({cx_dst}): synced {n_cx} files")

    # 5. Optionally update vendored .claude/sdd-power/scripts/ in projects
    for proj in project_dirs:
        vend = proj / ".claude" / "sdd-power" / "scripts"
        if vend.is_dir():
            n_v = copy_tree_clean(scripts_src, vend)
            # Remove sync_install.py from project vendored scripts (only belongs in skill)
            si = vend / "sync_install.py"
            if si.is_file():
                si.unlink()
                n_v -= 1
            print(f"Vendored scripts ({proj.name}): updated {n_v} files")


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    args = sys.argv[1:]
    projs: list[Path] = []
    if "--projects" in args:
        idx = args.index("--projects")
        projs = [Path(p) for p in args[idx + 1 :]]
    sync_repo(repo_root, projs)


if __name__ == "__main__":
    main()
