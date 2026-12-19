# Валидатор трекинга sdd-power. Запускается из sdd.sh под LC_ALL=C (байтовая семантика
# одинакова в gawk и mawk; длины — в байтах, кириллица — 2 байта на символ).
# Запуск: awk -f common.awk -f validate.awk (общие функции — в common.awk).
# Вход (строго в этом порядке): PLAN.md TIMELINE.md WORKLOG.md LESSONS.md PATTERNS.md|/dev/null
# ENVIRON: STAGEFILES — имена файлов stages/ через пробел; SINCE — дата ГГГГ-ММ-ДД, с которой
# действуют проверки записей WORKLOG (старые записи не переписывают); NOGIT=1 — проект без git.
# Выход: строки «ОШИБКА: ...» и «ПРЕДУПРЕЖДЕНИЕ: ...».

function ph(s)           { return (s == "" || s ~ /^<.*>$/ || s ~ /^<[^>]*>[*[:space:]]*$/) }
function short(s, n,   a, m, i, r) {
  m = split(s, a, /[[:space:]]+/)
  if (m <= n) return s
  r = a[1]; for (i = 2; i <= n; i++) r = r " " a[i]
  return r "…"
}
function say(strict, msg) { print (strict ? "ОШИБКА: " : "ПРЕДУПРЕЖДЕНИЕ: ") msg }
function hasfile(id) { return (" " ENVIRON["STAGEFILES"] " ") ~ (" " qre(id) "-") }
function qre(s) { gsub(/\./, "[.]", s); return s }
# заголовок записи содержит название этапа целиком (не короче 20 байт — короткие названия совпадают случайно)
function titlelink(h,   i) { for (i = 1; i <= ns; i++) if (length(stitle[sorder[i]]) >= 20 && index(h, stitle[sorder[i]]) > 0) return sorder[i]; return "" }
function sha(s) { return s ~ /[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]/ }

FNR == 1 { F = base(FILENAME) }

# ---------------------------------------------------------------- PLAN.md
F == "PLAN.md" {
  if ((id = sid($0)) != "") {
    ns++; sorder[ns] = id; inplan[id] = 1; cur = id; lastt = 0
    if ($0 ~ /(—|–|-)[[:space:]]*(закрыт|closed)/) hclosed[id] = 1
    k = tickets($0, tk); for (j = 1; j <= k; j++) if (!(tk[j] in ptk)) ptk[tk[j]] = id
    t = $0; sub(/^## (Этап|Stage) [0-9]+([.-][0-9]+)*[A-Za-z]?\.[[:space:]]*/, "", t); sub(/[[:space:]]*(—|–|-)[[:space:]]*(закрыт|closed).*$/, "", t); stitle[id] = t
    next
  }
  if (ns == 0 && $0 ~ /^(Последнее обновление|Last updated):/) { planupd = firstdate($0); next }
  if ($0 ~ /^## /) { cur = ""; lastt = 0; next }
  if (cur == "") next
  if ($0 ~ /^<!--[[:space:]]*(закрыт|closed)/) { mclosed[cur] = 1; next }
  if ($0 ~ /^\*\*(DoD этапа|Stage DoD):\*\*/) {
    v = $0; sub(/^\*\*(DoD этапа|Stage DoD):\*\*[[:space:]]*/, "", v)
    dod[cur] = ph(v) ? "ph" : "ok"; next
  }
  if ($0 ~ /^(\*\*)?(Основание|Basis)(\*\*)?[[:space:]]*:/) { sosn[cur] = 1; next }
  if ($0 ~ /^- \[.\]/) {
    t = $0; sub(/^- \[.\][[:space:]]*/, "", t); gsub(/\*\*/, "", t)
    nt++; tstage[nt] = cur; tstatus[nt] = substr($0, 4, 1); tline[nt] = FNR
    tnum[nt] = ""
    if (match(t, /^[0-9]+[A-Za-z]?(\.[0-9]+[A-Za-z]?)+/)) { tnum[nt] = substr(t, RSTART, RLENGTH); sub(/^[0-9]+[A-Za-z]?(\.[0-9]+[A-Za-z]?)+[[:space:].):]*/, "", t) }
    else if (match(t, /^[A-Z][A-Z0-9]*-[0-9]+/)) { tnum[nt] = substr(t, RSTART, RLENGTH); sub(/^[A-Z][A-Z0-9]*-[0-9]+[[:space:].):—–-]*/, "", t); if (!(tnum[nt] in ptk)) ptk[tnum[nt]] = cur }
    ttitle[nt] = t
    if (ph(t) || t ~ /^<[^>]*>/) { tph[nt] = 1; nph[cur]++ }
    ntask[cur]++
    if (tstatus[nt] == "x") tdone[cur]++
    if (tstatus[nt] == "-") tdef[cur]++
    if ($0 ~ /(Основание|Basis)(\*\*)?[[:space:]]*:/) tosn[nt] = 1
    if ($0 ~ /(Проверка|Verification)(\*\*)?[[:space:]]*:/)  tprov[nt] = 1
    if (tnum[nt] != "") { if (tnum[nt] in known) dup[tnum[nt]] = 1; known[tnum[nt]] = nt }
    lastt = nt; next
  }
  if (lastt > 0 && $0 ~ /^[[:space:]]+(-[[:space:]]*)?(\*\*)?(Основание|Basis)/) tosn[lastt] = 1
  if (lastt > 0 && $0 ~ /^[[:space:]]+(-[[:space:]]*)?(\*\*)?(Проверка|Verification)/)  tprov[lastt] = 1
  next
}

# ------------------------------------------------------------ TIMELINE.md
F == "TIMELINE.md" {
  if ($0 ~ /^\|[[:space:]]*[0-9]+([.-][0-9]+)*[A-Za-z]?\./) {
    split($0, c, "|")
    idc = c[2]; gsub(/^[[:space:]]+|[[:space:]]+$/, "", idc)
    match(idc, /^[0-9]+([.-][0-9]+)*[A-Za-z]?\./); id = substr(idc, 1, RLENGTH - 1)
    stt = c[3]; gsub(/^[[:space:]]+|[[:space:]]+$/, "", stt)
    tl[id] = stt; tln++; tlorder[tln] = id
  }
  if ($0 ~ /^\*\*(Обновлено|Updated):\*\*/) tlupd = firstdate($0)
  if ($0 ~ /^\*\*(Текущее положение|Current position):\*\*/) tlpos = $0
  next
}

# ------------------------------------------------------------- WORKLOG.md
F == "WORKLOG.md" {
  line = $0
  if (incom || line ~ /<!--/) { incom = (line !~ /-->/); next }
  if (line ~ /^## \[/ && !isdate(substr(line, 5))) { inph = 1; next }   # образец формата из шаблона
  if (inph && line !~ /^## /) next
  inph = 0
  if (line ~ /^## \[/) {
    wn++; whdr[wn] = line; wlines[wn] = 0; wbytes[wn] = 0; wcommit[wn] = 0; wsha[wn] = 0
    wdate[wn] = substr(line, 5, 10); wts[wn] = substr(line, 5, 16)
    h = line; sub(/^## \[[^]]*\][[:space:]]*(—|–|-)?[[:space:]]*/, "", h)
    k = tokens(h, ht); for (j = 1; j <= k; j++) { if (index(h, ht[j]) == 1 || index(h, ht[j]) <= 3) hnum[wn, ++hn[wn]] = ht[j] }
    k = tokens(line, lt); for (j = 1; j <= k; j++) seen[lt[j]] = 1
    next
  }
  k = tokens(line, lt); for (j = 1; j <= k; j++) seen[lt[j]] = 1
  if (wn && line ~ /[^[:space:]]/ && line !~ /^---/) { wlines[wn]++; wbytes[wn] += length(line) + 1 }
  if (wn && line ~ /Коммит|Commit/) {
    wcommit[wn] = 1
    if (sha(line) || line ~ /не коммит|без коммита|с кодом|этим коммитом|в этом коммите|локальн/ ||
        line ~ /not committed|with the code|in this commit|no commit|local tracking/) wsha[wn] = 1
  }
  next
}

# ------------------------------------------------------------- LESSONS.md
F == "LESSONS.md" {
  lbytes += length($0) + 1
  if ($0 ~ /\*\*(Правило|Rule):\*\*/) {
    r = $0; sub(/.*\*\*(Правило|Rule):\*\*[[:space:]]*/, "", r)
    if (r ~ /^</) { lastr = 0; next }
    lrules++; lastr = lrules; ltext[lrules] = r; lline[lrules] = FNR
    if ($0 ~ /\*\*(Причин[аы]|Основание|Reason|Basis)[^*]*:\*\*|WORKLOG|Расхожден|iscrepanc/) lev[lrules] = 1
    next
  }
  if (lastr && $0 ~ /^## /) { lastr = 0; next }
  if (lastr && $0 ~ /\*\*(Причин[аы]|Основание|Reason|Basis)[^*]*:\*\*/) lev[lastr] = 1
  next
}

# ------------------------------------------------------------ PATTERNS.md
F == "PATTERNS.md" {
  pbytes += length($0) + 1
  if ($0 ~ /^- \*\*(Сигнал|Signal):\*\*/ && $0 !~ /(Сигнал|Signal):\*\*[[:space:]]*</) {
    pn++
    s = $0; sub(/^- \*\*(Сигнал|Signal):\*\*[[:space:]]*/, "", s)   # не substr: байтовый срез рвёт кириллицу
    if ($0 !~ /Образец|Sample/ || $0 !~ /Проверено|Verified/)
      print "ПРЕДУПРЕЖДЕНИЕ: PATTERNS.md:" FNR " «" short(s, 6) "» — нет «Образец» или «Проверено»: решение без ссылки на код и проверки — мнение, а не база."
  }
  next
}

# ------------------------------------------------------------------- END
END {
  real = 0
  for (k = 1; k <= nt; k++) if (!tph[k]) real++
  closed_all = (ns > 0)
  for (i = 1; i <= ns; i++) { id = sorder[i]; if (!(hclosed[id] || mclosed[id])) closed_all = 0 }
  # все этапы закрыты и архивированы — план не «пустой», а исчерпанный: об этом скажет next
  if (nt == 0 && !closed_all) print "ПРЕДУПРЕЖДЕНИЕ: в PLAN.md нет ни одной задачи — план ещё не заполнен."
  else if (nt > 0 && real == 0 && !closed_all)
    print "ПРЕДУПРЕЖДЕНИЕ: PLAN.md остался шаблоном (все задачи — заглушки) — заполни план по документации."

  # этапы
  for (i = 1; i <= ns; i++) {
    id = sorder[i]
    st = (id in tl) ? tl[id] : ""
    strict = (st ~ /^(в работе|завершён|in progress|completed)$/)
    isclosed = hclosed[id] || mclosed[id] || (st ~ /^(завершён|completed)$/ && hasfile(id))
    istmpl = (ntask[id] > 0 && nph[id] == ntask[id])

    if (!(id in tl)) print "ОШИБКА: этап " id " есть в PLAN.md, но нет строки в TIMELINE.md — положение дел врёт."
    if (!isclosed && !(istmpl && !strict) && (!(id in dod) || dod[id] == "ph"))
      say(strict, "этап " id " без DoD — нечем закрывать" (strict ? "" : " (этап ещё не в работе — детализируй при подходе)") ".")
    if (istmpl && strict) print "ОШИБКА: этап " id " «" st "», а его задачи — заглушки шаблона."
    if (st ~ /^(завершён|completed)$/ && !hasfile(id)) print "ОШИБКА: этап " id " помечен «завершён», но саммари stages/" id "-<имя>.md нет."
    if ((hclosed[id] || mclosed[id]) && st != "" && st !~ /^(завершён|отменён|completed|cancelled)$/)
      print "ПРЕДУПРЕЖДЕНИЕ: этап " id " закрыт в PLAN.md, а в TIMELINE.md — «" st "»."
    if (st != "" && st !~ /^(не начат|в работе|завершён|заблокирован|отменён|отложен|пауза|not started|in progress|completed|blocked|cancelled|deferred|paused)$/)
      print "ПРЕДУПРЕЖДЕНИЕ: этап " id ": статус «" st "» вне набора TIMELINE."
    if (!isclosed && !istmpl && ntask[id] > 0 && tdone[id] > 0 && (tdone[id] + tdef[id]) == ntask[id])
      print "ПРЕДУПРЕЖДЕНИЕ: этап " id ": все задачи [x] (" (tdef[id] > 0 ? tdone[id] "/" ntask[id] : ntask[id]) "), а этап не закрыт — выполни закрытие (references/stage-close.md), иначе PLAN.md растёт, а этап висит «в работе»."
    if (st ~ /^(в работе|in progress)$/) { nwork++; wlist = wlist (wlist == "" ? "" : ", ") id }
  }
  if (nwork > 3)
    print "ПРЕДУПРЕЖДЕНИЕ: этапов «в работе» в TIMELINE.md: " nwork " (" wlist ") — закрой готовые, ждущие только срока задачи перенеси в «Наблюдения», брошенное отметь."
  for (i = 1; i <= tln; i++) {
    id = tlorder[i]
    if (!(id in inplan)) print "ОШИБКА: этап " id " есть в TIMELINE.md, но нет в PLAN.md — работа вне плана или потерянный этап: заведи его в PLAN."
  }

  # задачи
  for (k = 1; k <= nt; k++) {
    id = tstage[k]
    if (tph[k]) continue
    st = (id in tl) ? tl[id] : ""
    strict = (st ~ /^(в работе|завершён|in progress|completed)$/)
    lbl = "задача «" short(ttitle[k], 6) "» (PLAN.md:" tline[k] ")"
    if (tstatus[k] !~ /^( |~|x|!|-)$/) print "ПРЕДУПРЕЖДЕНИЕ: " lbl ": статус «" tstatus[k] "» вне набора [ ] [~] [x] [!] [-]."
    if (tnum[k] == "") print "ОШИБКА: " lbl " без номера вида <этап>.<N> — по номеру её сверяют с WORKLOG."
    else if (tstatus[k] == "x" && !(tnum[k] in seen))
      print "ПРЕДУПРЕЖДЕНИЕ: задача " tnum[k] " закрыта [x], но её номер не встречается в WORKLOG.md — за галочкой не видно работы."
    # этап не в работе: одна строка на этап, а не на задачу — будущие этапы пишут крупными мазками
    if (tstatus[k] == "-") continue
    if (!strict) { if (!tosn[k] && !sosn[id]) aosn[id]++; if (!tprov[k]) aprov[id]++ }
    else {
      if (!tosn[k] && !sosn[id]) say(1, lbl ": нет «Основание» — задача не привязана к документации или запросу.")
      if (!tprov[k]) say(1, lbl ": нет «Проверка» — нечем подтвердить закрытие.")
    }
    if (tstatus[k] == "~") inprog++
  }
  for (i = 1; i <= ns; i++) {
    id = sorder[i]
    if (!aprov[id] && !aosn[id]) continue
    m = ""
    if (aprov[id]) m = "у " aprov[id] " задач нет «Проверка»"
    if (aosn[id])  m = m (m == "" ? "у " aosn[id] " задач" : ", у " aosn[id]) " нет «Основание»"
    print "ПРЕДУПРЕЖДЕНИЕ: этап " id " (" ((id in tl) && tl[id] != "" ? tl[id] : "не начат") "): " m " — детализируй, когда этап возьмёшь в работу."
  }
  for (n in dup) print "ОШИБКА: номер задачи " n " повторяется в PLAN.md — ссылки WORKLOG и LESSONS станут двусмысленными."
  if (inprog > 3) print "ПРЕДУПРЕЖДЕНИЕ: задач в [~]: " inprog " — больше трёх «в работе» значит, что что-то брошено."

  # WORKLOG: старые записи не переписывают — проверки содержания действуют с SINCE
  since = ENVIRON["SINCE"]
  newest = ""; prevts = ""; ninv = 0; nun = 0; lastlinked = ""
  for (w = 1; w <= wn; w++) {
    if (!isdate(wts[w])) continue
    wl[w] = link(whdr[w]); if (wl[w] == "") wl[w] = titlelink(whdr[w])
    if (wl[w] != "" && wts[w] > lastlinked) lastlinked = wts[w]
  }
  for (w = 1; w <= wn; w++) {
    h = whdr[w]; sub(/^## /, "", h)
    if (isdate(wts[w])) {
      if (wts[w] > newest) newest = wts[w]
      if (since == "" || wdate[w] >= since) {
        if (prevts != "" && wts[w] > prevts) ninv++
        prevts = wts[w]
        # работа позже последней записи по плану и без связи с ним: ни номера задачи/этапа,
        # ни тикета или названия этапа. Старые записи с вольным заголовком внутри плана — не в счёт.
        if (wl[w] == "" && wts[w] > lastlinked && h !~ /синхрониз|трекинг|sdd-power|миграци|skip-sdd|служебн/ &&
            h !~ /sync|tracking|migration|housekeeping/ && h !~ /\[(ops|audit|content|hotfix|support|OPS|AUDIT|CONTENT|HOTFIX|SUPPORT)\]/) {
          if (++nun <= 5) print "ПРЕДУПРЕЖДЕНИЕ: запись WORKLOG «" short(h, 8) "» не связана ни с одним этапом PLAN.md (нет номера задачи, этапа или тикета из заголовка этапа) — работа вне плана: заведи этап с «Основание: запрос пользователя от <дата>» и укажи его номер или тикет в заголовке записи."
        }
      }
    }
    if ((since == "" || wdate[w] >= since) && wlines[w] > 22) print "ПРЕДУПРЕЖДЕНИЕ: запись WORKLOG «" short(h, 7) "» — " wlines[w] " строк при бюджете ~20."
    if (since == "" || wdate[w] < since) continue
    if (wbytes[w] > 4608) print "ПРЕДУПРЕЖДЕНИЕ: запись WORKLOG «" short(h, 7) "» — " int(wbytes[w] / 1024 + 0.5) " КБ при бюджете ~4 КБ: в «Решения» только неочевидное из кода."
    if (ENVIRON["NOGIT"] != "1" && (!wcommit[w] || !wsha[w])) print "ПРЕДУПРЕЖДЕНИЕ: запись WORKLOG «" short(h, 7) "» — нет SHA в «Коммит» (или «записывается с кодом» / «не коммитилось»)."
    for (j = 1; j <= hn[w]; j++) {
      n = hnum[w, j]; p = parent(n)
      if ((n in known) || (n in inplan)) continue
      # задачи закрытого этапа уехали в stages/ — сверять не с чем
      if ((p in inplan) && (hclosed[p] || mclosed[p] || tl[p] ~ /^(завершён|completed)$/)) continue
      print "ПРЕДУПРЕЖДЕНИЕ: запись WORKLOG «" short(h, 7) "» ссылается на " n ", которого нет в PLAN.md — работа вне плана? Заведи задачу."
    }
  }

  if (nun > 5) print "ПРЕДУПРЕЖДЕНИЕ: и ещё записей WORKLOG вне плана: " nun - 5 "."
  if (ninv > 0)
    print "ПРЕДУПРЕЖДЕНИЕ: в WORKLOG.md " ninv " раз(а) более новая запись стоит ниже более старой — новые пишутся сверху; переставь записи, не меняя их текста."
  # устаревшие PLAN и TIMELINE: работа записана в журнал позже, чем обновлялись план и положение
  nd = substr(newest, 1, 10)
  if (nd != "" && planupd != "" && planupd < nd)
    print "ПРЕДУПРЕЖДЕНИЕ: PLAN.md «Последнее обновление» " planupd ", а в WORKLOG есть запись от " nd " — отметь задачи и обнови дату в шапке."
  if (nd != "" && tln > 0 && real > 0) {
    if (tlupd == "") print "ПРЕДУПРЕЖДЕНИЕ: в TIMELINE.md нет строки «**Обновлено:** <дата>» над «Текущее положение» — без неё устаревшее положение не видно."
    else if (tlupd < nd) print "ПРЕДУПРЕЖДЕНИЕ: TIMELINE.md обновлён " tlupd ", а в WORKLOG есть запись от " nd " — обнови статусы этапов и «Текущее положение»."
  }

  # базы знаний
  if (lrules > 20) print "ПРЕДУПРЕЖДЕНИЕ: в LESSONS.md правил " lrules " при бюджете 20 — консолидируй, потом добавляй."
  if (lbytes > 20480) print "ПРЕДУПРЕЖДЕНИЕ: LESSONS.md — " int(lbytes / 1024 + 0.5) " КБ при бюджете 20 КБ (~10 тыс. символов): файл читается целиком каждую сессию."
  miss = 0
  for (r = 1; r <= lrules; r++) if (!lev[r]) {
    if (++miss <= 5) print "ПРЕДУПРЕЖДЕНИЕ: LESSONS.md:" lline[r] " «" short(ltext[r], 6) "» — нет «Причина» со ссылкой на WORKLOG/расхождение: правило без доказательства."
  }
  if (miss > 5) print "ПРЕДУПРЕЖДЕНИЕ: и ещё правил без «Причина»: " miss - 5 "."
  if (pn > 25) print "ПРЕДУПРЕЖДЕНИЕ: в PATTERNS.md решений " pn " при бюджете 25 — консолидируй или подними общие в библиотеку стека."
  if (pbytes > 10240) print "ПРЕДУПРЕЖДЕНИЕ: PATTERNS.md — " int(pbytes / 1024 + 0.5) " КБ при бюджете 10 КБ."
}
