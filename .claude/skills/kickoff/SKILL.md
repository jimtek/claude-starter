---
name: kickoff
description: Interview me about a new project, fill in SPEC.md and CLAUDE.md, show what Claude can't read or change, and set up checks that run.
disable-model-invocation: true
---

If SPEC.md says `Status: approved`, the project is set up: say so and ask what
to change. If an earlier kickoff stopped partway, SPEC.md is still a draft:
check which steps below are done and continue from the first that isn't.

Ask one interview question at a time, never a list. Don't ask the next until
I've given a value for this one: if my answer is empty or doesn't answer it, say
what's missing and ask again. Never fill it in yourself. The one exception: if I
say "later" to an open question other than stack, write "To be decided" and
don't ask it again in this loop.
- Open questions (project name, purpose, users, scope, out of scope,
  constraints, success criteria, current goal, stack): write only the question
  as your reply and end your turn, so I type into an empty box. Don't use
  AskUserQuestion, and offer no examples, suggestions, defaults or choices
  unless I ask. If I ask, give a few, then ask me for my answer. Record only
  what I type or pick.
- Setup questions (test command, lint command, build command, where tests and
  test config live): use the AskUserQuestion tool, one question per call, with 2
  to 4 choices that fit the stack. I can type my own under "Other". Offer "None"
  only where none is a real answer. If I dismiss it, stop and tell me /kickoff
  will resume there.

On technical questions (stack and the setup questions) I may defer to you. If I
ask for suggestions, give a few and let me pick. If I say "choose for me",
propose one answer with a one-line reason, and record it only after I say yes.

1. Interview me in a loop until nothing is missing:
   a. Compare what the files say with the items listed above. A gap is anything
      empty, vague or contradicting another answer, or a success criterion
      nobody could check.
   b. Ask one question about the most important gap. Close the open-question gaps
      before the setup ones, which depend on them.
   c. Write my answer into the file it belongs in as soon as I give it, so
      nothing is lost if the session ends.
   d. Go back to a. An answer can open new gaps or reopen old ones.
   Ask a follow-up only if the answer would change what you write.
   When no gaps remain, summarize what you have, including anything left to be
   decided, and ask what's wrong or missing. If I name something, loop again.
2. Finish SPEC.md (one page) and every placeholder in CLAUDE.md. Remove the
   line in CLAUDE.md that asks for /kickoff.
3. Read `.claude/settings.json` and tell me in plain words which paths Claude
   can't read or change, which it can read but not change, and which it must
   ask about before changing. Suggest additions for this stack, such as
   credential or state files, and ask what I'd like to change. Tell me that
   `docs/permissions.md` explains how to change these rules later.
4. Set "Test paths:" in CLAUDE.md to the paths of the tests and test config,
   separated by commas, and propose matching `Edit(...)` ask rules. Change
   `.claude/settings.json` only after I agree to each change.
5. Set up the test runner. If it fails when there are no tests, add one test
   that only proves it runs. Fill in `scripts/run-checks.sh`, deleting the line
   of any check that doesn't apply, and run it. Fix the setup until it passes.
6. Record the stack choice in `docs/decisions/`, using `0000-template.md`.
7. Ask whether to replace README.md with a project README. The workflow stays in
   `docs/workflow.md`.
8. Run `scripts/check-starter.sh`. Show me what changed and the output of both
   scripts, and stop.
9. After I approve, set `Status: approved` in SPEC.md, set "Next:" in CLAUDE.md
   to `/spec <first feature>` and commit. Tell me the next step is `/spec`.
