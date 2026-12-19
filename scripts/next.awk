# next.awk — где остановились и что следующее. Вход: PLAN.md TIMELINE.md WORKLOG.md (под LC_ALL=C).
# Запуск: awk -f common.awk -f next.awk (общие функции — в common.awk).

function num(s,   t) { t = s; sub(/^- \[.\][[:space:]]*/, "", t); gsub(/\*\*/, "", t); return match(t, /^[0-9]+[A-Za-z]?(\.[0-9]+[A-Za-z]?)+/) ? substr(t, RSTART, RLENGTH) : "?" }

FNR == 1 { F = base(FILENAME) }

F == "PLAN.md" {
  P[++pn] = $0
  if ((id = sid($0)) != "") {
    if (cur != "") fin[cur] = pn - 1
    ns++; sorder[ns] = id; head[id] = $0; start[id] = pn; cur = id; inplan[id] = 1
    if ($0 ~ /(—|–|-)[[:space:]]*(закрыт|closed)/) closed[id] = 1
    k = tickets($0, tk); for (j = 1; j <= k; j++) if (!(tk[j] in ptk)) ptk[tk[j]] = id
    next
  }
  if ($0 ~ /^## / || $0 ~ /^---[-]*$/) { if (cur != "") { fin[cur] = pn - 1; cur = "" } }
  else if (cur != "" && $0 ~ /^<!--[[:space:]]*(закрыт|closed)/) closed[cur] = 1
  else if (cur != "" && $0 ~ /^- \[.\]/) { n = num($0); if (n != "?") { nt++; known[n] = nt; tstage[nt] = cur } }
  next
}

F == "TIMELINE.md" {
  if ($0 ~ /^\|[[:space:]]*[0-9]+([.-][0-9]+)*[A-Za-z]?\./) {
    split($0, c, "|")
    idc = c[2]; gsub(/^[[:space:]]+|[[:space:]]+$/, "", idc)
    match(idc, /^[0-9]+([.-][0-9]+)*[A-Za-z]?\./); id = substr(idc, 1, RLENGTH - 1)
    stt = c[3]; gsub(/^[[:space:]]+|[[:space:]]+$/, "", stt)
    tl[id] = stt
  }
  next
}

# WORKLOG: самая свежая по дате запись, связанная с этапом плана (порядок в файле может быть нарушен)
F == "WORKLOG.md" {
  if (incom || $0 ~ /<!--/) { incom = ($0 !~ /-->/); next }
  if ($0 ~ /^## \[/ && isdate(substr($0, 5))) {
    ts = substr($0, 5, 16); s = link($0)
    if (s != "" && ts > lastts) { lastts = ts; laststage = s }
  }
  next
}

END {
  if (cur != "") fin[cur] = pn
  if (ns == 0) { print "В PLAN.md нет этапов — план ещё не заполнен."; exit }

  for (i = 1; i <= ns; i++) {
    id = sorder[i]
    for (n = start[id]; n <= fin[id]; n++) {
      if (P[n] !~ /^- \[.\]/) continue
      s = substr(P[n], 4, 1); total[id]++
      if (s == "x") done[id]++
      else if (s == "-") deferred[id]++
      else if (s == "!") blocked[id]++
      else if (s == "~") { if (!(id in wip)) wip[id] = n }
      else if (!(id in todo)) todo[id] = n
    }
  }
  allclosed = 1
  for (i = 1; i <= ns; i++) if (!closed[sorder[i]]) allclosed = 0
  if (allclosed) {
    print "Все этапы PLAN.md (" ns ") закрыты — открытой работы в плане нет."
    print "Новая работа начинается с нового этапа в PLAN.md и строки в TIMELINE.md: «Основание» — раздел доки или «запрос пользователя от <дата>»; затем код."
    exit
  }

  # текущий этап: этап свежей записи WORKLOG, если он открыт → «в работе» по TIMELINE →
  # первый незакрытый с открытыми задачами → с блокерами → последний незакрытый
  for (i = 1; i <= ns; i++) {
    id = sorder[i]
    if (tl[id] ~ /^(отложен|пауза|deferred|paused)$/) defstage[id] = 1
    if (tl[id] ~ /^(завершён|отменён|completed|cancelled)$/) closed[id] = 1
  }
  if (laststage != "" && !closed[laststage] && !defstage[laststage] && ((laststage in wip) || (laststage in todo))) chosen = laststage
  for (i = 1; i <= ns && chosen == ""; i++) { id = sorder[i]; if (tl[id] ~ /^(в работе|in progress)$/ && !closed[id] && ((id in wip) || (id in todo))) chosen = id }
  for (i = 1; i <= ns && chosen == ""; i++) if (tl[sorder[i]] ~ /^(в работе|in progress)$/ && !closed[sorder[i]]) chosen = sorder[i]
  for (i = 1; i <= ns && chosen == ""; i++) { id = sorder[i]; if (!closed[id] && !defstage[id] && ((id in wip) || (id in todo))) chosen = id }
  for (i = 1; i <= ns && chosen == ""; i++) { id = sorder[i]; if (!closed[id] && !defstage[id] && blocked[id]) chosen = id }
  for (i = ns; i >= 1 && chosen == ""; i--) if (!closed[sorder[i]]) chosen = sorder[i]
  id = chosen

  print head[id] "   [" ((id in tl) ? tl[id] : "нет строки в TIMELINE") "]"
  printf "Прогресс: закрыто %d из %d", done[id] + 0, total[id] + 0
  if (blocked[id]) printf " · заблокировано %d", blocked[id]
  print ""
  for (n = start[id]; n <= fin[id]; n++) if (P[n] ~ /^\*\*(DoD этапа|Stage DoD):\*\*/) { print P[n]; break }

  n = (id in wip) ? wip[id] : ((id in todo) ? todo[id] : 0)
  print ""
  if (n) {
    print ((id in wip) ? "Следующая задача (была в [~] — сверь с кодом, статусу не верь):" : "Следующая задача:")
    print P[n]
    shown_sub = 0; skipped_sub = 0
    for (m = n + 1; m <= fin[id] && P[m] !~ /^- \[.\]/ && P[m] !~ /^\*\*/; m++) {
      if (P[m] !~ /[^[:space:]]/) continue
      if (ENVIRON["HOOKMODE"] == "1" && shown_sub >= 5) { skipped_sub++; continue }
      print P[m]; shown_sub++
    }
    if (skipped_sub > 0) print "  … (ещё " skipped_sub " строк деталей — см. PLAN.md)"
    rest = ""
    for (m = start[id]; m <= fin[id]; m++)
      if (m != n && P[m] ~ /^- \[[ ~]\]/) rest = rest (rest == "" ? "" : ", ") num(P[m])
    if (rest != "") print "Дальше в этапе: " rest
  } else if (blocked[id]) {
    print "Открытых задач нет, заблокировано " blocked[id] " — разбери блокеры («Открытые вопросы» в PLAN.md) или бери задачи другого этапа."
  } else {
    print "Все задачи этапа " id " закрыты → закрытие этапа по references/stage-close.md:"
    print "  DoD целиком → верификация → sdd.sh stage " id " <slug> → archive-tasks " id ((ENVIRON["NOGIT"] == "1") ? "" : " → тег stage/" id) " → TIMELINE → LESSONS/PATTERNS → validate"
  }

  # остальные незакрытые этапы: в работе с открытым, готовые к закрытию
  other = ""; ready = ""
  for (i = 1; i <= ns; i++) {
    s = sorder[i]; if (s == id || closed[s] || defstage[s]) continue
    if (total[s] > 0 && done[s] > 0 && (done[s] + deferred[s]) == total[s]) ready = ready (ready == "" ? "" : ", ") s
    else if (tl[s] ~ /^(в работе|in progress)$/) other = other (other == "" ? "" : ", ") s
  }
  if (other != "") print "Также в работе: этапы " other
  if (ready != "") print "Все задачи [x], а этап не закрыт: " ready " → ритуал закрытия"
}
