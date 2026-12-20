# Interviews

How `/anchor setup` and `/anchor brief` ask their questions. Each names its own
parts, never more than 5. `/anchor brief` asks in another way: see "In `/anchor brief`".

## Where we are
Start every message and every question during the command with the part, even
when asking again, giving suggestions or summarizing:

    Part 3 of 5: Goal and limits
    Done: 1, 2 · Now: 3 · Left: 4, 5

- When a part comes back, add the round: `Part 3 of 5: Goal and limits (round 2)`.
- If an answer reopens an earlier part, show that part's number and where it
  came from: `Part 1 of 5: Project (reopened from Part 3)`.
- In AskUserQuestion, use `Part 3 of 5` as the header.
- A part is done when it has no gaps. A gap is anything empty, vague or
  contradicting another answer, or something nobody could check or test.

## Asking
Ask with AskUserQuestion, one part at a time and at most 4 questions per call. I
type my answer under "Other". Offer only options that don't suggest an answer,
such as "Can't answer yet", "Choose for me" on a technical question, or "ok" for
a fact found in the repo. If a part needs a long answer, ask for it in the chat.
If the dialog isn't available, ask in the chat.

- Each question has 2 to 4 options in all, counting "Can't answer yet", "Choose
  for me", "ok" and "None". If only one fits, add "Ask me in the chat".
- The header holds only `Part 3 of 5`. Put the Done/Now/Left line, the round and
  "reopened from" in a chat message before the call. A part with more than 4
  questions takes more than one call.
- "Can't answer yet" means "later". Leave it out for a question that can't be
  "later", such as the stack in `/anchor setup`.
- If I dismiss the dialog, that isn't an answer. Stop, and say which command
  resumes here.

## After each reply
1. Write each answer into the file it belongs in right away, so nothing is lost
   if the session ends.
2. Look for gaps again. Ask about this part's gaps before moving on, listing
   only those questions and saying in each what's missing. An answer can open
   new gaps or reopen old ones.

Ask a follow-up only if the answer would change what you write.

## What counts as an answer
- For an eligible feature request, use facts I already supplied in the request,
  approved criteria or earlier answers. Ask only about unresolved outcomes.
- Record only what I type or pick. If an answer is empty or doesn't answer the
  question, ask again. Never fill it in yourself.
- Offer no examples, suggestions, defaults or choices unless I ask. The options
  under "Asking" are the exception, and so are the options of setup questions,
  which may suggest answers. During `/anchor brief`, you may describe one
  concrete case and two outcomes my words allow. Explain both neutrally in
  the question and let me supply the answer. Skip it if I already settled it.
  If I ask for examples or suggestions, give a few and let me answer.
- On technical questions, such as the stack, a command, a limit, a format or an
  error response, I may answer "choose for me". Propose one answer with a
  one-line reason, and record it only after I say yes.

## In `/anchor brief`
`/anchor brief` asks every missing question at once, not one part at a time.
These rules replace "Where we are" and "Asking" for brief, except the
definition of a gap. The other sections stay the same.

- Ask in the chat. Don't use AskUserQuestion.
- Put every missing question in one message. Start the message with the parts
  that are already filled, such as `Filled: 1, 4`. Then give a heading for each
  part with a question, such as `Part 2 of 5: Reasoning`.
- In each question, say what is missing.
- In "After each reply", look for gaps in all parts at once. Ask about them in
  one message, grouped by part, as above.
- Describe a case with two outcomes only for an input that my request or my
  answers name. Don't make up new inputs to ask about.
- If nothing is missing, don't ask. Show the finished spec.

## Accelerated path

Use Golden Paths only for an Accelerated brief. Identify one to three
primary user journeys from the user's answers. If more than three remain,
ask which to deliver first. Never drop an agreed requirement on your own.
Ask only about missing decisions that change the outcome.

For each golden path, show the result, the main failure and how the user
can recover. For an uncertain save, establish how to verify the result
before retrying. Keep safeguards against data loss, security failures
such as private data exposure or bypassed permissions, wrong results,
hidden failures, blocked recovery and regressions, even in rare cases.
Give every required behavior a testable criterion. The limit of three
applies only to journeys.

List agreed deferrals once under "Out of scope". Give them no criterion.
Keep an unanswered question about required behavior under "Open questions".
For example, export exactly the filtered rows. On failure, report the error
and keep the filters for retry. If the user defers scheduled exports, leave
scheduling out of the criteria.

### Impact preview

Before approval, show "Accelerated path", the expected impact and likely
stops. Use the pinned reporter in "Workflow approvals" in docs/workflow.md
with `--planned` for known paths and the applicable effects. Check both
repos in a companion. Include the runner if the first runnable feature
needs a smoke check. Consider shared callers, architecture and reversibility.

Report missing evidence separately from path risk. A draft may still need
an approved criterion and a focused test. Never invent evidence to get an
automatic decision. Flag unknown or protected paths, high or uncertain impact,
disabled approvals, unavailable checks and known host prompts. Explain what
needs a decision. Recheck after scope changes. The preview authorizes
nothing. Apply the usual workflow approvals at each stage.
