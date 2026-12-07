Target: the arguments. It can be a feature, a task, a file, a workflow or a
question in plain words.

If it's blank, ask "What would you like me to draw and explain?", give an example,
such as `/anchor explain how the pre-commit checks work`, and stop.

Only read. Don't change, create or commit any file, even to fix a stale diagram.

1. Read `.claude/skills/anchor/diagrams.md`.
2. Read what answers the question:
   - A task, such as `T2`: its part of `tasks.md`, `plan.md` and `spec.md` in the
     current spec folder, then the code.
   - A feature: its spec folder, then the code. I named it, so you may open it even
     if it isn't the current one.
   - This project's workflow: `docs/workflow.md`, CLAUDE.md and the files in
     `.claude/skills/anchor/actions/`.
   - Anything else: search for it, then follow the code.
   If nothing matches, say what you searched for and ask what I meant.
3. Explain what the code does now. If it isn't built yet, say so and draw what the
   spec or plan proposes.
4. Choose the diagram. For what happens and in what order, use a sequence. If I ask
   how files or components relate, use a dependency diagram (`flowchart`).
5. If a saved diagram answers the question, check it as `diagrams.md` says. Reuse
   it if it's right. If it's stale, draw the corrected one.

## Answer
1. The diagram, shown as `diagrams.md` says.
2. If a saved diagram is stale: its file and heading, each message that is wrong,
   and the file and line that prove it. Name the step that updates it:
   `/anchor build <task>` for `plan.md`, `/anchor brief <folder>` for `spec.md`.
3. A short walkthrough in plain words, in the same order as the diagram. Give the
   path and line that supports each step.
4. Anything you inferred or couldn't confirm.
