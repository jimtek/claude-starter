Accept an existing `NNN-name` feature folder as the first word, with or
without the `specs/` prefix. Match a direct child of `specs/` containing
`spec.md`. For merged work, also check the default branch if the folder is
absent from this checkout. Use the remaining text verbatim as the finding.
Otherwise use the current feature and the whole argument as the finding.
Stop on an invalid explicit `specs/` path.
For a different target or an interrupted switch, follow “Switching features
for a fix” in docs/workflow.md before editing pointers or feature files. Use
that checkout and folder throughout.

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
   approved and there's no finding, say so and stop.
   If the plan and tasks are approved and an unfinished task already covers
   this finding, name its exact build command and stop. Otherwise continue.
   For a finding, also:
   - Match a review finding to its dated entry and ID. If a label repeats,
     use the code and companion hashes or entry position. Ask if ambiguous.
     If the entry is missing, follow the save retry in review.md first.
     Preserve the original entry and decisions. For an older summary, get
     missing details from the report. Never guess. Link the new task to the
     round, revisions, ID, affected criteria and expected proof. Name the
     task progress commit as the place to find the result.
     A diagnosis supplies reproduction evidence. Keep it with the task.
   - Search for every other place with the same problem, such as each similar
     action, and list them. One task fixes and tests them all.
   - If the review that produced this finding says round 3 or later and has
     important findings, don't add more separate fixes. Tell me what the findings so far have in common,
     propose one change of approach and stop. Once I agree to it, plan that
     change as the finding. Also offer to accept the findings as known limits.
     If I accept, record each decision after the finding details in tasks.md
     using the format in pr.md. Never accept an unmet criterion. Stop.
2. Read `docs/lessons-learned.md`, relevant records in `docs/decisions/` and the
   code involved.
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
   Show the plan and apply the current approval decision. Include any decision
   record paths in the scope before approval.
4. After plan approval, use `docs/decisions/0000-template.md` for each new
   consequential choice. Mark the record accepted and link it from the plan.
   If it replaces a decision, keep the old record and mark it replaced by the
   new one. Commit the records and links with the approved plan
   (`Status: approved`).
5. Write or update `tasks.md`: ordered tasks, each listing its criteria, with
   every criterion covered. Keep finished tasks as they are. Add tasks for new
   or changed criteria and for the finding, setting `tasks.md` back to `draft`.
   Split by behavior, not by example, so that no task's tests already pass when
   it starts. Size each so its implementation is one small commit that can be
   reviewed and reverted on its own. If a task changes approved tests, first try
   the change in a scratch copy outside the repo and run all tests there. List
   every approved test that conflicts. Show the tasks and apply the current decision.
6. After approval, set `Status: approved`, set "Task:" in CLAUDE.md to the
   first task that isn't done and commit. Tell me the next step is `/anchor build`
   with that task, such as `/anchor build T1`.
