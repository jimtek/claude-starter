After a feature PR merges, run the retro on a new branch from the updated
default branch. Follow the companion’s commit rules in adopt mode.

1. Look at this session, the current spec folder, the git log since the last
   retro, what reviews and PR comments found since then, and the lessons that
   `/anchor log` added since then. The last retro is the newest commit that
   `git log --grep='^Retro:'` lists. If there is none, start from the first commit
   of the current spec folder.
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
7. Ask before committing. Start the message with `Retro:`, so that the next retro
   knows where to start. If the commit has a CLAUDE.md rule that I approved, add
   the line `Hotfix: rule from the retro of <feature>` to the message. Without it
   `scripts/check-starter.sh` refuses the commit, because no task covers the rule.
