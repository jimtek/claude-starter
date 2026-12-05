---
name: kickoff
description: Interview me about a new project, fill in SPEC.md and CLAUDE.md, and set up checks that run.
disable-model-invocation: true
---

If SPEC.md says `Status: approved`, the project is set up: say so and ask what
to change. If an earlier kickoff stopped partway, SPEC.md is still a draft:
check which steps below are done and continue from the first that isn't.

1. Interview me a few questions at a time: purpose, users, scope, out of scope,
   constraints, success criteria, stack, the test, lint and build commands, and
   where tests and test config live. Ask instead of guessing.
2. Fill in SPEC.md (one page) and every placeholder in CLAUDE.md. Remove the
   line in CLAUDE.md that asks for /kickoff.
3. Set "Test paths:" in CLAUDE.md to the paths of the tests and test config,
   separated by commas. Propose matching `Edit(...)` ask rules in
   `.claude/settings.json`, and change them only after I agree.
4. Set up the test runner. If it fails when there are no tests, add one test
   that only proves it runs. Fill in `scripts/run-checks.sh`, deleting the line
   of any check that doesn't apply, and run it. Fix the setup until it passes.
5. Record the stack choice in `docs/decisions/`, using `0000-template.md`.
6. Ask whether to replace README.md with a project README. The workflow stays in
   `docs/workflow.md`.
7. Run `scripts/check-starter.sh`. Show me what changed and the output of both
   scripts, and stop.
8. After I approve, set `Status: approved` in SPEC.md and commit. Tell me the
   next step is `/spec`.
