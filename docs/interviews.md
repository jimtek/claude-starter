# Interviews

How `/kickoff` and `/spec` ask their questions. Each command names its own parts,
never more than 5.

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

## The answer table
When a part has two or more questions, write them to `answers.md` at the top of
the project. Git ignores it. Replace what was there:

    # Interview: <command and spec folder>

    Part 3 of 5: Goal and limits
    Done: 1, 2 · Now: 3 · Left: 4, 5

    Type in the Answer column, save, then reply "done" in the chat.
    For a long answer, write it under the table, starting with its number.

    | # | Question | Answer |
    |---|----------|--------|
    | 1 | ...      |        |
    | 2 | ...      |        |

- One part per table, at most 5 rows.
- Leave every Answer cell empty. Never fill one in.
- Add an Options column, before Answer, only for setup questions and for rows
  where I asked for suggestions.
- Then reply with the part, a link to the file and "save it and reply done", and
  end your turn. Don't repeat the table in the chat.
- Also accept answers I type in the chat instead.

When a part has only one question, ask it in the chat and end your turn, so I
type into an empty box. Don't use AskUserQuestion unless the command says to.

## After each reply
1. Read `answers.md`. If every cell is still empty, ask whether I saved it.
2. Write each answer into the file it belongs in right away, so nothing is lost
   if the session ends.
3. Look for gaps again. Ask about this part's gaps before moving on, listing
   only those rows and saying in each what's missing. An answer can open new
   gaps or reopen old ones.

Ask a follow-up only if the answer would change what you write. If a command
starts and `answers.md` holds answers for it that aren't recorded yet, record
them first. If it holds another interview's unrecorded answers, ask before
replacing it. Delete it when the interview ends.

## What counts as an answer
- Record only what I type or pick. If an answer is empty or doesn't answer the
  question, ask again. Never fill it in yourself.
- Offer no examples, suggestions, defaults or choices unless I ask, except on
  setup questions. If I ask, give a few and let me answer.
- On technical questions, such as the stack, a command, a limit, a format or an
  error response, I may answer "choose for me". Propose one answer with a
  one-line reason, and record it only after I say yes.
