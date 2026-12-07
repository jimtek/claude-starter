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
1. If `tasks.md` isn't `approved`: if `spec.md` or `plan.md` isn't approved, or
   `tasks.md` has gaps or a criterion without a task, stop and name
   `/feature-plan`. Otherwise show me `tasks.md` and ask me to approve it. After
   I say yes, read the `SKILL.md` of `/feature-plan`, do its approval step for
   `tasks.md` and go on. Then run `scripts/check-starter.sh`. It also checks the
   approval order and that every criterion has a task. If it fails, stop and
   say why.
   If the last review's line isn't under "Reviews" in `tasks.md`, add it.
2. If the task has a test commit, go to step 8. If its tests are written but
   not committed, show them and go to step 6.
3. Run `scripts/run-checks.sh`. If it fails, stop: a task starts from passing
   checks.

If the task has no criteria (setup) or only adds tests for code that already
works, there's nothing to fail first. Follow "Tasks without a failing test".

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
9. If a new test uses random data, timers or concurrency, run it 20 times: one
   pass proves little, and one failure means the test or the code is wrong. Then
   run `scripts/run-checks.sh` and show its output. If anything fails, leave
   "Done: no", don't commit the implementation, and stop with the failure.
10. Compare the result with the task and its part of `plan.md`. If anything is
    missing or different, leave "Done: no", tell me what and why, and stop: I
    decide whether to do it or change the plan. Otherwise set "Done: yes", move
    "Task:" in CLAUDE.md to the next task and commit: `NNN T1: implement ...`.
    Stop. Name the next step: `/spec-review` when every task is done or 5 tasks
    are done since the last line under "Reviews", otherwise `/test-first`.

## Tasks without a failing test
- **Setup:** before changing anything, tell me what you'll run to prove it works
  and what it shows now. For a new check, that's an example of bad code it must
  reject. Say "the check accepts bad code now", not "red". Stop for my approval,
  then do the work, run the same proof again and remove any example files.
  Leave "Test commit: none" and continue at step 9.
- **Tests only:** write the tests, then show each one can fail by breaking the code
  in a temporary copy outside the repo. Stop for my review. Commit the tests,
  record the hash and continue at step 9.
