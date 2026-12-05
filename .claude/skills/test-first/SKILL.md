---
name: test-first
description: Write failing tests for one task, stop for review, then implement without changing them.
argument-hint: "[task]"
disable-model-invocation: true
---

Task: $ARGUMENTS (if blank, use "Task:" in CLAUDE.md). Do one task only.

## Red
1. Check that `spec.md`, `plan.md` and `tasks.md` are all `approved`. If not,
   stop and say which isn't.
2. Write tests from the task's acceptance criteria, not from the code you intend
   to write. Name each after its criterion, such as `001-AC1`.
3. Run them and show the output. Each new test must fail because the behavior is
   missing, not because of syntax, import or setup errors. If one already passes,
   say so and ask.
4. Stop for my review. Don't implement.

## Green, after I approve the tests
5. Commit the tests by themselves: `NNN T1: add failing tests for ...`.
   Record the commit hash under "Test commit" in `tasks.md`.
6. Implement until they pass. Don't edit the tests or test configuration. If a
   test seems wrong, stop and ask. If I agree, fix it, show it failing, commit it
   alone and update "Test commit" with the new hash added.
7. Run the whole test suite, plus lint and build. Show the output.
8. Set "Done: yes", move "Task:" in CLAUDE.md to the next task and commit:
   `NNN T1: implement ...`. Stop. Name the next step: `/test-first`, or
   `/spec-review` when every task is done.
