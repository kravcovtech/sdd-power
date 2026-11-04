# LESSONS — Bookshelf

Rules distilled from mistakes already made and from proven discrepancies with the documentation — what we don't repeat.
The counterpart of PATTERNS.md (verified solutions that we do repeat).
**Read in full every session. Budget: no more than 20 rules and 20 KB (~10k characters).**

---

## Storage

- **Rule:** write time into the database with the SQLite expression `datetime('now')`, not as a string from `datetime.now()` in Python.
  **Reason:** in the first version `added_at` was written in local time without a timezone, and the `list` ordering mixed up books added before and after the clock change (WORKLOG 2026-10-12 — "1.1 SQLite schema and the add command").

## Export

- **Rule:** don't hold the full result set in memory before exporting — read it with a cursor.
  **Reason:** on 5,000 books `fetchall` gave RSS of 86 MB against 41 MB with a cursor, and the growth is linear in catalog size, while the docs require 50,000 books without memory growth (WORKLOG 2026-11-03 — "2.2 Streaming CSV export").

## Compatibility

- **Rule:** open a CSV file with an explicit `newline="\n"`.
  **Reason:** `csv.writer` writes `\r\n` by default, so on Windows the export came out with doubled line breaks — a discrepancy with section 4 of the docs (Documentation discrepancies #2).
