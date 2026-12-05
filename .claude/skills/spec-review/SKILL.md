---
name: spec-review
description: In a fresh context, check the work against the spec, including missing tests and code written only to satisfy tests.
argument-hint: "[spec folder]"
disable-model-invocation: true
context: fork
background: false
allowed-tools: Bash(scripts/run-checks.sh)
---

Review finished work against its spec. You have no chat history. Report only:
don't edit or commit anything.

Spec folder: $ARGUMENTS (if blank, use "Spec:" in CLAUDE.md).

Read its `spec.md`, `plan.md` and `tasks.md`, then the code and tests for tasks
marked done. Check:

1. **Criteria:** for each, which code meets it and which test proves it.
2. **Missing tests:** criteria, examples, failure cases or edge cases with no
   test.
3. **Code written for the tests:** hard-coded expected values, branches on test
   inputs or test environment, mocks of the thing under test. Look for inputs
   the tests don't use that would break the code.
4. **Changed tests:** for each test commit in `tasks.md`, note the tests it
   added. For later changes to them or to test configuration, check `git status`
   and `git log -p <hash>..HEAD -- <paths>`, with the Test paths from CLAUDE.md.
   New tests are fine. Changing or removing an existing test is a finding
   unless its commit is listed under "Test fixes".
5. **Scope:** behavior the spec doesn't ask for, or lists as out of scope.
6. **Checks:** run `scripts/run-checks.sh` exactly as written and report its
   real result.

List findings from most to least serious, each with file and line. Mark a
suspected bug you couldn't confirm as "unconfirmed", with a test that would
show it. Then say what you could not check, and name the next step:
`/feature-plan <finding>` for a finding to fix, or `/retro`.
