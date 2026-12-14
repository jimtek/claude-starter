---
name: spec-review
description: Only for /anchor review, which the user types. Never start it for any other reason.
argument-hint: "[spec folder]"
user-invocable: false
context: fork
background: false
allowed-tools: Bash(scripts/run-checks.sh)
---

Review finished work. You have no chat history. Report only: don't edit or
commit anything.

Spec folder: $ARGUMENTS (if blank, use "Spec:" in CLAUDE.md).

For a clean final review, the caller supplies temporary project and code roots
and full commit hashes. Use only those roots, including for Git, imports and
checks. Run the project root's scripts/run-checks.sh from that directory. A
companion uses the supplied clean team checkout. Check both hashes. Review
the whole feature on every clean final review, including rounds 3 and later.

Read `REVIEW.md`, then the folder's `spec.md`, `plan.md` and `tasks.md`.

## What to cover
For a final review use the supplied final round. Check it against the last
dated "all tasks" entry marked clean under Reviews. Start at 1 if absent,
otherwise add 1 to that entry's round. Ignore interim entries, evidence,
decisions and task changes when counting. Report a mismatch and stop.
Review the whole feature every time. Check every required result against
the plan and candidate. List permitted pending manual checks separately.

For an interim review focus on high-impact problems, especially blockers
for a criterion. Start new tasks at interim round 1. For the same tasks
increment the last interim round. From round 3 cover changes and affected
callers. Use a task range even when all tasks are done. Report behavior,
tests or configuration changes without a task in either kind of review.

Trace prior findings by dated entry, revisions, ID and criteria. Match each
to a linked task and its completion commit (`git log -p -- <feature>/tasks.md`),
saved evidence or explicit decision. Report each resolution and the proof
you verified, including checks at unchanged code. Distinguish unresolved
and unverified items. Do not infer acceptance from silence or a repeated
round number. Leave old summaries intact. Don't repeat a decided finding
unless the evidence no longer holds.

## What to check
1. **Criteria:** for each, which code meets it and which test proves it.
2. **Bugs the spec doesn't mention:** follow each action from the user to the
   saved data and back, with the cases in `REVIEW.md`. The spec can have gaps,
   so code that matches it can still be wrong.
3. **Missing tests:** criteria, examples, failure cases or edge cases with no
   test.
4. **Code written for the tests:** hard-coded expected values, branches on test
   inputs or test environment, mocks of the thing under test. Look for inputs
   the tests don't use that would break the code.
5. **Content Claude wrote,** such as questions, sample data or help text: is it
   right, and not only in the right form? Check it against the spec's quality
   criterion and say how much of it you checked.
6. **Changed tests:** for each test commit in `tasks.md`, note the tests it
   added. For later changes to them or to test configuration, check `git status`
   and `git log -p <hash>..HEAD -- <paths>`, with the Test paths from CLAUDE.md.
   New tests are fine. Changing or removing an existing test is a finding
   unless its commit is listed under "Test fixes".
7. **Finished tasks:** for each done task, setup tasks included, compare every
   part of its text and of its part of `plan.md` with the code and configuration.
   List each part that's missing or different. "Done: yes" isn't proof.
8. **Scope:** behavior the spec doesn't ask for, or lists as out of scope.
9. **Checks:** run `scripts/run-checks.sh` exactly as written and report its
   real result.
10. **Diagrams:** read `.claude/skills/anchor/diagrams.md`. Check the sequence in
   `spec.md` against the criteria, and against the code once every task is done.
   Check the sequence of each done task in `plan.md` against both. Report one
   that is stale, still says "Proposed behavior" or has a second copy. A done
   task without a sequence isn't a finding: it may be older than this rule.

## Before reporting
- Try to prove each finding wrong: read the callers, the tests and the code that
  might already handle it. Drop it if you succeed. Mark a suspected bug you
  couldn't confirm as "unconfirmed", with a test that would show it.
- Look for the same problem everywhere else, such as in every similar action.
  Report it once, listing every place.

## Report
Start with the number of findings of each kind, or say there's nothing to fix.
List them from most to least serious, each with file, line and an example of
what goes wrong:
- **Important:** a wrong result, lost data, a security hole, a crash, a failure
  the user isn't told about, a user who gets stuck, an unmet criterion, a missing
  part of a done task, or a changed test that isn't listed. Being unlikely
  doesn't make one of these a nit.
- **Pre-existing:** an important problem that was there before this work.
- **Diagram:** a stale diagram. Give its file and heading, the message that's
  wrong, and the line of the spec or code that proves it. If the code breaks a
  criterion, that is an Important finding instead.
- **Nit:** anything else. List at most 5, and say how many you left out.

Name the commit you reviewed and any uncommitted changes. Then say what you could
not check. If this is round 3 or later and there are
still Important findings, say what they have in common and suggest a change of
approach, not more separate fixes.

For each Important finding, say how likely it is, whether it loses data and how
the user recovers. Then give the owner three choices: fix it, change the approach
or accept it as a known limit. Recommend one.

Compare the actual diff with the high-risk areas in REVIEW.md and the rules or
effects in the task's approval record, if available. When the change affects
authentication, permissions, private data or handling of untrusted input,
recommend `/anchor security-review <target>` with the actual file or component
and the reason. Keep the findings, review line and normal next step. A high
risk rating alone or a copy edit in a sensitive file does not warrant this
recommendation. Leave starting the security review to the user.

Give the entry to add under "Reviews" in `tasks.md`, using today's date and
the current commit:

    - YYYY-MM-DD, T1-T5, round 1, at <hash>: 2 important, 1 diagram, 1 nit

For a verified clean final review with passing checks, give this line instead:

    - YYYY-MM-DD, all tasks, round 1, at <full code hash>, clean: nothing to fix

In a companion insert `, companion <full companion hash>` immediately before
`, clean`. If there are findings, replace “nothing to fix” with counts in
this order: `0 unmet, 2 important, 0 pre-existing, 1 diagram, 1 nit`.
Count unmet criteria separately as well as under Important. Number Important
findings I1, I2 and so on in report order. Use the real round and counts.
A partial review or one run against live uncommitted inputs uses the old
format without the clean marker. For an interim companion review, give
both current hashes and note any uncommitted inputs in the entry.

After either dated line, include one plain text line per reported finding.
Start each line with two spaces, a dash and a space. Number each kind from
1 in report order (I Important, P Pre-existing, D Diagram, N Nit). Count
only listed findings. Give the affected criteria in brackets, or [none]
if none apply. State the problem, location and evidence needed to verify
a fix. For example, the following line belongs to its dated review.

```text
  - I1 [AC1, AC2]: Missing live results for both export flows in the test plan
```

Keep user decisions out of the returned entry.

Name the next step, as an exact command: `/anchor chart <finding>` for a finding to
fix, `/anchor build <task>` for a stale diagram in `plan.md`,
`/anchor brief <folder>` for one in `spec.md`, `/anchor build <next task>` if tasks
remain, or `/anchor pr` for a finished feature with a clean review.
