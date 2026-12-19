#!/usr/bin/env sh
# Локальная проверка трекинга перед коммитом: та же команда, что в CI, но до пуша.
# Установка: cp examples/ci/pre-commit.sh .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit
# Пропустить разово: git commit --no-verify
#
# Это не замена хука commit_guard (тот проверяет запись WORKLOG с SHA после коммита в IDE):
# здесь проверяется структура и согласованность файлов трекинга до коммита.

SDD=${SDD:-tools/sdd}            # или путь к scripts/ клонированного скилла
[ -d docs/sdd-power ] || exit 0  # проект без трекинга — проверять нечего

if [ -f "$SDD/sdd.py" ] && command -v python3 >/dev/null 2>&1; then
  CMD="python3 -X utf8 \"$SDD/sdd.py\" validate --strict --root ."
elif [ -f "$SDD/sdd.py" ] && command -v python >/dev/null 2>&1; then
  CMD="python -X utf8 \"$SDD/sdd.py\" validate --strict --root ."
elif [ -f "$SDD/sdd.sh" ]; then
  CMD="bash \"$SDD/sdd.sh\" validate --strict --root ."
else
  echo "pre-commit: не найден $SDD/sdd.py (или sdd.sh) — укажите путь через SDD=…"
  exit 0
fi

eval "$CMD" || {
  echo "pre-commit: в трекинге есть ошибки — почините их или пропустите разово через --no-verify"
  exit 1
}
