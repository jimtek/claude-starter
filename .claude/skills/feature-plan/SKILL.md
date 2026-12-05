---
name: feature-plan
description: Turn an approved spec into plan.md and tasks.md.
disable-model-invocation: true
---

1. Read the current `spec.md` (see "Spec:" in CLAUDE.md). If its Status is not
   `approved`, stop and say so.
2. Read `docs/lessons-learned.md`, relevant records in `docs/decisions/` and the
   code involved.
3. Write `plan.md`. Show it and stop.
4. After I approve, set `Status: approved` and commit.
5. Write `tasks.md`: ordered tasks, each listing its criteria, with every
   criterion covered. Size each so its implementation is one small commit that
   can be reviewed and reverted on its own. Show it and stop.
6. After I approve, set `Status: approved`, set "Task:" in CLAUDE.md to T1 and
   commit. Tell me the next step is `/test-first`.
