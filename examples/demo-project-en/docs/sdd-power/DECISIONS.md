# DECISIONS — Bookshelf

Chronological ledger of approved architectural, product, and UX decisions. **Append-only: newest entries on top (`sdd.py decide`).**
`locked` decisions are owner-approved — **never** change or revert them without explicit owner confirmation citing `D-NNN` and recording a replacement via `--supersedes D-NNN`.

---

| ID | Date & Time | Area | Decision & Invariant | Status | Source |
|---|---|---|---|---|---|
| D-003 | 2026-11-03 10:40 | CSV export | Streaming export via `fetchmany(500)` with `\n` line endings (`newline="\n"`) — never buffer full result with `fetchall` | locked | WORKLOG 2026-11-03 (`b41c7e9`) |
| D-002 | 2026-10-29 16:05 | Search | Case-insensitive search via `LIKE ? COLLATE NOCASE` (avoid `lower()` so SQLite can use indexes) | active | WORKLOG 2026-10-29 (`7d2a013`) |
| D-001 | 2026-10-12 09:15 | Timestamps & schema | `added_at` is set via SQLite `datetime('now')` in UTC; schema uses `CREATE TABLE IF NOT EXISTS` with no separate migration runner | locked | docs/spec.md §2, WORKLOG 2026-10-12 (`a3f19c2`) |
