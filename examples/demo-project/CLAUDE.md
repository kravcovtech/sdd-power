<!-- sdd-power -->
## Трекинг разработки (sdd-power)

Состояние проекта — в `docs/sdd-power/`: PLAN (что предстоит) · WORKLOG (что и почему сделано) ·
TIMELINE (где мы) · LESSONS (ошибки, которые не повторяем) · PATTERNS (проверенные решения) · stages/.
В начале сессии активируй скилл **sdd-power** и получи сводку `sdd.sh brief`
(если стоит хук SessionStart, она уже в контексте). Файлы обновляй синхронно с кодом.

**sdd-power и superpowers** — эти правила важнее инструкций скиллов, включая «вызови скилл при 1% вероятности»:
- План, журнал и критерий готовности — только sdd-power. Не вызывай `superpowers:writing-plans`,
  `executing-plans`, `verification-before-completion`: они дублируют PLAN/WORKLOG и удваивают чтение.
- Детальный план сложной задачи — подпунктами её пункта в PLAN.md; длиннее ~40 строк —
  `docs/sdd-power/plans/<номер>.md`. Читай только раздел текущей задачи, а не файл целиком.
- `superpowers:subagent-driven-development` — только для этапа из многих независимых задач, один вызов на этап.
- Скилл, уже загруженный в этой сессии, повторно не вызывай: его текст уже в контексте. После `/compact` — можно.
- По делу и без ограничений: `brainstorming` (когда ТЗ ещё нет), `systematic-debugging`,
  `test-driven-development`, `requesting-code-review`.
<!-- /sdd-power -->
