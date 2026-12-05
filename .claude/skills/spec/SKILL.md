---
name: spec
description: Interview me and write a feature spec with testable acceptance criteria, or continue or revise one.
argument-hint: "[feature, or a spec folder to continue or revise]"
disable-model-invocation: true
---

Feature: $ARGUMENTS

1. Read SPEC.md. If its Status isn't `approved`, stop and tell me to finish
   /kickoff.
2. If the argument names a folder in `specs/`, continue that spec. If its
   `spec.md` is approved, first set it, `plan.md` and `tasks.md` back to
   `draft`. Show me what's there and go to step 4. Otherwise list the folder
   names in `specs/` to pick the next number, but don't open other features'
   specs.
3. Copy `specs/_template/` to `specs/NNN-short-name/`.
4. Set "Spec:" under "Current work" in CLAUDE.md to that folder, and "Task:" to
   none.
5. Interview me in a loop until nothing is missing:
   a. Compare `spec.md` with what it needs: problem, behavior, edge cases,
      failures and what is out of scope. A gap is anything empty, vague or
      contradicting another answer, or a behavior no test could check.
   b. Ask one question about the most important gap.
   c. Write my answer into `spec.md` as soon as I give it.
   d. Go back to a. An answer can open new gaps or reopen old ones.
   On a technical question, such as a limit, format or error response, I may
   defer to you. If I ask for suggestions, give a few and let me pick. If I say
   "choose for me", propose one answer with a one-line reason, and write it only
   after I say yes.
   Ask a follow-up only if the answer would change the spec. If I can't answer
   yet, record the question under "Open questions" and carry on with other gaps.
   When only open questions remain, stop and say the spec can't be approved yet.
   When no gaps remain, summarize what you have and ask what's wrong or missing.
   If I name something, loop again.
6. Finish `spec.md`, leaving `plan.md` and `tasks.md` alone. Give each behavior
   one criterion that a test can pass or fail, and list its examples under it
   rather than as more criteria. Cover failure cases. No implementation detail,
   and no words like "fast" or "easy" without a measure.
7. Show me the spec and stop. Don't plan or code.
8. After I approve, set `Status: approved` and commit. Tell me the next step is
   `/feature-plan`.
