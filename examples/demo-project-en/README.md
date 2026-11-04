# Bookshelf — demo project

A synthetic example: what a filled-in `docs/sdd-power/` looks like on a small project.
The code and the documentation here are demo data written for this example; there is no real product behind them.

What the example shows:

- stage 1 is closed: its task list moved into `docs/sdd-power/stages/1-catalog.md`, the plan keeps only the "— closed" heading;
- stage 2 is in progress: it has `[x]`, `[~]` and `[ ]` tasks, each with a "Basis" and a "Verification";
- stage 3 is written in broad strokes — that is what a future stage looks like before it is taken up;
- the plan tables hold an open question, a proven documentation discrepancy, a finding noticed along the way and an observation with a due date;
- LESSONS and PATTERNS follow the rules: a rule carries a "Reason", a solution carries a "Sample" in the code and what it was "Verified" by;
- WORKLOG is append-only, newest on top, and every entry carries a task number and a "Commit" field.

Check this example's tracking:

```bash
bash ../../scripts/sdd.sh validate --strict --root .
```

The Russian variant of the same example — [examples/demo-project](../demo-project).
