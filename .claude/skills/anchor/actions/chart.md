When reading Reviews, count `local full review` and `local focused review`
as final entries alongside older finals. Skip interim task ranges when
numbering final entries. Preserve the label, entry position, round, both
applicable revisions and finding ID when tracing a finding. A local
entry never supplies authenticated coverage. Require a fresh full review
before inheriting coverage in a different mode. A label alone proves
neither authorship nor approval.

Accept an existing `NNN-name` feature folder as the first word, with or
without the `specs/` prefix. Match a direct child of `specs/` containing
`spec.md`. For merged work, also check the default branch if the folder is
absent from this checkout. Use the remaining text verbatim as the finding.
Otherwise use the current feature and the whole argument as the finding.
Stop on an invalid explicit `specs/` path.
For a different target or an interrupted switch, follow “Switching features
for a fix” in docs/workflow.md before editing pointers or feature files. Use
that checkout and folder throughout.

## Round 3 stop
[The owner decides](../../../../docs/workflow.md#the-owner-decides) overrides
each limit in this file on blockers, acceptance and rounds. Give the risk and
one recommendation. Then follow the owner's choice.

For a direct fix request, planning or a linked build, first match the
finding using step 1. Check the target before a build referral, a resume
shortcut or any task, test or code edit.

Treat the requested ID as a starting point. Resolve its current status
before deciding which rule applies. This includes direct fixes, old links
in approved tasks and every build resume.

1. Search every dated entry, including interim task ranges. Match the
   feature, date, entry position, review kind, task range if interim,
   round, revisions and finding ID. Record criteria, description and
   blocker status. For a short round and ID request, check unfinished
   tasks for an exact source link before asking. If one unfinished task
   uniquely identifies a matching entry by kind and revisions, follow
   that link and name it. Respect any explicit range or revision. If
   several candidates remain, ask which entry before edits or referral.
   An interim entry alone is a valid source.
   It never counts toward final numbering, coverage or publication.
2. Trace later occurrences in order. An interim finding can remain open
   without any final entry or become a verified final finding. A later
   interim report cannot waive a final blocker. Check explicit links,
   verified decisions, resolutions and task proof. Follow a carry by the same criteria, description and blocker
   status even if its ID changed. For a full review with revised wording,
   require evidence that the same issue is still open. Compare the
   underlying issue and its proof, not Markdown or severity labels.
   A reused ID, similar topic or shared criterion alone proves nothing.
3. If the issue was resolved or validly accepted, report the proof and
   stop. Treat a later regression as a new finding. Optional items can
   remain open without another line. Do not infer closure from omission.
   If an important link is missing, ambiguous or contradictory, show the
   competing evidence and ask for clarification before edits or referral.
4. Apply the rules below to the **current open occurrence**, including
   its current kind and round. For example, if round 2 I2 is carried as
   round 3 I1, either reference requires the round 3 stop, even if round
   3 I2 is unrelated. Link the current occurrence and retain the original
   reference in the task. Reuse an agreement only for the same approach,
   scope and proof. An optional finding that remains optional proceeds
   even if the same entry has Important findings.

- For a targeted optional finding, including an interim diagram, draft
  one linked task in step 5 or reuse a matching unfinished one. Include
  the original range, date, round, ID and applicable revisions. A
  completed task owning a stale diagram is not the linked correction.
  Do not refer the developer back to that completed task. Correct its
  existing sequence in place through the linked task.
- For an Unconfirmed finding, honor a valid decision. Otherwise offer only
  the named check (recommended) or acceptance with a reason and wait for
  my choice. Running only that check needs no change of approach. Missing
  required proof still blocks.
- To fix a **blocker of final round 2 or of a later final round**, draft
  no task on a request to fix it. Answer with these three choices and stop:
  - Make the promise smaller: `/anchor brief <folder>`.
  - Remove the part: `/anchor brief <folder>`.
  - Park the feature. The work stops, and you change no file.

  A smaller promise cannot defer a case that the reviewer skill forbids
  to defer. The next final review checks the change. If it lists a
  blocker, this rule applies again. If I say in plain words that I want
  one more fix round, draft the task and record my order in it. The rule
  for round 3 below stays.
- To fix an **Important finding from round 3 onward**, check for my
  explicit agreement to the approach for this finding. An existing task
  or test commit alone is insufficient. Without agreement, read
  [Reassessment](../../spec-review/SKILL.md#reassessment) and give all six
  parts, even for a new cause. Propose one change of approach and stop
  until I agree. For a non-blocking Important finding, also offer acceptance
  with a reason. Never offer acceptance for a blocker.
- Reuse matching agreement on every path, including build resume. If an
  approved unfinished task covers the approach and proof, use it. Otherwise
  assess risk and write one pending draft in `tasks.md` at step 5. Revise
  the linked unfinished task in place. Add one only if none matches.
  Even when approval is manual, show the written draft before asking for
  task approval. Do not ask separately for permission to draft.
- Record the agreed approach and the proof that closes the whole class.
  Derive tests from the rule across input forms, callers and layouts.
  Include valid controls and verify which operations a refusal prevents.
  Agreement alone never approves the task, changes to approved tests or
  implementation. Keep the usual workflow approvals.

## Plan the feature
For local feature stages, apply “Workflow approvals” in docs/workflow.md wherever
this action asks for approval or directs a stop for review of a draft or tests.
1. Read the selected feature’s `spec.md`. If its Status is not
   `approved`: if it has gaps or open questions, stop and name
   `/anchor brief <folder>`. Otherwise show it and ask me to approve it. After I
   say yes, read `.claude/skills/anchor/actions/brief.md`, do its approval step and
   go on.
   If the finding is behavior the spec doesn't cover, stop and suggest revising
   it with `/anchor brief <folder>`. The rule under "When things go wrong" covers
   every action, even one without an example. If `plan.md` and `tasks.md` are both
   approved and there's no finding, say so and stop. The exception is a plan
   without the one approval, which `build.md` describes. Return both files to
   draft, write "Files to change" in the template's form, change nothing else
   and ask for the one approval as step 5 says.
   For a finding, reread `spec.md`, `plan.md` and `tasks.md` and recheck
   current revisions in each applicable repo first, including after a lost
   reply, restart or duplicate request. If any read or save fails, explain
   the reason and exact retry steps, and stop. Also:
   - Match a review finding to its dated entry and ID. If a label repeats,
     use the code and companion hashes or entry position. Ask if ambiguous.
     If the entry is missing or ends with an unfinished partial entry in
     `Reviews`, follow the save retry in `review.md` first: complete only an
     exact trailing prefix from the verified original report and confirm its
     round and location, or stop and request that report when unavailable.
     Preserve all prior entries and decisions. For an older summary, get
     missing details from the report. Never guess.
     A diagnosis supplies reproduction evidence. Keep it with the task.
   - Search for every other place with the same problem, such as each similar
     action, and list them. One task fixes and tests them all.
   - Check `Blockers:` on the entry's `Scope:` line and the blocker classes:
     unmet criteria, regressions, security issues, data-loss risks and
     missing required proof. Acceptance cannot waive a blocker in any round.
     Never offer or record acceptance for a blocker.
   - Honor valid decisions. Apply the [round 3 stop](#round-3-stop) to
     the current open occurrence, tracing forward from the requested ID.
   - If I choose acceptance, require a separate explicit decision and reason
     for each non-blocking Important finding. For a final decision read
     the installed `status` first.
     Stop if the registration, original or mode cannot be verified.
     - Local mode. Follow “Local final reviews” in the trusted workflow.
       Use the installed `decide` command with the registered roots and
       base. Supply the original key, finding ID and one-line reason.
       Match the returned report to the feature, round, revisions and
       finding. Show the report and proposed reason. Answer `decision`
       with true only for that explicit choice. Retry the same command
       after interruption. The controller saves the entry and decision.
     - Authenticated mode. Follow “Authenticated review evidence” in the
       trusted workflow. Verify the report and capture each authenticated
       decision before saving it. Recover the same event on retry. Ask
       again only if capture never succeeded. Stop without host support.
       Reread `tasks.md` before writing. Append accepted findings in ID
       order using the format in `pr.md`.
     In both modes preserve earlier records and stop on conflicts. Confirm
     the round and `<spec folder>/tasks.md` under `Reviews` and stop.
   - Only then, if the plan and tasks are approved and an unfinished task
     covers the finding, required proof and any agreed approach, name its
     exact build command and stop. Otherwise continue.
2. Read `docs/lessons-learned.md`, relevant records in `docs/decisions/` and the
   code involved.
   For an Accelerated feature, plan for the approved golden paths, recovery,
   safeguards and affected callers. Check "Out of scope" and "Later".
   Give deferred work no task or dedicated test. If a deferral conflicts
   with a requirement or safety rule, explain the conflict and return to
   the brief before changing scope.
3. If `plan.md` is approved, go to step 5. Otherwise write it, or update the
   draft to match the spec. Leave "Task sequences" as it is: `/anchor build` fills
   it in.
   - If this feature creates the project's first runnable entry point and the
     runner lacks a smoke check, plan a task to exercise it in the runner. In
     a companion, use an existing team smoke command when available. For checks
     that need a person or special hardware, record the steps and expected
     observation under "Test strategy".
   - Check saved data and public interfaces the change affects. For each changed
     interface, identify its callers and give an example of an existing call and
     result. Say what stays compatible or which approved criterion authorizes
     migration. If the spec leaves the outcome open, return to brief. Carry the
     example and expected result into the test strategy. Reuse a regression
     check when one exists. If a new test covers behavior that already works,
     plan it as tests-only under build's existing rules. Keep a failing test
     for the changed behavior. Use a manual check when automation is impractical.
   - For a choice that constrains other callers or would be costly to reverse,
     show the alternatives, chosen approach, reason and consequences under
     "Decisions". Link an accepted record if it already covers the choice.
     A routine edit that follows an existing pattern needs no new record.
   - Under "Files to change", write one line for each file, in the form that
     `specs/_template/plan.md` gives. Include test files.
   Leave the plan as a draft. Don't ask about it before the tasks are written.
4. For each new consequential choice, name the path of its decision record in
   the plan. Write the record at step 6, after the approval.
5. Write or update `tasks.md`: ordered tasks, each listing its criteria, with
   every criterion covered. Keep finished tasks and the `Reviews` and `Later`
   sections, including all finding details and user decisions, as they are.
   Reread `tasks.md` before writing; on a concurrent conflict, stop and show
   the differences. Add tasks for new or changed criteria. For a finding,
   revise its unfinished task or add one if missing. Link a review fix to
   the round, revisions, ID, affected criteria and expected proof. Name the
   task progress commit as the place to find the result. Set `tasks.md`
   back to `Status: draft` and `Approval: pending`.
   Split by behavior, not by example, so that no task's tests already pass when
   it starts. Size each so its implementation is one small commit that can be
   reviewed and reverted on its own. If a task changes approved tests, first try
   the change in a scratch copy outside the repo and run all tests there. List
   every approved test that conflicts.
   Then show the plan and the tasks together in one message and ask one question
   that covers both. Only my decision gives this approval, also with
   `workflowApprovals: true`. If I ask for a change, correct the drafts, show both
   again and ask once. If the plan was already approved, show and ask about the
   tasks only.
6. After approval, use `docs/decisions/0000-template.md` for each decision
   record that the plan names. Mark the record accepted and link it from the
   plan. If it replaces a decision, keep the old record and mark it replaced by
   the new one. Set `Status: approved` and `Approval: user` in each file that I
   approved. In CLAUDE.md set "Task:" to the first task that isn't done and
   "Next:" to the build of that one task, such as `/anchor build T1`.
   Commit them all together, with the line `Approval: user` in the message. Tell
   me the next step is `/anchor build` with that task, such as
   `/anchor build T1`, or with all open tasks, such as `/anchor build T1-T3`.
