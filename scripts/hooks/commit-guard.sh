#!/usr/bin/env bash
# sdd-power, хук PostToolUse (Bash): после git commit требует запись WORKLOG с SHA.
# Правило «обновляй трекинг в тот же момент, что и код» текстом нарушалось в каждом проекте —
# хук делает его непропускаемым. Возвращает Claude причину ("decision":"block"); коммит не отменяет.
# Тишина, если: команда — не коммит; коммит старше 5 минут; в сообщении коммита есть [skip-sdd];
# в проекте нет трекинга; SHA уже вписан в WORKLOG.md или коммит включает WORKLOG.md —
# и при этом нет записей «не коммитилось», сделанных после предыдущего коммита
# (их работа ушла в этот коммит, и без SHA мост между журналом и историей рвётся).

input=$(cat)
printf '%s' "$input" | grep -qE '"command"[[:space:]]*:[[:space:]]*"[^"]*git[^"]*[[:space:]]commit' || exit 0

dir=${CLAUDE_PROJECT_DIR:-$PWD}
command -v cygpath >/dev/null 2>&1 && dir=$(cygpath -u "$dir")
root=$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null) || exit 0
command -v cygpath >/dev/null 2>&1 && root=$(cygpath -u "$root")
wl="$root/docs/sdd-power/WORKLOG.md"
[ -f "$wl" ] || exit 0

ct=$(git -C "$root" log -1 --format=%ct 2>/dev/null) || exit 0
[ $(( $(date +%s) - ct )) -le 300 ] || exit 0
git -C "$root" log -1 --format=%B | grep -qF '[skip-sdd]' && exit 0
sha=$(git -C "$root" rev-parse --short=7 HEAD)

# записи с «не коммитилось» новее предыдущего коммита
prev=$(git -C "$root" log -1 --skip=1 --format=%cd --date=format:'%Y-%m-%d %H:%M' 2>/dev/null)
stale=$(PREV="$prev" LC_ALL=C awk '
  function out() { if (h != "" && c ~ /не коммит|not committed/ && c !~ /не коммитилось:|not committed:|outside git|no git|server|сервер|вне git|без git|gitignore|remote/ && ts >= ENVIRON["PREV"]) { n++; if (n <= 3) l = l (l == "" ? "" : "; ") h } h = "" }
  incom || /<!--/ { incom = ($0 !~ /-->/); next }
  /^## \[/ { out(); if (substr($0, 5, 16) ~ /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]/) { ts = substr($0, 5, 16); h = substr($0, 4); gsub(/"/, "", h); gsub(/[\\]/, "", h); c = "" } next }
  h != "" && c == "" && /Коммит|Commit/ { c = $0 }
  END { out(); if (n) printf "%d: %s%s", n, l, (n > 3 ? "; …" : "") }' "$wl")
if [ -n "$stale" ]; then
  printf '{"decision":"block","reason":"sdd-power: коммит %s сделан, а записи WORKLOG после предыдущего коммита помечены «не коммитилось» (%s). Если их работа вошла в этот коммит — замени в поле «Коммит» на `%s` (единственная разрешённая правка старой записи). Работа правда вне git — поясни: «не коммитилось: <почему>»."}\n' "$sha" "$stale" "$sha"
  exit 0
fi

git -C "$root" show --name-only --format= HEAD | grep -qx 'docs/sdd-power/WORKLOG.md' && exit 0
grep -qF "$sha" "$wl" && exit 0

printf '{"decision":"block","reason":"sdd-power: коммит %s сделан, а в docs/sdd-power/WORKLOG.md записи о нём нет. Добавь запись сверху: номер задачи, что сделано, «Коммит: `%s`», чем проверено; отметь задачу в PLAN.md и статус в TIMELINE.md. Служебный коммит без записи — пометь [skip-sdd] в сообщении."}\n' "$sha" "$sha"
exit 0
