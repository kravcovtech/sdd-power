# DECISIONS — <project name>

Chronological ledger of architectural, product, and UX decisions. **Append-only: new entries go ON TOP (`sdd.py decide`), old entries are never deleted.**
Protects decision ordering across parallel sessions and prevents accidental rollback of owner-approved invariants.

Statuses: `locked` (owner-approved — do NOT change or roll back without explicit owner confirmation + `sdd.py decide --supersedes D-NNN`) · `active` (in force) · `superseded by D-NNN` (replaced by a newer decision)

---

| ID | Date & Time | Area | Decision & Invariant | Status | Source |
|---|---|---|---|---|---|
| D-000 | <YYYY-MM-DD HH:MM> | <area> | <what was chosen and which invariant must hold> | active | <stage / commit / session> |
