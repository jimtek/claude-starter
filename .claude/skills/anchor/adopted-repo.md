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
  protections before edits and checks. Save progress once on companion main.
- Code, tests, stubs, branches and pull requests belong to the team's repo. Run
  Git there with `git -C <path>`. Everything else belongs to the companion.
- Commit specs and progress to the companion's `main`. It has no pull requests.
- Never commit to the team's default branch. Check the branch before each commit.
- The team's rules win for code, branches, commits and pull requests. The starter's
  rules win for the workflow.
- `/anchor build` commits tests in the team's repo, then their hash and the Red
  line in the companion, before any code. When the task passes, it commits code
  in the team's repo, then progress, the Green line and the sequence in the
  companion. For verification alone, commit only companion progress and evidence.
- The team's commits and files hold no spec or task ID, approval or evidence line.
- Update `tasks.md` hashes after rebase or squash. They refer to team commits unless labeled `companion`.
- Name tests in the team's style. List each criterion's tests on a "Tests:" line in
  `tasks.md`. `/anchor test` and `/anchor review` use that line.
- `/anchor review`, `/anchor pr`, `/anchor handoff` and `/anchor retro` check both repos.
- Don't put spec IDs or links to the companion in the team's repo.
- Don't use `/anchor release`.
- Never use Git host commands for the companion. Its `starter` remote points
  at the starter. Run `gh` in the team's repo or specify the team repo with `-R`.
- Stage only the task's files by name in the team's repo. Exclude other edits.
