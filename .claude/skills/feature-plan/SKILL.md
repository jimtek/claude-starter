---
name: feature-plan
description: Turn an approved spec into plan.md and tasks.md, or add a task for a review finding.
argument-hint: "[review finding]"
disable-model-invocation: true
---

Finding: $ARGUMENTS (blank unless I'm adding a task for a review finding)

1. Read the current `spec.md` (see "Spec:" in CLAUDE.md). If its Status is not
   `approved`: if it has gaps or open questions, stop and name `/spec <folder>`.
   Otherwise show it and ask me to approve it. After I say yes, read the
   `SKILL.md` of `/spec`, do its approval step and go on.
   If the finding is behavior the spec doesn't cover, stop and suggest revising
   it with `/spec <folder>`. The rule under "When things go wrong" covers every
   action, even one without an example. If `plan.md` and `tasks.md` are both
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
   draft to match the spec. Show it and stop.
4. After I approve, set `Status: approved` and commit.
5. Write or update `tasks.md`: ordered tasks, each listing its criteria, with
   every criterion covered. Keep finished tasks as they are. Add tasks for new
   or changed criteria and for the finding, setting `tasks.md` back to `draft`.
   Split by behavior, not by example, so that no task's tests already pass when
   it starts. Size each so its implementation is one small commit that can be
   reviewed and reverted on its own. Show it and stop.
6. After I approve, set `Status: approved`, set "Task:" in CLAUDE.md to the
   first task that isn't done and commit. Tell me the next step is `/test-first`.
