#!/usr/bin/env python3
"""Cross-IDE global hooks CLI management (Antigravity / Claude Code / Codex) for sdd-power v5.4."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from .common import SDD_VERSION, die, read_text, resolve_python_cmd, write_text_atomic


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


def _resolve_adapter_script(ctx: Any, ide: str) -> Path:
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


def _strip_agents_hooks_json(data: dict) -> int:
    """Remove top-level sdd-power* keys from Antigravity .agents/hooks.json."""
    removed = 0
    for key in list(data.keys()):
        if isinstance(key, str) and "sdd-power" in key.lower():
            del data[key]
            removed += 1
    return removed


def _install_claude_global_hooks(ctx: Any) -> None:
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

    py_cmd = resolve_python_cmd()
    base = f'{py_cmd} -X utf8 "{adapter.resolve().as_posix()}"'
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


def _install_codex_global_hooks(ctx: Any) -> None:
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

    py_cmd = resolve_python_cmd()
    base = f'{py_cmd} -X utf8 "{adapter.resolve().as_posix()}"'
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


def _cleanup_project_hooks(ctx: Any) -> None:
    print(f"== Очистка устаревшего вендоринга sdd-power: {ctx.root}")
    changed = False

    vend_dir = ctx.root / ".claude" / "sdd-power"
    if vend_dir.is_dir():
        shutil.rmtree(vend_dir)
        print("  удалён каталог: .claude/sdd-power/")
        changed = True

    for fname in ("settings.json", "settings.local.json"):
        proj_settings = ctx.root / ".claude" / fname
        if proj_settings.is_file():
            data, err = _read_json_dict(proj_settings)
            if err or data is None:
                die(f"Отказ: {err} — .claude/{fname} не изменён.")
            removed = _strip_sdd_hooks(data)
            if removed > 0:
                _atomic_write_json(proj_settings, data)
                print(
                    f"  очищено записей sdd-power в .claude/{fname}: {removed} "
                    "(остальные настройки сохранены, валидный JSON)"
                )
                changed = True

    agents_hooks = ctx.root / ".agents" / "hooks.json"
    if agents_hooks.is_file():
        data, err = _read_json_dict(agents_hooks)
        if err or data is None:
            die(f"Отказ: {err} — .agents/hooks.json не изменён.")
        removed = _strip_agents_hooks_json(data)
        if removed > 0:
            _atomic_write_json(agents_hooks, data)
            print(f"  очищено записей sdd-power в .agents/hooks.json: {removed} (остальные настройки сохранены)")
            changed = True

    local_ag_skill = ctx.root / ".agents" / "skills" / "sdd-power"
    if local_ag_skill.is_dir() and (_antigravity_plugin_dir() / "plugin.json").is_file():
        shutil.rmtree(local_ag_skill)
        print("  удалена локальная копия скилла: .agents/skills/sdd-power/")
        changed = True

    if ctx.config.is_file() and ctx.get_conf("hooks") == "on" and _claude_global_hooks_installed():
        ctx.set_conf("hooks", "global")
        print("  docs/sdd-power/config.yml: hooks: on → global")
        changed = True

    if not changed:
        print("  устаревших проектных хуков или вендоринга не обнаружено.")


def _print_hooks_status(ctx: Any) -> None:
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
    for fname in ("settings.json", "settings.local.json"):
        proj_cl_evs = sorted(_configured_events_in_hooks_file(ctx.root / ".claude" / fname))
        if proj_cl_evs:
            dups.append(f".claude/{fname} ({', '.join(proj_cl_evs)})")
    proj_ag = ctx.root / ".agents" / "hooks.json"
    if proj_ag.is_file() and re.search(r'"sdd-power[^"]*"', read_text(proj_ag)):
        dups.append(".agents/hooks.json (дубль Antigravity)")
    if (ctx.root / ".agents" / "skills" / "sdd-power" / "SKILL.md").is_file() and (ag_dir / "plugin.json").is_file():
        dups.append(".agents/skills/sdd-power/ (локальный дубль скилла)")
    print(
        f"  Проект ({ctx.root.name}): "
        + (", ".join(dups) + " → `sdd.py hooks cleanup-project`" if dups else "чисто (0 локальных дублей)")
    )


def cmd_hooks(ctx: Any, action: str, ide: str = "") -> None:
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


def install_claude_hooks(ctx: Any, vendored: bool = False) -> None:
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
    core_src = ctx.script_dir / "sdd_core"
    if core_src.is_dir():
        core_dst = dst / "sdd_core"
        core_dst.mkdir(parents=True, exist_ok=True)
        for pyf in core_src.glob("*.py"):
            shutil.copy2(pyf, core_dst / pyf.name)
    cg_src = ctx.script_dir / "hooks" / "commit-guard.sh"
    if cg_src.is_file():
        shutil.copy2(cg_src, dst / "hooks" / "commit-guard.sh")
    print("  скрипты скопированы в .claude/sdd-power/scripts (v5: sdd.py + sdd_core/ + fallback sdd.sh)")

    settings = ctx.root / ".claude" / "settings.json"
    py_cmd = resolve_python_cmd()
    c1 = (
        f'{py_cmd} -X utf8 "$CLAUDE_PROJECT_DIR/.claude/sdd-power/scripts/sdd.py" brief --hook --root "$CLAUDE_PROJECT_DIR" '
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
