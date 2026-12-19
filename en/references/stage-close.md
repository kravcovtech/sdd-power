# Closing a stage

Read this when all tasks of a stage are `[x]` (`next`/`brief` will say so). Don't move on to the next stage until the ritual is complete: it is what makes a stage a unit you can come back to, and it is exactly here that the knowledge bases get filled.

1. **The stage DoD** — the commands from its line in PLAN.md, in full, not from memory of the individual tasks: the tasks may each have passed while the stage as a whole has not. A red run is a loop, not a verdict: fix and re-run until green. If it won't go green — the stage stays open and the problem goes to the user; a closed stage with a red DoD does not exist.
2. **Verification in three dimensions** (the "Verification" section of the summary). The DoD answers "does it work", verification answers "is this what we planned":
   - **completeness** — all tasks closed, all documentation requirements for the stage implemented, the edge cases from "Verification" covered;
   - **correctness** — the behaviour answers the intent of the docs, not just the letter of the check;
   - **coherence** — the decisions from WORKLOG are actually in the code: "we decided one thing, the code does another" is the most expensive finding, and tests don't see it.
   Findings: **critical** — blocks closing; **warning** — settles as a task in PLAN or a line under "Worth knowing going forward"; **proposal** — into "Improvement proposals".
3. **The summary (phase 1):** create the template with `sdd.py stage <ID> <slug>` (or the first `sdd.py close <ID> <slug>` creates it and exits with code `2` without archiving) and **fill in every section** — compressing the WORKLOG for the stage's period. The **"Stage decisions and their verdict"** section is the main entrance to the knowledge base: for every decision that shaped the stage — a sample in the code and a verdict based on the observable result (`helped` / `hurt` / `no effect` / `unclear`). Put `unclear` if several things changed at once or a single observation stands behind the conclusion: invented attribution poisons the base for every task that follows.
4. **The knowledge bases** (in detail — `references/knowledge.md`):
   - `helped` + a sample → `sdd.py pattern --signal "..." --solution "..." --sample "..." --verified "..."` (entry in `PATTERNS.md`);
   - `hurt`, or a proven documentation discrepancy → `sdd.py lesson --rule "..." --reason "..."` (entry in `LESSONS.md`, ≤ 650 chars);
   - checkable mechanically → a test/linter instead of an entry;
   - applicable to any project on this stack → `sdd.py promote --kind pattern|lesson --stack _common|<stack> --text "…"`;
   - check the budgets (LESSONS ≤ 20 rules and 20 KB, PATTERNS ≤ 25 and 10 KB) — a stage close is the best moment to consolidate.
5. **Mechanical close (phase 2):** once the summary has no `<...>` placeholders left:
   - **Atomic close + commit + tag (`tracked`):** `sdd.py close <ID> <slug> --commit` — verifies no open tasks (`[-]` deferred are allowed) and no extraneous staged files outside `docs/sdd-power/`, archives tasks into the summary, updates `TIMELINE.md`, prunes `.bak/` (keeps last 5), runs `validate`, commits `docs/sdd-power/`, and tags `stage/<ID>` on the **new** `HEAD`.
   - **Two-step close (without `--commit`):** `sdd.py close <ID> <slug>` archives and updates tracking without prematurely tagging the old `HEAD`; then `git add docs/sdd-power/ && git commit -m "chore(sdd): close stage <ID> (<slug>)"` → `sdd.py tag <ID>` (verifies `stages/<ID>-*.md` is committed in `HEAD` before tagging).
   - **In `local-only` / `team-github` / `none` modes:** `sdd.py close <ID> <slug>` completes cleanly — `stage/*` tags are neither created nor required.
6. **PLAN.md** — the discrepancy, question and finding tables must not sit in open statuses for closed tasks; confirmed documentation fixes are proposed for inclusion in the documentation itself. If `WORKLOG.md > 150 KB`, run `sdd.py compact`.
7. **Closing commit** — tracking-only commits (`docs/sdd-power/*`) are accepted automatically by `commit_guard` and `commits_report` without `[skip-sdd]`.
