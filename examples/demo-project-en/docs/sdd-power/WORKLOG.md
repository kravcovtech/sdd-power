# WORKLOG — Bookshelf

A journal of completed work. **Append-only: new entries go on TOP, old ones are never edited or deleted.**
If an entry turns out to be wrong — don't fix it, add a new one explaining why.

The "Commit" field is mandatory: the short SHA is the bridge between the decision journal and the repository history.
"not committed" is a temporary marker: when the work reaches a commit, replace it with the SHA.

---

## [2026-11-03 10:40] — 2.2 Streaming CSV export

- **Done:** `export_csv` writes rows from the `iter_books` cursor (`fetchmany(500)`), with the headers as a separate first line.
- **Commit:** `b41c7e9`
- **Verified:** `pytest tests/test_export.py -q` — 2 passed; exporting 5,000 books: RSS 41 MB against 86 MB with `fetchall`.
- **Decisions and reasons:** `fetchmany` with a step of 500 instead of row-by-row `fetchone` — on 5,000 books the row-by-row variant took 3.4 s against 0.9 s at the same memory; 500 is the first step where the time stopped dropping.
- **Facts and measurements:** 5,000 books — 0.9 s / 41 MB; 50,000 books not measured yet (a real volume is needed) → row 1 under "Observations".
- **Deviations from the plan or documentation:** the docs require `\n` line endings while `csv.writer` writes `\r\n` by default → we open the file with `newline="\n"`, recorded under "Documentation discrepancies" #2.
- **Closed in PLAN.md:** none — the task stays `[~]` until the measurement on a full catalog.
- **To the knowledge base:** PATTERNS — export through a cursor, sample `bookshelf/export.py:12`.

## [2026-10-29 16:05] — 2.1 Search by title and author

- **Done:** `find` searches a substring in `title` and `author` via `LIKE ? COLLATE NOCASE`; an empty query exits with code 2 and a hint on stderr.
- **Commit:** `7d2a013`
- **Verified:** `pytest tests/test_export.py::test_find_is_case_insensitive` — passed; a manual `find ""` run → exit code 2.
- **Decisions and reasons:** `COLLATE NOCASE` instead of `lower()` on both sides — `lower()` stops SQLite from using the index and mangles non-ASCII case in builds without ICU.
- **Closed in PLAN.md:** task 2.1 → `[x]`.

## [2026-10-21 18:20] — stage 1 closed: summary, tag, task list moved

- **Done:** the stage DoD was run in full, `stages/1-catalog.md` filled in, the `stage/1` tag placed, the task list moved out of PLAN.md.
- **Commit:** `3c90f52`
- **Verified:** `pytest tests/ -q` — 2 passed; `sdd.sh validate` — 0 errors.
- **Decisions and reasons:** the schema is created on every connection via `CREATE TABLE IF NOT EXISTS` — the docs explicitly rule out a separate migration mechanism (section 2).
- **Closed in PLAN.md:** discrepancy #1 → "fixed".
- **To the knowledge base:** LESSONS — don't store the added-at date as a string from `datetime.now()` without a timezone.

## [2026-10-12 09:15] — 1.1 SQLite schema and the add command

- **Done:** the `books` table, a connection with `row_factory`, the `add` command with `title` and `author` required.
- **Commit:** `a3f19c2`
- **Verified:** a manual `add`/`list` run on an empty database; the `bookshelf.db` file is created on first run.
- **Decisions and reasons:** `added_at` is filled by the SQLite expression `datetime('now')` — the time comes from a single source and is always UTC.
- **Closed in PLAN.md:** task 1.1 → `[x]`.
