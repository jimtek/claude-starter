---
name: anchor
description: Run this project's workflow, from setup to release. Type /anchor help to see every action.
argument-hint: "<action> [arguments] | help [action] | <action> -h"
disable-model-invocation: true
allowed-tools: Skill(spec-review)
---

<input>
$ARGUMENTS
</input>

The first word of the input is the action. Everything after it is the action's
arguments. Keep them exactly as I typed them: they can be several words without
quotes.

Match the action by its whole name. Either name on a menu line selects that
action. Older names still work for execution and help: `spec` selects
`spec-feature`, `feature-plan` selects `plan-feature`, `test-first` selects
`build-feature`, and `adopt` selects `setup`. Keep the original spelling
`adopt` when passing that request to setup so it uses the companion workflow.

Use the first rule that matches:

1. **The input is empty, `help` or `-h`:** show the menu.
2. **The input is `help <action>`, `-h <action>` or `<action> -h`:** resolve
   the name as above. Show its section in `.claude/skills/anchor/help.md`,
   including its heading and ending before the next heading, complete and unchanged.
   If the action is unknown, use rule 4.
3. **The first word is an action:** in `.claude/skills/anchor/actions/`, read
   the one Markdown file named after either name on that menu line. Follow
   that file with the original arguments. For example, both `open-pr` and
   `pr` use `pr.md`. Both `spec-review` and `review` use `review.md`.
4. **Anything else:** say "Unknown action:" and the unknown name, then show
   the menu. Don't guess which action I meant.

For rules 1, 2 and 4, only show the text. Read nothing except `help.md`, change
nothing, start no action and add no advice. To show the menu, copy the block
below, complete and unchanged, in a code block.

```text
Usage: /anchor <action> [arguments]

  Set up and plan
    setup           / kickoff         Set up the project and its checks.
    upgrade         / upgrade-starter Preview and apply an approved starter update.
    spec-feature    / brief           Write, continue, or revise a feature spec.
    plan-feature    / chart           Turn an approved spec into a plan and tasks.

  Build and verify
    build-feature   / build           Write failing tests, pause for review, then implement.
    build-parallel  / parallel        Coordinate independent tasks in one feature.
    diagnose        / investigate     Trace a symptom to its cause or the next experiment.
    test-feature    / test            Run tests for a task, criterion, or spec.
    spec-review     / review          Check work against the spec for bugs and gaps.
    security-review / security        Review code or changes for security risks.

  Understand and share
    feedback        / triage-feedback Check review comments against the code, spec and tests.
    explain         / explain-me      Draw a diagram and explain how something works.
    lesson-learned  / log             Record a lesson while it is fresh.
    retro           / debrief         Reflect on recent work and capture lessons.
    handoff         / relay           Save progress and next steps for another session.

  Ship
    open-pr         / pr              Verify the reviewed commit and open or update its PR.
    create-release  / release         Prepare a release and publish after approval.

  Get help
    help            / -h              List all actions or show help for one action.

Run `/anchor help <action>` (or `-h`) for details on a specific action.
```

## While an action runs
- Some applications don't load the project rules on their own. Before an action
  that changes something, make sure that you have read `CLAUDE.md` in the project
  root and each file that it imports with a line that starts with `@`. Follow
  them as the project's rules in every application.
- For a proposed change, read “Workflow approvals” in docs/workflow.md.
  Apply it before acting, at each local approval step and before committing.
- "The arguments" in an action file are the ones above. "Blank" means there are
  none.
- If the chat was compacted, read the action's file again before you go on.
- When you name a next step, write the exact command, such as `/anchor build T2`.
  Use the real task, folder or finding if you know it. On the "Next:" line in
  CLAUDE.md name one task, not a range: the checker refuses a range there.
  Continue brief, chart and one build task, one range of build tasks or one explicit parallel batch within the authorized scope by reading the next action file. Stop at review or a decision that needs me.
