From me: the arguments.

1. Look at this session, `git status` and "Current work" in CLAUDE.md. Don't
   explore the code again.
2. Read `docs/handoff.md` again right before writing, even if you've seen it:
   another session may have changed it. Keep its lines that are still true.
   Rewrite it, keeping its opening instructions and headings:
   - "Updated:" today's date and the branch.
   - Where things stand, including uncommitted files and whether checks pass,
     if known from this session. Say "not run" rather than guess.
   - For a build, include the last verified result and the revision it
     covers if known. Identify remaining work, blockers and the next safe
     action. Distinguish uncommitted changes from verified results. Replace
     stale claims. Link to the task for details instead of copying its log.
   - Decisions, failed attempts and open questions that no other file records.
     Move a lasting design decision to `docs/decisions/` only if I agree.
   - If a failed attempt or a decision is a lesson about the workflow, and not
     about this project only, also add it to `docs/lessons-learned.md`. Use the
     format that the file gives and the `starter` tag. Skip a lesson that the
     file already holds.
   - Next action: the first concrete thing to do.
3. Correct "Next:" in CLAUDE.md if it's out of date.
4. Commit the note and the lessons file, with nothing else:
   `git commit docs/handoff.md docs/lessons-learned.md -m "Update handoff note"`.
   Leave all other changes uncommitted and don't push.
5. Show me the note and each lesson that you added. List anything uncommitted or unpushed, since that won't be
   on another machine.
