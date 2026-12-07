# Use the starter with an existing repo

Status: approved

Delete this file before the PR is merged. The template copies every file to new
projects.

## Intent
A developer joins a team that already has repos. They want to use the starter's
workflow in one of those repos. The workflow is only for them. The team sees only
normal code, tests, commits and pull requests.

## Goals
- The developer can start in any existing repo without permission from the team.
- Specs, plans, tasks and lessons have their own Git history.
- The team's rules apply to the team's code.

## Not goals
- Share the workflow with the team.
- Use one companion for more than one repo.
- Update a companion automatically when the starter changes.

## This has failed if
- A starter file, spec ID or setting appears in the team's repo.
- Company information is pushed to the starter.
- `/kickoff` works differently for a new project.

## Approaches
1. **Two folders side by side (chosen on 2026-12-07).** The companion is a clone
   of the starter. Claude starts there and has access to the team's repo. Nothing
   clashes, and specs have history. The cost is two Git histories.
2. **Hidden files in the team's repo.** Claude needs only one folder. But the files
   can clash with the team's files, specs have no history, and `git clean -fdx`
   deletes them.
3. **The team's repo inside the companion.** Git must ignore the inner repo. In a
   test, `rg` from the companion then skipped all of the team's code.

## Test results
Tested on 2026-12-07 with Claude Code 2.1.337 and throwaway repos:

| Question | Result |
|---|---|
| Does `"additionalDirectories": ["../team"]` give access? | Yes, when passed with `--settings`. In `.claude/settings.json` it needs the trust prompt first. |
| Do `Edit(tests/**)` and `Edit(*.test.*)` ask in the second folder? | Yes |
| Does a rule with a full path, `Edit(//full/path/**)`, ask? | Yes |
| Does `Edit(../team/rel/**)` ask? | **No. The edit went through.** |

So `/adopt` writes full paths in edit rules, and the checker rejects `../`.

## Design

### The two folders
    ~/work/acme-api/           the team's repo
    ~/work/acme-api-claude/    the companion

    cd ~/work
    git clone -o starter <starter-url> acme-api-claude

The developer opens `acme-api-claude` in Claude Code, accepts the trust prompt and
types `/adopt ../acme-api`.

### `/adopt <path>`
A new skill that only the user can start. It replaces `/kickoff` in a companion.
It changes nothing in the team's repo. If it stopped partway, it continues from the
first step that isn't done.

1. Check that the path is a Git repo and isn't the companion. Disable pushing to
   the `starter` remote.
2. Add the path to `additionalDirectories`. If Claude still can't read the folder,
   ask the developer to start a new session and type `/adopt` again.
3. Read the README, contributing guide, CI, configs, pull request template and
   recent history. Don't read secrets.
4. Interview the developer, as described in "The interview". Fill in `SPEC.md`,
   `REVIEW.md` and the placeholders in CLAUDE.md from the confirmed answers.
   Steps 5 to 8 use the answers from parts 3 and 4.
5. Copy `adopted-repo.md` from the skill's folder to `docs/` and fill it in.
   Import it in CLAUDE.md. Also import the team's `CLAUDE.md` or `AGENTS.md`, if
   there is one. Claude Code asks the developer to approve that import.
6. List the team's Claude skills, hooks and permission rules, which don't load from
   a second folder. Copy only what the developer chooses.
7. Propose edit rules, with full paths, for the team's tests and test config.
   Propose read denies for its secret files. Deny merge commands for its Git host.
8. Point `scripts/run-checks.sh` at the team's repo and fill in the commands that
   its CI uses. Ask before installing dependencies. Run it.
   If a check already fails, propose a narrower command that uses the tool's own
   options. Record what it leaves out under "Known failures".
   Don't add deliberate mistakes to the team's repo, as `/kickoff` does.
9. Delete `.github/workflows/starter-checks.yml` from the companion. Run
   `scripts/check-starter.sh`. Show the result and stop for approval.
10. After approval, set `Status: approved`, set "Next:" to `/spec <first feature>`
    and commit in the companion.

### The interview
It follows `docs/interviews.md`: the progress line, the `answers.md` table and
resuming at the first part with a gap. It has 4 parts:

| Part | Name | Claude brings | The developer answers |
|---|---|---|---|
| 1 | Project | a draft of the purpose, users, stack and scope, with the source of each fact | what is wrong or missing |
| 2 | Your work | nothing | current goal, deadline, areas to avoid, worst things to break |
| 3 | Team rules | the branch, commit, test and pull request rules it found | unwritten rules, and any policy on AI use or credit |
| 4 | Checks and protections | the commands from CI, checks that already fail, files to protect | yes or no to each proposal |

- One rule differs from `docs/interviews.md`. Claude may draft facts that it found
  in the repo. They count only after the developer confirms them. Claude never
  drafts the developer's goals or the team's unwritten rules.
- In parts 1 to 3, the developer can answer "later". Claude writes "To be decided"
  and doesn't ask again in that run.
- The `/spec` interview doesn't change.

### `docs/adopted-repo.md`
At most 40 lines, and loaded in every session of a companion. It holds the repo's
path, its default branch, its branch, commit and test naming rules, and "Known
failures". It also holds these rules, which override the other files:

- Code, tests, stubs, branches and pull requests belong to the team's repo. Run
  Git there with `git -C <path>`. Everything else belongs to the companion.
- Commit specs and progress to the companion's `main`. It has no pull requests.
- Never commit to the team's default branch. Check the branch before each commit.
- The team's rules win for code, branches, commits and pull requests. The starter's
  rules win for the workflow.
- `/test-first` makes two commits when a task passes: the code in the team's repo,
  then the progress in the companion.
- Hashes in `tasks.md` are commits in the team's repo. If a rebase or squash
  changes them, update them.
- Name tests in the team's style. List each criterion's tests on a "Tests:" line in
  `tasks.md`. `/test-feature` and `/spec-review` use that line.
- `/spec-review`, `/handoff` and `/retro` check both repos.
- Don't put spec IDs or links to the companion in the team's repo.
- Don't use `/kickoff` or `/create-release`.

### The existing skills don't change
The rules above are in one file that only a companion has. This keeps new projects
the same and avoids a second set of steps in each skill.

### `scripts/check-starter.sh`
- Require the two new files in `.claude/skills/adopt/`. Give `/adopt` the same lock
  as the other workflow skills.
- If `docs/adopted-repo.md` exists:
  - don't require the Git hook that blocks commits on `main`
  - fail if CLAUDE.md doesn't import the file, or if it has more than 40 lines or a
    placeholder after approval
  - fail if its path isn't a Git repo
  - fail if an edit rule or a test path starts with `../`
  - fail if the `starter` remote still accepts a push
- Add the tests to `scripts/test-check-starter.sh` first.

### Docs
Add "Use it with an existing repo" to README.md. Add short notes to
`docs/workflow.md` and `docs/permissions.md`.

## Limits
- No Git hook blocks a commit on the team's default branch. The rule, the prompt
  before each push and the team's branch protection are the safeguards.
- The companion holds company information. Keep it local, or back it up only where
  the employer allows.
- Full paths break if a folder moves. Run `/adopt` again to fix them.

## How to prove it works
1. Both checker scripts pass, and the existing checker tests don't change.
2. Make a throwaway "team" repo with its own CLAUDE.md, Git hook, pull request
   template and one failing test. Run `/adopt`, then one small feature from `/spec`
   to `/spec-review`.
3. Confirm that the team's repo has only the feature's code and tests, and that its
   hook still runs.
4. Confirm that Claude can't read a `.env` file there, must ask before it edits a
   test, and must ask before `git -C <path> push`.

## Left to the builder
The wording of the skill, the order of the questions and the checker's messages.
