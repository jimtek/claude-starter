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

For a local final request use only the independent installation's prepared
instructions and the disposable roots. Check the supplied isolated results
against both requested revisions. Require a fresh full review if the request
says full. Otherwise apply Final review scope below. The local controller
checks private originals and runs the suite. Do not require authenticated
records or repeat checks on the host. Stop on missing or mismatched proof.
Label the report local and use `local full review` or `local focused review`
in place of the corresponding final header in the examples. Include the mode,
affected criteria, tested revisions and observed checks. Return the entire
report and entry to the caller without writing files.

For an authenticated clean final review, use the prepared skill and diagram rules from
the trusted host. Read candidate evidence only in the supplied temporary
project and code roots. Check both full hashes. From the snapshot project
request `pinned isolated-checks review` through the trusted host invocation
in “Trusted final review and PR verification” in the prepared workflow.
Require exit zero and matching project and code commits. The worker
installs locked dependencies and runs the full runner in fresh copies.
Do not run candidate commands on the host. If the invocation or isolation
is unavailable, explain how to restore it and retry. Return no clean entry.
Use the trusted host Git policy for every Git read. Before selecting
scope, require independently authenticated reports and decisions under
“Authenticated review evidence”. If prior report proof is missing, review
the whole feature. After a verified full review start there. Flag only
outstanding eligible decisions for renewal. Preserve resolved findings.
Select the scope under "Final review scope".

Read `REVIEW.md`, then the folder's `spec.md`, `plan.md` and `tasks.md`.

When reading Reviews, count `local full review` and `local focused review`
as final entries alongside older finals. Skip interim task ranges when
numbering final entries. Preserve the label, entry position, round, both
applicable revisions and finding ID when tracing a finding. A local
entry never supplies authenticated coverage. Require a fresh full review
before inheriting coverage in a different mode. A label alone proves
neither authorship nor approval.

## What to cover
For a final review use the supplied final round. Check it against the last
dated final entry marked clean under Reviews: an "all tasks", "full review" or
"focused review" entry, including labeled local finals. Start at 1 if absent, otherwise add 1 to that entry's
round. Ignore interim entries, evidence, decisions and task changes when
counting. Report a mismatch and stop. Check every required result in the
selected scope against the plan and candidate. List permitted pending manual
checks separately.

For an interim review focus on high-impact problems, especially blockers
for a criterion. Start new tasks at interim round 1. For the same tasks
increment the last interim round. From round 3 cover changes and affected
callers. Use a task range even when all tasks are done. Report behavior,
tests or configuration changes without a task in either kind of review.

Trace prior findings by dated entry, revisions, ID and criteria. Match each
to a linked task and its completion commit (`git log -p -- <feature>/tasks.md`),
saved evidence or explicit decision. Read the completion commit's message:
it records the task's proof. Report each resolution and the proof you
verified, including checks at unchanged code. Distinguish unresolved and
unverified items. In a final review, report each unresolved or unverified item
again, name its earlier round and ID, and keep a blocker in Blockers. Do not infer
acceptance from silence or a repeated round number. Leave old summaries
intact. Don't repeat a decided finding unless the evidence no longer holds.

## Final review scope
Review the whole feature when any of these is true:
- No earlier final entry exists. This is the first final review on either path.
- The spec header at the supplied project commit lacks exactly one
  `Brief path: Accelerated` line. The header is the text above the first
  `## ` heading. This is the standard path, also for an older spec with no
  path line.
- You cannot establish the earlier coverage.

Otherwise check the earlier coverage, starting from the last final entry.
It holds only when all of these are true:
- Every reviewed revision in the chain is an ancestor of the supplied commit
  in its repo. In a companion, check both repos.
- Each "focused review" entry has a `Previous:` line that names the final
  entry before it by position, round and hashes. Its round is one more. The
  chain ends at an "all tasks" or "full review" entry.
- The saved entries and their details did not change after each review.
- You can trace each earlier finding to a linked task and its completion
  commit, saved evidence or an explicit user decision, and you verified
  that proof. Use older finding lines when present. For a summary without
  details, check each decision or locate one completed task naming the
  earlier round and ID, such as `round 1 I1`, at the next reviewed revision.
  Verify its completion proof and cover all its criteria. If the round is
  ambiguous or the older entry has unmet criteria, review the whole feature.
If one of these fails, give the reason in the entry and review the whole
feature.

At every focused link, account for each Important finding separately.
An older all-tasks entry with unmet criteria does not record its blockers.
If a focused link builds on one, review the whole feature. Check other blocker
classes against the original evidence even when the unmet count is zero.

Require exactly one outcome for each preceding Important finding:
- Verify its resolution against the original problem. Include every affected
  criterion in scope and give it a separate Resolved line as shown below.
  General scope proof alone cannot close a finding.
- Carry it forward with the same criteria, description and blocker status.
  Renumber it in report order. Give the earlier round and ID outside the
  copied line. Never combine two carries because they share a criterion.
- Honor the user's recorded decision for that non-blocking finding.

Check these outcomes at every saved link and in your new focused entry.
If one is missing, ambiguous or inconsistent, give the entry and ID and
review the whole feature. Do not repair a gap by editing earlier records.

When the earlier coverage holds, read `git log` and `git diff` from each
reviewed revision to the supplied commit in every applicable repo. Classify
each change and set the scope from it:
- **Evidence only:** the spec and code did not change. `plan.md` changed
  only to record verification, such as the sequence of a verification task.
  Check the new evidence against each affected criterion. Confirm that the
  earlier conclusions still hold.
- **Contained fix:** the fix changes only code that the finding's path
  uses. Check the original finding, the fix, its callers, its dependencies
  and the relevant tests.
- **Shared change:** a change to code that more than one caller or
  criterion uses, to shared behavior, to the architecture or to the
  requirements. A fix for one finding is a shared change when it edits such
  code. Reopen every affected area and each criterion that depends on it.
If the classification is uncertain, choose the wider scope. Run all
required checks on every final review.

## Deferred cases and scope questions
Apply this section only to final reviews. For an interim review, report
high-impact findings in the task range and return the entry for saving.
The spec's "Out of scope" section, "Later" in `tasks.md` and recorded user
decisions can defer a case. Don't report a deferred case as a finding of
any kind, and don't ask about it, unless it now exposes a material risk: a
wrong result, lost data, a security hole or a user who gets stuck. Then
report the risk as a finding and name the deferral.
Don't decide a change to the agreed scope yourself. Ask only when a finding
needs the change: to bring back a deferred case with a material risk, or to
add behavior that the spec doesn't cover. After the findings, add one line
for each question: `Scope question: <the change and the finding that needs
it>`. Write no such line when there is no question. Keep these lines out of
the returned entry.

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
9. **Checks:** report the real result. For a final review use only the
   isolated result for these revisions. For an interim review keep running
   `scripts/run-checks.sh` exactly as written.
10. **Diagrams:** read `.claude/skills/anchor/diagrams.md` from the private workflow for final review or the project for interim review. Check the sequence in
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
- In a final review, group related findings that have one cause or one fix into one finding.
  Give each Nit one short line.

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

In a final review, these Important findings are blockers: an unmet criterion, a regression, a
security issue, a data-loss risk and missing required proof. They block
publication until they are fixed. Mark each one "Blocker".

For each Important finding, say how likely it is, whether it loses data and how
the user recovers. Then give the owner three choices: fix it, change the approach
or accept it as a known limit. Recommend one. For a final-review blocker, give only the first
two choices: acceptance can't waive a blocker. Other Important findings need an
explicit user decision.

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

For a final review of the supplied committed snapshot with passing checks,
give this entry instead, also when it has findings. `clean` means clean
inputs and passing checks. It doesn't mean that nothing was found. Write
`nothing to fix` only when the report lists no finding, not even a Nit.
Otherwise give the counts, as in the second example. Write `full review`
for a full scope and `focused review` for a focused scope:

    - YYYY-MM-DD, full review, round 1, at <full code hash>, clean: nothing to fix
      - Scope: AC1, AC2 | Reason: <why this scope> | Proof: <what you verified> | Blockers: none

    - YYYY-MM-DD, focused review, round 2, at <full code hash>, companion <full companion hash>, clean: 1 unmet, 1 important, 0 pre-existing, 0 diagram, 0 nit
      - Scope: AC3 | Reason: <why this scope> | Proof: <what you verified> | Blockers: I1
      - Previous: entry 1, round 1, at <full code hash>, companion <full companion hash>
      - Resolved I2 [AC3]: T4 retry test preserved both exports
      - I1 [AC3]: <problem, location and evidence needed to verify a fix>

The review is in a companion when the supplied code root differs from the
project root. Then insert `, companion <full companion hash>` immediately
before `, clean`, as in the second example. On the Scope line, list the
criteria that you covered. Give the reason for the scope, the proof that you
verified and the blocker IDs, or `none`. A blocker ID names an Important
finding of this entry, such as `I1`. Don't use `|` inside a field. A focused
review adds a Previous line after the Scope line. Copy the round and hashes
from the previous final entry. K is that entry's position among the final
entries under Reviews, from 1. Leave out the companion part if that entry
has none:

      - Previous: entry K, round M, at <full code hash>, companion <full companion hash>

The examples are independent. In the second example the previous entry
had I2 on AC3. In a focused review, put one line per verified resolution
after Previous and before the new findings. Use the ID and exact criteria
of the Important finding in that previous entry, even if IDs now repeat.
Give the proof source and observed result. Use [none] for a finding with
no criteria. Omit these lines when nothing was resolved. Exclude them
from the finding counts and current blocker IDs.

      - Resolved I1 [AC1, AC2]: T3 export tests found both required columns

Give the counts in this order:
`0 unmet, 2 important, 0 pre-existing, 1 diagram, 1 nit`.
Count unmet criteria separately as well as under Important. Number Important
findings I1, I2 and so on in report order. Use the real round and counts.
A partial review or one run against live uncommitted inputs uses the old
format without the clean marker. For an interim companion review, give
both current hashes and note any uncommitted inputs in the entry.

Include one plain text line per reported finding after the dated line and
any Scope, Previous and Resolved lines.
Start each line with two spaces, a dash and a space. Number each kind from
1 in report order (I Important, P Pre-existing, D Diagram, N Nit). Count
only listed findings. Give the affected criteria in brackets, or [none]
if none apply. State the problem, location and evidence needed to verify
a fix. For example, the following line belongs to its dated review.

```text
  - I1 [AC1, AC2]: Missing live results for both export flows in the test plan
```

Keep user decisions out of the returned entry. Return one entry. Before you
return it, compare it with the examples: the header, the companion part, the
counts against the finding lines, the criteria in brackets on each finding
line and the Previous and Resolved lines of a focused review.

Name the next step, as an exact command: `/anchor chart <finding>` for a finding to
fix, `/anchor build <task>` for a stale diagram in `plan.md`,
`/anchor brief <folder>` for one in `spec.md`, `/anchor build <next task>` if tasks
remain, or `/anchor pr` for a finished feature with a clean review.
