# Workflow

## Stages
You start each stage by typing its command at the start of a message.

| Command | Produces | You approve |
|---|---|---|
| `/kickoff` (once) | `SPEC.md`, `REVIEW.md`, CLAUDE.md placeholders, `scripts/run-checks.sh` | project spec |
| `/adopt <path>` (once, instead of `/kickoff`) | the same files, for a team's existing repo, and `docs/adopted-repo.md` and permission rules | project spec |
| `/spec <feature or folder>` | `specs/NNN-name/spec.md` | feature spec |
| `/feature-plan` | `plan.md`, then `tasks.md` | each in turn |
| `/test-first` (per task) | failing tests, then code | the tests |
| `/spec-review` | findings from a fresh context | what to fix |
| `/retro` | `docs/lessons-learned.md` | each lesson |

A file is approved when its `Status:` line reads `approved`. Changing an
approved spec, plan or task list sets it and every later file in its folder back
to `draft`; recording progress in `tasks.md` doesn't count. To revise a spec,
run `/spec <folder>`. `scripts/check-starter.sh` fails while a file is approved
before the one it depends on, or while approved tasks miss a criterion.

To fix a review finding, run `/feature-plan <finding>` to add a task for it,
then `/test-first`. If the finding is new behavior, revise the spec first.

Ideas for future features go in `ideas/`. It's in Git, but Claude can't read
it, so it won't act on them early. When one is ready, describe it in `/spec`.

If you ask Claude directly for a fix or change, it first adds a task to
`tasks.md` with the criteria it affects and "Requested directly" with the date.
Your request approves that task, so the list stays approved, but not its tests:
they're still written first and shown to you. If the change isn't covered by the
spec, the spec is revised first. The task is done when the checks pass, like any
other.

## Reviews
- What was reviewed must be what gets merged. If behavior, tests or configuration
  changed after the commit on the last "Reviews" line, run `/spec-review` again
  before merging. It covers that change only, from round 3.
- Run `/spec-review` after every 5 tasks and again when all are done, so a
  mistake is found before later tasks copy it. It looks for bugs the spec doesn't
  mention as well as unmet criteria.
- `REVIEW.md` says what matters in this project. `/code-review` doesn't load it by
  itself, so CLAUDE.md points to it.
- A fix covers every place with the same problem, not only the one reported.
- Each review adds a line under "Reviews" in `tasks.md`. From round 3, a review
  covers only what changed since the last one. If round 3 still has important
  findings, stop fixing them one by one and look for their common cause.
- Nits are optional. Fixing them all leads to more commits and more rounds.

## Interviews
`/kickoff` and `/spec` each have up to 5 parts, and every question says which one
you're in. When a part has several questions, you type your answers into a table
in `answers.md`, save and reply "done". Details: `docs/interviews.md`.

## Sessions
- `docs/handoff.md` is loaded into every session. Claude adds decisions, failed
  attempts and open questions to it as you work.
- Before stopping partway, type `/handoff`. It rewrites the note and commits it
  alone. Unfinished work stays uncommitted, and nothing is pushed.
- If a session ends without it, the note may be incomplete: check `git status`.
- Start a fresh session for each task, or type `/clear`. Progress lives in
  files, not in the chat: "Current work" in CLAUDE.md names the spec, the task
  and the next step, and each command picks up where it stopped.
- To reopen the last conversation instead, run `claude --continue`.
- Don't run `/init`. `/kickoff` writes CLAUDE.md, and the commands rely on its
  "Current work" section and "Test paths:" line. To keep CLAUDE.md current, use
  `/retro`, which proposes changes when a lesson should apply in every session.

## Specs and tasks
- Each behavior gets one acceptance criterion, with its examples listed under
  it. Every example gets a test.
- Every action that saves, loads or deletes data gets failure examples.
- Content that Claude writes gets a criterion for its quality, not only its form.
- Tasks are split by behavior, so that no task's tests already pass when it
  starts.

## Tests
- `/kickoff` proves that each check fails on a deliberate mistake, and that the
  database works if there is one. Do the same for any check you add later.
- Keep scratch files outside the repo, where the linter can't read them.
- To run only one task's or criterion's tests, type `/test-feature T2` or
  `/test-feature 001-AC5`.
- A setup task has no failing test. It's proved by a check you approve first,
  run before and after. A task isn't done while part of its plan is missing.
- Tests with random data, timers or concurrency run 20 times before the commit.
- Tests come from acceptance criteria and carry their IDs, such as `001-AC1`.
- A new test must fail because the behavior is missing, not because of a typo,
  import or setup error.
- If the code under test doesn't exist yet, a stub declares what the tests use
  and raises "not implemented". It never returns a value, which could let a
  test pass. It's reviewed with the tests and committed alone before them.
- Approved tests don't change to make code pass. A wrong test is discussed,
  fixed, shown failing again, committed on its own and listed under "Test
  fixes" in `tasks.md`.
- `scripts/run-checks.sh` runs every check: test, lint and build. A task starts
  only from passing checks and is done only when the script exits 0. Run it
  unpiped, since a pipe can hide the exit code; its last line is the result.

## Commits
Nothing is committed to `main` directly: work happens on a branch and reaches
`main` by merging a pull request. A Git hook blocks the rest; see
`docs/permissions.md`. Pull requests follow `.github/pull_request_template.md`.
You merge them on GitHub, once the checks there pass; Claude can't.
After a merge, the next work starts on a new branch from the updated `main`.

Claude commits at each approval and when a task passes, for example:

    001: approve spec
    001 T1: add stub for login lockout
    001 T1: add failing tests for login lockout
    001 T1: implement login lockout

`git revert <commit>` undoes one step. Pushing always prompts.

## Releases
To publish a version, type `/create-release v1.2.0` on an up-to-date `main`, or
leave out the version to get a suggestion. It runs the checks, shows you the
version, commit and notes, and publishes only after you say yes. Merging never
publishes anything.

Don't move or delete a published tag. To fix a release, publish a new version.

## Existing repos
To use the starter in a team's repo, work from a companion: a clone of the
starter that sits beside the team's repo. Type `/adopt <path>` in the companion
instead of `/kickoff`; see the README. The team sees only normal code, tests,
commits and pull requests.

`docs/adopted-repo.md` in the companion holds the rules that differ. These
rules override the other files. What each command writes:

| Command | In the companion | In the team's repo |
|---|---|---|
| `/adopt` | `SPEC.md`, `REVIEW.md`, CLAUDE.md, `docs/adopted-repo.md`, `scripts/run-checks.sh`, `.claude/settings.json` (permission rules) | nothing, except what its own checks write and what an install you approved writes |
| `/spec` | `specs/NNN-name/spec.md`, and "Current work" in CLAUDE.md | nothing |
| `/feature-plan` | `plan.md`, `tasks.md`, and "Current work" in CLAUDE.md | nothing |
| `/test-first` | progress in `tasks.md` and CLAUDE.md, in a commit after the code | the tests and the code, in separate commits, and a stub if the tests need one; the checks can write build output |
| `/spec-review` | nothing: `/test-first`, `/feature-plan` or you add its result line to `tasks.md` later | nothing, but the checks it runs can write build output |
| `/handoff` | `docs/handoff.md` | nothing |
| `/retro` | `docs/lessons-learned.md`, `REVIEW.md` and CLAUDE.md, after you agree | nothing |

- Commit specs and progress to the companion's `main`. The companion has no pull
  requests.
- Never commit to the team's default branch. Follow the team's pull request
  rules and template.
- The team's rules win for code, branches, commits and pull requests. The
  starter's rules win for the workflow.
- `/spec-review`, `/handoff` and `/retro` check both repos.
- `/kickoff` and `/create-release` don't apply to a companion.
- Don't put spec IDs or links to the companion in the team's repo.
- If a folder moves, open the companion where it is now and type `/adopt <path
  to the team's repo>`. Do this also if both folders moved. `/adopt` updates the
  paths that it wrote, and shows each change first. Then start a new session.
  Until you do, the rules for the team's tests and secret files protect
  nothing.

## Permissions
What Claude can't read or change, what it must ask about first, how to change
those rules and where they fall short: see `docs/permissions.md`.
