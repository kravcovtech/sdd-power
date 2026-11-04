#!/usr/bin/env bash
# Регрессионные тесты sdd-power. Запуск из любого места:
#   bash tests/run.sh                  — синтетические проекты во временной папке
#   bash tests/run.sh --real DIR ...   — плюс прогон validate на КОПИЯХ реальных проектов
# Реальные проекты не меняются: копируется только docs/sdd-power.
set -uo pipefail

HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
SKILL=$(dirname -- "$HERE")
SH="$SKILL/scripts/sdd.sh"
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export SDD_LIBRARY="$T/library"
export HOME="$T/home"; mkdir -p "$HOME"

PASS=0; FAIL=0
ok()    { PASS=$((PASS+1)); }
fail()  { FAIL=$((FAIL+1)); printf 'FAIL: %s\n' "$1"; [ -n "${2:-}" ] && printf '%s\n' "$2" | sed 's/^/      /' | head -20; }
has()   { if printf '%s' "$2" | grep -qF -- "$3"; then ok; else fail "$1 — нет «$3»" "$2"; fi; }
hasnt() { if printf '%s' "$2" | grep -qF -- "$3"; then fail "$1 — лишнее «$3»" "$2"; else ok; fi; }
yes_()  { if eval "$2"; then ok; else fail "$1"; fi; }

newproj() { # $1 = имя; создаёт git-проект с развёрнутым трекингом, печатает путь
  local p="$T/$1"
  mkdir -p "$p"
  git -C "$p" init -q && git -C "$p" config core.autocrlf false && git -C "$p" config user.email t@t && git -C "$p" config user.name t
  bash "$SH" init --root "$p" --name X >/dev/null
  printf '%s' "$p"
}
plan() { cat > "$1/docs/sdd-power/PLAN.md"; }
timeline() { cat > "$1/docs/sdd-power/TIMELINE.md"; }
worklog() { cat > "$1/docs/sdd-power/WORKLOG.md"; }

# ------------------------------------------------------------------ init / setup
P="$T/t1"; mkdir -p "$P/docs"
echo "# Продуктовый план компании" > "$P/docs/PLAN.md"
echo "# Наш таймлайн релизов" > "$P/TIMELINE.md"
printf '# WORKLOG — Старый\n\n## [2026-01-01 10:00] — запись\n' > "$P/WORKLOG.md"
out=$(bash "$SH" init --root "$P" --name 'R&D / Проект' 2>&1)
yes_ "T1 чужой docs/PLAN.md не перемещён"  '[ -f "$P/docs/PLAN.md" ]'
yes_ "T1 чужой TIMELINE.md не перемещён"   '[ -f "$P/TIMELINE.md" ]'
has  "T1 о чужом файле сообщено" "$out" "не похож на трекинг"
yes_ "T1 старый WORKLOG по сигнатуре подобран" '[ ! -f "$P/WORKLOG.md" ] && grep -q "Старый" "$P/docs/sdd-power/WORKLOG.md"'
has  "T1 имя с & и / подставлено дословно" "$(head -1 "$P/docs/sdd-power/PLAN.md")" "R&D / Проект"
yes_ "T1 создан PATTERNS.md" '[ -f "$P/docs/sdd-power/PATTERNS.md" ]'

# ------------------------------------------------------------------ snapshot
P=$(newproj t2); echo spec > "$P/spec.md"
bash "$SH" snapshot --root "$P" --docs "spec.md" >/dev/null
bash "$SH" snapshot --root "$P" --docs "nope.md" >/dev/null 2>&1; rc=$?
yes_ "T2 snapshot с неверным путём — ненулевой код" '[ $rc -ne 0 ]'
echo changed > "$P/spec.md"
out=$(bash "$SH" check --root "$P")
has  "T2 снимок не стёрт, дрейф виден" "$out" "ИЗМЕНИЛАСЬ"
bash "$SH" setup --root "$P" --stack django >/dev/null
bash "$SH" snapshot --root "$P" --docs "spec.md" >/dev/null
has  "T2 snapshot сохраняет прочие ключи config.yml" "$(cat "$P/docs/sdd-power/config.yml")" "stack: django"
P=$(newproj t2b); echo spec > "$P/spec.md"
printf 'project: Old\nsnapshot: 2026-08-03\nrigor: full\n' > "$P/docs/sdd-power/config.yml"
sed -i 's/снимок от <дата\/версия>/снимок от 2026-08-01/' "$P/docs/sdd-power/PLAN.md"
has  "T2b конфиг старого формата: расхождение даты снимка видно" "$(bash "$SH" validate --root "$P")" "(2026-08-01) не совпадает с config.yml (2026-08-03)"
bash "$SH" snapshot --root "$P" --docs spec.md >/dev/null
c=$(cat "$P/docs/sdd-power/config.yml")
has   "T2b snapshot обновил «snapshot:» старого формата" "$c" "snapshot: $(date +%Y-%m-%d)"
hasnt "T2b snapshot не плодит второй ключ" "$c" "snapshot_date"

# ------------------------------------------------------------------ validate: фикстура
P=$(newproj t3)
plan "$P" <<'EOF'
# PLAN — X

Источник требований: `spec.md` — снимок от <дата>

## Этап 0.7. Дизайн
**DoD этапа:** мокапы утверждены

- [x] **0.7.1 Мокапы** — Основание: §1. Проверка: показ пользователю.

## Этап 1. Закрыт вручную — закрыт

<!-- Состав этапа перенесён в stages/1-a.md -->

## Этап 2. Текущий
**DoD этапа:** `make test` зелёный

- [!] **2.1 Заблокированная**
  - Основание: §1
  - Проверка: тест
- [ ] **2.2 Открытая**
  - Основание: §2
  - Проверка: тест
- [x] **2.3 Инлайн** — делает X. Основание: §5.5. Проверка: pytest.
- [x] **2.4 Без работы в WORKLOG**
  - Основание: §2.4
  - Проверка: тест
- [x] **2.6 Без проверки**
  - Основание: §3

## Этап 3. Будущий
**DoD этапа:** <...>

- [ ] **3.1 <задача>**
  - Основание: ...
  - Проверка: ...

## Этап 4. По запросу пользователя

Основание: запрос пользователя от 2026-10-01

- [ ] **4.1 Вёрстка**
  - Проверка: скриншоты
EOF
timeline "$P" <<'EOF'
| Этап | Статус | Начат | Завершён | Саммари | Комментарий |
|---|---|---|---|---|---|
| 0.7. Дизайн | завершён | | | | |
| 1. Закрыт | завершён | | | | |
| 2. Текущий | в работе | | | | |
| 3. Будущий | не начат | | | | |
| 4. По запросу | не начат | | | | |
| 9. Призрак | в работе | | | | |
EOF
worklog "$P" <<'EOF'
# WORKLOG — X

## [2026-10-02 10:00] — 2.3 Инлайн-задача
- **Что сделано:** требование §2.4 доки; версия 1.95.0
- **Коммит:** `abc1234`

## [2025-01-01 10:00] — старая запись без SHA
- **Что сделано:** что-то
- **Коммит:** потом
EOF
touch "$P/docs/sdd-power/stages/1-a.md" "$P/docs/sdd-power/stages/0.7-design.md"
printf 'strict_since: 2026-01-01\n' >> "$P/docs/sdd-power/config.yml"
out=$(bash "$SH" validate --root "$P")
hasnt "T3 закрытый вручную этап без ложной ошибки DoD" "$out" "этап 1 без DoD"
hasnt "T3 инлайн «Основание» принят"  "$out" "«Инлайн"
hasnt "T3 этап-уровневое «Основание» принято" "$out" "«Вёрстка» (PLAN.md:47): нет строки «Основание»"
has   "T3 настоящая нехватка «Проверки» поймана" "$out" "«Без проверки»"
has   "T3 §2.4 не засчитан как работа по задаче 2.4" "$out" "задача 2.4 закрыта [x]"
hasnt "T3 задача 2.3 найдена в WORKLOG" "$out" "задача 2.3 закрыта"
has   "T3 этап из TIMELINE без PLAN пойман" "$out" "этап 9 есть в TIMELINE.md, но нет в PLAN.md"
hasnt "T3 будущий этап-заглушка не отключает проверки" "$out" "остался шаблоном"
has   "T3 дробный этап 0.7 разобран" "$out" "ВЕРДИКТ"
hasnt "T3 дробный этап 0.7 не слит с этапом 0" "$out" "этап 0 "
hasnt "T3 старая запись WORKLOG до strict_since не проверяется" "$out" "старая запись"
bash "$SH" validate --root "$P" --strict >/dev/null; rc=$?
yes_ "T3 --strict даёт код 1 при ошибках" '[ $rc -eq 1 ]'

# SHA в новых записях
worklog "$P" <<'EOF'
# WORKLOG — X

## [2026-10-03 10:00] — 2.2 без SHA
- **Что сделано:** x
- **Коммит:** потом

## [2026-10-02 10:00] — 2.3 Инлайн-задача
- **Коммит:** записывается с кодом
EOF
out=$(bash "$SH" validate --root "$P")
has   "T4 новая запись без SHA — предупреждение" "$out" "2.2 без SHA"
hasnt "T4 «записывается с кодом» принято" "$out" "2.3 Инлайн-задача» — нет SHA"

# работа вне плана по заголовку записи
worklog "$P" <<'EOF'
# WORKLOG — X

## [2026-10-03 10:00] — 14.2 Спрайт иконок
- **Коммит:** `abc1234`
EOF
out=$(bash "$SH" validate --root "$P")
has   "T5 номер из WORKLOG, которого нет в PLAN, пойман" "$out" "14.2"

# ------------------------------------------------------------------ next
out=$(bash "$SH" next --root "$P")
has   "T6 next выбирает этап «в работе»" "$out" "Этап 2."
has   "T6 next предлагает открытую, а не заблокированную задачу" "$out" "2.2 Открытая"
hasnt "T6 next не предлагает [!]" "$(printf '%s' "$out" | grep -A1 'Следующая задача')" "2.1"

# ------------------------------------------------------------------ archive-tasks
bash "$SH" stage 2 cur --root "$P" >/dev/null
out=$(bash "$SH" archive-tasks 2 --root "$P" 2>&1); rc=$?
has  "T7 archive отказывает при открытых задачах" "$out" "незакрытых задач"
yes_ "T7 PLAN не тронут при отказе" 'grep -q "2.2 Открытая" "$P/docs/sdd-power/PLAN.md"'
WINROOT=$P; command -v cygpath >/dev/null 2>&1 && WINROOT=$(cygpath -w "$P")
out=$(bash "$SH" archive-tasks 2 --force --root "$WINROOT" 2>&1); rc=$?
yes_ "T7 archive --force отрабатывает (в т.ч. путь с обратными слэшами)" '[ $rc -eq 0 ]'
has  "T7 состав перенесён в саммари" "$(cat "$P"/docs/sdd-power/stages/2-cur.md)" "2.2 Открытая"
has  "T7 маркер ссылается относительно PLAN" "$(cat "$P/docs/sdd-power/PLAN.md")" "<!-- закрыт: см. stages/2-cur.md"
yes_ "T7 резервная копия не в корне трекинга" '[ ! -f "$P/docs/sdd-power/PLAN.md.bak" ]'
out=$(bash "$SH" validate --root "$P")
hasnt "T7 после архивации проверки содержания работают" "$out" "остался шаблоном"

# ------------------------------------------------------------------ LESSONS / PATTERNS
P=$(newproj t8)
{ echo "# LESSONS — X"; echo; echo "---"; echo
  for i in $(seq 1 21); do echo "- **Правило:** правило номер $i"; echo "  **Причина:** WORKLOG 2026-10-0$((i%9+1))"; done
  echo "- **Правило:** правило без основания"; } > "$P/docs/sdd-power/LESSONS.md"
cat > "$P/docs/sdd-power/PATTERNS.md" <<'EOF'
# PATTERNS — X

---

- **Сигнал:** импорт CSV из 1С → **Решение:** chardet не использовать, cp1251 явно · **Образец:** `import/csv.py:12` · **Проверено:** test_import
- **Сигнал:** что-то → **Решение:** без образца
EOF
out=$(bash "$SH" validate --root "$P")
has  "T8 LESSONS: правил больше 20" "$out" "правил 22"
has  "T8 LESSONS: правило без причины" "$out" "правило без основания"
has  "T8 PATTERNS: решение без образца/проверки" "$out" "без образца"
hasnt "T8 PATTERNS: полная запись принята" "$out" "импорт CSV"
big=$(head -c 30000 /dev/zero | tr '\0' 'x')
printf -- '- **Правило:** длинное %s\n  **Причина:** WORKLOG\n' "$big" >> "$P/docs/sdd-power/LESSONS.md"
out=$(bash "$SH" validate --root "$P")
has  "T8 LESSONS: бюджет по объёму" "$out" "КБ при бюджете"

# ------------------------------------------------------------------ setup / brief / library
P="$T/t9"; mkdir -p "$P/docs"; git -C "$P" init -q
echo "# ТЗ" > "$P/docs/spec.md"; touch "$P/manage.py"
out=$(bash "$SH" setup --root "$P" --name Boost 2>&1)
has  "T9 setup: режим нового проекта" "$out" "новый проект"
has  "T9 setup: стек определён" "$out" "django"
has  "T9 setup: предложены кандидаты доки" "$out" "docs/spec.md"
has  "T9 setup: в конце сводка brief" "$out" "Текущий этап"
yes_ "T9 setup: strict_since записан" 'grep -q "^strict_since:" "$P/docs/sdd-power/config.yml"'
out=$(bash "$SH" setup --root "$P" --docs "docs/spec.md" 2>&1)
has  "T9 повторный setup: режим продолжения" "$out" "продолжение"
has  "T9 повторный setup: снимок сделан" "$out" "зафиксирован: docs/spec.md"
bash "$SH" promote --root "$P" --kind lesson --text "Кодировку CSV задавать явно" >/dev/null
bash "$SH" promote --root "$P" --kind lesson --text "Кодировку CSV задавать явно" >/dev/null
bash "$SH" promote --root "$P" --kind pattern --text "Гейт трат — в схеме БД" >/dev/null
lib="$SDD_LIBRARY/django/INDEX.md"
yes_ "T10 promote: дубль не добавлен" '[ "$(grep -c "Кодировку CSV" "$lib")" -eq 1 ]'
out=$(bash "$SH" brief --root "$P")
has  "T10 brief показывает библиотеку стека" "$out" "Гейт трат — в схеме БД"
has  "T10 brief показывает объём" "$out" "brief:"

P="$T/t9m"; mkdir -p "$P"; git -C "$P" init -q
printf '# PLAN — Старый\n\n## Этап 1. Каркас\n' > "$P/PLAN.md"
printf '# Мой CLAUDE\n\n<!-- sdd-power -->\nстарый текст якоря\n<!-- /sdd-power -->\n\nхвост пользователя\n' > "$P/CLAUDE.md"
out=$(bash "$SH" setup --root "$P" 2>&1)
has  "T9m setup: режим миграции" "$out" "миграция"
yes_ "T9m setup: старый PLAN перенесён" '[ ! -f "$P/PLAN.md" ] && grep -q "Старый" "$P/docs/sdd-power/PLAN.md"'
yes_ "T9m якорь несёт правило совместной работы с superpowers" 'grep -q "superpowers:writing-plans" "$P/CLAUDE.md" && grep -q "повторно не вызывай" "$P/CLAUDE.md"'
yes_ "T9m якорь обновлён, текст пользователя цел" 'grep -q "brief" "$P/CLAUDE.md" && ! grep -q "старый текст якоря" "$P/CLAUDE.md" && grep -q "хвост пользователя" "$P/CLAUDE.md" && grep -q "Мой CLAUDE" "$P/CLAUDE.md"'

# ------------------------------------------------------------------ hooks
P=$(newproj t11)
mkdir -p "$P/.claude"; echo '{"permissions":{"allow":["Bash(ls)"]}}' > "$P/.claude/settings.json"
bash "$SH" setup --root "$P" --hooks >/dev/null 2>&1
bash "$SH" setup --root "$P" --hooks >/dev/null 2>&1
s=$(cat "$P/.claude/settings.json")
has  "T11 hooks: прочие настройки сохранены" "$s" "Bash(ls)"
yes_ "T11 hooks: SessionStart добавлен один раз" '[ "$(grep -c "brief --hook" "$P/.claude/settings.json")" -eq 1 ]'
yes_ "T11 hooks: commit-guard добавлен один раз" '[ "$(grep -c "commit-guard" "$P/.claude/settings.json")" -eq 1 ]'
yes_ "T11 hooks: скрипты скопированы в проект" '[ -f "$P/.claude/sdd-power/scripts/sdd.sh" ] && [ -f "$P/.claude/sdd-power/scripts/validate.awk" ] && [ -f "$P/.claude/sdd-power/scripts/common.awk" ]'
out=$(cd "$P" && bash .claude/sdd-power/scripts/sdd.sh brief --hook)
has  "T11 brief из копии в проекте работает" "$out" "Текущий этап"

G="$P/.claude/sdd-power/scripts/hooks/commit-guard.sh"
J='{"tool_name":"Bash","tool_input":{"command":"git commit -m x"}}'
echo a > "$P/a.txt"; git -C "$P" add a.txt; git -C "$P" commit -qm "code only"
out=$(printf '%s' "$J" | CLAUDE_PROJECT_DIR="$P" bash "$G")
has  "T12 guard: коммит без WORKLOG — блок" "$out" '"decision"'
sha=$(git -C "$P" rev-parse --short HEAD)
printf '\n## [2026-10-20 10:00] — x\n- **Коммит:** `%s`\n' "$sha" >> "$P/docs/sdd-power/WORKLOG.md"
out=$(printf '%s' "$J" | CLAUDE_PROJECT_DIR="$P" bash "$G")
yes_ "T12 guard: SHA вписан в WORKLOG — тишина" '[ -z "$out" ]'
echo b > "$P/b.txt"; git -C "$P" add -A; git -C "$P" commit -qm "code + worklog"
out=$(printf '%s' "$J" | CLAUDE_PROJECT_DIR="$P" bash "$G")
yes_ "T12 guard: коммит с WORKLOG — тишина" '[ -z "$out" ]'
echo c > "$P/c.txt"; git -C "$P" add c.txt; git -C "$P" commit -qm "chore [skip-sdd]"
out=$(printf '%s' "$J" | CLAUDE_PROJECT_DIR="$P" bash "$G")
yes_ "T12 guard: [skip-sdd] — тишина" '[ -z "$out" ]'
out=$(printf '%s' '{"tool_name":"Bash","tool_input":{"command":"ls -la"}}' | CLAUDE_PROJECT_DIR="$P" bash "$G")
yes_ "T12 guard: не коммит — тишина" '[ -z "$out" ]'

# ------------------------------------------------------------------ 1. трекинг в git worktree
M="$T/t14"; mkdir -p "$M"; git -C "$M" init -q -b master
git -C "$M" config core.autocrlf false; git -C "$M" config user.email t@t; git -C "$M" config user.name t
echo x > "$M/x.txt"; git -C "$M" add x.txt; git -C "$M" commit -qm init
git -C "$M" worktree add -q "$T/t14wt" -b feat 2>/dev/null
bash "$SH" init --root "$T/t14wt" >/dev/null
has   "T14 worktree: трекинга нет в основной ветке — предупреждение" "$(bash "$SH" brief --root "$T/t14wt")" "живёт только в worktree (ветка feat)"
git -C "$T/t14wt" add -A; git -C "$T/t14wt" commit -qm tracking; git -C "$M" merge -q feat
echo y >> "$T/t14wt/docs/sdd-power/WORKLOG.md"; git -C "$T/t14wt" commit -qam worklog
has   "T14 worktree: ветка опережает master" "$(bash "$SH" brief --root "$T/t14wt")" "опережает master на 1"
hasnt "T14 основная рабочая копия: без предупреждения" "$(bash "$SH" brief --root "$M")" "worktree"

# ------------------------------------------------------------------ 2. будущие этапы — одна строка
P=$(newproj t15)
plan "$P" <<'EOF'
# PLAN — X

## Этап 1. Текущий
**DoD этапа:** тесты

- [ ] **1.1 Задача**
  - Основание: §1
  - Проверка: тест

## Этап 2. Будущий
**DoD этапа:** потом

- [ ] **2.1 Первая** — Основание: §2
- [ ] **2.2 Вторая** — Основание: §2
- [ ] **2.3 Третья**
EOF
timeline "$P" <<'EOF'
| Этап | Статус | Начат | Завершён | Саммари | Комментарий |
|---|---|---|---|---|---|
| 1. Текущий | в работе | | | | |
| 2. Будущий | не начат | | | | |
EOF
out=$(bash "$SH" validate --root "$P")
has   "T15 будущий этап свёрнут в одну строку" "$out" "этап 2 (не начат): у 3 задач нет «Проверка», у 1 нет «Основание»"
hasnt "T15 без построчных предупреждений" "$out" "«Первая»"

# ------------------------------------------------------------------ 3. проект без git
P="$T/t16"; mkdir -p "$P"; bash "$SH" init --root "$P" >/dev/null
plan "$P" <<'EOF'
# PLAN — X

## Этап 1. Единственный
**DoD этапа:** готово

- [x] **1.1 Сделано**
  - Основание: §1
  - Проверка: прогон
EOF
timeline "$P" <<'EOF'
| Этап | Статус | Начат | Завершён | Саммари | Комментарий |
|---|---|---|---|---|---|
| 1. Единственный | в работе | | | | |
EOF
printf '# WORKLOG — X\n\n## [2099-01-01 10:00] — 1.1 Сделано\n- **Что сделано:** x\n' > "$P/docs/sdd-power/WORKLOG.md"
printf 'strict_since: 2026-01-01\n' >> "$P/docs/sdd-power/config.yml"
hasnt "T16 без git: SHA не требуется" "$(bash "$SH" validate --root "$P")" "нет SHA"
hasnt "T16 без git: в ритуале закрытия нет тега" "$(bash "$SH" next --root "$P")" "тег stage"
bash "$SH" stage 1 one --root "$P" >/dev/null
s=$(cat "$P/docs/sdd-power/stages/1-one.md")
has   "T16 без git: саммари без тега" "$s" "нет (проект без git)"
hasnt "T16 без git: в саммари нет stage/1" "$s" "stage/1"
has   "T16 без git: подсказка archive без тега" "$(bash "$SH" archive-tasks 1 --root "$P")" "тег не ставится"
has   "T16 без git: маркер закрытия без тега" "$(cat "$P/docs/sdd-power/PLAN.md")" "без git — тега нет"
has   "T16 без git: хук на коммит не ставится" "$(bash "$SH" setup --root "$P" --hooks 2>&1)" "хук на коммит не ставится"
yes_  "T16 без git: в settings.json нет commit-guard" '! grep -q commit-guard "$P/.claude/settings.json"'

# ------------------------------------------------------------------ 4. «Образец» в PATTERNS
P=$(newproj t17); mkdir -p "$P/src"; echo ok > "$P/src/real.py"
cat > "$P/docs/sdd-power/PATTERNS.md" <<'EOF'
# PATTERNS — X

---

- **Сигнал:** a → **Решение:** b · **Образец:** `src/real.py:3` · **Проверено:** тест
- **Сигнал:** c → **Решение:** d · **Образец:** scratchpad `mp/edit.py` · **Проверено:** прогон
- **Сигнал:** e → **Решение:** f · **Образец:** `src/missing.py` · **Проверено:** тест
- **Сигнал:** g → **Решение:** h · **Образец:** `deadbee` · **Проверено:** тест
EOF
out=$(bash "$SH" validate --root "$P")
hasnt "T17 существующий образец принят" "$out" "PATTERNS.md:5"
has   "T17 образец в scratchpad пойман" "$out" "PATTERNS.md:6 — образец во временной папке"
has   "T17 несуществующий путь пойман" "$out" 'образец `src/missing.py` не найден'
has   "T17 несуществующий коммит пойман" "$out" "коммит-образец deadbee не найден"
bash "$SH" setup --root "$P" --code remote >/dev/null 2>&1
out=$(bash "$SH" validate --root "$P")
hasnt "T17 code: remote — пути не проверяются" "$out" "src/missing.py"
has   "T17 code: remote — scratchpad ловится всё равно" "$out" "временной папке"

# ------------------------------------------------------------------ 5. снимок файла вне проекта, с пробелами
P=$(newproj t18); X="$T/ext dir"; mkdir -p "$X"; echo v1 > "$X/ТЗ v3 (полное).docx"; echo a > "$P/a.md"; echo b > "$P/b.md"
out=$(bash "$SH" snapshot --root "$P" --docs "$X/ТЗ v3 (полное).docx" --docs "a.md b.md")
has  "T18 файл вне проекта с пробелами зафиксирован" "$out" "ТЗ v3 (полное).docx"
has  "T18 старая форма «a.md b.md» работает" "$out" "зафиксирован: b.md"
yes_ "T18 в снимке 3 файла" '[ "$(grep -c . "$P/docs/sdd-power/docs.lock")" -eq 3 ]'
echo v2 > "$X/ТЗ v3 (полное).docx"
has  "T18 изменение внешнего файла поймано" "$(bash "$SH" check --root "$P")" "ИЗМЕНИЛАСЬ с момента снимка: $X/ТЗ v3"
if command -v cygpath >/dev/null 2>&1; then
  has "T18 путь вида C:\\… принят" "$(bash "$SH" snapshot --root "$P" --docs "$(cygpath -w "$X/ТЗ v3 (полное).docx")")" "Снимок: 1"
fi

# ------------------------------------------------------------------ 7. регрессии из реальных проектов (2026-11)
# работа вне плана без номера задачи: тикет, номер, «этап N», название этапа связывают; новое — нет
P=$(newproj t20)
plan "$P" <<'EOF'
# PLAN — X

Последнее обновление: 2026-10-23 10:00

## Этап 1. Категории каталога для витрины США (DP-001)
**DoD этапа:** категории на сайте
Основание: запрос пользователя от 2026-10-20

- [x] **1.1 Категории** — Проверка: открыть раздел.
- [ ] **1.2 Тексты** — Проверка: прочитать.

## Этап 2. Поиск
**DoD этапа:** поиск работает
Основание: §2

- [ ] **2.1 Поиск** — Проверка: запрос.
EOF
timeline "$P" <<'EOF'
| Этап | Статус | Начат | Завершён | Саммари | Комментарий |
|---|---|---|---|---|---|
| 1. Категории | в работе | — | — | — | |
| 2. Поиск | не начат | — | — | — | |

**Обновлено:** 2026-10-23
EOF
worklog "$P" <<'EOF'
# WORKLOG — X

---

## [2026-10-25 10:00] — DP-009 новая форма заявки
- **Коммит:** записывается с кодом

## [2026-10-23 10:00] — решения пользователя по этапу 1
- **Коммит:** записывается с кодом

## [2026-10-22 10:00] — правка по DP-001
- **Коммит:** записывается с кодом

## [2026-10-21 10:00] — Категории каталога для витрины США: черновик
- **Коммит:** записывается с кодом

## [2026-10-20 09:00] — вольный заголовок
- **Коммит:** записывается с кодом
EOF
out=$(bash "$SH" validate --root "$P")
has   "T20 запись с тикетом вне плана поймана" "$out" "DP-009 новая форма заявки» не связана"
hasnt "T20 тикет из заголовка этапа связывает" "$out" "правка по DP-001» не связана"
hasnt "T20 «по этапу 1» связывает" "$out" "по этапу 1» не связана"
hasnt "T20 название этапа связывает" "$out" "черновик» не связана"
hasnt "T20 старая запись внутри плана не шумит" "$out" "вольный заголовок"
has   "T20 PLAN устарел относительно WORKLOG" "$out" "«Последнее обновление» 2026-10-23, а в WORKLOG есть запись от 2026-10-25"
has   "T20 TIMELINE устарел относительно WORKLOG" "$out" "TIMELINE.md обновлён 2026-10-23"
out=$(bash "$SH" next --root "$P")
has   "T20 next: этап свежей записи по плану" "$out" "## Этап 1. Категории"

# этап свежей работы выбирается раньше первого «в работе»; порядок записей; этапы с [x] не закрыты
P=$(newproj t21)
plan "$P" <<'EOF'
# PLAN — X

## Этап 1. Старый
**DoD этапа:** a
Основание: §1

- [x] **1.1 Готово** — Проверка: a.

## Этап 2. Висит
**DoD этапа:** b
Основание: §2

- [~] **2.1 Ждёт** — Проверка: b.

## Этап 3. Свежий
**DoD этапа:** c
Основание: §3

- [ ] **3.1 Делаем** — Проверка: c.

## Этап 4. Ещё
**DoD этапа:** d
Основание: §4

- [ ] **4.1 Ещё** — Проверка: d.
EOF
timeline "$P" <<'EOF'
| Этап | Статус | Начат | Завершён | Саммари | Комментарий |
|---|---|---|---|---|---|
| 1. Старый | в работе | — | — | — | |
| 2. Висит | в работе | — | — | — | |
| 3. Свежий | в работе | — | — | — | |
| 4. Ещё | в работе | — | — | — | |
EOF
worklog "$P" <<'EOF'
# WORKLOG — X

---

## [2026-10-20 10:00] — 1.1 готово
- **Коммит:** записывается с кодом

## [2026-10-25 10:00] — 3.1 начато
- **Коммит:** записывается с кодом

## [2026-10-22 10:00] — 2.1 начато
- **Коммит:** записывается с кодом
EOF
out=$(bash "$SH" next --root "$P")
has   "T21 next: этап самой свежей записи, а не первый «в работе»" "$out" "## Этап 3. Свежий"
has   "T21 next: прочие этапы в работе перечислены" "$out" "Также в работе: этапы 2, 4"
has   "T21 next: готовый к закрытию этап назван" "$out" "Все задачи [x], а этап не закрыт: 1"
out=$(bash "$SH" validate --root "$P")
has   "T21 все задачи [x], а этап не закрыт" "$out" "этап 1: все задачи [x] (1), а этап не закрыт"
has   "T21 больше трёх этапов в работе" "$out" "этапов «в работе» в TIMELINE.md: 4"
has   "T21 порядок «новые сверху» нарушен" "$out" "более новая запись стоит ниже более старой"
has   "T21 нет «Обновлено» в TIMELINE" "$out" "нет строки «**Обновлено:** <дата>»"
out=$(bash "$SH" brief --root "$P")
has   "T21 brief: свежая запись первой, по дате" "$(printf '%s\n' "$out" | grep -A1 '^## Последние записи' | tail -1)" "3.1 начато"

# все этапы закрыты: не «план не заполнен» и не «закрой этап 12»
P=$(newproj t22)
plan "$P" <<'EOF'
# PLAN — X

## Этап 1. Разведка — закрыт
<!-- закрыт: см. stages/1-recon.md, тег stage/1 -->
EOF
timeline "$P" <<'EOF'
| Этап | Статус | Начат | Завершён | Саммари | Комментарий |
|---|---|---|---|---|---|
| 1. Разведка | завершён | — | — | [stages/1-recon.md](stages/1-recon.md) | |
EOF
echo "# Этап 1" > "$P/docs/sdd-power/stages/1-recon.md"
out=$(bash "$SH" validate --root "$P")
hasnt "T22 все этапы закрыты — не «план не заполнен»" "$out" "нет ни одной задачи"
out=$(bash "$SH" next --root "$P")
has   "T22 next: все этапы закрыты" "$out" "Все этапы PLAN.md (1) закрыты"
hasnt "T22 next: не предлагает закрыть закрытый этап" "$out" "закрытие этапа по references"

# brief: образец формата, пример в комментарии и заглушки баз знаний — не содержимое
P=$(newproj t23)
out=$(bash "$SH" brief --root "$P")
hasnt "T23 brief: образец формата WORKLOG не запись" "$out" "ГГГГ-ММ-ДД"
hasnt "T23 brief: пример из комментария не запись" "$out" "Экспорт отчётов в CSV"
has   "T23 brief: пустые LESSONS — одной строкой" "$out" "LESSONS — ошибки, которые не повторяем: пока пусто"
hasnt "T23 brief: заглушка правила не выводится" "$out" "<что делать или чего не делать>"
has   "T23 brief: хуки не стоят — напоминание" "$out" "Хуки не установлены"
cat > "$P/docs/sdd-power/WORKLOG.md" <<'EOF'
# WORKLOG — X

---

## [ГГГГ-ММ-ДД ЧЧ:ММ] — <краткий заголовок шага>

- **Коммит:** `<короткий SHA>`

## [2026-10-27 11:35] — TASK-005: правки
- **Коммит:** не коммитилось: нет git
EOF
out=$(bash "$SH" brief --root "$P")
hasnt "T23 brief: заглушка старого шаблона не запись" "$out" "ГГГГ"
has   "T23 brief: настоящая запись видна" "$out" "TASK-005: правки"
has   "T23 validate: работа без плана при шаблонном PLAN" "$(bash "$SH" validate --root "$P")" "TASK-005: правки» не связана"
has   "T23 шаблон PLAN: раздел «Наблюдения»" "$(cat "$P/docs/sdd-power/PLAN.md")" "## Наблюдения"
has   "T23 шаблон TIMELINE: строка «Обновлено»" "$(cat "$P/docs/sdd-power/TIMELINE.md")" "**Обновлено:**"

# «Наблюдения»: наступивший срок помечен
cat >> "$P/docs/sdd-power/PLAN.md" <<'EOF'
EOF
awk '{ print } /^\| # \| Что проверить/ { getline; print; print "| 2 | Позиции новых разделов | 12.7 | 2020-01-10 | ждёт срока |"; print "| 3 | Раскатка описаний | 11.7 | 2099-12-01 | ждёт срока |" }' "$P/docs/sdd-power/PLAN.md" > "$P/x" && mv "$P/x" "$P/docs/sdd-power/PLAN.md"
out=$(bash "$SH" brief --root "$P")
has   "T24 наблюдение со сроком в прошлом" "$out" "Наблюдение — СРОК НАСТУПИЛ: 2 · Позиции новых разделов"
has   "T24 наблюдение со сроком впереди" "$out" "Наблюдение: 3 · Раскатка описаний"

# «не коммитилось», а коммит после записи был; хук на коммит не молчит, если коммит включает WORKLOG
P=$(newproj t25)
worklog "$P" <<'EOF'
# WORKLOG — X

---

## [2020-01-01 10:00] — 1.1 старая работа
- **Коммит:** не коммитилось (коммит не запрошен)

## [2020-01-02 10:00] — 1.2 вне git
- **Коммит:** не коммитилось: данные на сервере
EOF
git -C "$P" add -A >/dev/null && git -C "$P" commit -qm "первый [skip-sdd]"
out=$(bash "$SH" validate --root "$P")
has   "T25 «не коммитилось» до коммита поймано" "$out" "с «не коммитилось», после которых был коммит"
has   "T25 в списке старая запись" "$out" "1.1 старая работа"
hasnt "T25 «не коммитилось: <почему>» не шумит" "$out" "1.2 вне git"
G="$SKILL/scripts/hooks/commit-guard.sh"
awk 'NR == 3 { print "## [2099-01-01 10:00] — 1.3 новая работа"; print "- **Коммит:** не коммитилось (коммит не запрошен)"; print "" } { print }' "$P/docs/sdd-power/WORKLOG.md" > "$P/x" && mv "$P/x" "$P/docs/sdd-power/WORKLOG.md"
echo code > "$P/code.txt"; git -C "$P" add -A >/dev/null && git -C "$P" commit -qm "код и журнал"
out=$(printf '{"tool_input":{"command":"git commit -m x"}}' | CLAUDE_PROJECT_DIR="$P" bash "$G")
has   "T25 хук: коммит с WORKLOG, а запись «не коммитилось»" "$out" '"decision":"block"'
has   "T25 хук: названа запись" "$out" "1.3 новая работа"
sed -i "s/не коммитилось (коммит не запрошен)/\`$(git -C "$P" rev-parse --short=7 HEAD)\`/" "$P/docs/sdd-power/WORKLOG.md"
git -C "$P" add -A >/dev/null && git -C "$P" commit -qm "SHA в журнал"
out=$(printf '{"tool_input":{"command":"git commit -m x"}}' | CLAUDE_PROJECT_DIR="$P" bash "$G")
hasnt "T25 хук: SHA вписан — тишина" "$out" "decision"

# режим по тикетам: без снимка общей доки нет упрёка; подсказка режима по reports/
P=$(newproj t26); mkdir -p "$P/reports"; echo r > "$P/reports/DP-001-tz.md"
out=$(bash "$SH" setup --root "$P")
has   "T26 setup: подсказка режима по тикетам" "$out" "setup --mode tickets"
has   "T26 setup: предложение хуков" "$out" "Предложи пользователю: setup --hooks"
bash "$SH" setup --root "$P" --mode tickets >/dev/null
hasnt "T26 tickets: снимок не требуется" "$(bash "$SH" brief --root "$P")" "Снимок документации: не зафиксирован"

# ------------------------------------------------------------------ 6. доказательства и журнал задач
has "T19 LESSONS: «Причина» ведёт к реальному источнику" "$(cat "$SKILL/assets/LESSONS.template.md")" "отчёт задачи"
has "T19 WORKLOG: поле «Задача / отчёт»" "$(cat "$SKILL/assets/WORKLOG.template.md")" "**Задача / отчёт:**"

# ------------------------------------------------------------------ 8. закладка коммитов: работа мимо трекинга
P=$(newproj t27); git -C "$P" add -A; git -C "$P" commit -qm init
out=$(bash "$SH" brief --root "$P")
has   "T27 первая сводка ставит закладку" "$out" "Закладка коммитов: поставлена"
yes_  "T27 закладка вне git" 'grep -qx ".seen-commit" "$P/docs/sdd-power/.gitignore" && [ -z "$(git -C "$P" status --short)" ]'
hasnt "T27 пустой WORKLOG — не «не прочитано»" "$out" "НЕ ПРОЧИТАНО"
has   "T27 пустой WORKLOG назван" "$out" "записей пока нет"
echo a > "$P/a.txt"; git -C "$P" add a.txt; git -C "$P" commit -qm "ручная правка"; s1=$(git -C "$P" rev-parse --short=7 HEAD)
echo b > "$P/b.txt"; git -C "$P" add b.txt; git -C "$P" commit -qm "служебное [skip-sdd]"
out=$(bash "$SH" brief --root "$P")
has   "T27 коммит мимо трекинга виден" "$out" "Коммиты без записи WORKLOG (работа мимо трекинга): 1 — $s1 ручная правка"
hasnt "T27 [skip-sdd] учтён" "$out" "служебное"
has   "T27 неучтённый показывается и во второй раз" "$(bash "$SH" brief --root "$P")" "$s1 ручная правка"
printf '\n## [2026-11-04 12:00] — 1.1 ре-синхронизация\n\n- **Коммит:** `%s`\n' "$s1" >> "$P/docs/sdd-power/WORKLOG.md"
hasnt "T27 SHA в WORKLOG — коммит учтён" "$(bash "$SH" brief --root "$P")" "Коммиты без записи"
yes_  "T27 закладка дошла до HEAD" '[ "$(cat "$P/docs/sdd-power/.seen-commit")" = "$(git -C "$P" rev-parse HEAD)" ]'
echo c > "$P/c.txt"; printf '\n## [2026-11-04 13:00] — 1.2 правка\n\n- **Коммит:** записывается с кодом\n' >> "$P/docs/sdd-power/WORKLOG.md"
git -C "$P" add -A; git -C "$P" commit -qm "1.2 с журналом"
hasnt "T27 коммит вместе с WORKLOG учтён" "$(bash "$SH" brief --root "$P")" "Коммиты без записи"
echo deadbeef00 > "$P/docs/sdd-power/.seen-commit"
has   "T27 потерянная закладка названа" "$(bash "$SH" brief --root "$P")" "не найдена в истории"

# ------------------------------------------------------------------ 9. сбой разбора — не «всё чисто»
B="$T/broken-skill"; cp -r "$SKILL" "$B"; echo 'BEGIN { x = ' > "$B/scripts/validate.awk"; echo 'BEGIN { x = ' > "$B/scripts/next.awk"
out=$(bash "$B/scripts/sdd.sh" brief --root "$T/t27")
has   "T28 упавший валидатор — ошибка, а не ноль" "$out" "валидатор не отработал"
hasnt "T28 упавший валидатор не даёт «ошибок 0»" "$out" "Валидатор: ошибок 0"
has   "T28 упавший разбор этапа назван" "$out" "НЕ ПРОЧИТАНО: разбор PLAN/TIMELINE упал"
P=$(newproj t28); printf '# PLAN — X\n\nбез этапов\n' > "$P/docs/sdd-power/PLAN.md"
printf '# WORKLOG — X\n\n---\n\n## [вчера] — что-то\n' > "$P/docs/sdd-power/WORKLOG.md"
out=$(bash "$SH" brief --root "$P")
has   "T28 PLAN без этапов назван" "$out" "В PLAN.md нет этапов"
has   "T28 WORKLOG в чужом формате назван" "$out" "не в формате"
yes_  "T28 хук: запасная строка при сбое сводки" 'bash "$SH" setup --root "$P" --hooks >/dev/null 2>&1; grep -q "сводка НЕ построена" "$P/.claude/settings.json"'

# ------------------------------------------------------------------ вывод — корректный UTF-8
if command -v iconv >/dev/null 2>&1; then
  for d in t3 t8 t9 t11 t15 t16 t17 t18 t20 t21 t23; do
    for c in validate brief next "brief --hook"; do
      if bash "$SH" $c --root "$T/$d" 2>&1 | iconv -f UTF-8 -t UTF-8 >/dev/null 2>&1; then ok
      else fail "T13 вывод «$c» на $d — битый UTF-8 (байтовый срез посреди символа)"; fi
    done
  done
fi

# ------------------------------------------------------------------ английский трекинг
# Шаблоны en/ ведут файлы английскими метками: разбор двуязычный, поведение то же.
ENSK="$SKILL"; [ -d "$SKILL/en/assets" ] && ENSK="$SKILL/en"
ESH="$ENSK/scripts/sdd.sh"
P="$T/t29"; mkdir -p "$P"
git -C "$P" init -q && git -C "$P" config core.autocrlf false && git -C "$P" config user.email t@t && git -C "$P" config user.name t
echo spec > "$P/SPEC.md"; git -C "$P" add -A >/dev/null; git -C "$P" commit -qm init
out=$(bash "$ESH" setup --root "$P" --name Demo --lang en --docs SPEC.md 2>&1)
has  "T29 setup положил английские шаблоны" "$(cat "$P/docs/sdd-power/PLAN.md")" "Last updated:"
has  "T29 язык записан в config.yml" "$(cat "$P/docs/sdd-power/config.yml")" "lang: en"
has  "T29 якорь CLAUDE.md на английском" "$(cat "$P/CLAUDE.md")" "Development tracking (sdd-power)"
has  "T29 подсказка про дату снимка на английском" "$out" "snapshot of"

cat > "$P/docs/sdd-power/PLAN.md" <<'EOF'
# PLAN — Demo

Requirements source: `SPEC.md` — snapshot of 2026-11-04
Last updated: 2026-11-04 15:30

## Stage 1. First slice
**Stage DoD:** `./run.sh` prints ok.

- [x] **1.1 Make it print ok**
  - Basis: section 1
  - Verification: `./run.sh`
EOF
cat > "$P/docs/sdd-power/TIMELINE.md" <<'EOF'
# TIMELINE — Demo

| Stage | Status | Started | Completed | Summary | Comment |
|---|---|---|---|---|---|
| 1. First slice | in progress | 2026-11-04 | — | — | |

**Updated:** 2026-11-04
**Current position:** stage 1, task 1.1
**Next step:** close stage 1
EOF
cat > "$P/docs/sdd-power/WORKLOG.md" <<'EOF'
# WORKLOG — Demo

---

## [2026-11-04 15:30] — 1.1 Make it print ok

- **Done:** run.sh prints ok.
- **Commit:** `8487b87`
- **Verified:** `./run.sh` → ok
EOF
printf 'strict_since: 2026-11-04\n' >> "$P/docs/sdd-power/config.yml"
out=$(bash "$ESH" validate --root "$P")
has  "T29 английский трекинг без ошибок" "$out" "ошибок — 0"
hasnt "T29 английские метки не выглядят как заглушки" "$out" "остался шаблоном"
# ошибки находятся и в английском плане: проверяем до закрытия этапа, пока задачи ещё в PLAN
cp "$P/docs/sdd-power/PLAN.md" "$T/t29-plan.bak"
sed -i 's/- \[x\] \*\*1.1 Make it print ok\*\*/- [x] **Make it print ok**/' "$P/docs/sdd-power/PLAN.md"
out=$(bash "$ESH" validate --root "$P")
has  "T29 задача без номера найдена в английском плане" "$out" "без номера"
cp "$T/t29-plan.bak" "$P/docs/sdd-power/PLAN.md"
out=$(bash "$ESH" next --root "$P")
has  "T29 next разобрал английский этап" "$out" "Stage 1. First slice"
has  "T29 next увидел английский статус" "$out" "[in progress]"
has  "T29 next разобрал английский DoD" "$out" "Stage DoD"
has  "T29 заготовка записи на английском" "$out" "**Commit:**"
out=$(bash "$ESH" brief --root "$P")
has  "T29 brief разобрал английские таблицы" "$out" "Next step:"
bash "$ESH" stage 1 first-slice --root "$P" >/dev/null
has  "T29 саммари взяло английское название этапа" "$(head -1 "$P/docs/sdd-power/stages/1-first-slice.md")" "Stage 1 — First slice"
bash "$ESH" archive-tasks 1 --root "$P" >/dev/null
has  "T29 этап закрыт английской пометкой" "$(cat "$P/docs/sdd-power/PLAN.md")" "— closed"
has  "T29 пометка-комментарий на английском" "$(cat "$P/docs/sdd-power/PLAN.md")" "<!-- closed: see stages/"
has  "T29 состав этапа перенесён английским заголовком" "$(cat "$P/docs/sdd-power/stages/1-first-slice.md")" "## Stage composition"
out=$(bash "$ESH" validate --root "$P")
has  "T29 закрытый этап: TIMELINE расходится с планом" "$out" "закрыт в PLAN.md"


# демо-проекты репозитория: пример из README должен оставаться валидным
for d in demo-project demo-project-en; do
  if [ -d "$SKILL/examples/$d/docs/sdd-power" ]; then
    C="$T/ex-$d"; mkdir -p "$C/docs"; cp -r "$SKILL/examples/$d/docs/sdd-power" "$C/docs/"
    cp -r "$SKILL/examples/$d/bookshelf" "$C/" 2>/dev/null
    out=$(bash "$SH" validate --root "$C")
    has "T30 демо-проект $d валиден" "$out" "без ошибок и предупреждений"
  fi
done

# ------------------------------------------------------------------ реальные проекты (копии)
if [ "${1:-}" = "--real" ]; then
  shift
  for R in "$@"; do
    C="$T/real-$(basename "$R")"; mkdir -p "$C/docs"; cp -r "$R/docs/sdd-power" "$C/docs/"
    echo "== регрессия на копии $(basename "$R")"
    bash "$SH" validate --root "$C" | grep -E '^(ОШИБКА|ПРЕДУПРЕЖДЕНИЕ|ВЕРДИКТ)' \
      | sed -E 's/«[^»]*»/«…»/g; s/[0-9]+/N/g' | sort | uniq -c | sort -rn
    out=$(bash "$SH" brief --root "$C"); printf '%s\n' "$out" | tail -1
  done
fi

echo
echo "Тестов пройдено: $PASS, провалено: $FAIL"
[ "$FAIL" -eq 0 ]
