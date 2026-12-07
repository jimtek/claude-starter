---
name: test-feature
description: Run only the tests of one task, one criterion or one spec, and show the result. Changes nothing.
argument-hint: "[T2 | 001-AC5 | AC5 | 001]"
disable-model-invocation: true
---

Target: $ARGUMENTS (if blank, use "Task:" in CLAUDE.md).

Only run tests. Don't change files, commit or fix a failure.

1. Find the tests:
   - A task, such as `T2`: in the current spec's `tasks.md`, take the hashes under
     "Test commit" and "Test fixes". List their files with
     `git show --name-only --format= <hash>` and keep the test files that still
     exist. If there's no test commit, use the task's criteria as below, and say
     that this may include other tasks' tests. If it has no criteria either, say
     it has no tests and stop.
   - A criterion, such as `001-AC5`: tests with that ID in their name. For `AC5`
     alone, use the current spec's number. `AC1` must not match `AC10`.
   - A spec number, such as `001`: tests whose name has `001-AC`.
2. Run them with the "One test file" command in CLAUDE.md, adding the test
   runner's own name filter and its option to list each test. Don't pipe it.
3. If nothing matched, say so. Never report that as a pass.
4. Show a table of test name, result and, for a failure, the first line of the
   error. Then give the totals and the exit code.
