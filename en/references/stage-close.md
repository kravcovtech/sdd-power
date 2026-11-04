# Closing a stage

Read this when all tasks of a stage are `[x]` (`next`/`brief` will say so). Don't move on to the next stage until the ritual is complete: it is what makes a stage a unit you can come back to, and it is exactly here that the knowledge bases get filled.

1. **The stage DoD** — the commands from its line in PLAN.md, in full, not from memory of the individual tasks: the tasks may each have passed while the stage as a whole has not. A red run is a loop, not a verdict: fix and re-run until green. If it won't go green — the stage stays open and the problem goes to the user; a closed stage with a red DoD does not exist.
2. **Verification in three dimensions** (the "Verification" section of the summary). The DoD answers "does it work", verification answers "is this what we planned":
   - **completeness** — all tasks closed, all documentation requirements for the stage implemented, the edge cases from "Verification" covered;
   - **correctness** — the behaviour answers the intent of the docs, not just the letter of the check;
   - **coherence** — the decisions from WORKLOG are actually in the code: "we decided one thing, the code does another" is the most expensive finding, and tests don't see it.
   Findings: **critical** — blocks closing; **warning** — settles as a task in PLAN or a line under "Worth knowing going forward"; **proposal** — into "Improvement proposals".
3. **The summary:** `sdd.sh stage <ID> <slug>`, then fill it in — it compresses the WORKLOG for the stage's period. The **"Stage decisions and their verdict"** section is the main entrance to the knowledge base: for every decision that shaped the stage — a sample in the code and a verdict based on the observable result (`helped` / `hurt` / `no effect` / `unclear`). Put `unclear` if several things changed at once or a single observation stands behind the conclusion: invented attribution poisons the base for every task that follows.
4. **The knowledge bases** (in detail — `references/knowledge.md`):
   - `helped` + a sample → a line in PATTERNS.md;
   - `hurt`, or a proven documentation discrepancy → a rule in LESSONS.md;
   - checkable mechanically → a test/linter instead of an entry;
   - applicable to any project on this stack → `sdd.sh promote --kind pattern|lesson --text "…"`;
   - check the budgets (LESSONS ≤ 20 rules and 20 KB, PATTERNS ≤ 25 and 10 KB) — a stage close is the best moment to consolidate.
5. **Moving the task list:** `sdd.sh archive-tasks <ID>` — the tasks leave PLAN.md for the summary, and the plan keeps the heading with "— closed" and a link. The command refuses if the stage still has open tasks: finish, move or cancel them. A task that is only waiting for a date (indexing, a measurement in 4–6 weeks, watching a metric) does not hold the stage: move it as a row into "Observations" in PLAN.md with a date and a success criterion, and mark it cancelled in the stage with a "→ Observation #N" link (`--force` — only deliberately, with the reason in WORKLOG). A copy of the plan goes to `docs/sdd-power/.bak/`.
6. **The git tag** `stage/<ID>`. No git — note it in the summary: without a tag, the only return point is the WORKLOG dates.
7. **TIMELINE.md** — `completed`, the date, the link to the summary, "Current position" and the date under "Updated".
8. **PLAN.md** — the discrepancy, question and finding tables must not sit in open statuses for closed tasks; confirmed documentation fixes are proposed for inclusion in the documentation itself.
9. **`sdd.sh validate`** — a green run: after all the moving around, the files don't contradict each other.
