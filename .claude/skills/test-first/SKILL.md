---
name: test-first
description: Write failing tests for one task, stop for review, then implement without changing them.
argument-hint: "[task]"
disable-model-invocation: true
---

Task: $ARGUMENTS (if blank, use "Task:" in CLAUDE.md). Do one task only.

Run `scripts/run-checks.sh` exactly as written, never piped or redirected, and
judge it by its exit code.

## Start
1. Check that `tasks.md` is `approved`, then run `scripts/check-starter.sh`. It
   also checks the approval order and that every criterion has a task. If
   either fails, stop and say why.
2. If the task has a test commit, go to step 8. If its tests are written but
   not committed, show them and go to step 6.
3. Run `scripts/run-checks.sh`. If it fails, stop: a task starts from passing
   checks.

## Red
4. Write tests from the task's acceptance criteria, not from the code you intend
   to write. Name each after its criterion, such as `001-AC1`. If a criterion
   changed, update its old tests too.
5. Run them and show the output. Each new test must fail because the behavior is
   missing, not because of syntax, import or setup errors. If the code under
   test doesn't exist yet, add a stub that only declares what the tests use and
   raises "not implemented", which counts as missing behavior. Never let a stub
   return a value. If a test already passes, say so and ask.
6. Stop for my review of the tests and any stub. Don't implement.

## Green, after I approve
7. Commit any stub alone (`NNN T1: add stub for ...`), then the tests alone
   (`NNN T1: add failing tests for ...`). Record the tests' commit hash under
   "Test commit" in `tasks.md`. If that commit changes older tests, also list it
   under "Test fixes" with the reason.
8. Implement until the tests pass. Don't edit the tests or test configuration.
   If a test seems wrong, stop and ask. If I agree, fix it, show it failing,
   commit it alone and list that commit under "Test fixes" with the reason.
9. Run `scripts/run-checks.sh` and show its output. If it fails, leave
   "Done: no", don't commit the implementation, and stop with the failure.
10. Set "Done: yes", move "Task:" in CLAUDE.md to the next task and commit:
    `NNN T1: implement ...`. Stop. Name the next step: `/test-first`, or
    `/spec-review` when every task is done.
