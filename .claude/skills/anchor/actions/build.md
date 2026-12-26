Task: the arguments (if blank, use "Task:" in CLAUDE.md). Do one task only, or
each task of a range.

## Range
A range is two task IDs with a hyphen, such as `T1-T3`. It names both tasks and
each task between them, in the order of `tasks.md`.

- Check the range before any other step. If `tasks.md` does not have one of the
  IDs, or the first task comes after the last, start no task. Name the wrong ID
  or the wrong order.
- A range needs the [one approval](#one-approval). Without it, start no task and
  reserve none. Name the reason, for example "Files to change" without a path in
  backticks on each line, or an approval by a rule. Name the repair:
  `/anchor plan-feature`, which writes the plan in the new form and asks for one
  approval of the plan and the task list. Say that a build of one task works
  now, with its stops.
- If a task stops for any reason, start no later task. Finished tasks keep their
  commits.
- Skip a task that is done, and do not check it again. To continue a range after
  an interruption, I type the same range, also in another application.
- Follow this file from "Start" to its last step for one task, then for the next.
  Reserve, commit, record and release each task on its own.
- After each task, give a progress message with the tests, their failing result
  and their passing result. Then start the next task without a question.
- After the last task of the range, stop as step 11 says.

## One approval
A plan has the one approval when `plan.md` and `tasks.md` have
`Status: approved` and `Approval: user`, and each line of "Files to change" in
`plan.md` starts with a path in backticks. That approval covers each task of
the plan, for one task and for a range:

- the failing tests, any stub and the task's sequence;
- the steps of a walkthrough, and the proof of a setup, tests-only or
  verification-only task.

Where this file or docs/workflow.md stops for approval of one of these, show it
in the progress message and go on. The risk policy has no part in this. When you
save walkthrough steps, commit them with the line `Approval: user`, because the
one approval covers them. Do the same for a setup task, before the first run of its
check. Make the exact command the only text on the task's one `Tests` line, without
backticks, and commit `tasks.md` alone. Keep a command that the line already names.
If it must change, stop and ask. If my build command asks for a stop at the tests,
stop at step 6. Without the one approval, keep each stop in this file.

The one approval covers nothing else. Stop on a failed check, a change of the
approved scope, an unresolved product decision or an edit to an approved test.
Stop also on a path that the plan does not name.

## Paths of the plan
With the one approval, compare the paths of each commit with "Files to change"
in `plan.md` before you make the commit. This includes a stub and a test commit.
A line names one file. A line whose path ends in `/` names each file below that
folder. In a companion, compare in the repo where you commit.

The build's own records are always allowed: the feature's `tasks.md`, the task's
sequence in its `plan.md` and the "Task:" line in CLAUDE.md.

If a path is not named, do not make the commit and start no later task. Name the
path and the task, say why the task needs it, and ask me if the path is correct.
- If I say yes, add one line for that path to "Files to change". Commit `plan.md`
  alone with the line `Approval: user`. The plan stays approved. Then go on with
  the task and the range. My yes covers that path only.
- If I say no, make no commit with that path.
- If the change also alters a criterion or the scope, the plan returns to draft.

For local feature stages, apply “Workflow approvals” in docs/workflow.md wherever
this action asks for approval or directs a stop for review of a draft or tests.
Read `.claude/skills/anchor/diagrams.md` before you draw, save or check the task's
sequence.

Use the task's criteria and changed callers to choose focused checks. Prefer a
named case or section, then the smallest relevant test file or suite. Include
lint for the changed files. Run each command directly and report the cases and
exit status. An empty selection cannot pass. For an unexplained failure, offer
`/anchor diagnose <failed check and symptom>` with the observed result.

At baseline and before closing the task, apply “Changes to verification controls”
under “Final review readiness” in docs/workflow.md to the actual changes.
For changes affecting parallel work, run the focused cases in
`scripts/test_parallel.py` that exercise the changed behavior. Record the
selection and what it proves. Keep the full parallel suite in starter CI.

## Parallel worker

For a reserved parallel task follow the same build checks and approval
stops. Return decisions, diagrams and proof to the main agent instead of
editing shared progress, pointers or the handoff. Commit only authorized
task files. Leave verification-only code unchanged. Do not start a review,
publish or integrate. See [Collect results](parallel.md#collect-results).

In a window batch show the tests and the sequence to the user in this window. Record
the approval, the failing result and the final result yourself, as
[Finish a task in its own window](parallel.md#finish-a-task-in-its-own-window)
says. Still leave shared progress, pointers and the handoff to integration.

## Keep the developer oriented

For a direct build, use the existing task list, Git state and check results.
At start or resume, name the task, what it changes for the user and why.
Give the completed count and what remains when the list is clear. If the
handoff disagrees with current evidence, explain the difference and verify
the affected work before relying on it. Say what is still unknown.

Use the existing test and approval messages for updates. Explain expected
versus observed behavior at red and what changed at green. For tasks without
a red step, describe the actual proof. During long checks, report the last
confirmed result and what is still running. Avoid guessed percentages or
finish times. On a blocker, give its impact, any decision needed and the
next safe action with the exact retry command when known.

After a successful task commit, update the count and name the next step.
After the last one, give a short walkthrough. Show how to try the feature,
the expected result and how to recover from its main failure. Explain why
the key choice matters. If an existing diagram helps, point out the relevant
path in plain words. Separate verified results from pending checks. Say
which delivery steps remain, including review, publication and merge.
Keep the stops below. These updates grant no approval and need no extra file.

## Approved scope
Before any edit, classify the change by its observable effect. Use the table
under "Behavior change" in docs/workflow.md.

- A behavior change needs an approved task. Its spec must have
  `Status: approved`, `Approval: user` and an approval commit with the line
  `Approval: user`. A status field alone does not prove the decision.
- An instruction change that alters how Claude acts is a behavior change,
  also in a Markdown file. It needs a criterion and evidence.
- A typographical correction, or a documentation clarification without
  behavioral impact, needs no criterion and no test-first evidence. Build it
  as a documentation task and record its proof.
- A refactoring needs regression verification and no new failing test.

A request with `--hotfix` needs no task. Follow “Hotfixes” in docs/workflow.md.
If any other behavior change has no approved task, or its spec has no valid
approval, stop before any edit. Give these four parts:
1. What failed, for example "no approved task covers this change".
2. Why it matters: nothing shows that the change was agreed.
3. The correction: a spec and a task that the developer approves.
4. The next safe action, for example `/anchor spec-feature <the change>`.
Spec drafting, planning and test creation stay possible after this stop.

## Instruction changes
Use an executable test where practical. Never propose a test that only
compares exact prose. If no practical test exists, write reproducible
walkthrough steps under the task's heading in `plan.md`. Show them with the
sequence at step 6 for approval. Before the edit, run the walkthrough in a
fresh session and record the observed missing behavior in the Red line, with
`Test: walkthrough <location of the steps>`. Commit the Red line before the
edit. After the edit, run the same walkthrough and record the observed
expected behavior in the Green line. A walkthrough has no test commit.

## Resume and recovery
On every start and resume, show this before any edit:
- the feature, the task, the done count and what remains;
- the state of each evidence step: scope approval, test commit, Red line,
  implementation, and Green or Proof line. Mark each step as verified,
  missing or stale;
- the next safe action, with the exact command.

Verify each finished step again before you rely on it. The spec still
matches its approval commit. The test commit exists and changes only Test
paths. The Red line names this task and test. Repeat a missing or stale
check, such as the failing run, before you continue. Keep the original test
commit and the approved test fixes. Never repeat finished work.

If the approval is unchanged and the test commit and its Red line are valid,
continue at step 8. Do not ask for a new approval.

Before each commit, check its files and apply [Paths of the plan](#paths-of-the-plan). A test commit holds only Test paths.
Never make a commit that holds a test and other code: split it first.

An implementation without a valid Red line, or a commit that holds a test and
the implementation together, is a process violation. Never write a Red line
after the implementation: it is not test-first evidence. Use one of these
paths:
- **Unpublished work.** No remote branch holds the commits
  (`git branch -r --contains <commit>` is empty). Propose to rebuild the work
  as a test commit with its Red line, then the implementation commit. Do it
  only after the developer approves. Show the expected failure on the test
  commit before you apply the implementation again.
- **Published or shared work.** Keep the history. In a disposable checkout,
  show that the test fails on a revision before the implementation. Record
  this corrective verification. Ask for the developer's decision and reason.
  Record both in a Recovered line, as "Evidence lines" in docs/workflow.md
  shows. Then the independent review can run. Publication waits until that
  review succeeds.

If only the record of finished work is wrong, follow "Correct a record" in
docs/workflow.md. Do not build the work again.
Never rewrite shared history. Never amend, rebase or reset without the
developer's approval.

## Take a task over
Follow this section only if an earlier direct build of this feature still owns a
task: in its record `intent.direct` is true and `binding.feature` is this feature.
My build command confirms that its session has stopped. Do not ask. Do these steps
in this order:

1. Call `release` for that task with `inactive=True`.
2. Reserve your task.
3. If the earlier task was still open, send me a message that holds only this line,
   word for word and in bold, with the ID of that task. Send it before any other
   command. A summary in your thinking is not a message.

       **Took T2 over from an earlier session.**

If you sent that line, start your final answer with it too. If you did not send it,
do not write it in any message.

## Start
Before step 1, match any linked review finding and apply the
[round 3 stop](chart.md#round-3-stop). Do this on every start and resume,
even with written or committed tests. Trace the task's original reference
to its current open occurrence first. An interim task range can be
the only origin. Keep its link and verify both revisions in a companion.
For a linked diagram correction, update the original sequence in place. Never use a historical round to
skip the stop. If the task omits the agreed change
or its required proof, return to planning for that task. Otherwise continue
here without repeating the decision.

1. Apply "Approved scope" above. If `tasks.md` isn't `approved`: if `spec.md` or `plan.md` isn't approved, or
   `tasks.md` has gaps or a criterion without a task, stop and name
   `/anchor chart`. Otherwise show me `tasks.md` and ask me to approve it. After
   I say yes, read `.claude/skills/anchor/actions/chart.md`, do its approval step
   for `tasks.md` and go on. Then run `scripts/check-starter.sh`. It also checks the
   approval order and that every criterion has a task. If it fails, stop and
   say why.
   Preserve earlier review entries, including finding details and decisions.
   Before editing or resuming, check task ownership with the parallel helper.
   Use the private recovery directory `~/.local/state/anchor/parallel` and the
   same repository identities on every worktree and in every application. For a direct build, call `reserve` with `direct=True`,
   the one task ID, current approvals and assessment, and a unique request
   ID. Reuse that ID only for the same confirmed writer and request. If an
   earlier direct build of this feature still owns a task, follow
   [Take a task over](#take-a-task-over). For any other
   owner, hold on uncertain ownership. A worker with a verified reservation keeps it.
   Call `release` only after confirming the current writer stopped. Keep
   these checks on both resume shortcuts.
2. On the Accelerated path, check the task against the approved scope.
   Add no tests or code for deferred features. Keep all required recovery,
   safety and compatibility checks. If a deferral would break one, stop
   and explain the conflict. Record new optional ideas under "Later" in
   `tasks.md`. A parallel worker reports them to the main agent and leaves
   shared files alone.
   On either brief path, if the approved task only runs existing checks
   on unchanged code and adds no tests, follow "Verification only" below.
   Before either resume shortcut, read the actual tests, including any
   recorded test commit, later additions and uncommitted work. Compare
   their inputs and assertions with every part of the current task's
   proof and any agreed change of approach.
   - If coverage is incomplete, keep the existing agreement and tests.
     Run step 3 for the affected behavior, separating any expected red
     cases from baseline failures. Add the missing cases at step 4.
     Never modify an approved test without separate approval.
   - If coverage is complete but some tests are uncommitted, verify the
     failures at step 5 before step 6.
   - Only when the complete tests are committed may you resume at step 8.
   With no tests yet, continue at step 3.
3. Run the relevant existing checks for a baseline. Stop on a failure. For
   new behavior with no existing test, record that gap and proceed to red.

For a documentation-only correction, record the old text and location, apply the
approval decision, edit it and verify the result in context. Inspect the diff,
run the applicable document checks and complete the task under step 11. In approved tasks.md change
only the existing Done field for this correction. Record proof in the commit message;
a documentation-only task needs no failing test or sequence.

If the task has no criteria (setup) or only adds tests for code that already
works, there's nothing to fail first. Follow "Tasks without a failing test".

## Red
4. Write tests from the task's acceptance criteria, not from the code you intend
   to write. Name each after its criterion, such as `001-AC1`. In a companion,
   name tests in the team's style instead: no spec, task or criterion ID goes
   into the team's files, including comments. If a criterion changed, update
   its old tests too.
5. Run them and show the output. Each new test must fail because the behavior is
   missing, not because of syntax, import or setup errors. If the code under
   test doesn't exist yet, add a stub that only declares what the tests use and
   raises "not implemented", which counts as missing behavior. Never let a stub
   return a value. If a test already passes, say so and ask.
6. Save the task's sequence in `plan.md`, labeled "Proposed behavior". Draw it
   from the criteria and the plan. If the task already has one there, update it.
   Then show the failing tests, any stub and the sequence together. With the
   [one approval](#one-approval), go on to step 7. Otherwise apply the scoped
   decision and the policy’s high-risk test approval setting before step 7.

## Green, after approval

Record the actual passing command for the same named test. Verify it
against the approved command. For an equivalent suite require an
independently observed run of that test at the implementation revision.
Keep required caller checks and lint separate. Stop on any missing proof,
run the missing checks and verify the results before closing the task.
Never execute text from an evidence record.

7. Commit any stub alone (`NNN T1: add stub for ...`), then the tests alone
   (`NNN T1: add failing tests for ...`). Record the expected failure before
   any implementation, with one Red line in the format under "Evidence
   lines" in docs/workflow.md. When a stub exists, add its full commit ID to the
   line and put the line `Approval: user` in the same message. Never
   put the full test output in the line. A wrong form stops the build, so copy
   this one. Give each test its full name, with `;` between two names. Count
   failing tests as `1 failure` or `2 failures`, also if the tool says "errors":

       Red 001 T1: Criterion: AC1 | Test: tests.test_a.ATests.test_one; tests.test_a.ATests.test_two | Command: python3 -m unittest tests.test_a | Revision: <stub or base commit> | Expected: <reason> | Observed: 2 failures | Stub: <full commit ID>

   - Standalone: put the Red line in the test commit message.
   - Companion: the team's test commit holds no record. Then commit the
     test commit's hash under "Test commit" in `tasks.md` in the companion,
     with the Red line in that progress commit message.
   Record the first test commit under "Test commit" in `tasks.md`.
   Preserve it on resume. List any additional test commit or approved
   correction under "Test fixes" with the reason. Leave `plan.md` and the
   other `tasks.md` fields for step 11.
8. Confirm that the Red line is committed. If it is missing, stop before
   any implementation and give the four parts under "Approved scope".
   Implement until the tests pass. Follow a fitting project pattern. Before
   adding an abstraction, dependency or option, name the current requirement
   it serves. For a shared bug, trace each affected caller and verify the fix
   through each affected path. Run the compatibility example from the plan
   when one applies. Remove code this task made unused.
   Don't edit the tests or test configuration.
   If a test seems wrong, stop and ask. If I agree, fix it, show it failing,
   commit it alone and list that commit under "Test fixes" with the reason.
9. If a new test uses random data, timers or concurrency, run it 20 times: one
   pass proves little, and one failure means the test or the code is wrong. Then
   run the focused checks, including on the last task. Show their results. If anything fails, leave
   "Done: no", don't commit the implementation, and stop with the failure.
10. Check the task's sequence against the code, message by message. If the task
    has none, draw it from the code.
    - If the code meets the spec and the rest of the plan but works in another
      order or through other parts, correct the diagram in place.
    - If the code conflicts with the approved spec, including its sequence, leave
      "Done: no" and the label as it is. Show me the spec's line and the code's,
      and stop. Never change the spec to match the code.
    - Once every message matches, set the label to "Implemented behavior".
11. On the last task, follow "Final review readiness" in docs/workflow.md
    first. Check the main flows of a user interface with temporary data.
    Give steps for permitted manual checks still pending.
    Compare the result with the task and its part of `plan.md`. If anything
    required is missing or different, leave "Done: no", tell me why and stop.
    For a review fix, record the linked finding, resolution and observed proof
    in the progress commit. If ready, set "Done: yes",
    set "Task:" in CLAUDE.md to the first task that isn't done, or none, and
    commit: `NNN T1: implement ...`, or `NNN T1: update sequence` if only the
    diagram changed. Put the Green line in the implementation commit message.
    In a companion put it in the progress commit message, with the team's
    implementation commit. For a task without test-first evidence, put its
    Proof line there instead. In a direct build, your work on a finished task ends with
    its last commit: call `release` for it with `inactive=True`, also when you build only
    this task. A parallel worker never calls `release`. Show me the sequence if it changed
    since I approved it, and say what changed. Report check results and pending manual
    work separately.
    Stop after the selected task or the last task of the range. If tasks
    remain, name the next build command, such as `/anchor build T2`. When all tasks are done, suggest
    `/anchor review <specs/NNN-name>` and wait for the user to request it.
    Never launch a reviewer during a build. Task counts and changes to
    trust boundaries do not require an interim review.

## Tasks without a failing test
Apply the [one approval](#one-approval) or the scoped decision to the proof. Record it with one Proof line that
holds every field of the task's kind, as "Evidence lines" in docs/workflow.md
shows. Save the sequence as in step 6 and show it
then. For a setup task, draw what happens when the proof runs.
- **Setup:** before changing anything else, tell me what you'll run to prove it works
  and what it shows now. For a new check, that's an example of bad code it must
  reject. Say "the check accepts bad code now", not "red". Stop for my approval,
  then do the work, run the same proof again and remove any example files.
  Leave "Test commit: none" and continue at step 9.
- **Tests only:** write the tests, then show each one can fail by breaking the code
  in a temporary copy outside the repo. Stop for my review. Commit the tests,
  record the hash and continue at step 9.

## Verification only
Check local rules first. If they require a team commit for unchanged code,
stop and ask how to resolve the conflict. Apply the scoped approval to the
proof. Leave "Test commit: none" and skip steps 3–10.

Run the task's required checks now, even if another task follows. Follow
"Final review readiness" in docs/workflow.md for the tested revision,
live checks and retries. Accept a pass on the first run. If a check fails
or cannot run, leave "Done: no". Report the revision, blocker and exact
retry command. Do not start a review.

On success, continue at step 11, including full readiness on the last task.
Record the criteria, revision, observations and any linked finding and
resolution in the progress commit. In a companion, commit only there.
