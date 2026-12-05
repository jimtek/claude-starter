---
name: kickoff
description: Interview me about a new project, then fill in SPEC.md and the CLAUDE.md placeholders.
disable-model-invocation: true
---

If CLAUDE.md and SPEC.md have no double-brace placeholders, the project is
already set up. Say so and ask what to change.

1. Interview me a few questions at a time: purpose, users, scope, out of scope,
   constraints, success criteria, stack, test, build and lint commands, and where
   tests live. Ask instead of guessing.
2. Fill in SPEC.md (one page) and every placeholder in CLAUDE.md. Remove the
   line in CLAUDE.md that asks for /kickoff.
3. Compare the ask rules in `.claude/settings.json` with this stack's test paths
   and test config files. Propose changes and edit only after I agree.
4. Record the stack choice in `docs/decisions/`, using `0000-template.md`.
5. Ask whether to replace README.md with a project README. The workflow stays in
   `docs/workflow.md`.
6. Run `scripts/check-starter.sh`, show me what changed and stop.
7. After I approve, set `Status: approved` in SPEC.md and commit. Tell me the
   next step is `/spec`.
