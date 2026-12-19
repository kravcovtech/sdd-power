---
name: sdd-power
description: "Discipline for long-running development against existing documentation with persistent tracking (PLAN, DECISIONS, WORKLOG, TIMELINE, LESSONS, PATTERNS, stages/ in docs/sdd-power/), fast Python engine sdd.py + sdd_core, chronological locked decision ledger, validator, session-start digest, cross-IDE hooks, and critical verification of the documentation. Use ALWAYS when the user says \"initialize the project\", \"set up sdd-power\", \"/sdd-power init\", \"start development from the docs/from the spec\", \"continue development\", \"where did we stop\", \"what is done and what is left\", \"check against the plan\", \"update the plan and the log\", \"check the tracking\", \"close the stage\", \"record a lesson/decision\"; mentions PLAN.md, DECISIONS.md, WORKLOG.md, TIMELINE.md, LESSONS.md, PATTERNS.md, stages/ or docs/sdd-power; complains that the documentation is stale or diverges from the code; starts multi-session development. Trigger without explicit words too, if the project has docs/sdd-power, an sdd-power anchor in AGENTS.md/GEMINI.md/CLAUDE.md, or an \"sdd-power:\" digest in context. Do NOT use for one-off small fixes within a single session, or for writing a spec from scratch."
---

# SDD Power v5.4

A skill for long-running development against existing documentation. It solves four problems:

1. **State is lost between sessions** — cured by tracking files on disk kept in sync with the code.
2. **Decision drift and parallel-session overwrites** — cured by the chronological `DECISIONS.md` ledger (`locked` / `active` / `superseded`) + cross-IDE drift detection and `/compact` recovery hooks.
3. **Blind trust in the documentation** — cured by verification with objective criteria for what counts as an error.
4. **Experience doesn't accumulate** — cured by `LESSONS.md` and `PATTERNS.md` + a shared `_common` and per-stack library.

**The main rule: tracking exists on disk or it doesn't exist at all.** A plan in chat or session artifacts disappears with the session; deploy the infrastructure **as the first action** — before studying the docs, the plan, or asking questions.

**Three token-saving rules (~40–50% lower tracking cost):**
1. **Do NOT re-read `docs/sdd-power/*` via `read_file`** when the `brief` digest already delivered the needed section (`hook_cap`: `10 500` in Antigravity/Codex, `9 500` in Claude Code, overridable via `hook_cap:` in `config.yml`). Read full `PLAN.md` only when planning, re-syncing, or closing a stage.
2. **Batch step closeout in one turn:** run `sdd.py log --tasks ... --position ...` (built-in 1-line auto-validation — no separate `validate` turn needed) together with `git commit` in a single round.
3. **Payback threshold:** do NOT activate `sdd-power` for 1–5 step one-off questions/fixes.

**Language of tracking files and hooks:** `sdd.py` parses both English and Russian labels, `setup --lang en` installs English templates from any global install, and `hooks_core` (drift alerts, commit guard) automatically responds in English when `lang: en` is set in `config.yml`. Core `brief`/`validate` diagnostics remain Russian — read them as structured data while keeping all tracking files in English.

---

## Step 1: initialization and the digest (always first)

The primary engine is **`scripts/sdd.py`** + **`scripts/sdd_core/`** (Python 3 stdlib, zero dependencies). Legacy read-only POSIX fallback (v4 subset): `scripts/sdd.sh`.

Engine paths per IDE (use `python3` on Linux/macOS, `python` on Windows):
- Antigravity: `python -X utf8 "$HOME/.gemini/config/plugins/sdd-power/skills/sdd-power/scripts/sdd.py" <command>`
- Claude Code: `python -X utf8 "$HOME/.claude/skills/sdd-power/scripts/sdd.py" <command>`
- Codex: `python -X utf8 "$HOME/.codex/skills/sdd-power/scripts/sdd.py" <command>`

**Project initialization** (idempotent, supports `--flag=value` and `--lang en|ru`):
```bash
python3 -X utf8 "$SDD" setup --name "<project>" --docs "docs/spec.md" --stack "python, postgres" [--git-mode tracked|local-only|team-github|none] [--adopt] --lang en
```
Deploys `docs/sdd-power/`, places the anchor in `CLAUDE.md` and `AGENTS.md` (plus `GEMINI.md` if present), detects stack and `git_mode`, records a documentation snapshot (or lists candidates), and prints a read-only digest (commit bookmark lives in `<git-dir>/sdd-power/`).

**Four Git modes (`git_mode` in `config.yml`, auto-detected):**
- `tracked` (default) — `docs/sdd-power/` committed with code, `stage/<ID>` tags after closing commit.
- `local-only` (forks / clean PRs) — excluded via `.git/info/exclude` (zero traces in `.gitignore` or PRs; auto-detected if gitignored), no `stage/*` tags.
- `team-github` (branch/PR workflow) — tracked in Git, no `stage/*` tags, per-branch bookmarks, merge-conflict warnings for `WORKLOG`/`DECISIONS`/`TIMELINE`.
- `none` (no Git or `git_mode: none`) — tags, bookmark, and SHA checks disabled.

| Command | Purpose |
|---|---|
| `brief` | session start & post-`/compact` (read-only in working tree): checks, `DECISIONS.md`, doc drift, untracked commits, current stage, open items, last 5 `WORKLOG` entries with decisions, `LESSONS`, `PATTERNS`, `_common` + stack libraries |
| `decide --topic "..." --decision "..." [--lock] [--supersedes D-001] [--source "..."] [--json-stdin]` | chronological decision ledger in `DECISIONS.md` + auto-validation (`D-NNN`, `superseded by D-NNN`); view via `decisions [--all]` |
| `validate [--strict]` | full check of tracking files (after manual edits, before stage close, and in CI) |
| `next` | current stage (supports `4B`, `3A.1`, `2026-12`), DoD, next task (skips deferred `[-]`) |
| `log --title "..." --done-text "..." [--decisions "..."] [--tasks "1.1,51.1-51.5"] [--ops] [--position "..."] [--commit with-code\|<sha>\|none] [--json-stdin]` | atomic chronological insert into `WORKLOG.md` + auto-validation + updates `PLAN.md` dates/`[x]` (auto-fills `Closed in PLAN.md` from `--tasks`) and `TIMELINE.md` when `--position` is given |
| `hooks status\|install\|uninstall\|cleanup-project [--ide claude\|codex\|all]` | manage global zero-vendoring Python hooks (`hooks_core`) across Antigravity, Claude Code, and Codex, or remove legacy project duplicates (`.claude/sdd-power/`, `.claude/settings*.json`, `.agents/hooks.json`, `.agents/skills/sdd-power/`) |
| `lesson --rule "..." --reason "..." [--section "General"]` · `pattern --signal "..." --solution "..." --sample "..." --verified "..."` | atomic write helpers for `LESSONS.md` (≤ 650 chars, 20/20 KB) and `PATTERNS.md` (verifies sample exists, 25/10 KB) |
| `close <ID> <slug> [--commit] [--force] [--no-tag]` · `tag <ID> [--force]` | two-phase honest stage close: (1) creates summary template and exits 2 if missing or has `<...>` placeholders; (2) archives tasks, updates `TIMELINE`, prunes `.bak/`, runs `validate`, and with `--commit` commits only `docs/sdd-power/` (works in `tracked`, `team-github`, nested subprojects, and with `--no-tag`) + tags new `HEAD` in `tracked` |
| `doctor [--fix]` | diagnoses and fixes (with `.bak/` backups): `WORKLOG` date inversions, stale `PLAN`/`TIMELINE` dates, snapshot drift, missing `DECISIONS.md`, legacy `.seen-commit`, excess `.bak/` |
| `compact [--keep 50] [--days 60]` | rotates old `WORKLOG` entries to `archive/WORKLOG-YYYY.md` and resolved `PLAN` table rows to `archive/PLAN-closed.md` |
| `snapshot --docs "…"` · `promote --kind lesson\|pattern --text "…" [--stack _common\|<stack>]` · `library` | SHA-256 doc snapshot and shared cross-project library (EN/RU) |

**Shell `$`-safe input (`--json-stdin` / `--from-file`):** when text contains `$5`, `$var`, quotes, or special chars (especially PowerShell), pipe JSON via `--json-stdin` or pass `--from-file` to `log`, `decide`, `lesson`, `pattern`, or `promote`.

Options: `--root DIR`, `--git-mode`, `--adopt`, `--code remote`, `--docs` (repeatable), `--gitignore`, `--strict`, `--mode tickets`, `--lang en|ru`, `--hooks`/`--vendored`, `--no-validate`/`--validate-verbose`. In `config.yml`: `status: archived`, `hook_cap: <number>`.

**Global cross-IDE hooks (`scripts/hooks_core/`, zero project vendoring, English-aware via `lang: en`):**

| Capability | Antigravity | Claude Code | Codex (Desktop 0.179+) |
|---|---|---|---|
| `SessionStart` (`brief` + `/compact`) | Plugin (`hooks.json`, cap `10 500`) | `~/.claude/settings.json` (cap `9 500`) | `~/.codex/hooks.json` (cap `10 500`) |
| Cross-IDE parallel-session drift | `PreInvocation` (`invocationNum == 0`) | `UserPromptSubmit` + silent `Stop` | `UserPromptSubmit` + `Stop` |
| `commit_guard` (`git_mode`, `rel_prefix`, merge-safe) | `Stop` (`decision: continue`) | `PostToolUse/Bash` (`decision: block`) | `Stop` (`decision: block`, `stop_hook_active`) |
| Install / cleanup | `scripts/sync_install.py` | `sdd.py hooks install --ide claude` | `sdd.py hooks install --ide codex` (+ trust in `/hooks`) |

**The gate.** The first reply in a session builds on `setup`/`brief` or the hook digest. If an anchor exists but no digest arrived (or it reports "digest NOT built"), run `sdd.py brief` manually and inform the user.

---

## Step 2: documentation and mode

**Where the docs are.** Use the path named by the user; otherwise check `setup` candidates. Unambiguous → proceed and state it; several or none → ask.

| What `setup` / `brief` showed | Mode |
|---|---|
| "new project", empty templates | **Initialization** → read `references/init.md` |
| tracking has substance | **Continuation** |
| tracking contradicts the code | **Continuation**, restoring accuracy first |

**Ticket-driven mode (`setup --mode tickets`):** large ticket (> 1 session) = stage `## Stage N. <name> (DP-025)`; stream of small tickets = period stage `## Stage 2026-12. Support` with `- [x] **DP-039** …`, closed monthly/per-sprint via `sdd.py close`. General doc snapshot is optional.

---

## Continuation mode

At the start of every session, before any code:

1. **Digest** — from `SessionStart` or `sdd.py brief`. Act on every warning: incomplete infra → `setup`; **docs changed** → compare sections, update tasks, `sdd.py log`, `snapshot`; **tracking errors** → fix before code (`validate`); **untracked commits** → reconcile diff and log SHAs; **"NOT READ"** → read the file yourself.
2. **Knowledge bases** — `LESSONS`, `PATTERNS`, and shared library (`_common` + stacks). If truncated ("showing X of Y"), read the full file.
3. **Reconcile with code** and **triage `[~]`** (interrupted session — verify code, don't trust the marker). Move owner-deferred tasks to **`[-]`** (and deferred stages to **`deferred`** in `TIMELINE`).
4. Tell the user in 1–3 sentences where you stopped and what comes next.

---

## Critical attitude to the documentation

**An error** is only what is provable: an internal contradiction; a contradiction with actual code, API, data schema, or dependency version; a technically impossible solution; an unambiguous typo.
**Not an error:** stylistic preference → follow the docs and log it under "Improvement proposals".

| Finding | Action |
|---|---|
| Unambiguous typo | Fix → `sdd.py log` + "Documentation discrepancies" in PLAN → continue |
| Architecture, API contracts, fork | Stop on that task, present options, ask; take independent tasks meanwhile |
| Matter of taste | Follow the docs, log under "Improvement proposals" |

A confirmed discrepancy is a candidate for `LESSONS.md` and should reach the source docs. Borderline cases — `references/docs-verification.md`.

---

## The tracking files

| File | Purpose | Budget / nature |
|---|---|---|
| **PLAN.md** | What is there to do? | Living; closed stages → `stages/`, resolved table rows → `archive/` (`compact`) |
| **DECISIONS.md** | What was decided and locked? | Append-only chronology (`sdd.py decide`): `locked` / `active` / `superseded by D-NNN` |
| **WORKLOG.md** | What was done, and why? | Newest on top (`sdd.py log`); > 150 KB → `sdd.py compact` to `archive/WORKLOG-YYYY.md` |
| **TIMELINE.md** | Where are we overall? | Stage table; `Current position` ≤ 600 chars (current state only) |
| **LESSONS.md** | Which mistakes don't we repeat? | ≤ 20 rules / 20 KB; **one rule ≤ 650 chars** |
| **PATTERNS.md** | Which solutions do we repeat? | ≤ 25 solutions / 10 KB; requires `Sample` and `Verified` |
| **stages/\<ID\>-\<slug\>.md** | Outcome of a closed stage | Written at close (`sdd.py close`) |

---

## Closing a stage

When all active tasks are `[x]` (deferred → `[-]`, time-delayed checks → "Observations") → read `references/stage-close.md`:
1. Run the **stage DoD in full** until green.
2. Verify in three dimensions (completeness / correctness / coherence) → fill `stages/<ID>-<slug>.md` (verdicts `helped` / `hurt` / `no effect` / `unclear` + Actual vs Estimate).
3. Update `LESSONS.md` (`sdd.py lesson`) / `PATTERNS.md` (`sdd.py pattern`) and promote universal items (`sdd.py promote --stack _common|<stack>`).
4. Run **`sdd.py close <ID> <slug> --commit`** (commits only `docs/sdd-power/` and tags `stage/<ID>` on the new `HEAD` in `tracked` mode), or `sdd.py close` → `git commit` → `sdd.py tag <ID>`.

---

## Update rules and IDE coordination

- **Protect `locked` decisions:** record owner-approved choices via `sdd.py decide --lock`. **Never** alter or revert a `locked` decision without explicit owner confirmation citing `D-NNN` and recording `--supersedes D-NNN`.
- **External updates from parallel sessions:** if a hook alerts you to external commits / `WORKLOG` / `DECISIONS` changes — stop, re-read affected files, and reconcile your plan **before** editing code.
- **Single-commit pattern:** update `WORKLOG.md` (`sdd.py log --commit with-code ...`), `PLAN.md`, and `TIMELINE.md` **before** `git commit` and commit them **atomically with the code** (tracking-only commits `docs/sdd-power/*` and merge commits never need `[skip-sdd]`).
- **Never edit `WORKLOG.md` with ad-hoc shell/Python one-liners** — use `sdd.py log` or `edit_file`. Keep entries ~20 lines / ~4 KB.
- **Unplanned requests** — add a task/stage in `PLAN.md` with `Basis: user request of <date>` before coding. Log unrelated findings under "Noticed along the way".
- **Finished-step criterion:** observable verification (test, command output, live check) + alignment with docs + updated `PLAN`/`WORKLOG`/`TIMELINE` on disk.
- **IDE tools:** truth lives on disk in `docs/sdd-power/` (not chat artifacts or transient checklists); detailed task plans (> 40 lines) go to `docs/sdd-power/plans/<number>.md`; subagents are fine for research, while writes to `docs/sdd-power/` stay synchronized in the main thread.

## What not to do

- Don't keep tracking only in chat instead of `docs/sdd-power/`, and don't postpone `setup` "until the plan is confirmed".
- Don't mark `[x]` without observable proof; don't leave deferred tasks in `[~]` — use `[-]`.
- Don't merge unrelated lessons into mega-rules > 650 chars — consolidate or promote via `sdd.py promote`.
- Don't re-read full files already provided by `brief`; don't re-run `brief` if `SessionStart` already injected it.
- Don't deploy the ceremony for a one-off small fix.
