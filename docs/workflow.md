# Workflow

## Stages
You start each stage by typing its command at the start of a message.

| Command | Produces | You approve |
|---|---|---|
| `/kickoff` (once) | `SPEC.md`, CLAUDE.md placeholders | project spec |
| `/spec <feature>` | `specs/NNN-name/spec.md` | feature spec |
| `/feature-plan` | `plan.md`, then `tasks.md` | each in turn |
| `/test-first` (per task) | failing tests, then code | the tests |
| `/spec-review` | findings from a fresh context | what to fix |
| `/retro` | `docs/lessons-learned.md` | each lesson |

A file is approved when its `Status:` line reads `approved`. To change an
approved spec or plan, set it back to `draft` and approve it again.

## Tests
- Tests come from acceptance criteria and carry their IDs, such as `001-AC1`.
- A new test must fail because the behavior is missing, not because of a typo,
  import or setup error.
- Approved tests don't change to make code pass. A wrong test is discussed,
  fixed, shown failing again and committed on its own.

## Commits
Claude commits at each approval and when a task passes, for example:

    001: approve spec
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

For OS-level enforcement, look into Claude Code sandboxing.
