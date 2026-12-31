# {{PROJECT_NAME}}

If this file still has double-brace placeholders, ask me to run `/anchor setup`.

## Direction
{{WHAT_IT_IS_AND_WHO_IT_IS_FOR}}
{{CURRENT_GOAL}}
{{HARD_CONSTRAINTS}}

## Current work
- Spec: none
- Task: none
- Next: /anchor setup
@docs/handoff.md

## Commands
- Checks: `scripts/run-checks.sh` runs every check. Don't pipe it.
- One test file: {{ONE_TEST_FILE_COMMAND}}
- Test paths: `tests/**`

## Workflow
- `--hotfix` in my request means that you finish these steps now, without a spec, plan or task: (1) repair the code, text or instruction, (2) run `scripts/run-checks.sh`, (3) if it passes, commit with the line `Hotfix: <reason>` in the message. A hotfix is not done until it is committed. See “Hotfixes” in docs/workflow.md. The label covers that request only. Never assume it.
Start with my request. Continue approved local stages under “Workflow approvals” in docs/workflow.md.
- `/anchor` steps: brief, chart, build (a task or a range) or parallel (one batch), review, pr, retro after I merge the PR. `/anchor help`.
- Record each approval source and set Status to approved only with that evidence.
- Draft the spec, plan and tasks in order, then code. Changes to approved files return them and later files
  in the folder to draft, except when recording progress, a task's sequence or a path that I accept in a build.

## Tests
- Write tests from the acceptance criteria, show them failing for the expected
  reason. Apply the workflow approval decision, commit the tests, then implement.
- Never edit, skip or delete an approved test or its configuration to get a
  pass. If a test seems wrong, stop and ask.
- Don't write code that only handles the test's inputs.
- Use focused build checks. Run full review checks unless the trusted host verifies reuse.

## What to read
- For feature work, read the current spec folder or the one I explicitly target.
  Work only on the selected task, the requested range or the explicitly requested parallel batch.
- Only when needed: SPEC.md (purpose, scope), docs/workflow.md (full process),
  docs/lessons-learned.md (before planning), docs/decisions/ (before changing
  a design choice), docs/permissions.md (before changing permission rules).
- Before reviewing code, read REVIEW.md.
- Don't open, search or diff `ideas/`: those features aren't ready yet.

## Rules
- For direct review fixes, apply the round 3 stop in `.claude/skills/anchor/actions/chart.md` before edits. If a change has no task, add one first (docs/workflow.md). A hotfix needs none.
- Use an existing pattern when it fits. State any assumption that changes what a user or caller observes. Fix a bug everywhere it occurs, not only where it was found.
- Keep each edit tied to the task or hotfix. Put unrelated ideas and cleanup under "Later" in tasks.md, or in your reply for a hotfix.
- Never read or print secrets.
- Write docs, specs, commits and PRs in this style: Plain English based on ASD-STE100 principles: short sentences, active voice, one instruction per sentence, and one term for each thing. Keep a condition or reason with the statement it applies to. Project technical terms are allowed.

## Commits
- Never commit to `main` or merge a PR: I merge on GitHub. Then branch from `main`.
- Commit without asking at these points only: an approved spec, plan or tasks
  file; approved failing tests and any stub; a task or hotfix whose checks now pass; handoff.
- One purpose per commit. Keep tests and implementation in separate commits.
- If a commit would be too big to review or revert on its own, split the task.
- Never push, amend, rebase, reset or discard work without asking.
