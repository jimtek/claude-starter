---
name: spec
description: Interview me and write a feature spec with testable acceptance criteria.
argument-hint: "[feature]"
disable-model-invocation: true
---

Feature: $ARGUMENTS

1. Read SPEC.md. List the folder names in `specs/` to pick the next number, but
   don't open other features' specs.
2. Interview me a few questions at a time: behavior, edge cases, failures and
   what is out of scope.
3. Copy `specs/_template/` to `specs/NNN-short-name/`. Fill in `spec.md` only.
4. Write each acceptance criterion as one observable behavior that a test can
   pass or fail. Cover failure cases. No implementation detail, and no words like
   "fast" or "easy" without a measure.
5. Set "Spec:" under "Current work" in CLAUDE.md, and "Task:" to none.
6. Show me the spec and stop. Don't plan or code.
7. After I approve, set `Status: approved` and commit. Tell me the next step is
   `/feature-plan`.
