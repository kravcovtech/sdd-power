#!/usr/bin/env sh
# Локальная проверка трекинга перед коммитом: та же команда, что в CI, но до пуша.
# Установка: cp examples/ci/pre-commit.sh .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit
# Пропустить разово: git commit --no-verify
#
# Это не замена хука sdd-power на git commit (тот требует запись WORKLOG с SHA и ставится
# через setup --hooks в настройках Claude Code): здесь проверяется только структура файлов.

SDD=${SDD:-tools/sdd}            # или путь к scripts/ клонированного скилла
[ -f "$SDD/sdd.sh" ] || { echo "pre-commit: не найден $SDD/sdd.sh — укажите путь через SDD=…"; exit 0; }
[ -d docs/sdd-power ] || exit 0  # проект без трекинга — проверять нечего

bash "$SDD/sdd.sh" validate --strict --root . || {
  echo "pre-commit: в трекинге есть ошибки — почините их или коммитьте с --no-verify"
  exit 1
}
