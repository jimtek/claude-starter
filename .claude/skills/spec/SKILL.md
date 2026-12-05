---
name: spec
description: Interview me and write a feature spec with testable acceptance criteria, or continue or revise one.
argument-hint: "[feature, or a spec folder to continue or revise]"
disable-model-invocation: true
---

Feature: $ARGUMENTS

1. Read SPEC.md. If its Status isn't `approved`, stop and tell me to finish
   /kickoff.
2. If the argument names a folder in `specs/`, continue that spec. If its
   `spec.md` is approved, first set it, `plan.md` and `tasks.md` back to
   `draft`. Show me what's there and go to step 4. Otherwise list the folder
   names in `specs/` to pick the next number, but don't open other features'
   specs.
3. Copy `specs/_template/` to `specs/NNN-short-name/`.
4. Set "Spec:" under "Current work" in CLAUDE.md to that folder, and "Task:" to
   none.
5. Interview me a few questions at a time: behavior, edge cases, failures and
   what is out of scope. Write each answer into `spec.md` as soon as I give it.
6. Finish `spec.md`, leaving `plan.md` and `tasks.md` alone. Give each behavior
   one criterion that a test can pass or fail, and list its examples under it
   rather than as more criteria. Cover failure cases. No implementation detail,
   and no words like "fast" or "easy" without a measure.
7. Show me the spec and stop. Don't plan or code.
8. After I approve, set `Status: approved` and commit. Tell me the next step is
   `/feature-plan`.
