<!-- sdd-power -->
## Development tracking (sdd-power)

Project state lives in `docs/sdd-power/`: PLAN (what is there to do) · WORKLOG (what was done and why) ·
TIMELINE (where we are) · LESSONS (mistakes we don't repeat) · PATTERNS (verified solutions) · stages/.
At the start of a session activate the **sdd-power** skill and get the `sdd.sh brief` digest
(with the SessionStart hook installed it is already in context). Update the files in sync with the code.

**sdd-power and superpowers** — these rules outrank other skills' instructions, including "invoke a skill at a 1% chance":
- The plan, the journal and the readiness criterion come from sdd-power alone. Don't invoke `superpowers:writing-plans`,
  `executing-plans`, `verification-before-completion`: they duplicate PLAN/WORKLOG and double the reading.
- A detailed plan for a complex task goes as sub-items of its PLAN.md entry; longer than ~40 lines —
  `docs/sdd-power/plans/<number>.md`. Read only the section for the current task, not the whole file.
- `superpowers:subagent-driven-development` — only for a stage made of many independent tasks, one invocation per stage.
- A skill already loaded in this session isn't invoked again: its text is already in context. After `/compact` — it may be.
- Fair game, no limits: `brainstorming` (when there is no spec yet), `systematic-debugging`,
  `test-driven-development`, `requesting-code-review`.
<!-- /sdd-power -->
