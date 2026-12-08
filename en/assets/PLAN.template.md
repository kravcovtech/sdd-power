# PLAN — <project name>

Requirements source: `<path to documentation>` — snapshot of <date/version>
Last updated: <date time>

Numbers and volumes taken from the documentation reflect the state at the snapshot date. Docs changed → re-sync the plan and take a new snapshot date (with a WORKLOG entry).

Statuses: `[ ]` not started · `[~]` in progress · `[x]` done and verified · `[!]` blocked · `[-]` deferred/dropped

`[x]` goes in only on observable confirmation that it works. Not verified — stays `[~]` with a note.
Task size: roughly one commit and one working session. Doesn't fit — decompose it.
The task number is `<stage>.<N>` and is mandatory: WORKLOG.md and LESSONS.md reference a task by it, and the validator uses it to check that a work entry stands behind every checkmark. Don't reuse or reorder numbers.
"Basis" and "Verification" go either as sub-items or inline in the task line. Work requested by the user outside the docs becomes its own stage with a `Basis: user request of <date>` line under the heading: no work happens outside the plan.
A closed stage leaves only the heading with `— closed` and the marker `<!-- closed: see stages/<ID>-<name>.md, tag stage/<ID> -->` — both placed by `sdd.sh archive-tasks`; the task list moves into the summary.

---

## Stage 1. <stage name>
**Stage DoD:** <observable state after closing + the commands that verify it as a whole>

- [ ] **1.1 <task>**
  - Result: <what must work once this is done>
  - Basis: <documentation section>
  - Verification: <what will confirm it: which test, which command, which behaviour>
- [ ] **1.2 <task>**
  - Result: ...
  - Basis: ...
  - Verification: ...

## Stage 2. <stage name>
**Stage DoD:** <...>

- [ ] **2.1 <task>**
  - Result: ...
  - Basis: ...
  - Verification: ...

---

## Observations

Checks that are only waiting for a date: indexing, a position measurement in 4–6 weeks, watching a metric after a release. They don't hold a stage open: the work is done, the stage closes, and the observation lives here. When the date arrives, `brief` flags the row and a task is created in an open or a new stage.

| # | What to check and how | Task | Due | Status |
|---|---|---|---|---|
| 1 | <what to measure, where to look, what counts as success> | <task number> | <YYYY-MM-DD> | waiting for date / in task N.M / checked |

---

## Open questions

Ambiguities in the documentation that need a decision from the user. A task that depends on an open question is marked `[!]`.

| # | Question | Blocks | Status |
|---|---|---|---|
| 1 | <what is ambiguous> | <task> | awaiting answer / resolved |

---

## Documentation discrepancies

Proven errors in the documentation. Each one is a candidate for LESSONS.md.

| # | Where | What is wrong (proof) | Decision | Status |
|---|---|---|---|---|
| 1 | <docs section> | <why this is objectively an error> | <what was done or is proposed> | awaiting decision |

Statuses come only from this set: `awaiting decision` · `awaiting implementation` · `fixed` · `accounted` · `out of scope`.
`fixed`/`accounted` in the code ≠ fixed in the docs: if the docs live in the repository, note separately whether the fix reached the source.
Closed a task — check whether it also closes a row of this table.
Across all plan tables, don't reuse or reorder numbers — WORKLOG and LESSONS reference them.

---

## Noticed along the way

Problems spotted while working on something else: duplication, dead code, gaps in tests. They are not fixed on the spot — they land here and get planned separately.

| # | What was noticed | Where | Priority |
|---|---|---|---|
| 1 | <finding> | `path/file.py` | low / medium / high |

---

## Out of scope

Documentation requirements deliberately left out of the plan. This section closes the coverage check: every requirement in the docs is either in a task or here.

| # | Requirement (docs section) | Why out of scope | Whose decision |
|---|---|---|---|
| 1 | <section> | <reason> | user / default (reversible) |

---

## Improvement proposals

"I would do it differently" ideas — not documentation errors. Implemented only if the user decides to.

| # | Proposal | Why | Status |
|---|---|---|---|
| 1 | <what is proposed> | <benefit> | proposed / accepted / rejected |
