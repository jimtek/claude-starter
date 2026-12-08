---
name: anchor
description: Run this project's workflow, from setup to release. Type /anchor help to see every action.
argument-hint: "<action> [arguments] | help [action]"
disable-model-invocation: true
allowed-tools: Skill(spec-review)
---

<input>
$ARGUMENTS
</input>

The first word of the input is the action. Everything after it is the action's
arguments. Keep them exactly as I typed them: they can be several words without
quotes.

Use the first rule that matches:

1. **The input is empty, `help` or `-h`:** show the menu.
2. **The first word is `help` or `-h`, and an action follows; or the input is an
   action and then only `-h`:** show that action's section of
   `.claude/skills/anchor/help.md`, complete and unchanged.
3. **The first word is an action:** find its line in the menu. Read
   `.claude/skills/anchor/actions/<first name on that line>.md` and follow it.
   Both names on a line are the same action. `adopt`, an older name, is `setup`
   for a team's existing repo: read `setup.md`.
4. **Anything else,** including an unknown action after `help`: say "Unknown
   action:" and the name, then show the menu. Don't guess which action I meant.

For rules 1, 2 and 4, only show the text. Read nothing except `help.md`, change
nothing, start no action and add no advice. To show the menu, copy the block
below, complete and unchanged, in a code block.

```text
Usage: /anchor <action> [arguments]

  Set up and plan
    setup    / kickoff          Set up the project and its checks.
    brief    / spec             Write, continue, or revise a feature spec.
    chart    / feature-plan     Turn an approved spec into a plan and tasks,
                                or add a task for a review finding.

  Build and verify
    build    / test-first       Draw the task sequence, write failing tests,
                                pause for review, then implement.
    test     / test-feature     Run tests for one task, criterion, or spec.
    review   / spec-review      Check the work against the spec, look for
                                bugs and missing tests, and flag stale diagrams.
    security / security-review  Review code or a proposed change for security risks.

  Understand and share
    explain  / explain-me       Draw a diagram and explain how something works.
    log      / lesson-learned   Record one lesson while it is fresh.
    retro    / debrief          Reflect on recent work and identify lessons
                                for the project or starter.
    handoff  / relay            Save progress and next steps for another session.

  Publish
    pr       / open-pr          Verify the reviewed commit and open or update its PR.
    release  / create-release   Prepare a release and publish after approval.

  Get help
    help     / -h               List all actions or show help for one action.

For details on one action, add its name: /anchor help build
```

## While an action runs
- For a proposed change, read “Workflow approvals” in docs/workflow.md.
  Apply it before acting, at each local approval step and before committing.
- "The arguments" in an action file are the ones above. "Blank" means there are
  none.
- If the chat was compacted, read the action's file again before you go on.
- When you name a next step, write the exact command, such as `/anchor build T2`.
  Use the real task, folder or finding if you know it.
  Continue brief, chart and one build task within the authorized scope by reading the next action file. Stop at review or a decision that needs me.
