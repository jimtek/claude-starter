---
name: spec
description: Interview me and write a feature spec with testable acceptance criteria, or revise one.
argument-hint: "[feature, or a spec folder to revise]"
disable-model-invocation: true
---

Feature: $ARGUMENTS

1. Read SPEC.md. If its Status isn't `approved`, stop and tell me to finish
   /kickoff.
2. If the argument names a folder in `specs/`, this is a revision: set that
   folder's `spec.md`, `plan.md` and `tasks.md` back to `draft` and go to
   step 4. Otherwise list the folder names in `specs/` to pick the next number,
   but don't open other features' specs.
3. Copy `specs/_template/` to `specs/NNN-short-name/`.
4. Interview me a few questions at a time: behavior, edge cases, failures and
   what is out of scope.
5. Fill in `spec.md` only. Give each behavior one criterion that a test can
   pass or fail, and list its examples under it rather than as more criteria.
   Cover failure cases. No implementation detail, and no words like "fast" or
   "easy" without a measure.
6. Set "Spec:" under "Current work" in CLAUDE.md, and "Task:" to none.
7. Show me the spec and stop. Don't plan or code.
8. After I approve, set `Status: approved` and commit. Tell me the next step is
   `/feature-plan`.
