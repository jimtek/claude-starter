---
name: kickoff
description: Interview me about a new project, fill in SPEC.md and CLAUDE.md, show what Claude can't read or change, and set up checks that run.
disable-model-invocation: true
---

If SPEC.md says `Status: approved`, the project is set up: say so and ask what
to change. If an earlier kickoff stopped partway, SPEC.md is still a draft:
check which steps below are done and continue from the first that isn't.

Before the interview:
- If on `main`, create the branch `chore/kickoff`.
- Turn on the Git hook that blocks commits on `main`:
  `git config core.hooksPath .githooks`.
- Show me the name and email Git will put on commits. If either is missing, or I
  want another, ask for it and set it for this repo only. Mention that GitHub's
  no-reply address keeps a real one out of the history.

Read `docs/interviews.md` and follow it. The parts are:

| Part | Name | Covers |
|---|---|---|
| 1 | Project | project name, purpose, users |
| 2 | Scope | scope, out of scope |
| 3 | Goal and limits | current goal (a deadline as a date), constraints, stack, success criteria, writing style for docs |
| 4 | Checks | test, lint and build commands; where tests and test config live |
| 5 | Protections and review | steps 2 to 9; no new interview topics |

- In parts 1 to 3, if I say "later" to anything but the stack, write
  "To be decided" and don't ask it again in this run.
- Part 4 holds the setup questions. Give 2 to 4 options that fit the stack for
  each, and offer "None" only where it's a real answer. For a single setup
  question, use AskUserQuestion; if I dismiss it, stop and tell me /kickoff will
  resume there.

1. Interview me through parts 1 to 4, in order. If resuming, start at the first
   part with a gap. After part 4, summarize what you have, including anything
   left to be decided, and ask what's wrong or missing. If I name something, go
   back to its part.
2. Finish SPEC.md (one page) and every placeholder in CLAUDE.md. Remove the
   line in CLAUDE.md that asks for /kickoff. Fill in REVIEW.md from SPEC.md: the
   worst failures for these users, and the code that will be high risk, such as
   saved data, security, deletion and permissions. I check it in step 8.
3. Read `.claude/settings.json` and tell me in plain words which paths Claude
   can't read or change, which it can read but not change, and which it must
   ask about before changing. Suggest additions for this stack, such as
   credential or state files, and ask what I'd like to change. Tell me that
   `docs/permissions.md` explains how to change these rules later.
   Then list the plugins I have on: the `enabledPlugins` key of
   `~/.claude/settings.json`, and nothing else in that file. Suggest turning off
   here any that bring their own spec, plan or test-first process, since they
   compete with this one, and any this project won't use. Every plugin that runs
   at session start costs context in each session. For those I agree to, set
   `"enabledPlugins": {"name@marketplace": false}` in `.claude/settings.json`,
   which overrides my own settings for this project only. Never turn one on.
4. Set "Test paths:" in CLAUDE.md to the paths of the tests and test config,
   separated by commas, and propose matching `Edit(...)` ask rules. Change
   `.claude/settings.json` only after I agree to each change.
5. Add the stack's dependency, build, cache and tool output folders to
   `.gitignore`, and make the linter skip them too: some linters read folders
   Git ignores. Set up the test runner. If it fails when there are no tests,
   add one test that only proves it runs. Fill in `scripts/run-checks.sh`,
   deleting the line of any check that doesn't apply, and run it. Fix the setup
   until it passes.
   If the project is on GitHub, offer `.github/workflows/checks.yml`: on each
   pull request, with `permissions: contents: read`, check out the code, install
   the stack's version and locked dependencies, and run `scripts/run-checks.sh`.
   Use Linux unless the project needs another system. Tell me a failed check
   only blocks merging if branch protection requires it, which private repos on
   GitHub's free plan don't have.
6. Record the stack choice in `docs/decisions/`, using `0000-template.md`.
7. Ask whether to replace README.md with a project README. The workflow stays in
   `docs/workflow.md`.
8. Run `scripts/check-starter.sh`. Show me what changed and the output of both
   scripts, and stop.
9. After I approve, set `Status: approved` in SPEC.md, set "Next:" in CLAUDE.md
   to `/spec <first feature>` and commit. Offer to push and open a PR. Tell me the
   next step is to merge it, then run `/spec` on a new branch from `main`.
