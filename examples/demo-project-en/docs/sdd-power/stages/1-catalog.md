# Stage 1 — Catalog and the add command

**Status:** completed 2026-10-21 · **Tag:** `stage/1` · **Commits:** `a3f19c2..3c90f52`

The closing summary of a stage: written once at closing, **compressing** the WORKLOG entries of that period. After closing, this file is what gets read — not the worklog feed.

## What was done

- The catalog is stored in the SQLite file `bookshelf.db`; the `books` schema is created on the first connection.
- The `add` and `list` commands work: adding with `title` and `author` required, output by `added_at` descending.
- The connection returns rows as `sqlite3.Row`, so fields are addressed by name throughout the code.

## Stage decisions and their verdict

- `datetime('now')` on the SQLite side instead of time from Python — sample: `bookshelf/db.py:20` — verdict: helped — basis: the `list` ordering stopped depending on the local timezone (WORKLOG 2026-10-12)
- `CREATE TABLE IF NOT EXISTS` on every connection instead of separate migrations — sample: `bookshelf/db.py:5` — verdict: helped — basis: section 2 of the docs explicitly rules out migrations; `pytest tests/ -q` on an empty database is green
- `row_factory = sqlite3.Row` — sample: `bookshelf/db.py:17` — verdict: unclear — basis: it changed together with the schema, there is no separate observation

## Deviations from the documentation

- Section 3 makes the `year` column mandatory while section 2 allows `NULL` → an empty year is written as an empty string in the export, see "Documentation discrepancies" #1 in PLAN.md (status "fixed", the amendment landed in section 4 of the docs).

## How to verify

```
python -m pytest tests/ -q
python -m bookshelf add "House of Leaves" "Mark Danielewski" 2000 && python -m bookshelf list
```

The tests cover the schema and the output format; the manual run proves the database is created in an empty directory. At closing: 2 passed, `list` printed the added book.

## Verification

- **Completeness:** tasks 1.1–1.3 closed, the requirements of sections 2 and 3 for `add`/`list` implemented; the "empty `year`" edge case covered.
- **Correctness:** the output order answers the intent of section 3 ("recently added first"), not just the letter of the check.
- **Coherence:** the `datetime('now')` decision is actually in the code (`bookshelf/db.py:20`); no time is built in Python.

## Worth knowing going forward

- Search and export work with the same `sqlite3.Row` — don't replace `row_factory`, or the by-name access in `export.py` breaks.
- Deferred: the duplicated book-line formatting in the CLI → "Noticed along the way" #1 in PLAN.md.

## Stage composition

An archive of the stage tasks from PLAN.md — the numbers are kept verbatim; WORKLOG and LESSONS reference them.

- [x] **1.1 SQLite schema and the add command**
  - Result: `add` adds a book, the database is created on first run.
  - Basis: sections 2 and 3
  - Verification: a manual `add` + `list` run on an empty database
- [x] **1.2 The list command**
  - Result: all books printed by `added_at` descending.
  - Basis: section 3
  - Verification: a run on three books, the order matches the order they were added
- [x] **1.3 Row access by field name**
  - Result: `row_factory = sqlite3.Row`, fields addressed by name.
  - Basis: section 2
  - Verification: `pytest tests/ -q`
