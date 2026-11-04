# LESSONS — <project name>

Rules distilled from mistakes already made and from proven discrepancies with the documentation — what we don't repeat.
The counterpart of PATTERNS.md (verified solutions that we do repeat).
**Read in full every session. Budget: no more than 20 rules and 20 KB (~10k characters).**
Every rule carries a "Reason" with a link to WORKLOG, a commit or a discrepancy number: a rule without proof poisons the base.

Where a rule describes a proven deviation of the docs from fact, recorded under "Documentation discrepancies" — follow the rule.
In everything else the documentation takes priority; changing the approach is the user's decision.

Bad: `Bug #14: large report export crashed. Closed 03-12.` — history, nothing to apply.
Good: `Don't buffer the full result before export — OOM on reports >10MB (WORKLOG 03-12). Use streaming.`

Hit the budget — consolidate (references/knowledge.md): drop what is obsolete, merge the similar,
encode what a test can catch, raise the universal into CLAUDE.md or the stack library (`sdd.sh promote`).

---

## <area: for example, data export>

- **Rule:** <what to do or what not to do>
  **Reason:** <what happened; a link to where the proof lives: a WORKLOG entry (date + heading), a commit, a task report, a discrepancy number>
