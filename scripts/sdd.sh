#!/usr/bin/env bash
# sdd-power — инфраструктура, сводка и валидатор трекинга разработки.
#
# Команды:
#   setup [--name N] [--docs "f1 f2"] [--stack S] [--code local|remote] [--mode docs|tickets] [--hooks] [--gitignore]
#                                  инициализация проекта: новый, существующий или со старым трекингом
#   brief [--hook]                 сводка для старта сессии: проверки, этап, открытое, уроки, решения
#   check                          инфраструктура + дрейф доки + ошибки трекинга
#   validate [--strict]            полный разбор содержания (--strict: код 1 при ошибках)
#   next                           текущий этап, DoD, прогресс, следующая задача
#   snapshot --docs "f1 f2 ..."    зафиксировать снимок документации; файл вне проекта или с пробелами
#                                  в имени — отдельным --docs "C:/путь/ТЗ v3.docx" (ключ повторяется)
#   stage <ID> <slug>              заготовка саммари этапа из шаблона
#   archive-tasks <ID> [--force]   перенести состав закрытого этапа из PLAN в саммари
#   promote --kind lesson|pattern --text "..." [--stack S]   поднять запись в общую библиотеку
#   library [--stack S]            показать общую библиотеку стека
#   init [--name N] [--gitignore]  только развернуть файлы (setup делает это и больше)
# Общие ключи: --root DIR (по умолчанию корень git, иначе текущая папка).
#
# Код возврата: 0 — команда отработала (вердикт в тексте); 1 — validate/check --strict нашли ошибки;
# 2 — сбой вызова (нет аргумента, файла, шаблона).

set -uo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
SKILL_DIR=$(dirname -- "$SCRIPT_DIR")
ASSETS="$SKILL_DIR/assets"

CMD=${1:-help}
[ $# -gt 0 ] && shift
ORIG_ARGS=("$@")

ROOT="" NAME="" STACK="" KIND="" TEXT="" CODE="" MODE="" LANG_OPT=""
DOCS=()
GITIGNORE=0 HOOKS=0 FORCE=0 STRICT=0 HOOKMODE=0
POS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --root)  ROOT=${2:-};     shift 2 ;;
    --name)  NAME=${2:-};     shift 2 ;;
    --docs)  DOCS+=("${2:-}"); shift 2 ;;
    --code)  CODE=${2:-};     shift 2 ;;
    --mode)  MODE=${2:-};     shift 2 ;;
    --lang)  LANG_OPT=${2:-}; shift 2 ;;
    --stack) STACK=${2:-};    shift 2 ;;
    --kind)  KIND=${2:-};     shift 2 ;;
    --text)  TEXT=${2:-};     shift 2 ;;
    --gitignore) GITIGNORE=1; shift ;;
    --hooks)  HOOKS=1;  shift ;;
    --force)  FORCE=1;  shift ;;
    --strict) STRICT=1; shift ;;
    --hook)   HOOKMODE=1; shift ;;
    -h|--help) CMD=help; shift ;;
    *) POS+=("$1"); shift ;;
  esac
done

DOCS_ARG="${DOCS[*]:-}"
if [ -z "$ROOT" ]; then
  ROOT=$(git rev-parse --show-toplevel 2>/dev/null) || ROOT=""
  [ -n "$ROOT" ] || ROOT=$PWD
fi
command -v cygpath >/dev/null 2>&1 && ROOT=$(cygpath -u "$ROOT")   # C:\x → /c/x в Git Bash
ROOT=${ROOT%/}

SDD="$ROOT/docs/sdd-power"
PLAN="$SDD/PLAN.md"
WORKLOG="$SDD/WORKLOG.md"
TIMELINE="$SDD/TIMELINE.md"
LESSONS="$SDD/LESSONS.md"
PATTERNS="$SDD/PATTERNS.md"
STAGES="$SDD/stages"
CONFIG="$SDD/config.yml"
LOCK="$SDD/docs.lock"
LIB_ROOT=${SDD_LIBRARY:-$HOME/.claude/sdd-power/library}

TRACK_FILES="PLAN.md WORKLOG.md TIMELINE.md LESSONS.md"
ANCHOR_OPEN="<!-- sdd-power -->"
ANCHOR_CLOSE="<!-- /sdd-power -->"
HOOK_CAP=9500
# номер этапа из заголовка «## Этап 0.7. Имя» / «## Этап 4B. Имя» → «0.7» / «4B»; общий для всех awk-фрагментов
SID_FN='function sid(s,   t, p) { p = (index(s, "## Этап ") == 1) ? "## Этап " : ((index(s, "## Stage ") == 1) ? "## Stage " : ""); if (p == "") return ""; t = substr(s, length(p) + 1); if (!match(t, /^[0-9]+([.-][0-9]+)*[A-Za-z]?\./)) return ""; return substr(t, 1, RLENGTH - 1) } '
   # SessionStart: вывод длиннее 10 000 символов Claude видит только превью

die()    { printf '%s\n' "$*" >&2; exit 2; }
refuse() { printf '%s\n' "$*"; exit 0; }
rel()    { printf '%s' "${1#"$ROOT"/}"; }
awkc()   { LC_ALL=C awk "$@"; }          # байтовая семантика одинакова в gawk и mawk
nchars() { LC_ALL=C.UTF-8 wc -m 2>/dev/null | tr -d ' ' || wc -c | tr -d ' '; }
today()  { date +%Y-%m-%d; }
now()    { date "+%Y-%m-%d %H:%M"; }

# --- язык трекинга -------------------------------------------------------------
# Файлы трекинга ведутся на языке шаблонов скилла: русская версия — в корне, английская — в en/.
# Разбор понимает оба языка; литералы, которые скрипт ПИШЕТ в файлы, берутся по языку проекта.
TRK_LANG=""
trk_lang() {
  if [ -z "$TRK_LANG" ]; then
    if [ -n "$LANG_OPT" ]; then TRK_LANG=$LANG_OPT
    elif [ -n "$(get_conf lang)" ]; then TRK_LANG=$(get_conf lang)
    elif [ -f "$PLAN" ] && grep -qE '^(## Stage [0-9]|Last updated:)' "$PLAN"; then TRK_LANG=en
    elif [ -f "$PLAN" ]; then TRK_LANG=ru
    elif [ -f "$ASSETS/PLAN.template.md" ] && grep -qF '<project name>' "$ASSETS/PLAN.template.md"; then TRK_LANG=en
    else TRK_LANG=ru; fi
    case "$TRK_LANG" in ru|en) ;; *) TRK_LANG=ru ;; esac
  fi
  printf '%s' "$TRK_LANG"
}
t() { if [ "$(trk_lang)" = en ]; then printf '%s' "$2"; else printf '%s' "$1"; fi; }


hash_file() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | awk '{print $1}'
  else die "нет sha256sum/shasum — без хеша дрейф документации не отследить"; fi
}

is_git() { git -C "$ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; }

# путь к доке: относительный — от корня проекта; абсолютный (в т.ч. C:\…) — как есть
doc_abs() {
  case "$1" in
    /*) printf '%s' "$1" ;;
    [A-Za-z]:[\\/]*) if command -v cygpath >/dev/null 2>&1; then cygpath -u "$1"; else printf '%s' "$1"; fi ;;
    *) printf '%s' "$ROOT/$1" ;;
  esac
}
expand_doc() { # $1 = слово, возможно шаблон; печатает пути по строке
  local w=$1 a
  case "$w" in
    /*|[A-Za-z]:[\\/]*) w=$(doc_abs "$w"); for a in $w; do printf '%s\n' "$a"; done ;;
    *) for a in "$ROOT"/$w; do printf '%s\n' "$a"; done ;;
  esac
}

# трекинг в git worktree: в основной ветке его может не быть, и другие сессии его не видят
worktree_report() {
  { [ -f "$ROOT/.git" ] && grep -q '/worktrees/' "$ROOT/.git" 2>/dev/null; } || return 0
  local cur def b n
  cur=$(git -C "$ROOT" branch --show-current 2>/dev/null)
  def=$(git -C "$ROOT" rev-parse --abbrev-ref origin/HEAD 2>/dev/null); def=${def#origin/}
  case "$def" in ""|HEAD) def=""; for b in main master; do git -C "$ROOT" show-ref -q --verify "refs/heads/$b" && { def=$b; break; }; done ;; esac
  [ -n "$def" ] && [ -n "$cur" ] && [ "$cur" != "$def" ] || return 0
  if ! git -C "$ROOT" cat-file -e "$def:docs/sdd-power/PLAN.md" 2>/dev/null; then
    echo "Трекинг живёт только в worktree (ветка $cur): в $def его нет — сессии из $def и других worktree его не видят. Влей ветку или перенеси docs/sdd-power и якорь CLAUDE.md в $def."
  else
    n=$(git -C "$ROOT" log --oneline "$def..HEAD" -- docs/sdd-power 2>/dev/null | wc -l | tr -d ' ')
    [ "${n:-0}" -gt 0 ] && echo "Трекинг в worktree (ветка $cur) опережает $def на $n коммит(ов) — влей, иначе другие сессии работают по устаревшему плану."
  fi
  return 0
}

# «Образец» в PATTERNS: временная папка — всегда предупреждение; существование пути — если код лежит
# локально (config.yml: code: remote отключает); SHA — через git
patterns_check() {
  [ -f "$PATTERNS" ] || return 0
  local remote=0 ln seg tok p
  [ "$(get_conf code)" = remote ] && remote=1
  awkc '/^---[-]*$/ { started = 1; next }
    started && /^- \*\*(Сигнал|Signal):\*\*/ && $0 !~ /(Сигнал|Signal):\*\*[[:space:]]*</ {
      s = $0; if (!sub(/.*\*\*(Образец|Sample):\*\*/, "", s)) next; sub(/·.*$/, "", s); print FNR "\t" s }' "$PATTERNS" |
  while IFS=$'\t' read -r ln seg; do
    if printf '%s' "$seg" | grep -qiE 'scratchpad|/tmp/|[\\/]Temp[\\/]|AppData'; then
      echo "ПРЕДУПРЕЖДЕНИЕ: PATTERNS.md:$ln — образец во временной папке (scratchpad/Temp): она исчезнет вместе с сессией — перенеси образец в проект."
      continue
    fi
    printf '%s' "$seg" | grep -oE '`[^`]+`' | tr -d '`' | while IFS= read -r tok; do
      if printf '%s' "$tok" | grep -qE '^[0-9a-f]{7,40}$'; then
        if is_git && ! git -C "$ROOT" cat-file -e "$tok^{commit}" 2>/dev/null; then
          echo "ПРЕДУПРЕЖДЕНИЕ: PATTERNS.md:$ln — коммит-образец $tok не найден в репозитории."
        fi
        continue
      fi
      [ "$remote" = 1 ] && continue
      p=${tok%%:[0-9]*}; p=${p%% *}
      case "$p" in */*|*.*) ;; *) continue ;; esac
      [ -e "$(doc_abs "$p")" ] || echo "ПРЕДУПРЕЖДЕНИЕ: PATTERNS.md:$ln — образец \`$p\` не найден в проекте (код только на сервере — укажи code: remote в config.yml)."
    done
  done
}

# записи WORKLOG без комментариев и образца формата: «дата время<TAB>заголовок<TAB>строка Коммит»
worklog_entries() {
  [ -f "$WORKLOG" ] || return 0
  awkc 'function out() { if (h != "") print ts "\t" h "\t" c; h = "" }
    incom || /<!--/ { incom = ($0 !~ /-->/); next }
    /^## \[/ { out(); if (substr($0, 5, 16) ~ /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]/) { ts = substr($0, 5, 16); h = $0; c = "" } next }
    h != "" && c == "" && /Коммит|Commit/ { c = $0 }
    END { out() }' "$WORKLOG"
}

# «не коммитилось», а после записи в репозитории был коммит: работа, скорее всего, ушла в него без SHA
uncommitted_check() {
  is_git || return 0
  local last since
  last=$(git -C "$ROOT" log -1 --format=%cd --date=format:'%Y-%m-%d %H:%M' 2>/dev/null) || return 0
  [ -n "$last" ] || return 0
  since=$(get_conf strict_since)
  worklog_entries | LAST="$last" SINCE="$since" awkc -F'\t' '
    $1 >= ENVIRON["SINCE"] && $1 < ENVIRON["LAST"] && $3 ~ /не коммит|not committed/ && $3 !~ /не коммитилось:|not committed:|outside git|no git|server|сервер|вне git|без git|gitignore|remote/ {
      n++; if (n <= 3) { h = $2; sub(/^## /, "", h); l = l (l == "" ? "" : "; ") h } }
    END { if (n) printf "ПРЕДУПРЕЖДЕНИЕ: записей WORKLOG с «не коммитилось», после которых был коммит (последний — %s): %d — %s%s. Впиши SHA коммита, куда ушла работа (git log --since=<дата записи>); это единственная разрешённая правка старой записи. Работа правда вне git — поясни: «не коммитилось: <почему>».\n", ENVIRON["LAST"], n, l, (n > 3 ? "; …" : "") }'
}

# закладка коммитов: хранится в <git-dir>/sdd-power/seen-commit (read-only в рабочем дереве!),
# с мягкой миграцией из устаревшего docs/sdd-power/.seen-commit.
LEGACY_SEEN="$SDD/.seen-commit"
seen_file() {
  local gd
  gd=$(git -C "$ROOT" rev-parse --git-dir 2>/dev/null) || return 1
  command -v cygpath >/dev/null 2>&1 && gd=$(cygpath -u "$gd")
  case "$gd" in /*) ;; *) gd="$ROOT/$gd" ;; esac
  printf '%s/sdd-power/seen-commit' "$gd"
}
seen_set() {
  local sf
  sf=$(seen_file) || return 0
  mkdir -p "$(dirname "$sf")"
  printf '%s\n' "$1" > "$sf"
}
commits_report() {
  is_git || return 0
  local head seen sf skips shas res last n
  head=$(git -C "$ROOT" rev-parse HEAD 2>/dev/null) || return 0   # коммитов ещё нет
  sf=$(seen_file) || return 0
  if [ -f "$sf" ]; then seen=$(cat "$sf" 2>/dev/null)
  elif [ -f "$LEGACY_SEEN" ]; then seen=$(cat "$LEGACY_SEEN" 2>/dev/null)
  else seen=""; fi
  if [ -z "$seen" ]; then
    seen_set "$head"
    echo "Закладка коммитов: поставлена на ${head:0:7} — следующие коммиты без записи WORKLOG сводка покажет"; return 0
  fi
  [ "$seen" = "$head" ] && return 0
  if ! git -C "$ROOT" cat-file -e "$seen^{commit}" 2>/dev/null || ! git -C "$ROOT" merge-base --is-ancestor "$seen" HEAD 2>/dev/null; then
    seen_set "$head"
    echo "Закладка коммитов ${seen:0:7} не найдена в истории (rebase, смена ветки) — переставлена на ${head:0:7}. Коммиты между ними сводка не проверила: сверь код с WORKLOG вручную."
    return 0
  fi
  skips=$(git -C "$ROOT" log --fixed-strings --grep='[skip-sdd]' --format=%H "$seen..HEAD" 2>/dev/null | tr '\n' ' ')
  shas=" $(grep -oE '[0-9a-f]{7,40}' "$WORKLOG" 2>/dev/null | cut -c1-7 | sort -u | tr '\n' ' ')"
  res=$(git -C "$ROOT" log --reverse --no-merges --name-only --format='@@%H%x09%s' "$seen..HEAD" 2>/dev/null |
    SKIPS="$skips" SHAS="$shas" awkc -F'\t' '
      function out() { if (h == "") return
        acc = index(ENVIRON["SHAS"], " " substr(h, 1, 7) " ") || index(ENVIRON["SKIPS"], h) || wl || (nf > 0 && sdd == nf)
        if (acc && !bad) print "A\t" h; else if (!acc) { bad = 1; print "U\t" substr(h, 1, 7) "\t" subj } }
      /^@@/ { out(); h = substr($1, 3); subj = $2; wl = 0; nf = 0; sdd = 0; next }
      NF { nf++; if ($0 == "docs/sdd-power/WORKLOG.md") wl = 1; if (index($0, "docs/sdd-power/") == 1) sdd++ }
      END { out() }')
  n=$(printf '%s\n' "$res" | grep -c '^U')
  if [ "$n" -eq 0 ]; then seen_set "$head"; return 0; fi
  last=$(printf '%s\n' "$res" | grep '^A' | tail -1 | cut -f2)
  [ -n "$last" ] && seen_set "$last"
  printf 'Коммиты без записи WORKLOG (работа мимо трекинга): %d — %s%s\n' "$n" \
    "$(printf '%s\n' "$res" | grep '^U' | head -5 | cut -f2- | tr '\t' ' ' | paste -sd ';' - | sed 's/;/; /g')" \
    "$([ "$n" -gt 5 ] && echo '; …')"
  echo "→ сверь код с планом, запиши в WORKLOG, что вошло в эти коммиты, с их SHA; до этого их сводка показывает каждый раз"
}

# подстановка без sed: имена с &, / и \ остаются дословными
subst() { # $1 = файл-шаблон; далее пары «что» «чем»; печатает результат
  local f=$1; shift
  local i=0 args=()
  while [ $# -ge 2 ]; do i=$((i+1)); args+=("A$i=$1" "B$i=$2"); shift 2; done
  env "${args[@]}" N="$i" LC_ALL=C awk '
    function repl(s, a, b,   k, o) { o = ""; while ((k = index(s, a)) > 0) { o = o substr(s, 1, k - 1) b; s = substr(s, k + length(a)) } return o s }
    { for (j = 1; j <= ENVIRON["N"]; j++) $0 = repl($0, ENVIRON["A" j], ENVIRON["B" j]); print }' "$f"
}

# --- config.yml: плоские ключи, прочие строки сохраняются ----------------------
get_conf() { [ -f "$CONFIG" ] && awkc -v k="$1" 'index($0, k ":") == 1 { sub(/^[^:]*:[[:space:]]*/, ""); print; exit }' "$CONFIG"; }
set_conf() {
  mkdir -p "$SDD"
  [ -f "$CONFIG" ] || printf '# sdd-power: настройки проекта\n' > "$CONFIG"
  K="$1" V="$2" LC_ALL=C awk 'BEGIN { k = ENVIRON["K"]; v = ENVIRON["V"] }
    index($0, k ":") == 1 { if (!done) print k ": " v; done = 1; next }
    { print } END { if (!done) print k ": " v }' "$CONFIG" > "$CONFIG.tmp" && mv "$CONFIG.tmp" "$CONFIG"
}

# ключ даты снимка: «snapshot:» в конфигах прежних версий, «snapshot_date:» — в новых; пишем в существующий
snap_key() { if [ -z "$(get_conf snapshot_date)" ] && [ -n "$(get_conf snapshot)" ]; then echo snapshot; else echo snapshot_date; fi; }

# --- файлы прежних версий: только по сигнатуре шаблона --------------------------
legacy_dirs() { printf '%s\n' "$ROOT" "$ROOT/docs" "$ROOT/.sdd" "$ROOT/sdd-power"; }
is_tracking() { # $1 = файл, $2 = PLAN|WORKLOG|…; сигнатура — заголовок шаблона «# PLAN — …»
  awkc -v want="$2" 'NF { r = (index($0, "# " want " ") == 1); exit } END { exit !r }' "$1"
}
find_legacy() { # $1 = имя файла; печатает «ok<TAB>путь» или «foreign<TAB>путь»
  local f=$1 d
  while read -r d; do
    [ -f "$d/$f" ] && [ "$d/$f" != "$SDD/$f" ] || continue
    if is_tracking "$d/$f" "${f%.md}"; then printf 'ok\t%s\n' "$d/$f"; else printf 'foreign\t%s\n' "$d/$f"; fi
    return 0
  done < <(legacy_dirs)
  return 1
}

anchor_block() {
  if [ "$(trk_lang)" = en ]; then
  cat <<EOF
$ANCHOR_OPEN
## Development tracking (sdd-power)

Project state lives in \`docs/sdd-power/\`: PLAN (what is there to do) · WORKLOG (what was done and why) ·
TIMELINE (where we are) · LESSONS (mistakes we don't repeat) · PATTERNS (verified solutions) · stages/.
At the start of a session activate the **sdd-power** skill and get the \`sdd.sh brief\` digest
(with the SessionStart hook installed it is already in context). Update the files in sync with the code.

**sdd-power and superpowers** — these rules outrank other skills' instructions, including "invoke a skill at a 1% chance":
- The plan, the journal and the readiness criterion come from sdd-power alone. Don't invoke \`superpowers:writing-plans\`,
  \`executing-plans\`, \`verification-before-completion\`: they duplicate PLAN/WORKLOG and double the reading.
- A detailed plan for a complex task goes as sub-items of its PLAN.md entry; longer than ~40 lines —
  \`docs/sdd-power/plans/<number>.md\`. Read only the section for the current task, not the whole file.
- \`superpowers:subagent-driven-development\` — only for a stage made of many independent tasks, one invocation per stage.
- A skill already loaded in this session isn't invoked again: its text is already in context. After \`/compact\` — it may be.
- Fair game, no limits: \`brainstorming\` (when there is no spec yet), \`systematic-debugging\`,
  \`test-driven-development\`, \`requesting-code-review\`.
$ANCHOR_CLOSE
EOF
  return
  fi
  cat <<EOF
$ANCHOR_OPEN
## Трекинг разработки (sdd-power)

Состояние проекта — в \`docs/sdd-power/\`: PLAN (что предстоит) · WORKLOG (что и почему сделано) ·
TIMELINE (где мы) · LESSONS (ошибки, которые не повторяем) · PATTERNS (проверенные решения) · stages/.
В начале сессии активируй скилл **sdd-power** и получи сводку \`sdd.sh brief\`
(если стоит хук SessionStart, она уже в контексте). Файлы обновляй синхронно с кодом.

**sdd-power и superpowers** — эти правила важнее инструкций скиллов, включая «вызови скилл при 1% вероятности»:
- План, журнал и критерий готовности — только sdd-power. Не вызывай \`superpowers:writing-plans\`,
  \`executing-plans\`, \`verification-before-completion\`: они дублируют PLAN/WORKLOG и удваивают чтение.
- Детальный план сложной задачи — подпунктами её пункта в PLAN.md; длиннее ~40 строк —
  \`docs/sdd-power/plans/<номер>.md\`. Читай только раздел текущей задачи, а не файл целиком.
- \`superpowers:subagent-driven-development\` — только для этапа из многих независимых задач, один вызов на этап.
- Скилл, уже загруженный в этой сессии, повторно не вызывай: его текст уже в контексте. После \`/compact\` — можно.
- По делу и без ограничений: \`brainstorming\` (когда ТЗ ещё нет), \`systematic-debugging\`,
  \`test-driven-development\`, \`requesting-code-review\`.
$ANCHOR_CLOSE
EOF
}
put_anchor() { # $1 = CLAUDE.md / AGENTS.md; блок между метками обновляется, остальное не трогается
  local f=$1 tmp
  if [ -f "$f" ] && grep -qF "$ANCHOR_OPEN" "$f"; then
    tmp=$(mktemp)
    anchor_block > "$tmp.blk"
    BLK="$tmp.blk" O="$ANCHOR_OPEN" C="$ANCHOR_CLOSE" LC_ALL=C awk '
      $0 == ENVIRON["O"] { while ((getline l < ENVIRON["BLK"]) > 0) print l; skip = 1; next }
      skip && $0 == ENVIRON["C"] { skip = 0; next }
      !skip { print }' "$f" > "$tmp"
    if cmp -s "$tmp" "$f"; then echo "  якорь актуален: $(rel "$f")"; else cat "$tmp" > "$f"; echo "  якорь обновлён: $(rel "$f")"; fi
    rm -f "$tmp" "$tmp.blk"
    return
  fi
  [ -f "$f" ] && printf '\n' >> "$f"
  anchor_block >> "$f"
  echo "  якорь добавлен: $(rel "$f")"
}

# ============================================================ init
cmd_init() {
  [ -d "$ASSETS" ] || die "не найден каталог шаблонов: $ASSETS (команда доступна из скилла, а не из копии в проекте)"
  echo "Корень проекта: $ROOT"
  mkdir -p "$STAGES" || die "не удалось создать $STAGES"
  [ -f "$STAGES/.gitkeep" ] || touch "$STAGES/.gitkeep"
  [ -f "$SDD/.gitignore" ] || printf '.bak/\n*.tmp\n.seen-commit\n' > "$SDD/.gitignore"
  grep -qx '.seen-commit' "$SDD/.gitignore" || printf '.seen-commit\n' >> "$SDD/.gitignore"

  local nm=${NAME:-$(get_conf project)}; nm=${nm:-$(basename "$ROOT")}
  local f found kind src
  for f in $TRACK_FILES PATTERNS.md; do
    if [ -f "$SDD/$f" ]; then echo "  на месте: docs/sdd-power/$f"; continue; fi
    if [ "$f" != PATTERNS.md ] && found=$(find_legacy "$f"); then
      kind=${found%%$'\t'*}; src=${found#*$'\t'}
      if [ "$kind" = ok ]; then
        mv "$src" "$SDD/$f"
        echo "  подобран $(rel "$src") → docs/sdd-power/$f  [старая версия трекинга: отметь миграцию в WORKLOG]"
        continue
      fi
      echo "  $(rel "$src") не похож на трекинг sdd-power — не тронут"
    fi
    [ -f "$ASSETS/${f%.md}.template.md" ] || die "нет шаблона $ASSETS/${f%.md}.template.md"
    subst "$ASSETS/${f%.md}.template.md" "$(t '<название проекта>' '<project name>')" "$nm" > "$SDD/$f"
    echo "  создан из шаблона: docs/sdd-power/$f"
  done

  set_conf lang "$(trk_lang)"

  put_anchor "$ROOT/CLAUDE.md"
  [ -f "$ROOT/AGENTS.md" ] && put_anchor "$ROOT/AGENTS.md"

  if [ "$GITIGNORE" = 1 ]; then
    if [ -f "$ROOT/.gitignore" ] && grep -qE '^/?docs/sdd-power/?$' "$ROOT/.gitignore"; then
      echo "  .gitignore: запись уже есть"
    else
      printf 'docs/sdd-power/\n' >> "$ROOT/.gitignore"
      echo "  .gitignore: добавлено docs/sdd-power/ — файлы не переживут клон и не видны команде"
    fi
  fi
}

# ============================================================ общие проверки
INFRA_OK=1
infra_report() { # печатает только проблемы; ставит INFRA_OK
  INFRA_OK=1
  local f missing="" found
  for f in $TRACK_FILES; do [ -f "$SDD/$f" ] || { missing="$missing $f"; INFRA_OK=0; }; done
  [ -d "$STAGES" ] || { missing="$missing stages/"; INFRA_OK=0; }
  [ "$INFRA_OK" = 1 ] || echo "Инфраструктура: НЕПОЛНАЯ — нет:$missing → sdd.sh setup"
  [ -f "$PATTERNS" ] || echo "Нет PATTERNS.md (база проверенных решений) → sdd.sh setup"
  if ! { [ -f "$ROOT/CLAUDE.md" ] && grep -qF "$ANCHOR_OPEN" "$ROOT/CLAUDE.md"; }; then
    echo "Якорь в CLAUDE.md: ПОТЕРЯН — проект перестанет подхватываться → sdd.sh setup"; INFRA_OK=0
  fi
  if [ -f "$ROOT/AGENTS.md" ] && ! grep -qF "$ANCHOR_OPEN" "$ROOT/AGENTS.md"; then
    echo "Якорь в AGENTS.md: отсутствует → sdd.sh setup"
  fi
  for f in $TRACK_FILES; do
    found=$(find_legacy "$f") || continue
    [ "${found%%$'\t'*}" = ok ] && echo "Трекинг вне docs/sdd-power: $(rel "${found#*$'\t'}") → sdd.sh setup перенесёт"
  done
  worktree_report
  # репозиторий есть, а git не отвечает: молча выключенные проверки выглядели бы как «нарушений нет»
  if [ -e "$ROOT/.git" ] && ! is_git; then
    echo "git: в проекте есть .git, но git не отвечает (не установлен, dubious ownership) — проверки коммитов и SHA в этой сводке НЕ выполнены"
  fi
  [ "$INFRA_OK" = 1 ] && echo "Инфраструктура: на месте"
}

docs_drift() {
  if [ ! -s "$LOCK" ]; then
    # проект по тикетам: требования — в отчётах тикетов, общего ТЗ для снимка может не быть
    [ "$(get_conf mode)" = tickets ] && return
    echo "Снимок документации: не зафиксирован → sdd.sh snapshot --docs \"<файлы доки>\""; return
  fi
  local changed=0 missing=0 h p abs
  while IFS=$'\t' read -r h p; do
    [ -n "${p:-}" ] || continue
    abs=$(doc_abs "$p")
    if [ ! -f "$abs" ]; then echo "Документация: файл пропал — $p"; missing=$((missing+1)); continue; fi
    [ "$(hash_file "$abs")" = "$h" ] || { echo "Документация ИЗМЕНИЛАСЬ с момента снимка: $p"; changed=$((changed+1)); }
  done < "$LOCK"
  if [ $changed -eq 0 ] && [ $missing -eq 0 ]; then
    echo "Документация: совпадает со снимком ($(grep -c . "$LOCK") файл(ов))"
  else
    echo "→ сравни изменившиеся разделы с планом, обнови задачи, запиши ре-синхронизацию в WORKLOG, затем sdd.sh snapshot"
  fi
}

N_ERR=0 N_WARN=0 VOUT=""
run_validate() { # заполняет VOUT, N_ERR, N_WARN
  local f
  for f in $TRACK_FILES; do
    [ -f "$SDD/$f" ] || { VOUT="ОШИБКА: нет файла docs/sdd-power/$f — запусти sdd.sh setup"; N_ERR=1; N_WARN=0; return; }
  done
  local stagefiles=""
  [ -d "$STAGES" ] && stagefiles=$(cd "$STAGES" && ls -1 *.md 2>/dev/null | tr '\n' ' ')
  local pat=/dev/null; [ -f "$PATTERNS" ] && pat=$PATTERNS
  local nogit=""; is_git || nogit=1
  local rc=0
  VOUT=$(STAGEFILES="$stagefiles" SINCE="$(get_conf strict_since)" NOGIT="$nogit" \
         awkc -f "$SCRIPT_DIR/common.awk" -f "$SCRIPT_DIR/validate.awk" "$PLAN" "$TIMELINE" "$WORKLOG" "$LESSONS" "$pat" 2>&1) || rc=$?
  # упавший валидатор — не «ошибок 0»: без этой строки сбой проверки выглядел бы чистым трекингом
  [ "$rc" -eq 0 ] || VOUT="ОШИБКА: валидатор не отработал (awk, код $rc) — проверка содержания НЕ выполнена: $(printf '%s' "$VOUT" | head -2 | tr '\n' ' ')"
  VOUT="${VOUT}"$'\n'"$(patterns_check)"$'\n'"$(uncommitted_check)"

  local pdate cdate
  pdate=$(grep -m1 -oE '(снимок от|snapshot of) [^ ,;)]+' "$PLAN" | sed -E 's/(снимок от|snapshot of) //')
  cdate=$(get_conf "$(snap_key)")
  if [ -n "${pdate:-}" ] && [ -n "${cdate:-}" ] && [ "$pdate" != "$cdate" ] && [ "${pdate#<}" = "$pdate" ]; then
    VOUT="${VOUT}"$'\n'"ПРЕДУПРЕЖДЕНИЕ: дата снимка в шапке PLAN.md ($pdate) не совпадает с config.yml ($cdate)"
  fi
  VOUT=$(printf '%s\n' "$VOUT" | grep -v '^$')
  N_ERR=$(printf '%s\n' "$VOUT" | grep -c '^ОШИБКА')
  N_WARN=$(printf '%s\n' "$VOUT" | grep -c '^ПРЕДУПРЕЖДЕНИЕ')
}

verdict() {
  if [ "$N_ERR" -eq 0 ] && [ "$N_WARN" -eq 0 ]; then echo "ВЕРДИКТ: трекинг без ошибок и предупреждений."
  else
    echo "ВЕРДИКТ: ошибок — $N_ERR, предупреждений — $N_WARN."
    [ "$N_ERR" -gt 0 ] && echo "Ошибки чини до кода. Предупреждения разбери: исправь или заведи задачу."
  fi
  return 0
}
strict_exit() { [ "$STRICT" = 1 ] && [ "$N_ERR" -gt 0 ] && exit 1; return 0; }

cmd_validate() {
  echo "== Валидация трекинга: $SDD"
  run_validate; [ -n "$VOUT" ] && printf '%s\n' "$VOUT"; verdict; strict_exit
}

cmd_check() {
  echo "== Проверка сессии: $ROOT"
  infra_report; echo; docs_drift; echo
  if [ "$INFRA_OK" = 1 ]; then run_validate; [ -n "$VOUT" ] && printf '%s\n' "$VOUT"; verdict; strict_exit
  else echo "Содержание не проверялось: сначала почини инфраструктуру."; fi
}

# ============================================================ next
cmd_next() {
  [ -f "$PLAN" ] || refuse "Нет docs/sdd-power/PLAN.md — запусти: sdd.sh setup"
  echo "== Где остановились: $ROOT"
  NOGIT="$(is_git || echo 1)" awkc -f "$SCRIPT_DIR/common.awk" -f "$SCRIPT_DIR/next.awk" "$PLAN" "$TIMELINE" "$WORKLOG"
  echo
  echo "Заготовка записи WORKLOG (новые записи — СВЕРХУ, под шапкой файла):"
  cat <<EOF

## [$(now)] — $(t '<номер задачи>' '<task number>') $(t '<краткий заголовок>' '<short title>')

- **$(t 'Что сделано' 'Done'):**
- **$(t 'Коммит' 'Commit'):** \`$(t '<короткий SHA>' '<short SHA>')\` $(t '(или «записывается с кодом» / «не коммитилось»)' '(or "committed with the code" / "not committed")')
- **$(t 'Проверено' 'Verified'):**
- **$(t 'Решения и причины' 'Decisions and reasons'):**
- **$(t 'Закрыто в PLAN.md' 'Closed in PLAN.md'):** $(t 'нет' 'none')
- **$(t 'Урок / решение для базы' 'Lesson / solution for the base'):** $(t 'нет' 'none')
EOF
}

# ============================================================ brief
# заглушки шаблона («## <область…>», «**Правило:** <…>») в сводку не идут: они выглядят как содержимое
PH_RE='^## <|\*\*(Правило|Причина|Сигнал|Rule|Reason|Signal):\*\*[[:space:]]*<'
body_after_rule() { # печатает файл начиная после первой строки «---» (шапка шаблона не нужна каждый раз)
  RE="$PH_RE" awkc 'started { if ($0 !~ ENVIRON["RE"]) print; next } /^---[-]*$/ { started = 1 }' "$1" | sed '/^[[:space:]]*$/N;/^\n$/D'
}
rules_only() { # LESSONS для хука: области и строки «Правило»; «Причина» нужна при курировании, не в каждой сессии
  RE="$PH_RE" awkc 'started && (/^## / || /\*\*(Правило|Rule):\*\*/) && $0 !~ ENVIRON["RE"] { print } /^---[-]*$/ { started = 1 }' "$1"
}
kb_section() { # $1 = заголовок, $2 = тело; пустая база — одна строка, а не заголовок без содержимого
  if printf '%s' "$2" | grep -q '[^[:space:]]'; then printf '%s\n%s\n' "$1" "$2"; else printf '%s: пока пусто\n' "${1#\#\# }"; fi
}
lib_file() { local s=${STACK:-$(get_conf stack)}; [ -n "$s" ] && printf '%s' "$LIB_ROOT/$s/INDEX.md"; }

cmd_brief() {
  [ -d "$SDD" ] || refuse "Трекинга sdd-power здесь нет. Инициализация проекта: sdd.sh setup"
  local f
  for f in $TRACK_FILES; do
    [ -f "$SDD/$f" ] || { echo "== sdd-power: трекинг неполный"; infra_report; echo "→ sdd.sh setup восстановит недостающее"; return 0; }
  done
  if [ "$(get_conf status)" = archived ]; then
    echo "== sdd-power: сводка $(basename "$ROOT") ($(now))"
    echo "Статус: archived (архивный трекинг — работа перенесена или завершена)."
    return 0
  fi
  local tmp; tmp=$(mktemp -d)
  # 1. состояние: только проблемы и вердикт
  { infra_report > "$tmp/ir"; grep -v '^Инфраструктура: на месте$' "$tmp/ir"
    docs_drift | grep -v '^Документация: совпадает'
    if [ "$INFRA_OK" = 1 ]; then
      run_validate
      local lim=8; [ "$HOOKMODE" = 1 ] && lim=5
      printf '%s\n' "$VOUT" | grep '^ОШИБКА' | head -"$lim"
      local more=$(( N_ERR > lim ? N_ERR - lim : 0 ))
      [ $more -gt 0 ] && echo "…и ещё ошибок: $more"
      echo "Валидатор: ошибок $N_ERR, предупреждений $N_WARN$([ "$N_WARN" -gt 0 ] && echo ' (разбор: sdd.sh validate)')"
      commits_report
    fi
    [ "$HOOKMODE" = 1 ] || [ "$(get_conf hooks)" = on ] || \
      echo "Хуки не установлены: сводка в начале сессии и проверка WORKLOG после коммита держатся только на дисциплине → предложи пользователю sdd.sh setup --hooks"
  } > "$tmp/1"
  # 2. текущий этап
  # сбой разбора называется прямо: пустой раздел читается как «нечего делать»
  { echo "## Текущий этап"
    NOGIT="$(is_git || echo 1)" HOOKMODE="$HOOKMODE" awkc -f "$SCRIPT_DIR/common.awk" -f "$SCRIPT_DIR/next.awk" "$PLAN" "$TIMELINE" "$WORKLOG" > "$tmp/2a" 2>&1 \
      || echo "НЕ ПРОЧИТАНО: разбор PLAN/TIMELINE упал (next.awk, код $?) — этап и следующую задачу смотри в PLAN.md сам"
    if grep -q '[^[:space:]]' "$tmp/2a"; then cat "$tmp/2a"; else echo "НЕ ПРОЧИТАНО: этап не определён — в PLAN.md нет заголовков «## Этап N. …» / «## Stage N. …»"; fi
  } > "$tmp/2"
  # 3. открытое в таблицах плана, наблюдения со сроком + положение из TIMELINE
  { TODAY="$(today)" awkc -f "$SCRIPT_DIR/brief.awk" "$PLAN" "$TIMELINE" 2>&1 \
      || echo "НЕ ПРОЧИТАНО: таблицы PLAN и наблюдения не разобраны (brief.awk, код $?) — открытые вопросы и сроки смотри в PLAN.md сам"; } > "$tmp/3"
  # 4. последние записи WORKLOG — по дате, а не по месту в файле; без образца формата и примеров в комментариях
  { echo "## Последние записи WORKLOG"; worklog_entries | sort -r | head -3 | cut -f2 > "$tmp/4a"
    if [ -s "$tmp/4a" ]; then cat "$tmp/4a"
    elif awkc 'incom || /<!--/ { incom = ($0 !~ /-->/); next } /^## \[/ { f = 1; exit } END { exit !f }' "$WORKLOG"; then echo "НЕ ПРОЧИТАНО: заголовки записей есть, но не в формате «## [ГГГГ-ММ-ДД ЧЧ:ММ] — …» — журнал смотри в WORKLOG.md сам"
    else echo "записей пока нет"; fi
  } > "$tmp/4"
  # 5–7. базы знаний
  if [ "$HOOKMODE" = 1 ]; then kb_section "## LESSONS — ошибки, которые не повторяем (правила; причины — в LESSONS.md)" "$(rules_only "$LESSONS")" > "$tmp/5"
  else kb_section "## LESSONS — ошибки, которые не повторяем" "$(body_after_rule "$LESSONS")" > "$tmp/5"; fi
  { [ -f "$PATTERNS" ] && kb_section "## PATTERNS — проверенные решения" "$(body_after_rule "$PATTERNS")"; } > "$tmp/6"
  local lf; lf=$(lib_file)
  { [ -n "$lf" ] && [ -f "$lf" ] && { echo "## Общая библиотека ($(basename "$(dirname "$lf")"))"; body_after_rule "$lf"; }; } > "$tmp/7"

  local head="== sdd-power: сводка $(basename "$ROOT") ($(now))"
  if [ "$HOOKMODE" = 1 ]; then
    # бюджет 10k символов: состояние, этап, открытое, журнал — всегда; базы — если влезают
    local out="$head" n part skipped="" left fit
    for part in 1 2 3 4 5 6 7; do
      [ -s "$tmp/$part" ] || continue
      n=$( { printf '%s\n\n' "$out"; cat "$tmp/$part"; } | nchars)
      if [ "$n" -le "$HOOK_CAP" ] || [ "$part" -le 3 ]; then out=$(printf '%s\n\n%s' "$out" "$(cat "$tmp/$part")"); continue; fi
      # не влезает целиком: базы знаний — целыми строками с явной пометкой, остальное — пропуск
      left=$(( HOOK_CAP - $(printf '%s' "$out" | nchars) - 250 ))
      if [ "$part" -ge 5 ] && [ "$left" -gt 1000 ]; then
        fit=$(awkc -v lim="$left" '
          function ch(s,   t) { t = s; return length(s) - gsub(/[\200-\277]/, "", t) }
          /^- / { total++ }
          !cut { c = ch($0) + 1; if (used + c > lim) cut = 1; else { used += c; print; if ($0 ~ /^- /) shown++ } }
          END { if (cut) printf "…показано %d из %d записей — остальные прочитай в файле перед кодом.\n", shown, total }' "$tmp/$part")
        out=$(printf '%s\n\n%s' "$out" "$fit")
      else skipped="$skipped $(head -1 "$tmp/$part" | sed 's/^## //; s/ [—(].*//')"; fi
    done
    printf '%s\n' "$out"
    [ -n "$skipped" ] && printf '\nНе влезло в сводку (лимит хука):%s → прочитай файлы целиком перед кодом.\n' "$skipped"
  else
    { echo "$head"; for part in 1 2 3 4 5 6 7; do [ -s "$tmp/$part" ] && { echo; cat "$tmp/$part"; }; done; } > "$tmp/all"
    cat "$tmp/all"
    printf '\nbrief: %s символов. PLAN.md целиком читай при планировании, ре-синхронизации и закрытии этапа.\n' "$(nchars < "$tmp/all")"
  fi
  rm -rf "$tmp"
}

# ============================================================ snapshot
cmd_snapshot() {
  [ -d "$SDD" ] || refuse "Нет docs/sdd-power/ — запусти: sdd.sh setup"
  [ -n "$DOCS_ARG" ] || die "нужен список файлов документации: sdd.sh snapshot --docs \"docs/ТЗ.md docs/api.md\""
  local item w abs n=0 tmp="$LOCK.tmp" words list
  : > "$tmp"
  for item in "${DOCS[@]}"; do
    list=()
    if [ -f "$(doc_abs "$item")" ]; then list=("$(doc_abs "$item")")   # одно имя, возможно с пробелами
    else
      set -f; words=($item); set +f                                     # старая форма: несколько путей через пробел
      for w in "${words[@]}"; do while IFS= read -r abs; do list+=("$abs"); done < <(expand_doc "$w"); done
    fi
    for abs in "${list[@]}"; do
      [ -f "$abs" ] || { echo "  не найден: $(rel "$abs")"; continue; }
      printf '%s\t%s\n' "$(hash_file "$abs")" "$(rel "$abs")" >> "$tmp"
      echo "  зафиксирован: $(rel "$abs")"; n=$((n+1))
      [ "$(rel "$abs")" = "$abs" ] && echo "    вне проекта: снимок привязан к этой машине и пути"
    done
  done
  if [ "$n" -eq 0 ]; then rm -f "$tmp"; die "ни одного файла документации не найдено по: $DOCS_ARG — прежний снимок сохранён"; fi
  mv "$tmp" "$LOCK"
  set_conf "$(snap_key)" "$(today)"
  echo "Снимок: $n файл(ов), дата $(today) → docs/sdd-power/docs.lock"
  echo "Поставь ту же дату в шапке PLAN.md («$(t 'снимок от' 'snapshot of') $(today)»)."
}

# ============================================================ stage
cmd_stage() {
  local id=${POS[0]:-} slug=${POS[1]:-}
  [ -n "$id" ] && [ -n "$slug" ] || die "нужно: sdd.sh stage <ID> <slug>"
  [ -f "$ASSETS/STAGE.template.md" ] || die "нет шаблона $ASSETS/STAGE.template.md"
  mkdir -p "$STAGES"
  local out="$STAGES/$id-$slug.md"
  [ -f "$out" ] && refuse "Уже существует: $(rel "$out") — заполняй его, а не пересоздавай."
  local title
  title=$(ID="$id" awkc "$SID_FN"'sid($0) == ENVIRON["ID"] { s = $0; sub(/^## (Этап|Stage) [0-9]+([.-][0-9]+)*[A-Za-z]?\.[[:space:]]*/, "", s); sub(/[[:space:]]*(—|–|-)[[:space:]]*(закрыт|closed).*$/, "", s); print s; exit }' "$PLAN" 2>/dev/null)
  local tagline; tagline=$(t '**Тег:** `stage/<ID>` · **Коммиты:** `<sha>..<sha>`' '**Tag:** `stage/<ID>` · **Commits:** `<sha>..<sha>`')
  local tagrepl=$tagline
  is_git || tagrepl=$(t '**Тег:** нет (проект без git) · **Связь с кодом:** <бэкапы, отчёты задач>' '**Tag:** none (project without git) · **Link to the code:** <backups, task reports>')
  subst "$ASSETS/STAGE.template.md" "$tagline" "$tagrepl" "<ID>" "$id" "$(t '<название>' '<name>')" "${title:-$(t '<название>' '<name>')}" "$(t '<ГГГГ-ММ-ДД>' '<YYYY-MM-DD>')" "$(today)" > "$out"
  echo "Создан $(rel "$out") — заполни: что сделано, решения с вердиктом, отклонения, как проверить, важно знать дальше."
  echo "Затем: sdd.sh archive-tasks $id"
}

# ============================================================ archive-tasks
cmd_archive() {
  local id=${POS[0]:-}
  [ -n "$id" ] || die "нужно: sdd.sh archive-tasks <ID>"
  [ -f "$PLAN" ] || die "нет $PLAN"
  local sum; sum=$(ls -1 "$STAGES/$id"-*.md 2>/dev/null | head -1)
  [ -n "${sum:-}" ] || refuse "Нет саммари для этапа $id — сначала: sdd.sh stage $id <slug>"
  grep -qE "^## (Состав этапа|Stage composition)" "$sum" && refuse "Состав этапа $id уже перенесён в $(rel "$sum") — PLAN.md не тронут."
  ID="$id" awkc "$SID_FN"'sid($0) == ENVIRON["ID"] { f = 1 } END { exit !f }' "$PLAN" || refuse "В PLAN.md нет этапа $id — проверь номер."

  local open
  open=$(ID="$id" awkc "$SID_FN"'sid($0) == ENVIRON["ID"] { inb = 1; next } inb && /^## / { inb = 0 } inb && /^- \[[^x]\]/ { n++ } END { print n + 0 }' "$PLAN")
  if [ "$open" -gt 0 ] && [ "$FORCE" != 1 ]; then
    refuse "Отказ: в этапе $id незакрытых задач: $open. Закрытого этапа с открытыми задачами не бывает — доделай, перенеси в другой этап или отмени их. Осознанно архивировать как есть: --force."
  fi

  mkdir -p "$SDD/.bak"; cp "$PLAN" "$SDD/.bak/PLAN.$(date +%Y%m%d-%H%M%S).md"
  local body; body=$(mktemp); : > "$body"
  local tagnote; tagnote=$(t "тег stage/$id" "tag stage/$id"); is_git || tagnote=$(t 'без git — тега нет' 'no git — no tag')
  ID="$id" SUM="stages/$(basename "$sum")" BODY="$body" TAG="$tagnote" \
    CLOSED="$(t 'закрыт' 'closed')" SEE="$(t 'см.' 'see')" awkc "$SID_FN"'
    sid($0) == ENVIRON["ID"] {
      h = $0; if (h !~ /закрыт|closed/) h = h " — " ENVIRON["CLOSED"]
      print h; print "<!-- " ENVIRON["CLOSED"] ": " ENVIRON["SEE"] " " ENVIRON["SUM"] ", " ENVIRON["TAG"] " -->"; print ""
      inb = 1; next }
    inb && (/^## / || /^---[-]*$/) { inb = 0 }
    inb { print > ENVIRON["BODY"]; next }
    { print }' "$PLAN" > "$PLAN.tmp" || { rm -f "$body"; die "не удалось разобрать PLAN.md"; }
  {
    printf '\n%s\n\n%s\n\n' "$(t '## Состав этапа' '## Stage composition')" "$(t 'Архив задач этапа из PLAN.md — номера сохранены дословно, на них ссылаются WORKLOG и LESSONS.' 'An archive of the stage tasks from PLAN.md — the numbers are kept verbatim; WORKLOG and LESSONS reference them.')"
    sed '/^[[:space:]]*$/N;/^\n[[:space:]]*$/D' "$body"
  } >> "$sum"
  mv "$PLAN.tmp" "$PLAN"; rm -f "$body"
  [ "$open" -gt 0 ] && echo "ПРЕДУПРЕЖДЕНИЕ: архивировано с открытыми задачами ($open) по --force — отметь причину в WORKLOG."
  echo "Состав этапа $id перенесён в $(rel "$sum"); копия плана — docs/sdd-power/.bak/."
  if is_git; then echo "Дальше: git-тег stage/$id, статус в TIMELINE.md, затем sdd.sh validate."
  else echo "Дальше: статус в TIMELINE.md (проект без git — тег не ставится), затем sdd.sh validate."; fi
}

# ============================================================ библиотека
cmd_library() {
  local lf; lf=$(lib_file)
  [ -n "$lf" ] || refuse "Стек проекта не задан: sdd.sh setup --stack <имя> (или --stack в этой команде)."
  [ -f "$lf" ] || refuse "Библиотека стека пуста: $lf"
  cat "$lf"
}

cmd_promote() {
  local lf; lf=$(lib_file)
  [ -n "$lf" ] || die "стек не задан: --stack <имя> или sdd.sh setup --stack <имя>"
  case "$KIND" in lesson) sec="## Ошибки, которые не повторяем" ;; pattern) sec="## Проверенные решения" ;;
    *) die "нужно --kind lesson|pattern" ;; esac
  [ -n "$TEXT" ] || die "нужно --text \"одна строка: сигнал → правило/решение\""
  mkdir -p "$(dirname "$lf")"
  if [ ! -f "$lf" ]; then
    printf '# Библиотека sdd-power — %s\n\nОбщее для проектов этого стека: одна строка на запись, источник в конце.\nЧитается сводкой brief. Бюджет — 40 строк на раздел.\n\n---\n\n## Ошибки, которые не повторяем\n\n## Проверенные решения\n' "$(basename "$(dirname "$lf")")" > "$lf"
  fi
  if grep -qF -- "- $TEXT —" "$lf"; then echo "Уже есть в библиотеке: $TEXT"; return; fi
  local line="- $TEXT — $(get_conf project || true), $(today)"
  S="$sec" L="$line" awkc '{ print } $0 == ENVIRON["S"] { print ENVIRON["L"] }' "$lf" > "$lf.tmp" && mv "$lf.tmp" "$lf"
  local n; n=$(S="$sec" awkc '$0 == ENVIRON["S"] { in_ = 1; next } /^## / { in_ = 0 } in_ && /^- / { n++ } END { print n + 0 }' "$lf")
  echo "Добавлено в $lf ($sec: $n)"
  [ "$n" -gt 40 ] && echo "ПРЕДУПРЕЖДЕНИЕ: в разделе $n записей при бюджете 40 — консолидируй."
  return 0
}

# ============================================================ setup
detect_stack() {
  if [ -n "$(find "$ROOT" -maxdepth 2 -name manage.py -not -path '*/node_modules/*' 2>/dev/null | head -1)" ]; then echo django
  elif grep -qs '"manifest_version"' "$ROOT/manifest.json" "$ROOT/src/manifest.json" "$ROOT/public/manifest.json"; then echo chrome-mv3
  elif [ -f "$ROOT/composer.json" ]; then echo php
  elif [ -f "$ROOT/package.json" ]; then echo node
  elif [ -f "$ROOT/pyproject.toml" ] || [ -f "$ROOT/requirements.txt" ]; then echo python
  fi
}
docs_candidates() {
  find "$ROOT" -maxdepth 3 -type f \( -iname '*.md' -o -iname '*.txt' \) \
    -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/.claude/*' -not -path '*/docs/sdd-power/*' \
    -not -iname 'CLAUDE.md' -not -iname 'AGENTS.md' -not -iname 'CHANGELOG*' -not -iname 'LICENSE*' 2>/dev/null \
    | sed "s|^$ROOT/||" | awk '{ p = ($0 ~ /^(docs|doc|documentation|spec|specs)\//) ? 0 : 1; print p "\t" $0 }' | sort | cut -f2 | head -15
}

PYTHON=""
find_python() { local c; for c in python3 python; do command -v "$c" >/dev/null 2>&1 && "$c" -c 'import json' >/dev/null 2>&1 && { PYTHON=$c; return 0; }; done; return 1; }

install_hooks() {
  local dst="$ROOT/.claude/sdd-power/scripts"
  mkdir -p "$dst/hooks"
  cp "$SCRIPT_DIR/sdd.sh" "$SCRIPT_DIR/common.awk" "$SCRIPT_DIR/validate.awk" "$SCRIPT_DIR/next.awk" "$SCRIPT_DIR/brief.awk" "$dst/"
  [ -f "$SCRIPT_DIR/sdd.py" ] && cp "$SCRIPT_DIR/sdd.py" "$dst/"
  cp "$SCRIPT_DIR/hooks/commit-guard.sh" "$dst/hooks/"
  echo "  скрипты скопированы в .claude/sdd-power/scripts (версионируются с проектом, хуки не зависят от места скилла)"
  local settings="$ROOT/.claude/settings.json"
  # упавшая сводка не должна выглядеть как проект без трекинга: строка-замена попадает в контекст вместо неё
  local c1='python "$CLAUDE_PROJECT_DIR/.claude/sdd-power/scripts/sdd.py" brief --hook --root "$CLAUDE_PROJECT_DIR" 2>/dev/null || bash "$CLAUDE_PROJECT_DIR/.claude/sdd-power/scripts/sdd.sh" brief --hook --root "$CLAUDE_PROJECT_DIR" || echo "sdd-power: сводка НЕ построена (код $?) — трекинг в проекте есть; запусти sdd.sh brief вручную до работы"'
  local c2='bash "$CLAUDE_PROJECT_DIR/.claude/sdd-power/scripts/hooks/commit-guard.sh"'
  if ! find_python; then
    echo "  Python не найден — впиши хуки в .claude/settings.json вручную:"
    printf '  SessionStart: %s\n  PostToolUse (matcher Bash): %s\n' "$c1" "$c2"
    return
  fi
  local pyset=$settings; command -v cygpath >/dev/null 2>&1 && pyset=$(cygpath -w "$settings")
  local noguard=""; is_git || { noguard=1; echo "  проект без git — хук на коммит не ставится, только сводка SessionStart"; }
  SETTINGS="$pyset" C1="$c1" C2="$c2" NOGUARD="$noguard" PYTHONIOENCODING=utf-8 "$PYTHON" - <<'PY'
import json, os, sys
p = os.environ["SETTINGS"]
try:
    data = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
except Exception as e:
    print("  ОШИБКА: .claude/settings.json не разобран (%s) — хуки не установлены" % e); sys.exit(0)
hooks = data.setdefault("hooks", {})
def ensure(event, matcher, cmd):
    lst = hooks.setdefault(event, [])
    for m in lst:
        for h in m.get("hooks", []):
            if "sdd-power" in h.get("command", ""):
                h.update({"type": "command", "command": cmd, "timeout": 30})
                return "обновлён"
    entry = {"hooks": [{"type": "command", "command": cmd, "timeout": 30}]}
    if matcher:
        entry = {"matcher": matcher, **entry}
    lst.append(entry)
    return "добавлен"
r1 = ensure("SessionStart", None, os.environ["C1"])
r2 = None if os.environ.get("NOGUARD") else ensure("PostToolUse", "Bash", os.environ["C2"])
os.makedirs(os.path.dirname(p), exist_ok=True)
with open(p, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2); f.write("\n")
print("  хук SessionStart (сводка brief): %s" % r1)
if r2:
    print("  хук PostToolUse/Bash (запись WORKLOG после коммита): %s" % r2)
PY
  set_conf hooks on
}

cmd_setup() {
  [ -d "$ASSETS" ] || die "setup запускается из скилла (нужны шаблоны assets/), а не из копии в проекте"
  local mode
  if [ -f "$PLAN" ]; then mode="продолжение (трекинг есть — обновление до текущей версии скилла)"
  elif find_legacy PLAN.md 2>/dev/null | grep -q '^ok'; then mode="миграция (трекинг старой версии вне docs/sdd-power)"
  else mode="новый проект"; fi
  echo "== sdd-power setup: $ROOT"
  echo "Режим: $mode"
  echo
  cmd_init
  echo
  local nm=${NAME:-$(get_conf project)}; set_conf project "${nm:-$(basename "$ROOT")}"
  local st=${STACK:-$(get_conf stack)}; st=${st:-$(detect_stack)}
  if [ -n "$st" ]; then set_conf stack "$st"; echo "  стек: $st (общая библиотека: $LIB_ROOT/$st/INDEX.md)"
  else echo "  стек не определён — задай: sdd.sh setup --stack <django|chrome-mv3|php|node|…>"; fi
  case "$CODE" in local|remote) set_conf code "$CODE" ;; "") ;; *) die "--code: local или remote" ;; esac
  [ "$(get_conf code)" = remote ] && echo "  код: на сервере — существование путей «Образец» в PATTERNS не проверяется"
  is_git || echo "  git: нет — теги этапов и проверка SHA отключены; связь с кодом — бэкапы и отчёты задач"
  case "$MODE" in docs|tickets) set_conf mode "$MODE" ;; "") ;; *) die "--mode: docs или tickets" ;; esac
  if [ "$(get_conf mode)" = tickets ]; then
    echo "  режим: по тикетам — тикет = этап PLAN с тикетом в заголовке, «Основание» = отчёт тикета; снимок общей доки необязателен"
  elif [ -z "$(get_conf mode)" ] && { find "$ROOT/reports" "$ROOT/docs/reports" -maxdepth 2 -type f 2>/dev/null || true; } | grep -qE '/[A-Z][A-Z0-9]*-[0-9]+[^/]*$'; then
    echo "  похоже на проект по тикетам (reports/<ТИКЕТ>-…): если работа идёт тикетами, а не по одному ТЗ — setup --mode tickets"
  fi
  if [ -z "$(get_conf strict_since)" ]; then
    set_conf strict_since "$(today)"
    echo "  strict_since: $(today) — новые проверки WORKLOG действуют для записей с этой даты, старые не трогаются"
  fi
  echo
  if [ -n "$DOCS_ARG" ]; then cmd_snapshot
  elif [ ! -s "$LOCK" ]; then
    echo "Снимок документации не зафиксирован. Кандидаты (выбери источник требований):"
    docs_candidates | sed 's/^/  /'
    echo "→ sdd.sh snapshot --docs \"<файлы>\" (или setup --docs …)"
  else docs_drift; fi
  # хуки уже стоят — копии скриптов в проекте обновляются до версии скилла, иначе хук работает по старой логике
  if [ "$HOOKS" = 1 ] || [ "$(get_conf hooks)" = on ]; then echo; echo "Хуки:"; install_hooks
  else echo; echo "Хуки не установлены. Предложи пользователю: setup --hooks — сводка сама приходит в начале сессии, коммит без записи WORKLOG не проходит молча."; fi
  echo
  STACK=$st cmd_brief
}

cmd_help() { sed -n '2,/^$/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

case "$CMD" in
  setup) cmd_setup ;;
  init) cmd_init; echo; echo "Дальше: sdd.sh setup (стек, снимок доки, хуки) или заполни PLAN.md по документации." ;;
  brief) cmd_brief ;;
  check) cmd_check ;;
  next) cmd_next ;;
  validate) cmd_validate ;;
  snapshot) cmd_snapshot ;;
  stage) cmd_stage ;;
  archive-tasks) cmd_archive ;;
  promote) cmd_promote ;;
  library) cmd_library ;;
  log|close|compact)
    find_python || die "команда $CMD требует Python 3 (scripts/sdd.py)"
    exec "$PYTHON" "$SCRIPT_DIR/sdd.py" "$CMD" "${ORIG_ARGS[@]}"
    ;;
  help|--help|-h) cmd_help ;;
  *) echo "неизвестная команда: $CMD"; cmd_help; exit 2 ;;
esac
exit 0
