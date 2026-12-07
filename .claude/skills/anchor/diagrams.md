# Diagrams

How `/anchor brief`, `build`, `explain` and `review` draw and check diagrams.

## What to draw
- One question per diagram. Show who or what starts it, the parts that take part,
  the exchanges that matter, and the outcome.
- Draw what the software does when it runs, not the steps of writing it. If T2
  adds a confirmation message, draw the request, the part that confirms it and
  the reply the user sees.
- Add a branch (`alt` or `opt`) only if the behavior can't be understood without
  it.
- Take every name from the spec, the plan or the code. Don't invent a part.
- Aim for at most 5 participants and 10 messages. Leave out helpers and logging.

## Where a diagram lives
A saved diagram is a fenced `mermaid` block that starts with `sequenceDiagram`.
It has one copy.

- **Feature:** under "Sequence" in `spec.md`. Show only what the spec says, with
  no implementation detail.
- **Task:** in `plan.md`, under "Task sequences". The heading is the task's ID and
  title from `tasks.md`, and the line under it is the label:

      ### T2: Confirm the export

      Proposed behavior

      ```mermaid
      sequenceDiagram
          actor User
          participant Page as Export page
          participant API as Export API
          User->>Page: Click Export
          Page->>API: POST /exports
          API-->>Page: 201 with the file name
          Page-->>User: "Export ready: invoices.csv"
      ```

- The label is `Proposed behavior` until the code is checked against the diagram,
  then `Implemented behavior`.
- Find a task's diagram by its ID, even if the title changed. Replace it in place
  and correct the title. Never add a second one.
- If `plan.md` has no "Task sequences" section, add it at the end. If `spec.md`
  has no "Sequence" section, add it after "Behavior" the next time the spec is
  revised.
- If the diagram in `spec.md` already shows the whole task at the right level of
  detail, don't copy it. Under the task's heading, write only this line, with the
  right label: `Proposed behavior: see "Sequence" in spec.md`.
- Saving a task's diagram or label records progress. It doesn't set an approved
  `plan.md` back to draft.

In Mermaid text, don't use `;` or `#`, and don't use `end` as a name: they break
the diagram.

## How to show a diagram
In a terminal, or if you don't know that this surface renders Mermaid, draw it as
plain text in a code block, with the same participants, messages, order, branches
and outcome as the Mermaid:

    User           Export page        Export API
     |                  |                  |
     | Click Export     |                  |
     |----------------->|                  |
     |                  | POST /exports    |
     |                  |----------------->|
     |                  | 201, file name   |
     |                  |<- - - - - - - - -|
     | "Export ready:   |                  |
     |  invoices.csv"   |                  |
     |<- - - - - - - - -|                  |

- Give each participant a column and each message two rows or more: its text, then
  its arrow. A solid arrow is a call and a dashed one is a reply.
- Make every column the same width, and keep all the `|` lines straight.
- Stay under 100 columns: shorten a participant's name, or split a message's text
  over more rows. Always use columns, not a list of messages.
- Put a branch between two lines that name its condition, such as
  `--- if the file is missing ---` and `--- end ---`.

Draw a dependency diagram as plain text too, with names and arrows.

On a surface that renders Mermaid, show the Mermaid block instead. Show each diagram
once, in one form.

## How to check a diagram
Follow each message in the code: find the line that sends it and the line that
handles it. A diagram is stale if a participant, a message, the order, a branch
or the outcome is wrong, or if one that matters is missing. A different wording
isn't stale.
