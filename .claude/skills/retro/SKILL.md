---
name: retro
description: Record lessons from recent work, keep CLAUDE.md current, and say which lessons belong back in the starter.
disable-model-invocation: true
---

1. Look at this session, the current spec folder and the recent git log.
2. Ask me what went well and what didn't.
3. Propose lessons, one specific, actionable line each. Tag each `project` or
   `starter` (it would help any project in any stack).
4. After I agree, add them to `docs/lessons-learned.md`.
5. If a lesson should apply in every session, such as a command or convention
   Claude keeps missing, propose a line for CLAUDE.md. Point out any line in
   CLAUDE.md that's no longer true. Change CLAUDE.md only after I agree, and
   keep it within the line limit that `scripts/check-starter.sh` checks.
6. For each `starter` lesson, name the template file to change and give the new
   text, ready to apply in the template repo. Don't edit files outside this repo.
7. Ask before committing.
