# Knowledge base: mistakes and verified solutions

Read this when writing into LESSONS.md or PATTERNS.md, when you hit a budget, when closing a stage, or when raising an entry into the shared library.

## Three levels

| Where | What | Who reads it | Budget |
|---|---|---|---|
| `LESSONS.md` | project mistakes → rules of the form "don't do X, because Y" | every session, in full (in the hook — the "Rule" lines) | 20 rules, 20 KB |
| `PATTERNS.md` | the project's verified solutions → "in situation X we do Y, the sample is here" | every session (the brief digest) | 25 solutions, 10 KB |
| stack library `~/.claude/sdd-power/library/<stack>/INDEX.md` | both of the above, shared across all projects on that stack | the brief digest of any project on that stack | 40 lines per section |

The budgets are not a formality: a file that is read every session is paid for every session, and an overgrown dump dilutes attention — the rules stop taking effect. The validator checks size in KB, not in lines: long lines don't get around the budget.

## Proof is mandatory

An entry without proof is an opinion, and in the knowledge base an opinion does harm: later tasks will take it for fact.
- **LESSONS:** a rule has a `**Reason:**` with a link to WORKLOG, a commit or a discrepancy number.
- **PATTERNS:** a solution has a `Sample` (path:line or SHA — the details live in the code, not in a retelling) and `Verified` (a test, a measurement, a run).
- The verdict follows the observable result. If several things changed at once, or a single observation stands behind the conclusion, that is `unclear` and it does not go into the base: narrow the conclusion down to what the entry actually shows, or drop it.
- A solution ending up in the final code does not by itself prove that it is what helped.
- The link leads to where the proof actually is. "WORKLOG 2026-10-20", when the only WORKLOG entry for that date is about deploying the tracking, is not proof; reference the task report, the commit or the discrepancy number.

## LESSONS.md: rules, not a bug journal

Bad: `Bug #14: export crashed on large reports. Closed 03-12.`
Good: `Don't buffer the full result before export — OOM on reports >10MB (WORKLOG 03-12). Use streaming.`

**When to write.** Having closed a bug or resolved a discrepancy with the docs, ask: could this mistake repeat somewhere else in the project? If there is a generalizable rule — write it. A one-off typo or accident — WORKLOG is enough.

## PATTERNS.md: solutions we repeat

**When to write.** The solution worked (verdict `helped` in the stage summary, or confirmed by a test or measurement) and the situation will recur: an import format, an integration approach, a layout technique, a retry scheme. Write the signal as a *situation*, not a topic: "CSV import from 1C with Cyrillic", not "import".
Too general ("write tests") is useless; too specific ("field X in file Y") won't fire again. Aim in between.

## The consolidation ladder (shared by both bases)

Hit the budget — consolidate first, then add:
1. **Drop what is obsolete** (the code was rewritten, the docs were fixed) — with a note in WORKLOG explaining why.
2. **Merge** entries about one class of mistake or one situation.
3. **Encode what is checkable.** A rule whose violation can be caught mechanically shouldn't live as text: a test, a linter, a CI check — then delete the entry with a reference to the check. Text is for rules of judgement.
4. **Raise the universal:** project-wide → `AGENTS.md`/`CLAUDE.md` (picked up automatically); for all projects on the stack or `_common` → `sdd.py promote`.
5. If an entry can neither be generalized nor dropped — it displaces a weaker one: priority goes to the one whose mistake costs more.

## The shared stack library

```bash
python -X utf8 "$SDD" promote --kind lesson  --stack _common --text "signal → rule (reason)"
python -X utf8 "$SDD" promote --kind pattern --stack python  --text "signal → solution (sample: project/path)"
python -X utf8 "$SDD" library                       # show _common + the library for the project's stack
```

A PATTERNS sample is a path inside the project or a SHA; a temporary folder (scratchpad, Temp) won't do — the validator catches that. Code that lives only on a server — `setup --code remote`: path existence is then not checked.

The stack is set by `setup --stack <name>` (or detected automatically: django, chrome-mv3, php, node, python). The library path is `~/.claude/sdd-power/library/<stack>/INDEX.md`, overridable via the `SDD_LIBRARY` variable. Raise only what was confirmed in a project and does not depend on its specifics; delete the project-level entry after raising it, so you don't pay for it twice. The command does not add duplicates.
