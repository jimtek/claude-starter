---
name: kickoff
description: Interview me about a new project, fill in SPEC.md and CLAUDE.md, show what Claude can't read or change, and set up checks that run.
disable-model-invocation: true
---

If SPEC.md says `Status: approved`, the project is set up: say so and ask what
to change. If an earlier kickoff stopped partway, SPEC.md is still a draft:
check which steps below are done and continue from the first that isn't.

1. Interview me a few questions at a time: purpose, users, scope, out of scope,
   constraints, success criteria, stack, the test, lint and build commands, and
   where tests and test config live. Ask instead of guessing. Write each answer
   into the file it belongs in as soon as I give it, so nothing is lost if the
   session ends.
2. Finish SPEC.md (one page) and every placeholder in CLAUDE.md. Remove the
   line in CLAUDE.md that asks for /kickoff.
3. Read `.claude/settings.json` and tell me in plain words which paths Claude
   can't read or change, which it can read but not change, and which it must
   ask about before changing. Suggest additions for this stack, such as
   credential or state files, and ask what I'd like to change. Tell me that
   `docs/permissions.md` explains how to change these rules later.
4. Set "Test paths:" in CLAUDE.md to the paths of the tests and test config,
   separated by commas, and propose matching `Edit(...)` ask rules. Change
   `.claude/settings.json` only after I agree to each change.
5. Set up the test runner. If it fails when there are no tests, add one test
   that only proves it runs. Fill in `scripts/run-checks.sh`, deleting the line
   of any check that doesn't apply, and run it. Fix the setup until it passes.
6. Record the stack choice in `docs/decisions/`, using `0000-template.md`.
7. Ask whether to replace README.md with a project README. The workflow stays in
   `docs/workflow.md`.
8. Run `scripts/check-starter.sh`. Show me what changed and the output of both
   scripts, and stop.
9. After I approve, set `Status: approved` in SPEC.md, set "Next:" in CLAUDE.md
   to `/spec <first feature>` and commit. Tell me the next step is `/spec`.
