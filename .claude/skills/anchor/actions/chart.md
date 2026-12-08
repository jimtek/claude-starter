Finding: the arguments (blank unless I'm adding a task for a review finding).

For local feature stages, apply “Workflow approvals” in docs/workflow.md wherever
this action asks for approval or directs a stop for review of a draft or tests.
1. Read the current `spec.md` (see "Spec:" in CLAUDE.md). If its Status is not
   `approved`: if it has gaps or open questions, stop and name
   `/anchor brief <folder>`. Otherwise show it and ask me to approve it. After I
   say yes, read `.claude/skills/anchor/actions/brief.md`, do its approval step and
   go on.
   If the finding is behavior the spec doesn't cover, stop and suggest revising
   it with `/anchor brief <folder>`. The rule under "When things go wrong" covers
   every action, even one without an example. If `plan.md` and `tasks.md` are both
   approved and there's no finding, say so and stop.
   For a finding, also:
   - Add the review's line under "Reviews" in `tasks.md` if it isn't there.
   - Search for every other place with the same problem, such as each similar
     action, and list them. One task fixes and tests them all.
   - If that line says round 3 or later and has important findings, don't add
     more separate fixes. Tell me what the findings so far have in common,
     propose one change of approach and stop. Once I agree to it, plan that
     change as the finding.
2. Read `docs/lessons-learned.md`, relevant records in `docs/decisions/` and the
   code involved.
3. If `plan.md` is approved, go to step 5. Otherwise write it, or update the
   draft to match the spec. Leave "Task sequences" as it is: `/anchor build` fills
   it in. Show the plan and apply the current decision.
4. After approval, set `Status: approved` and commit.
5. Write or update `tasks.md`: ordered tasks, each listing its criteria, with
   every criterion covered. Keep finished tasks as they are. Add tasks for new
   or changed criteria and for the finding, setting `tasks.md` back to `draft`.
   Split by behavior, not by example, so that no task's tests already pass when
   it starts. Size each so its implementation is one small commit that can be
   reviewed and reverted on its own. Show the tasks and apply the current decision.
6. After approval, set `Status: approved`, set "Task:" in CLAUDE.md to the
   first task that isn't done and commit. Tell me the next step is `/anchor build`
   with that task, such as `/anchor build T1`.
