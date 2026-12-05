# Workflow

## Stages
You start each stage by typing its command at the start of a message.

| Command | Produces | You approve |
|---|---|---|
| `/kickoff` (once) | `SPEC.md`, CLAUDE.md placeholders, `scripts/run-checks.sh` | project spec |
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

## Specs and tasks
- Each behavior gets one acceptance criterion, with its examples listed under
  it. Every example gets a test.
- Tasks are split by behavior, so that no task's tests already pass when it
  starts.

## Tests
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
Claude commits at each approval and when a task passes, for example:

    001: approve spec
    001 T1: add stub for login lockout
    001 T1: add failing tests for login lockout
    001 T1: implement login lockout

`git revert <commit>` undoes one step. Pushing always prompts.

## Permissions
Rules are in `.claude/settings.json`. They reduce mistakes but are not a
security boundary:
- Read denies don't stop `grep -r` or a script from reading a secret.
- Test edit prompts don't stop a shell command from changing a test. The diff in
  `/spec-review` is the backstop.
- A push written another way, such as inside `sh -c`, can get past the prompt.
- Tests inside source files, as in Rust, can't be protected by path.
- In `auto` mode, project file edits and commands judged safe run without asking.
- In `dontAsk` mode, anything that would prompt is denied.

`scripts/check-starter.sh` fails if the starter's settings or scripts, or a
path on the "Test paths:" line in CLAUDE.md, lose their ask or deny rule.

`/spec-review` may run `scripts/run-checks.sh` without asking, and nothing
else, so a review run with `claude -p` can still run the checks. If it can't,
pass `--allowedTools "Bash(scripts/run-checks.sh)"` to `claude -p`.

For OS-level enforcement, look into Claude Code sandboxing.
