---
name: spec-review
description: In a fresh context, check the work against the spec, including missing tests and code written only to satisfy tests.
argument-hint: "[spec folder]"
disable-model-invocation: true
context: fork
background: false
---

Review finished work against its spec. You have no chat history. Report only:
don't edit or commit anything.

Spec folder: $ARGUMENTS (if blank, use "Spec:" in CLAUDE.md).

Read its `spec.md`, `plan.md` and `tasks.md`, then the code and tests for tasks
marked done. Check:

1. **Criteria:** for each, which code meets it and which test proves it.
2. **Missing tests:** criteria, failure cases or edge cases with no test.
3. **Code written for the tests:** hard-coded expected values, branches on test
   inputs or test environment, mocks of the thing under test. Try inputs the
   tests don't use.
4. **Unchanged tests:** for each "Test commit" hash, list its test files and
   check `git log <hash>..HEAD` and `git status` for later changes to them or to
   test configuration. A change not in another recorded test commit is a finding.
5. **Scope:** behavior the spec doesn't ask for, or lists as out of scope.
6. **Run the tests** and report the real result.

List findings from most to least serious, each with file and line. Then say what
you could not check.
