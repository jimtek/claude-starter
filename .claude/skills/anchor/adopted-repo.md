# Adopted repo

These rules override CLAUDE.md, the skills and the other docs.

- Code repo: `{{CODE_REPO}}`
- Default branch: {{DEFAULT_BRANCH}}
- Branch names: {{BRANCH_NAMES}}
- Commit messages: {{COMMIT_MESSAGES}}
- Test names: {{TEST_NAMES}}
- AI use and credit: {{AI_POLICY}}

## Known failures
{{KNOWN_FAILURES}}

## Rules
- For parallel work, pair each team worktree with its own companion copy.
  Check both revisions, the runner's actual directory and effective path
  protections before edits and checks. Keep shared progress in the original.
- Code, tests, stubs, branches and pull requests belong to the team's repo. Run
  Git there with `git -C <path>`. Everything else belongs to the companion.
- Commit specs and progress to the companion's `main`. It has no pull requests.
- Never commit to the team's default branch. Check the branch before each commit.
- The team's rules win for code, branches, commits and pull requests. The starter's
  rules win for the workflow.
- `/anchor build` makes two commits when a task passes: the code in the team's
  repo, then the progress and the task's sequence in the companion.
  For verification alone on unchanged code with no new tests, commit
  only the progress and evidence in the companion.
- Hashes in `tasks.md` refer to team commits unless labeled `companion`. If a rebase or squash
  changes them, update them.
- Name tests in the team's style. List each criterion's tests on a "Tests:" line in
  `tasks.md`. `/anchor test` and `/anchor review` use that line.
- `/anchor review`, `/anchor pr`, `/anchor handoff` and `/anchor retro` check both repos.
- Don't put spec IDs or links to the companion in the team's repo.
- Don't use `/anchor release`.
- Never run `gh`, or another Git host's command, for the companion: its `starter`
  remote points at the starter. Run it in the team's repo folder, since `gh` has
  no `-C`, or name the team's repo with `-R`.
- In the team's repo, stage only the task's files, by name. Uncommitted work
  there stays out of the commit.
