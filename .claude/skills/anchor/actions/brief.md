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
2. Read a request to switch paths separately from the feature name or folder.
   If the argument identifies an existing feature folder, continue that spec.
   A named merged feature may exist only on the default branch. For a
   different target, follow “Switching features for a fix” in docs/workflow.md
   before editing. In the selected checkout, return an approved spec and its
   plan and tasks to draft. Show the existing spec and go to step 4.
   For a new feature, list the folder names in `specs/` to pick the next
   number without opening other features' specs.
3. Copy `specs/_template/` to `specs/NNN-short-name/`.
4. Set "Spec:" under "Current work" in CLAUDE.md to that folder, and "Task:" to
   none.
5. Read `docs/interviews.md` and follow it, with its section "In `/anchor brief`".
   The parts are:

   | Part | Name | Covers | Goes into |
   |---|---|---|---|
   | 1 | Goal | what I want to achieve, who needs it, what the user can do or see, what project terms mean | "Problem" and "Behavior" |
   | 2 | Reasoning | why the goal is important | "Problem" |
   | 3 | Constraints | what boundaries you must respect, and what is out of scope | "Behavior" and "Out of scope" |
   | 4 | Acceptance criteria | how I know that the work is done and that it works when something goes wrong, including save, load and delete rules and the quality of content that you write | "Acceptance criteria" and "When things go wrong" |
   | 5 | Review and approve | the finished spec, steps 6 to 8; no new topics | nothing new |

   Select the interview for this feature before asking questions. Apply a
   switch request on any reply, including at draft review.
   - Start new features on the current path. Resume an existing draft on the
     Accelerated path only with one exact `Brief path: Accelerated` line above
     the first section in its own `spec.md`. Ignore examples and other specs.
   - Only my explicit request for the Accelerated path selects it. Save that
     line below Approval. A plain approval or "build it" never switches paths.
     To return to the current path, remove the line. Keep answers on either
     switch, check for gaps again and show the revised brief before approval.
     Use the save rules below. This choice grants no permissions.
   - On the Accelerated path use [Golden Paths](../../../../docs/interviews.md#accelerated-path)
     for part 4 and the failure examples in step 6. Show the agreed journeys,
     recovery, safeguards and deferrals together before approval.

   On both paths:
   - Fill parts 1 to 4 in `spec.md` with the facts in my request and, if
     continuing, in the spec. A continued spec includes answers saved before a
     session stopped and sections filled with older parts. Don't ask about
     those facts again.
   - Ask for everything missing within the selected scope in one message, grouped by
     part. Name the parts that are already filled. Don't guess an answer. If
     nothing is missing, go to step 6.
   - After my answers, ask again only about a gap that changes the spec. If the
     request or an answer contradicts itself, ask which is correct. Don't
     choose.

   Before every write to `spec.md`, including steps 6 and 7, separate the
   facts I gave you from the decisions I still need to make. For each new
   statement about what the product does, find the request, answer or settled
   requirement that gives that result. If you can identify only the case,
   write it as a question under "Open questions" and ask it in the chat.
   Leave the case out of "Behavior", failure rules, criteria, examples and
   the diagram until I answer. This also applies to a partial result:
   "handle errors properly" does not say that the product displays an error.
   Ask what should happen before writing even that much.

   Save each answer as soon as you get it. Read `spec.md` again before each
   write. Move a question's answer into the affected sections once I settle
   it. Keep changes from another window.

   If a save fails, show me the error and say that the answer isn't saved.
   Don't change permissions, and don't save the answer another way. Keep the
   answer in the chat. Save it after I say that the cause is fixed. Until
   then, don't count its part as filled.

   If I can't answer yet, record the question under "Open questions" and carry
   on with other gaps. When only open questions remain, stop and say the spec
   can't be approved yet.

   In part 1, check what each project term means. Reuse the project glossary
   if it defines the term. If two meanings would change what someone can do,
   ask about one case where they differ. For example, if the payer and the
   workspace administrator are different people, who counts as the “owner”?
   Record the agreed meaning under “Behavior”. Use it in each affected criterion.

   On the current path, start part 4 with every action from part 1 that saves,
   loads or deletes data. Ask for one rule to cover them all under "When things
   go wrong" in `spec.md`, then ask only about exceptions.

   On that path, for each save, ask what the user sees when the save is
   confirmed, when it is refused and when its result is unknown, such as after a
   lost reply.

   If Claude will write content for the feature, such as questions, sample data
   or help text, also ask in part 4 what makes it good and not only well formed,
   who checks that, and what happens to saved data when the content changes.
6. Finish `spec.md` with the behavior settled in step 5. Leave `plan.md` and
   `tasks.md` alone. Give each behavior one criterion that a test can pass or
   fail, and list its examples under it rather than as more criteria. Give
   every action from part 4 its failure examples on the current path. On the
   Accelerated path use the failure scope in docs/interviews.md in place of
   the template's full list. Give content a quality criterion. No implementation detail, and no words like
   "fast" or "easy" without a measure.
   Before showing the draft, start with “When things go wrong” and check the
   criteria for a case where the same input permits two observable results.
   Check only inputs that my request or my answers name. Don't make up new
   inputs, such as other whitespace or a repeated flag. Use the whole draft
   and my earlier answers to rule out either result.
   If both still fit, reopen the relevant interview part. Name the criterion,
   describe the case and both results, and ask which behavior I expect.
   Record my answer in the affected criteria and examples. If I defer, use
   “Open questions” as in step 5. When the expected result is clear, carry on.
   Read `.claude/skills/anchor/diagrams.md`. If a sequence helps explain the
   behavior, draw it under "Sequence", otherwise write "None". When you revise a
   spec, correct its sequence to match the criteria.
7. Show the whole spec and its sequence. On the Accelerated path include the
   impact preview in docs/interviews.md. On the current path mention that I
   can say "Use the Accelerated path for this feature" for a shorter brief.
   Resolve outstanding questions before approval. After a change, repeat this
   step with the revised scope.
8. Only my explicit decision approves a spec. A risk rule never approves a
   new spec or a changed criterion. With my decision for this scope, set
   `Status: approved` and `Approval: user`, and commit with the line
   `Approval: user` in the commit message. If
   the commit fails, unstage the files that you staged for it, so that no
   approved version stays staged. Then set `Status: draft` and
   `Approval: pending` again, show me the error and say that the spec isn't
   approved. Otherwise go on in the same answer: read `chart.md` in this folder,
   write the plan and the tasks, and ask for the one approval of both.
