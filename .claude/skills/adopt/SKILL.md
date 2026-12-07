---
name: adopt
description: Set up this companion for a team's existing repo: read the repo, interview me, fill in the files, and point the checks at the repo.
argument-hint: "<path to the existing repo>"
disable-model-invocation: true
---

"The companion" is this folder, a clone of the starter. "The team's repo" is the
path I give. Change no file, branch or Git config in the team's repo. Read it, and
run Git there with `git -C <path>`.

If SPEC.md says `Status: approved`, don't assume the setup works: run
`scripts/check-starter.sh` and `scripts/run-checks.sh`, tell me what fails, and
repair only that. This is how a moved folder gets fixed. If an earlier run stopped
partway, SPEC.md is still a draft: check which steps below are done and continue
from the first that isn't. If I gave no path, read the "Code repo:" line in
`docs/adopted-repo.md`, or ask me.

1. Check that the path is a Git repo and isn't the companion.
   - If `origin` is the starter, run `git remote rename origin starter`. If it's
     not clear what `origin` is, show me its URL and ask.
   - Run `git remote set-url --push starter DISABLED`, so that nothing from the
     companion goes to the starter.
   - If `git config core.hooksPath` is `.githooks`, unset it. The hook belongs to
     the starter.
   - Show me the Git name and email that each repo will use. If I want another in
     the companion, set it for this repo only. Never set one in the team's repo.
2. Add the path to `additionalDirectories` in `.claude/settings.json`, after I
   agree. If you still can't read the team's repo, ask me to start a new session
   and type `/adopt` again.
3. Read the team's README, contributing guide, CI files, configs, pull request
   template, `CLAUDE.md` or `AGENTS.md`, and the last 30 commits. Note where each
   fact comes from. Don't read secrets.
4. Read `docs/interviews.md` and follow it, with the changes below. Then finish
   SPEC.md (one page), REVIEW.md and every placeholder in CLAUDE.md. Put each
   CLAUDE.md answer on one line, because CLAUDE.md has a line limit. In
   REVIEW.md, write the worst failures for this repo's users, and the code that
   is high risk. Steps 5 to 8 use the answers from parts 3 and 4.
5. Copy `.claude/skills/adopt/adopted-repo.md` to `docs/adopted-repo.md` and fill
   it in from the answers. In "Code repo:", write only the path, relative to the
   companion, such as `../acme-api`. Use no `~` and add no note after it. Then
   edit CLAUDE.md:
   - Delete the line about `/kickoff` and the blank line after it.
   - After `@docs/handoff.md`, add `@docs/adopted-repo.md`. Then add an import of
     the team's `CLAUDE.md` (or `AGENTS.md`, if there is no `CLAUDE.md`). Claude
     Code asks me to approve that import.
   - Replace the line "Never commit to `main` or merge a PR..." with "Commit
     where `docs/adopted-repo.md` says. Never merge a PR." The old line
     contradicts the rules file.
   If the team wants AI credit, remove `attribution` from `.claude/settings.json`,
   after I agree.
6. List the Claude skills, hooks and permission rules in the team's repo. They
   don't load from a second folder. Copy only what I choose, into the companion.
7. Propose these changes to `.claude/settings.json`, and make each one only after
   I say yes:
   - Ask rules for the team's tests and test config. Write each as
     `Edit(//full/path/tests/**)`, with the full path from the root. `Edit(../...)`
     protects nothing. Set "Test paths:" in CLAUDE.md to the same paths.
   - Deny rules for the team's secret files, such as
     `Read(//full/path/.env)`.
   - Deny rules for the merge commands of the team's Git host. The starter
     already denies `gh pr merge`.
8. In `scripts/run-checks.sh`, change only the `cd` line and the three commands.
   The `cd` line becomes `cd "$(dirname "$0")/../<Code repo path>" || exit 2`.
   Use the commands that the team's CI runs. Delete the line of a check that CI
   doesn't have. Ask me before you install dependencies. Run the script, then
   `git -C <path> status --short`, and tell me if the run left new files.
   If a check already fails, propose a narrower command that uses the tool's own
   options. Write what it leaves out under "Known failures" in
   `docs/adopted-repo.md`, or "None". Don't add deliberate mistakes to the team's
   repo, as `/kickoff` does.
9. Delete `.github/workflows/starter-checks.yml`. Run `scripts/check-starter.sh`.
   Show me what changed in the companion, the output of both scripts, and
   `git -C <path> status --short`. Then stop.
10. After I approve, set `Status: approved` in SPEC.md and set "Next:" in
    CLAUDE.md to `/spec <first feature>`. Run `scripts/check-starter.sh` again and
    commit in the companion once it passes. Don't push. Tell me the next step is
    `/spec`.

## The interview

| Part | Name | You bring | I answer |
|---|---|---|---|
| 1 | Project | a draft of the purpose, users, stack and scope, with the source of each fact | what is wrong or missing |
| 2 | Your work | nothing | current goal (a deadline as a date), areas to avoid, the worst things to break |
| 3 | Team rules | the branch, commit, test and pull request rules you found | unwritten rules, and any policy on AI use or credit |
| 4 | Checks and protections | the commands from CI, the checks that already fail, the files to protect | yes or no to each proposal |

- These parts replace the parts of `/kickoff`. Show "Part 1 of 4" and so on.
- This overrides one rule in `docs/interviews.md`. You may draft facts that you
  found in the team's repo. Put each in a "Found in the repo" column, with its
  source, before the Answer column, and leave every Answer cell empty. A fact
  counts only after I confirm it. Never draft my goals or the team's unwritten
  rules.
- In parts 1 to 3, if I say "later", write "To be decided" and don't ask again
  in this run.
