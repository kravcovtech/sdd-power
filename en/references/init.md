# Initialization mode

Read this when `setup` reported "new project" or the tracking files are still empty templates.
The infrastructure is already deployed by `setup` — the files are on disk; what follows is filling them in.

1. **Read the documentation in full, with a critical eye.** Not skimming — the whole plan is built on it. As you go, note contradictions, ambiguities and places that diverge from the actual code.
   **Check what the docs are silent about** among the things the implementation will need (error handling, extreme volumes, migration of existing data, access rights — whatever applies). An unnoticed gap surfaces in the middle of implementation, when changing the approach is expensive; a noticed one is a row under "Open questions" or a deliberate assumption in the plan.
2. **Fill in PLAN.md on disk** — edit the file, don't compose the plan in your reply. Stages and tasks with references to documentation sections ("Basis"). The reference is what makes it possible to re-check a task when the docs change.
   - **Coverage in both directions:** every documentation requirement is either covered by a task or recorded under "Out of scope" with a reason. Task references guarantee "every task is based on the docs", but not "the whole of the docs is broken down into tasks".
   - **Stage DoD:** the observable state of the project after the stage closes, verifiable by commands. A criterion for the whole, not the sum of the checkmarks.
   - **Number and granularity:** the `<stage>.<N>` number is mandatory — WORKLOG and LESSONS reference it and the validator checks against it. One task ≈ one commit and one session; more than that — decompose it right away, otherwise the task hangs in `[~]` for months.
   - Write future stages in broad strokes: their DoD and "Verification" are a warning rather than an error until the stage is taken up.
3. **Fill in TIMELINE.md** — one row per stage. Record the documentation snapshot: `sdd.py snapshot --docs "<files>"` and the same date in the PLAN.md header ("snapshot of …"). From that point on, `brief`/`check` notice documentation changes by themselves.
4. **Record the problems you found** under "Documentation discrepancies" and "Open questions". Questions whose answer changes the architecture or the data model must be discussed with the user before the plan is confirmed — one at a time, in decreasing order of impact. Before any code the answers are almost free; afterwards each one costs a rework.
5. **The first WORKLOG entry** — "tracking deployed, plan built from such-and-such docs": the number of stages, tasks and discrepancies. A session may break off while the plan is being confirmed; after this entry the next one doesn't start from scratch.
6. **`sdd.py validate`** — fix the errors (a stage without a DoD, a stage without a TIMELINE row, a task without a number). A plan with structural errors is not shown.
7. **Show the plan to the user and wait for confirmation.** Decisions first: start with what is most likely to be changed (the data model, interfaces, user flows), mechanics last. A task whose criterion is "I'll know it when I see it" (interface, texts, visuals) starts with a cheap prototype to get the user's reaction.

**There is no documentation at all** — say so plainly: the skill works *from* docs. The fork: either the user brings a spec, or the two of you capture the requirements on at least one page and that becomes the source. Keep tracking without a requirements source only if the second path is chosen — otherwise "Basis" on tasks is empty and the coverage check loses its meaning.

**An existing project / fork (with or without Git) — `sdd.py setup --adopt`:**
1. Pick the Git mode (`--git-mode`):
   - `tracked` — solo/owned repo, tracking committed alongside code;
   - `local-only` — fork, upstream repo, or clean PR diffs (writes `docs/sdd-power/` into `.git/info/exclude`, zero traces in `.gitignore` or PRs);
   - `team-github` — team branch/PR workflow (in Git, no `stage/*` tags, per-branch bookmarks, merge-conflict warnings);
   - `none` — project without Git (or tracking decoupled from Git).
2. Run `sdd.py setup --adopt --git-mode <mode> [--docs "..."]`: it automatically sets `strict_since = today`, initializes the commit bookmark in `<git-dir>/sdd-power/` at `HEAD` (when Git is present), and prints an adoption summary of recent commits, top-level code directories, and fork artifacts (upstream `stage/*` tags, vendored `.claude/sdd-power/`, nested `*/docs/sdd-power/`).
3. Build the plan from the docs *and* the actual code. What was done before you becomes **Stage 0 "Initial state"** with `[x]` tasks whose "Verification" states what confirms that it works now (a test, a run). Not confirmed — `[~]` with a "not verified" note.
