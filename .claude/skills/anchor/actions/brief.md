Feature: the arguments.

For local feature stages, apply “Workflow approvals” in docs/workflow.md wherever
this action asks for approval or directs a stop for review of a draft or tests.
1. Read SPEC.md. If its Status isn't `approved`, read a file in
   `.claude/skills/anchor/actions/`: `adopt.md` if `docs/adopted-repo.md` exists or
   "Next:" in CLAUDE.md is `/anchor setup` with a path, otherwise `setup.md`. Check
   which of its steps are done.
   - A complete SPEC.md isn't enough. Stop and name `/anchor setup`, with the
     path if it's `adopt.md`, if SPEC.md has gaps or open questions ("To be
     decided" isn't a gap). Do the same if any step before its "show me and stop"
     step isn't done.
   - If only my approval is missing, show me SPEC.md. Then do that "show me"
     step and ask me to approve. After I say yes, do its approval step. After
     the one in `setup.md`, stop: its pull request must be merged first. After
     the one in `adopt.md`, go on.
2. If the argument identifies an existing feature folder, continue that spec.
   A named merged feature may exist only on the default branch. For a
   different target, follow “Switching features for a fix” in docs/workflow.md
   before editing. In the selected checkout, return an approved spec and its
   plan and tasks to draft. Show the existing spec and go to step 4.
   For a new feature, list the folder names in `specs/` to pick the next
   number without opening other features' specs.
3. Copy `specs/_template/` to `specs/NNN-short-name/`.
4. Set "Spec:" under "Current work" in CLAUDE.md to that folder, and "Task:" to
   none.
5. Read `docs/interviews.md` and follow it. The parts are:

   | Part | Name | Covers |
   |---|---|---|
   | 1 | Problem | who needs what, and why |
   | 2 | Behavior | what the user can do or see |
   | 3 | Edge cases and failures | limits, bad input, errors |
   | 4 | Out of scope | what this feature won't do |
   | 5 | Review and approve | steps 6 to 8; no new interview topics |

   Interview me through parts 1 to 4, in order, writing into `spec.md`. If
   continuing, start at the first part with a gap. If I can't answer yet, record
   the question under "Open questions" and carry on with other gaps. When only
   open questions remain, stop and say the spec can't be approved yet. After
   part 4, summarize what you have and ask what's wrong or missing. If I name
   something, go back to its part.

   In part 2, check what each project term means. Reuse the project glossary
   if it defines the term. If two meanings would change what someone can do,
   ask about one case where they differ. For example, if the payer and the
   workspace administrator are different people, who counts as the “owner”?
   Record the agreed meaning under “Behavior”. Use it in each affected criterion.

   In part 3, first list every action that saves, loads or deletes data, from
   part 2. Ask for one rule that covers them all in the cases under "When things
   go wrong" in `spec.md`, then ask only about actions that need a different one.

   For each action that saves data, ask what the user sees when the save is
   confirmed, when it is refused and when its result is unknown, such as after a
   lost reply.

   If Claude will write content for the feature, such as questions, sample data
   or help text, also ask in part 3 what makes it good and not only well formed,
   who checks that, and what happens to saved data when the content changes.
6. Finish `spec.md`, leaving `plan.md` and `tasks.md` alone. Give each behavior
   one criterion that a test can pass or fail, and list its examples under it
   rather than as more criteria. Give every action from part 3 its failure
   examples, not only the main one. Give content a quality criterion. No
   implementation detail, and no words like "fast" or "easy" without a measure.
   Before showing the draft, start with “When things go wrong” and check the
   criteria for a case where the same input permits two observable results.
   Use the whole draft and my earlier answers to rule out either result.
   If both still fit, reopen the relevant interview part. Name the criterion,
   describe the case and both results, and ask which behavior I expect.
   Record my answer in the affected criteria and examples. If I defer, use
   “Open questions” as in step 5. When the expected result is clear, carry on.
   Read `.claude/skills/anchor/diagrams.md`. If a sequence helps explain the
   behavior, draw it under "Sequence", otherwise write "None". When you revise a
   spec, correct its sequence to match the criteria.
7. Show the spec and its sequence. Resolve outstanding questions before approval.
8. With a valid decision for this scope, set `Status: approved` and commit. Tell me the next step is
   `/anchor chart`.
