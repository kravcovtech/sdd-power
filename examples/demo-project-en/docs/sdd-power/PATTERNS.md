# PATTERNS — Bookshelf

The project's verified solutions: what worked and gets reused instead of being reinvented in every task.
The counterpart of LESSONS.md: there — mistakes we don't repeat; here — solutions we do.
**Budget: up to 25 solutions and 10 KB.**

---

## Data export

- **Signal:** exporting a catalog whose size is set by the user, not by the code → **Solution:** read with a `fetchmany(500)` cursor and write to the file row by row · **Sample:** `bookshelf/export.py:12` · **Verified:** an RSS measurement of 41 MB against 86 MB on 5,000 books (WORKLOG 2026-11-03)

## Search

- **Signal:** substring search in text typed by a human (case and non-ASCII letters) → **Solution:** `LIKE ? COLLATE NOCASE` instead of `lower()` on both sides · **Sample:** `bookshelf/db.py:40` · **Verified:** `pytest tests/test_export.py::test_find_is_case_insensitive`
