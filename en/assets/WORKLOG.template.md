# WORKLOG — <project name>

A journal of completed work. **Append-only: new entries go on TOP, old ones are never edited or deleted.**
If an entry turns out to be wrong — don't fix it, add a new one explaining why.

The "Commit" field is mandatory: the short SHA is the bridge between the decision journal and the repository history — it is how the exact diff behind a "why we did it this way" entry is recovered. If the tracking is kept outside git (`setup --gitignore`), that SHA is the only link between them.
"not committed" is a temporary marker: when the work reaches a commit, replace it with the SHA. This is the only edit of an old entry that is allowed. If the work will stay outside git for good, write "not committed: <why>".

An entry heading carries the task number (`12.3`), the stage ("stage 12") or the ticket from the stage heading (`DP-025`): that is how the validator sees that the work follows the plan.

If the project keeps its own task journal (client reports, `notes.md`, tickets) — WORKLOG does not retell it: an entry = decisions and reasons + a link to the task report in the "Task / report" field.

**Entry budget — about 20 lines.** "Decisions and reasons" holds only what is not obvious from the code. Whatever the diff shows is already there.

---

<!-- Entry format (new entries on top, right under this comment):

## [YYYY-MM-DD HH:MM] — <task number or ticket> <short step title>

- **Done:** <to the point, no retelling of the code>
- **Task / report:** <number and link, if the project has its own task journal: `DP-016 → reports/2026-10/DP-016.md`; otherwise delete this line>
- **Commit:** `<short SHA>` (or "committed with the code" if the entry is committed together with the code, or "not committed")
- **Verified:** <what confirms it works: a test run, command output, a manual check>
- **Decisions and reasons:** <what was chosen and why exactly this way; the "why" is what matters here, the code shows the "what">
- **Facts and measurements:** <optional: numbers that later become the basis for decisions>
- **Deviations from the plan or documentation:** <what and the justification> → <how PLAN.md was updated>
- **Closed in PLAN.md:** <which discrepancies / open questions / findings moved to a closed status; otherwise "none">
- **To the knowledge base:** <LESSONS: a rule from a mistake | PATTERNS: a verified solution with a sample | "none">

-->

<!-- Example of a filled-in entry — delete it when starting a project:

## [2026-03-12 14:30] — 1.4 CSV report export

- **Done:** implemented the `/export/csv` endpoint, streaming the result.
- **Commit:** `a3f19c2`
- **Verified:** `pytest tests/test_export.py` — 12 passed; a 40MB report export went through, memory stayed within 90MB.
- **Decisions and reasons:** streaming instead of buffering — on reports >10MB the process died with OOM when loading everything into memory.
- **Deviations from the plan or documentation:** the documentation describes a `page_size` parameter, in the real API it is called `limit` → recorded under "Documentation discrepancies" #2, fixed in place.
- **To the knowledge base:** LESSONS — don't buffer the full result before export; PATTERNS — streaming via `export/stream.py:40`.

-->
