---
name: retro
description: Record lessons from recent work, keep CLAUDE.md current, and say which lessons belong back in the starter.
disable-model-invocation: true
---

1. Look at this session, the current spec folder, the git log since the last
   lesson was added, and what reviews and PR comments found since then.
2. Ask me what went well and what didn't.
3. Propose lessons, one specific, actionable line each. Tag each `project` or
   `starter` (it would help any project in any stack).
   For each, name the strongest way to apply it: a test, lint rule or check that
   fails by itself; if none can, a step in a skill or a line in `REVIEW.md`; and
   only then a line to remember.
4. After I agree, add them to `docs/lessons-learned.md`. Add a problem that got
   past a review to "Seen before" in `REVIEW.md`. For a `project` lesson that can
   be a check, offer to add it as a task.
5. If a lesson should apply in every session, such as a command or convention
   Claude keeps missing, propose a line for CLAUDE.md. Point out any line in
   CLAUDE.md that's no longer true. Change CLAUDE.md only after I agree, and
   keep it within the line limit that `scripts/check-starter.sh` checks.
6. For each `starter` lesson, name the template file to change and give the new
   text, ready to apply in the template repo. Don't edit files outside this repo.
7. Ask before committing.
