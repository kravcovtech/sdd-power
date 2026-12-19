# SDD Power

*[Русская версия](README.md)*

A skill for Antigravity, Claude Code, and Codex: discipline for long-running development against existing project documentation — with persistent state tracking, a locked decision ledger (`DECISIONS.md`), a validator, cross-IDE hooks, bases of accumulated experience, and critical verification of the documentation itself.

It's for work that doesn't fit in a single session: the agent comes back to the project a week later with an empty context and has to understand within a minute what's done, what's left, why a particular decision was made, and which rakes have already been stepped on here.

**Version 5.4** — modular shared core `scripts/sdd_core/` (single source of truth for `sdd.py` and `hooks_core/`), **bilingual EN/RU `hooks_core` messages**, reliable Cyrillic/non-ASCII nested subprojects (`-c core.quotepath=false`), clean merge-commit exemption and strict `local-only` matching in `commit_guard`, `setup --lang en` working from any global install, `close --commit` for `--no-tag`/`team-github`/nested subprojects, fast `setup` pruning `node_modules`/`.venv`, `--flag=value`, Windows CI matrix, and `DECISIONS.md` in both demo projects. Built on v5.3 (cross-IDE parity for Antigravity / Claude Code / Codex, `sdd.py hooks`, token optimization). See also the [demo project](examples/demo-project-en), [CI check](examples/ci), and [CHANGELOG.md](CHANGELOG.md).

## The four problems it solves

**State is lost between sessions.** The context resets. A week later neither the agent nor the human remembers where they stopped or why that approach was chosen. The cure is tracking files updated at the same moment as the code — not "later".

**Decision drift and parallel-session overwrites.** When multiple sessions (even across different IDEs) touch the same repo, or a session compacts context via `/compact`, stale plans can revert already approved decisions. The cure is the append-only `DECISIONS.md` ledger (`locked` / `active` / `superseded`) paired with cross-IDE sync hooks (`PreInvocation` / `UserPromptSubmit`).

**Blind trust in the documentation.** Documentation is written by people; it goes stale and contains errors. An agent that executes faulty docs literally produces bugs that are hard to explain afterwards. The cure is a verification protocol with an objective criterion: an error is only what can be proven by a code fragment, two contradicting paragraphs, or a runtime failure. "I would do it differently" is not an error and goes into "Improvement proposals".

**Experience doesn't accumulate.** The same mistakes repeat, good solutions get reinvented in every task. The cure is two bases: LESSONS (mistakes we don't repeat) and PATTERNS (solutions we do), plus a shared per-stack library across all projects.

All three only work together with discipline. One "I'll write it up later" and the files can no longer be trusted, which makes them useless. Hence the main rule: **the tracking exists on disk or it doesn't exist at all.** A plan laid out in the chat disappears with the session — which is why in v4 that rule is backed by a hook, not just by prose.

## How it works

State lives in `docs/sdd-power/`. The roles of the files don't overlap — that's the protection against the same thing sprawling across three places:

| File | Answers the question | Nature |
|---|---|---|
| `PLAN.md` | What is there to do? | Living document, rewritten |
| `DECISIONS.md` | What was decided, when, and what must not be reverted? | Append-only chronological ledger (`locked`/`active`/`superseded`) |
| `WORKLOG.md` | What was done, and why? | Append-only, newest on top |
| `TIMELINE.md` | Where are we overall? | Table of stages |
| `LESSONS.md` | Which mistakes don't we repeat? | Curated, ≤ 20 rules / 20 KB |
| `PATTERNS.md` | Which solutions do we repeat? | Curated, ≤ 25 solutions / 10 KB |
| `stages/<ID>-<name>.md` | What does a closed stage amount to? | Written once, at closing |

By default the directory is **versioned together with the code** (`git_mode: tracked`): the files survive a fresh clone, colleagues can see them, and they roll back with the branch. Four `git_mode` values are supported: `tracked` (solo/local git), `local-only` (`setup --git-mode local-only` writes to `.git/info/exclude` with zero traces in `.gitignore` or PRs; or `setup --gitignore`), `team-github` (branch/PR workflow without `stage/*` tags and with merge-conflict checks), and `none` (projects without git).

The decisions that separate this from "keep a TODO file":

- **The infrastructure is deployed as the first action** — before studying the docs, before the plan, before the questions. The first reply of a session contains the output of `setup` or `brief`: talking about created files does not substitute for created files.
- **A session starts with a digest, not with reading everything.** `brief` returns the tracking problems, documentation drift, commits that bypassed the tracking, the current stage, the next task, lessons and solutions for roughly one third of the volume of reading the files in full. The whole of PLAN.md is opened when planning, re-syncing and closing a stage.
- **Rules that can be checked mechanically became a check.** `validate` parses the content: a stage without a DoD, a stage in the plan without a TIMELINE row, "completed" without a summary, an `[x]` task whose number is never mentioned in WORKLOG, work outside the plan, dates out of sync, knowledge-base budgets in kilobytes. Errors are fixed before any code; warnings are triaged.
- **Global hooks make the discipline unskippable across all 3 IDEs.** `sdd.py hooks install --ide claude|codex|all` installs global Python hooks (`SessionStart`, cross-IDE parallel-session drift detection, and `commit_guard`) with zero vendored `.claude/sdd-power/` files in project repos. Check parity via `sdd.py hooks status` and remove legacy project vendoring via `sdd.py hooks cleanup-project`.
- **Nothing enters the knowledge base without proof.** A rule in LESSONS carries a reason linking to WORKLOG, a commit or a discrepancy; a solution in PATTERNS carries a sample in the code (`path:line` or a SHA) and what verified it. A solution ending up in the final code proves nothing by itself; "several things changed at once" is `unclear` and does not go into the base.
- **The strongest form of consolidation is turning a rule into a check.** What a test, a linter or CI can catch shouldn't live as text betting on a future session's memory.
- **Documentation drift is caught by hashes.** `snapshot` records the paths and SHA-256 of the docs; every session `brief` says which file changed and demands a plan re-sync.
- **Coverage is checked in both directions.** Every task references a documentation section, and every documentation requirement is either covered by a task or explicitly moved to "Out of scope" with a reason.
- **The stage DoD is verified by commands**, not by a sum of checkboxes, and is complemented by verification in three dimensions: completeness, correctness, coherence ("we decided one thing, the code does another" is the most expensive finding, because tests don't see it).
- **PLAN doesn't accumulate history.** At stage close `archive-tasks` moves the task list into the summary, leaving the heading with a link; task numbers are kept verbatim, so references from WORKLOG and LESSONS keep working.
- **Scope is held.** Duplication and dead code noticed along the way become a task in PLAN.md, not part of the current diff.
- **Old projects are picked up with one command.** `setup` collects tracking files from earlier versions, places the `<!-- sdd-power -->` anchor in CLAUDE.md (which activates the skill even in a session where the user's phrasing didn't trigger it) and switches the newer WORKLOG checks on from the current date, so old entries don't turn red.

## What it gives you in practice

- **A session starts with work, not archaeology.** The digest arrives in context via the hook — the agent immediately knows the stage, the next task and the open questions instead of re-reading files or, worse, guessing.
- **A shorter context is cheaper and more accurate.** The digest instead of a full read saves about two thirds of the volume at startup, and SKILL.md in v4 is half as long: details load on demand. The freed context goes to the task.
- **A checkmark means work.** `[x]` goes in only on observable confirmation, and the commit hook keeps the code and the journal from drifting apart. The tracking can be trusted — otherwise it's worse than not having it.
- **A decision doesn't have to be remembered.** A month later "why is it like this here" is answered by WORKLOG with the SHA, and "what was in stage 2" by a 40-line summary instead of ten chronological entries.
- **Mistakes don't repeat and solutions aren't reinvented.** LESSONS and PATTERNS are read every session; what is common to the stack is raised into the library and works on the next project already.
- **Errors in the spec are found before implementation, not after.** The critical pass over the docs at the start and the hash snapshot mean discrepancies become findings in the plan rather than bugs in the code.
- **An interrupted session doesn't cost a rework.** The state is on disk, unclosed `[~]` items are triaged at the start of the next session, and work continues from the break.
- **Manual work done outside the agent isn't lost.** Commits without a journal entry show up in every digest until they're accounted for — the bookmark only moves across accounted commits.

## Commands

One idempotent script does everything — it never overwrites existing files:

```bash
SDD=~/.claude/skills/sdd-power/scripts/sdd.py

python -X utf8 "$SDD" setup --name "Project" --docs "docs/spec.md" --git-mode tracked --adopt   # initialize / adopt existing repo
python -X utf8 "$SDD" brief                      # read-only digest: checks, DECISIONS, stage, next task, lessons, patterns
python -X utf8 "$SDD" validate                   # full tracking validation
python -X utf8 "$SDD" next                       # current stage (incl. 4B), DoD, next task, WORKLOG draft
python -X utf8 "$SDD" log --title "1.1 Feature" --done-text "..." --tasks "1.1" --commit with-code   # atomic WORKLOG entry
python -X utf8 "$SDD" decide --topic "API" --decision "..." --lock   # locked decision in DECISIONS.md
python -X utf8 "$SDD" lesson --rule "..." --reason "..."             # add lesson to LESSONS.md
python -X utf8 "$SDD" pattern --signal "..." --solution "..." --sample "a.py:10" --verified "pytest"
python -X utf8 "$SDD" close 2 auth --commit      # two-phase stage close + commit docs/sdd-power/ + tag stage/2
python -X utf8 "$SDD" tag 2                      # create stage/2 tag after manual close commit
python -X utf8 "$SDD" doctor --fix               # auto-fix date inversions, stale headers, legacy .seen-commit
python -X utf8 "$SDD" hooks status               # global hooks parity across Antigravity / Claude Code / Codex
python -X utf8 "$SDD" hooks install --ide all    # install global hooks into ~/.claude/settings.json & ~/.codex/hooks.json
python -X utf8 "$SDD" hooks cleanup-project      # remove legacy project .claude/sdd-power/ vendoring safely
python -X utf8 "$SDD" compact                    # rotate old WORKLOG entries and closed PLAN table rows
python -X utf8 "$SDD" snapshot --docs "docs/spec.md"   # record a documentation snapshot
python -X utf8 "$SDD" promote --kind pattern --stack _common --text "…"   # raise into shared library
python -X utf8 "$SDD" library                    # show the stack library
```

The project root comes from `git rev-parse --show-toplevel`, otherwise the current directory; set it explicitly with `--root DIR`. The `--strict` option returns exit code 1 on errors — for CI. The agent calls the script itself; you need it by hand only to pick up an old project once.

Without bash the skill works in manual mode — SKILL.md holds the same steps as ordinary commands, but the digest, the validator and drift detection won't be available.

## What it doesn't do

- This is a discipline, not an autopilot. The files are worth exactly as much as the honesty they're filled in with; an agent that marks `[x]` without verifying breaks the system faster than not having it.
- The validator checks structure and consistency, not meaning. It catches a stage without a DoD and a checkmark without a worklog entry, but it can't tell an honest entry from an invented one.
- The commit hook catches commits made from Antigravity, Claude Code, and Codex sessions (`Stop` / `PostToolUse/Bash`). Manual work done outside the IDE is caught by the `brief` digest — a list of commits with no journal entry.
- It doesn't replace documentation and won't write it for you. With no coherent source of requirements there's nothing to build a plan on.
- It doesn't settle architectural forks by itself. Questions whose answer changes the data model are escalated to the user before any code.
- It's overkill for a one-off small fix in a single session — no need to deploy the ceremony.

## Installation

The English version is a self-contained copy of the skill in `en/` (templates, references, scripts and tests) and is installed by copying that directory:

```bash
git clone https://github.com/kravcovtech/sdd-power.git /tmp/sdd-power \
  && cp -r /tmp/sdd-power/en ~/.claude/skills/sdd-power \
  && chmod +x ~/.claude/skills/sdd-power/scripts/sdd.sh
```

Windows (PowerShell):

```powershell
git clone https://github.com/kravcovtech/sdd-power.git $env:TEMP\sdd-power
Copy-Item -Recurse "$env:TEMP\sdd-power\en" "$env:USERPROFILE\.claude\skills\sdd-power"
```

For a single project, copy `en/` to `.claude/skills/sdd-power` inside the repository instead. To update, repeat the copy.

Restart Claude Code. The skill triggers on phrases like "initialize the project", "start development from the docs" or "pick up where we stopped", and also whenever the project already has a `docs/sdd-power/` directory or the anchor in CLAUDE.md.

## How to use it

**First session** — initialization:

> Initialize the project from the documentation in `docs/`

As its first action the agent runs `setup`: deploys `docs/sdd-power/`, places the anchor in CLAUDE.md, detects the stack, records a documentation snapshot and offers the hooks. Then it reads the documentation with a critical eye, decomposes the requirements into stages and numbered tasks, shows the discrepancies and open questions it found — and waits for you to confirm the plan before the first line of code.

**Every session after** — continuation:

> Continue development

The digest arrives in context by itself (if the hooks are installed). The agent reconciles the files with the actual state of the code, deals with unclosed `[~]` items, and tells you in two sentences where you stopped and what comes next.

Useful phrases: "check against the plan", "check the tracking", "record progress", "where did we leave off", "close the stage", "record a lesson", "record a solution".

## Picking up an existing project

If development is already under way and there's no tracking, or it sits at old paths:

```bash
python3 -X utf8 ~/.claude/skills/sdd-power/scripts/sdd.py setup --root /path/to/project --docs "docs/spec.md" --adopt --lang en
python3 -X utf8 ~/.claude/skills/sdd-power/scripts/sdd.py validate --root /path/to/project
```

`setup` is idempotent: it collects files from earlier versions of the skill, creates what's missing and clobbers nothing. On a real project `validate` usually finds genuine defects right away — a stage without a DoD, a closed task with no trace in the worklog.

## What filled-in tracking looks like

[`examples/demo-project-en`](examples/demo-project-en) is a synthetic "Bookshelf" project (demo data, not anyone's real code) with a complete `docs/sdd-power/`: stage 1 closed with a summary and its task list moved, stage 2 in progress with `[x]`, `[~]` and `[ ]`, stage 3 in broad strokes, `DECISIONS.md` with `locked`/`active` invariants, filled-in tables of discrepancies, questions, findings and observations, LESSONS with a "Reason" and PATTERNS with a "Sample" in the code. The Russian twin is [`examples/demo-project`](examples/demo-project).

The example is useful two ways: read it before setting up tracking of your own, and run the validator on it to see what clean output looks like:

```bash
python3 -X utf8 scripts/sdd.py validate --strict --root examples/demo-project-en
```

Both demo projects are checked by this repository's CI (on both Linux and Windows), so the example never drifts from the scripts.

## Checking the tracking in CI

`sdd.py validate --strict` returns exit code 1 on errors — so it can be a pipeline step next to the tests: a PR with code and broken tracking is visible immediately rather than a month later. Ready-made templates are in [`examples/ci/`](examples/ci): GitHub Actions, GitLab CI and a local pre-commit, with two ways to wire it up (copy `scripts/sdd.py` + `scripts/sdd_core/` into your repository, or clone the skill on the fly). For Python-less environments, a legacy read-only POSIX fallback `scripts/sdd.sh` + `*.awk` (v4 subset) remains available.

The step only makes sense if the tracking is versioned (`tracked` or `team-github`): with `local-only` / `--gitignore` there will be no files in CI.

## Languages

The Russian version lives at the repository root, the English one in `en/`; each keeps its files in its own language, and the parsing is bilingual: `## Этап` and `## Stage`, `**DoD этапа:**` and `**Stage DoD:**`, `Основание`/`Basis`, `**Коммит:**`/`**Commit:**`, the statuses `в работе`/`in progress` — one codebase understands both. `setup` detects the project's language from the templates and records it in `config.yml` (`--lang en|ru` works from any global install); file markers, anchors, and **`hooks_core` messages** (`commit_guard` and parallel-session drift alerts) follow the project language.

What's missing: **CLI diagnostics (`brief`, `validate`) remain Russian** — a deliberate trade-off (for the agent this output is structured data, not a UI; your tracking files and hook alerts stay in your project's language).

## Repository layout

```
.
├── README.md                         # Russian
├── README.en.md                      # English
├── CHANGELOG.md                      # what changed between versions and why
├── LICENSE
├── SKILL.md                          # the core: modes, protocol, update rules (Russian, v5.4)
├── antigravity/                      # Antigravity plugin (plugin.json, hooks.json, thin shims)
├── scripts/
│   ├── sdd.py                        # primary CLI engine (Python 3 stdlib, zero dependencies)
│   ├── sdd_core/                     # shared core (common.py, parsers.py, hooks_cli.py)
│   ├── hooks_core/                   # cross-IDE hooks (state.py, guard.py, adapters/{antigravity,claude_code,codex}.py)
│   ├── sync_install.py               # syncs repo to en/scripts/ and all 3 IDEs
│   ├── sdd.sh + *.awk                # legacy POSIX fallback (v4 subset)
│   └── hooks/commit-guard.sh         # legacy bash hook for --vendored
├── assets/                           # tracking file templates (PLAN, DECISIONS, WORKLOG, TIMELINE, LESSONS, PATTERNS, STAGE)
├── references/                       # loaded on demand (init, knowledge, stage-close, docs-verification)
├── tests/
│   ├── test_sdd_v5.py                # engine regression tests (v5.0–v5.2)
│   ├── test_hooks_parity.py          # cross-IDE hook parity tests (v5.3)
│   ├── test_audit_v54.py             # audit regression tests (v5.4)
│   └── run.sh                        # legacy bash/awk tests
├── examples/
│   ├── demo-project/                 # demo data: a filled-in docs/sdd-power (RU, incl. DECISIONS.md)
│   ├── demo-project-en/              # the same in English
│   └── ci/                           # tracking-step templates: Actions, GitLab, pre-commit
├── .github/workflows/ci.yml          # Linux + Windows tests, scripts/ parity check, validate --strict on demos
└── en/                               # the self-contained English copy of the skill (v5.4)
    ├── SKILL.md
    ├── assets/
    ├── references/
    ├── scripts/                      # a byte-for-byte copy of root scripts/ (verified in CI)
    └── tests/
```

The Russian version sits at the root so that a plain `git clone` into `~/.claude/skills/` installs it directly.

`references/` is loaded only when needed: `init.md` (initialization mode in detail), `knowledge.md` (the knowledge bases: proof, budgets, consolidation), `stage-close.md` (the stage-closing ritual), `docs-verification.md` (borderline cases: a documentation error or a matter of taste).

## Roadmap

- [x] Branch/PR team tracking (`git_mode: team-github`, merge-conflict checks, per-branch bookmarks)
- [x] Bilingual `hooks_core` alerts (EN/RU via `lang`)
- [ ] Localized CLI diagnostics for `validate`/`brief` (today they are Russian even on an English project)
- [ ] A command for a quick reconciliation of the tracking against the code — not just structure, but "is what's in the diff written down"

## Contributing

Did the system fall apart on your project, did the files drift from the code, did the validator produce a false positive or the hook block a legitimate commit? Open an issue with the concrete scenario or send a pull request — and run `python3 -m unittest discover -s tests -v` (and `bash tests/run.sh` on POSIX) before sending it. Keep the Russian and English versions in sync.

## License

[MIT](LICENSE) — free to use, including commercially. Attribution is appreciated but not required.

---

Maintained by [@kravcovtech](https://github.com/kravcovtech).
