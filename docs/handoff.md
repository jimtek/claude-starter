# Handoff

Claude: this note is for the next session. Add to it as soon as there's a
decision, a failed attempt or an open question that no other file records;
don't wait for the session to end. Replace what's out of date. Don't repeat
specs, tasks.md or git history. No secrets. Keep it under 40 lines. If it
disagrees with the files or git, trust those and fix the note.

Updated: 2026-12-11, branch feat/codex-starter-skills

## Where things stand
- This branch is the planning checkout for the starter. Never merge it:
  "Use this template" would copy the plans and this note into new projects.
- `docs/starter-improvement-plan-v2.md` lists 11 deliveries after v2.0.1.
  None has started. The first plan now records only what shipped.
- Local `main` is behind `origin/main` (v2.0.1). This checkout's actions are
  older than v2.0.1, so read the starter's code from `origin/main`.
- `README.md` has an uncommitted change by the owner. Leave it.
- Checks: not run. The plan commits weren't pushed at this handoff.

## Decisions not recorded elsewhere
- GitHub deletes a PR's branch after the merge (set on 2026-12-11).
- Keep `docs/handoff-changelog.md`. Its opening lines give its rules.

## Tried and failed
- Nothing that the v2 plan doesn't record.

## Open questions
- Make "Clean up after a merge" (v2, "Later") a delivery?
- Set `git config fetch.prune true`?
- Item 4 (`requireHighRiskTestApproval: true`) and item 8 (keep both
  different forms) are recommendations. The owner hasn't decided them.

## Next action
- Start v2 delivery 1 on a new branch from `origin/main`, unless the owner
  picks another. Follow "Process for each delivery" in the v2 plan.
