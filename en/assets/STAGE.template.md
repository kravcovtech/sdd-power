# Stage <ID> — <name>

**Status:** completed <YYYY-MM-DD> · **Tag:** `stage/<ID>` · **Commits:** `<sha>..<sha>`

The closing summary of a stage: written once at closing, **compressing** the WORKLOG entries of that period. After closing, this file is what gets read — not the worklog feed.

## What was done

- <the outcome, to the point: what works now; not a retelling of every step>

## Stage decisions and their verdict

The verdict follows the observable result, not the fact that a decision "looks right".
`helped` + a sample in the code → a candidate for PATTERNS.md · `hurt` → a candidate for LESSONS.md ·
`no effect` / `unclear` (several changes at once, one observation) → does not go into the knowledge base.

- <decision> — sample: `<path or sha>` — verdict: helped | hurt | no effect | unclear — basis: <test, measurement, WORKLOG entry>

## Deviations from the documentation

- none | <what and why, link to the discrepancy number in PLAN.md>

## How to verify

```
<the stage DoD commands from PLAN.md: tests, a run, a manual scenario>
```

<what exactly these commands prove; the actual result of the run at closing>

## Verification

- **Completeness:** <all tasks and documentation requirements for the stage are closed; edge cases covered>
- **Correctness:** <behaviour answers the intent of the docs, not just the letter of the check>
- **Coherence:** <the decisions from WORKLOG are actually reflected in the code>

## Worth knowing going forward

- <local gotchas and conventions for neighbouring stages that don't amount to a project-wide rule>
- <any deferred tail — why, and where it is recorded (a task in PLAN.md, a finding, an open question)>
