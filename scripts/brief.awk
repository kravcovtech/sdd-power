# brief.awk — открытые строки таблиц PLAN.md и положение из TIMELINE.md (под LC_ALL=C).
# Только то, что требует действия: открытые вопросы, нерешённые расхождения, находки высокого приоритета.

function base(p,   a, n) { n = split(p, a, "/"); return a[n] }
function short(s, n,   a, m, i, r) {
  m = split(s, a, /[[:space:]]+/)
  if (m <= n) return s
  r = a[1]; for (i = 2; i <= n; i++) r = r " " a[i]
  return r "…"
}
function trim(s) { gsub(/^[[:space:]]+|[[:space:]]+$/, "", s); return s }
function firstdate(s) { return match(s, /[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]/) ? substr(s, RSTART, RLENGTH) : "" }
BEGIN { TODAY = ENVIRON["TODAY"] }

FNR == 1 { F = base(FILENAME) }

F == "PLAN.md" {
  if ($0 ~ /^## /) { sec = substr($0, 4); hdr = 0; next }
  if ($0 !~ /^\|/) next
  if ($0 ~ /^\|[-:| ]+\|?[[:space:]]*$/) next
  if (!hdr) { hdr = 1; next }
  if ($0 ~ /\|[[:space:]]*</) next
  n = split($0, c, "|"); st = ""
  for (i = n; i >= 1; i--) { x = trim(c[i]); if (x != "") { st = x; break } }
  kind = ""
  if (sec ~ /^(Открытые вопросы|Open questions)/ && st !~ /решён|снят|закрыт|отвечен|не актуал|resolved|dropped|closed|answered|obsolete/) kind = "Вопрос"
  else if (sec ~ /^(Расхождения|Documentation discrepancies)/ && st !~ /^(исправлено|учтено|вне объёма|fixed|accounted|out of scope)/) kind = "Расхождение"
  else if (sec ~ /^(Найдено попутно|Noticed along the way)/ && $0 ~ /высок|high/ && st !~ /сделано|исправлено|закрыт|в задаче|done|fixed|closed|in task/) kind = "Попутно (высокий)"
  else if (sec ~ /^(Наблюдения|Observations)/ && st !~ /проверено|снято|закрыт|отменено|в задаче|checked|dropped|closed|cancelled|in task/) {
    # | # | Что проверить | Задача | Срок | Статус | — срок наступил → наблюдение становится задачей
    d = (n >= 5) ? firstdate(c[5]) : ""
    kind = (d != "" && TODAY != "" && d <= TODAY) ? "Наблюдение — СРОК НАСТУПИЛ" : "Наблюдение"
  }
  if (kind == "") next
  row = $0; sub(/^\|[[:space:]]*/, "", row); sub(/[[:space:]]*\|[[:space:]]*$/, "", row); gsub(/[[:space:]]*\|[[:space:]]*/, " · ", row)
  if (kind ~ /СРОК/) row = row " → заведи задачу по нему в открытом или новом этапе"
  if (++cnt[kind] <= 6) out[++on] = "- " kind ": " short(row, 35)
  else more[kind]++
  next
}

F == "TIMELINE.md" {
  if ($0 ~ /^\*\*(Текущее положение|Следующий шаг|Current position|Next step):\*\*/) tline[++tn] = $0
  next
}

END {
  if (!on && !tn) exit
  print "## Открытое в плане и положение"
  for (i = 1; i <= tn; i++) print tline[i]
  for (i = 1; i <= on; i++) print out[i]
  for (k in more) print "- …ещё «" k "»: " more[k] " (см. PLAN.md)"
}
