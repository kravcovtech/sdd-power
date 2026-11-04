# PLAN — Bookshelf

Requirements source: `docs/spec.md` — snapshot of 2026-10-20
Last updated: 2026-11-03 10:40

Numbers and volumes taken from the documentation reflect the state at the snapshot date. Docs changed → re-sync the plan and take a new snapshot date (with a WORKLOG entry).

Statuses: `[ ]` not started · `[~]` in progress · `[x]` done and verified · `[!]` blocked

---

## Stage 1. Catalog and the add command — closed
<!-- closed: see stages/1-catalog.md, tag stage/1 -->

## Stage 2. Search and export
**Stage DoD:** `find` and `export` behave as sections 4–5 require: `python -m pytest tests/ -q` is green; `python -m bookshelf export /tmp/out.csv` on a catalog of 50,000 books keeps RSS within 90 MB (`/usr/bin/time -v`).

- [x] **2.1 Search by title and author**
  - Result: `find <query>` prints matches in the same format as `list`; case-insensitive; an empty query exits with code 2.
  - Basis: section 5 "Search"
  - Verification: `pytest tests/test_export.py::test_find_is_case_insensitive`; a manual `find ""` run → exit code 2
- [~] **2.2 Streaming CSV export**
  - Result: `export <file>` writes the headers and rows as a stream, memory does not grow with catalog size.
  - Basis: section 4 "Export"
  - Verification: `pytest tests/test_export.py::test_export_writes_header_and_rows`; an RSS measurement on 50,000 books
  - Status: the cursor and streaming writes are done, the measurement on a full catalog is not — hence `[~]`, not `[x]`
- [ ] **2.3 Exit codes and error messages**
  - Result: an unknown command, an empty query and a missing path each exit with code 2 and a hint on stderr.
  - Basis: sections 3 and 5
  - Verification: a manual run of the four scenarios + a test on the exit code

## Stage 3. Tags and selections
**Stage DoD:** a book can be tagged, `find` also searches tags, a selection by tag exports as its own CSV; `pytest tests/ -q` is green.

- [ ] **3.1 Tag filter in find**
  - Basis: section 2 (the `tags` field) — the behaviour isn't described in the docs, see "Open questions" #1
  - Verification: a test on selecting by tag
- [ ] **3.2 Export of a selection by tag**
  - Basis: sections 2 and 4
  - Verification: a test on the column set of the selection export

---

## Observations

| # | What to check and how | Task | Due | Status |
|---|---|---|---|---|
| 1 | Measure export memory on a catalog of 50,000 books after a month of real data: `/usr/bin/time -v`, success is RSS ≤ 90 MB | 2.2 | 2026-12-01 | waiting for date |

---

## Open questions

| # | Question | Blocks | Status |
|---|---|---|---|
| 1 | Section 5 names only `title` and `author` for the search, while section 2 stores `tags`. Should `find` search tags too, or does that need a separate command? | 3.1 | awaiting answer |

---

## Documentation discrepancies

| # | Where | What is wrong (proof) | Decision | Status |
|---|---|---|---|---|
| 1 | Section 3, the `export` row | The docs make the `year` column mandatory while section 2 allows `year = NULL`: with an empty year the export would fail on `str(None)` | An empty year is written as an empty string in the CSV; the discrepancy was taken into the docs by amending section 4 | fixed |
| 2 | Section 4 | "`\n` line endings" contradicts the default behaviour of `csv.writer` (`\r\n`) — on Windows the export came out with doubled line breaks | Open the file with `newline="\n"` and record that in the docs | awaiting decision |

Statuses come only from this set: `awaiting decision` · `awaiting implementation` · `fixed` · `accounted` · `out of scope`.

---

## Noticed along the way

| # | What was noticed | Where | Priority |
|---|---|---|---|
| 1 | The book line formatting is duplicated across two CLI branches — they will diverge as soon as a column is added | `bookshelf/cli.py` | medium |

---

## Out of scope

| # | Requirement (docs section) | Why out of scope | Whose decision |
|---|---|---|---|
| 1 | Section 6: concurrent access | The docs explicitly exclude it from support; SQLite in a single process is enough | default (reversible) |

---

## Improvement proposals

| # | Proposal | Why | Status |
|---|---|---|---|
| 1 | Move the search to FTS5 instead of `LIKE` | On a catalog of >100k books `LIKE '%…%'` scans the whole table | proposed |
