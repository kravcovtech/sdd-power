# common.awk — общие функции validate.awk и next.awk (под LC_ALL=C: длины и срезы — в байтах).
# Связь записи WORKLOG с этапом плана: номер задачи, номер этапа, тикет из заголовка этапа, «этап N».
# Функции link() нужны глобальные массивы, которые заполняет вызывающий скрипт при разборе PLAN.md:
#   known[номер задачи] = индекс задачи, tstage[индекс] = этап, inplan[этап] = 1, ptk[тикет] = этап.

function base(p,   a, n) { n = split(p, a, "/"); return a[n] }
function sid(s,   t, p) {
  p = (index(s, "## Этап ") == 1) ? "## Этап " : ((index(s, "## Stage ") == 1) ? "## Stage " : "")
  if (p == "") return ""
  t = substr(s, length(p) + 1)
  if (!match(t, /^[0-9]+([.-][0-9]+)*[A-Za-z]?\./)) return ""
  return substr(t, 1, RLENGTH - 1)
}
function parent(n,   k) { k = n; sub(/\.[0-9]+[A-Za-z]?$/, "", k); return k }
# номера задач в тексте: N.M[.K] (включая 4B.1), не после «§», букв, цифр, точки (версии и разделы доки не в счёт)
function tokens(line, out,   tmp, tok, pre, n) {
  n = 0; tmp = line
  while (match(tmp, /[0-9]+[A-Za-z]?(\.[0-9]+[A-Za-z]?)+/)) {
    tok = substr(tmp, RSTART, RLENGTH)
    pre = (RSTART > 1) ? substr(tmp, RSTART - 1, 1) : ""
    if (!(RSTART > 2 && substr(tmp, RSTART - 2, 2) == "§") && pre !~ /[0-9A-Za-z_.]/) out[++n] = tok
    tmp = substr(tmp, RSTART + RLENGTH)
  }
  return n
}
# идентификаторы тикетов: DP-024, TASK-005
function tickets(s, out,   n, tmp) {
  n = 0; tmp = s
  while (match(tmp, /[A-Z][A-Z0-9]*-[0-9]+/)) { out[++n] = substr(tmp, RSTART, RLENGTH); tmp = substr(tmp, RSTART + RLENGTH) }
  return n
}
# «этап 12», «этапы 5, 9», «по этапу 3» → номера этапов
function stagewords(s, out,   n, tmp, k, pre, rest) {
  n = 0; tmp = s
  while ((k = index(tmp, "тап")) > 0) {
    pre = (k > 2) ? substr(tmp, k - 2, 2) : ""
    rest = substr(tmp, k + 6)
    tmp = rest
    if (pre != "э" && pre != "Э") continue
    rest = substr(rest, 1, 40)
    while (match(rest, /^[^0-9]*[0-9]+([.-][0-9]+)*[A-Za-z]?/)) {
      if (RSTART != 1) break
      if (substr(rest, 1, RLENGTH) ~ /[;:(]/) break
      out[++n] = substr(rest, 1, RLENGTH); sub(/^[^0-9]*/, "", out[n])
      rest = substr(rest, RLENGTH + 1)
      if (rest !~ /^[[:space:]]*(,|и |–|-)/) break
    }
  }
  tmp = s
  while ((k = index(tmp, "tage")) > 0) {
    pre = (k > 1) ? substr(tmp, k - 1, 1) : ""
    rest = substr(tmp, k + 4)
    tmp = rest
    if (pre != "s" && pre != "S") continue
    rest = substr(rest, 1, 40)
    while (match(rest, /^[^0-9]*[0-9]+([.-][0-9]+)*[A-Za-z]?/)) {
      if (RSTART != 1) break
      if (substr(rest, 1, RLENGTH) ~ /[;:(]/) break
      out[++n] = substr(rest, 1, RLENGTH); sub(/^[^0-9]*/, "", out[n])
      rest = substr(rest, RLENGTH + 1)
      if (rest !~ /^[[:space:]]*(,|and |–|-)/) break
    }
  }
  return n
}
# этап, к которому относится заголовок записи WORKLOG; "" — не связана с планом
function link(h,   a, k, j, n, p) {
  k = tokens(h, a)
  for (j = 1; j <= k; j++) {
    n = a[j]
    if (n in known) return tstage[known[n]]
    if (n in inplan) return n
    p = parent(n); if (p in inplan) return p
  }
  k = tickets(h, a);    for (j = 1; j <= k; j++) if (a[j] in ptk) return ptk[a[j]]
  k = stagewords(h, a); for (j = 1; j <= k; j++) if (a[j] in inplan) return a[j]
  return ""
}
function isdate(s) { return s ~ /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]/ }
function firstdate(s) { return match(s, /[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]/) ? substr(s, RSTART, RLENGTH) : "" }
