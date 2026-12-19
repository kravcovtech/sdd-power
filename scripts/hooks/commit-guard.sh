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
# Поддержка вложенного подпроекта (docs/sdd-power ближе к cwd, чем корень git)
troot=""
cur="$dir"
while :; do
  if [ -f "$cur/docs/sdd-power/WORKLOG.md" ]; then troot="$cur"; break; fi
  [ "$cur" = "$root" ] || [ "$cur" = "/" ] || [ -z "$cur" ] && break
  cur=$(dirname "$cur")
done
[ -n "$troot" ] || exit 0
wl="$troot/docs/sdd-power/WORKLOG.md"
cfg="$troot/docs/sdd-power/config.yml"
[ -f "$cfg" ] && grep -qiE '^status:[[:space:]]*archived[[:space:]]*$' "$cfg" && exit 0

# Определение git_mode (none / local-only / team-github / tracked)
gmode=""
if [ -f "$cfg" ]; then
  gmode=$(awk 'BEGIN{IGNORECASE=1} /^git_mode:[[:space:]]*/ { sub(/^[^:]*:[[:space:]]*/, ""); sub(/[[:space:]]+$/, ""); print tolower($0); exit }' "$cfg")
fi
[ "$gmode" = "none" ] && exit 0
if [ -z "$gmode" ]; then
  if ! git -C "$troot" ls-files --error-unmatch "docs/sdd-power/PLAN.md" >/dev/null 2>&1; then
    if git -C "$troot" check-ignore -q "docs/sdd-power/PLAN.md" 2>/dev/null || git -C "$troot" check-ignore -q "docs/sdd-power" 2>/dev/null; then
      gmode="local-only"
    fi
  fi
fi

# Пропускаем merge-коммиты (паритет с commits_report --no-merges)
parents=$(git -C "$root" rev-list --parents -n 1 HEAD 2>/dev/null || true)
[ "$(printf '%s\n' "$parents" | wc -w)" -gt 2 ] && exit 0

ct=$(git -C "$root" log -1 --format=%ct 2>/dev/null) || exit 0
[ $(( $(date +%s) - ct )) -le 1800 ] || exit 0
git -C "$root" log -1 --format=%B | grep -qF '[skip-sdd]' && exit 0

rel_prefix=""
if [ "$troot" != "$root" ]; then rel_prefix="${troot#"$root"/}/"; fi
sdd_prefix="${rel_prefix}docs/sdd-power/"
changed=$(git -c core.quotepath=false -C "$root" show --name-only --format= HEAD)
# Вложенный подпроект: если коммит не затронул ни одного файла внутри rel_prefix — выходим тихо
if [ -n "$rel_prefix" ] && ! printf '%s\n' "$changed" | awk -v p="$rel_prefix" 'NF && index($0, p) == 1 { f = 1; exit } END { exit !f }'; then
  exit 0
fi

sha=$(git -C "$root" rev-parse --short=7 HEAD)

# записи с «не коммитилось» новее предыдущего коммита (не для local-only)
prev=$(git -C "$root" log -1 --skip=1 --format=%cd --date=format:'%Y-%m-%d %H:%M' 2>/dev/null)
if [ "$gmode" != "local-only" ]; then
  stale=$(PREV="$prev" LC_ALL=C awk '
    function out() { if (h != "" && c ~ /не коммит|not committed/ && c !~ /не коммитилось:|not committed:|outside git|no git|server|сервер|вне git|без git|gitignore|remote|локальн|local tracking/ && ts >= ENVIRON["PREV"]) { n++; if (n <= 3) l = l (l == "" ? "" : "; ") h } h = "" }
    incom || /<!--/ { incom = ($0 !~ /-->/); next }
    /^## \[/ { out(); if (substr($0, 5, 16) ~ /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]/) { ts = substr($0, 5, 16); h = substr($0, 4); gsub(/"/, "", h); gsub(/[\\]/, "", h); c = "" } next }
    h != "" && c == "" && /^([[:space:]]*-[[:space:]]*)?(\*\*)?(Коммит|Commit)(\*\*)?:/ { c = $0 }
    END { out(); if (n) printf "%d: %s%s", n, l, (n > 3 ? "; …" : "") }' "$wl")
  if [ -n "$stale" ]; then
    printf '{"decision":"block","reason":"sdd-power: коммит %s сделан, а записи WORKLOG после предыдущего коммита помечены «не коммитилось» (%s). Если их работа вошла в этот коммит — замени в поле «Коммит» на `%s` (единственная разрешённая правка старой записи). Работа правда вне git — поясни: «не коммитилось: <почему>»."}\n' "$sha" "$stale" "$sha"
    exit 0
  fi
fi

# Коммит с WORKLOG.md ИЛИ чисто трекинговый коммит (только docs/sdd-power/*, например закрытие этапа) — легитимен без [skip-sdd]
printf '%s\n' "$changed" | grep -qx "${sdd_prefix}WORKLOG.md" && exit 0
if [ -n "$changed" ] && printf '%s\n' "$changed" | awk -v p="$sdd_prefix" 'NF { n++; if (index($0, p) == 1) s++ } END { exit !(n > 0 && s == n) }'; then
  exit 0
fi
grep -qF "$sha" "$wl" && exit 0

if [ "$gmode" = "local-only" ]; then
  prev_sha=$(git -C "$root" rev-parse --short=7 HEAD~1 2>/dev/null || true)
  if [ -n "$prev_sha" ] && grep -qiE "(локальный трекинг|local tracking)[[:space:]]*\([[:space:]]*HEAD[[:space:]]+$prev_sha" "$wl"; then
    exit 0
  fi
  newest_ts=$(LC_ALL=C awk '
    incom || /<!--/ { incom = ($0 !~ /-->/); next }
    /^## \[/ && substr($0, 5, 10) ~ /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]$/ && $0 !~ /трекинг развёрнут|tracking initialized/ {
      print substr($0, 5, 16); exit
    }' "$wl")
  if [ -n "$newest_ts" ] && { [ -z "$prev" ] || [ "$newest_ts" \> "$prev" ] || [ "$newest_ts" = "$prev" ]; }; then
    exit 0
  fi
fi

printf '{"decision":"block","reason":"sdd-power: коммит %s сделан, а в docs/sdd-power/WORKLOG.md записи о нём нет. Добавь запись через `sdd.py log` (или сверху WORKLOG.md) с `Коммит: %s`, отметь задачу в PLAN.md и статус в TIMELINE.md. Совет: коммить трекинг вместе с кодом (`Коммит: записывается с кодом`), чтобы не плодить второй коммит."}\n' "$sha" "$sha"
exit 0
