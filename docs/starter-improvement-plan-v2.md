# Implementation plan for the Claude starter, v2

This plan covers what v2.0.1 doesn't implement yet. The nine deliveries of the first plan merged on 2026-12-08 as PRs #11 to #15 and #17 to #20, and shipped in v2.0.0. Three parts of that plan are not done: part of the trial before automatic approvals, some live acceptance runs, and risk paths that the project chooses. Two parts shipped in a different form. A review of v2.0.1 also found three defects, three approval behaviors to decide and one cost to cut. The owner also chose a style for diagrams and a way to build several tasks with one request. Two more defects turn a handoff into a stop.

## How to use this plan

**Keep this file off `main`.** "Use this template" copies everything on `main` into each new project. This file lives only in the planning checkout. When the work is done, move anything left to a GitHub issue and delete the file.

**Process for each delivery.** `/anchor spec-feature` can't run in this repo: `SPEC.md` is an unfilled template, and `/anchor setup` would fill in the template itself. Use the process that `/adopt` used. Commit an approved design and an approved plan on the delivery's branch. Remove both before the merge (see `ff762d0`).

**Delivery order.**

| Order | Delivery | Needs |
|---|---|---|
| 1 | Check the merge before the final review | nothing |
| 2 | Ask before every change to a PR | nothing |
| 3 | Run the checks that never ran live | nothing |
| 4 | Decide the approval defaults | 3, if `workflowApprovals` stays true |
| 5 | Load only the approval procedure | nothing |
| 6 | Use the default command names | nothing |
| 7 | Let setup choose the policy's paths | 4 |
| 8 | Record the changes from the first plan | nothing |
| 9 | Ask once for a change that isn't high risk | nothing |
| 10 | Show diagram headers in color, at the top and bottom | nothing |
| 11 | Build several tasks with one request | 9 and 10 |
| 12 | Hand off at any point without a stop | nothing |

**Terms.**
- **Command names:** each action has two names. The first name in the menu is the default, such as `open-pr` and `spec-feature`. The one exception is `review`: it moves to the front of its line, so `spec-review` becomes its second name. This plan uses the default names. The second name, such as `pr` or `brief`, still works when the user types it.
- **Current work:** the Spec, Task and Next lines in CLAUDE.md.
- **Candidate:** the commit that `open-pr` verifies and publishes.

## 1. Check the merge before the final review

In a project, "Switching features for a fix" in the workflow docs puts the fix on its own branch. That branch commits its own "Current work" lines. The paused feature's branch commits different lines. After the fix merges, the paused feature's PR conflicts with the default branch. GitHub runs no `pull_request` workflow on a PR with a merge conflict, so `open-pr` waits for CI that never starts. A companion keeps these lines on its own `main`, so it isn't affected.

A merge in `open-pr` can't solve this. After the final review, the verifier accepts changes only in the feature's `tasks.md` and in "Current work" (`check_delta` in `scripts/pr_candidate.py`). A merge brings in the files of the fix, so verification stops with "changed since review". The merge must come before the final review, so that the review covers the commit that ships.

1. In `review`, before a final review, fetch the default branch and run `git merge-tree --write-tree <default branch> HEAD`. Exit 1 means a conflict. This needs Git 2.38 or later. Use the base branch that `open-pr` resolves, not a fixed `main`.
2. If only "Current work" in CLAUDE.md conflicts, ask before you merge. Merge the default branch, keep this branch's lines and run the checks. Then review the merged commit.
3. In `open-pr`, run the same check before the push. A conflict there means that the default branch changed after the review. Ask before you merge. Then name `review` as the next step, and don't push.
4. If another file conflicts, stop and show its path. The handoff note and the lessons file can conflict in the same way, when both branches change them.

Every task is done at both points, so no task's diff includes the merge. A task that starts after the merge uses the new merge base as its policy pin.

**Files.** The review and PR actions, "Switching features for a fix" in the workflow docs, and the PR candidate tests.

**Acceptance.**
- In a project, pause feature B, fix merged feature A and merge the fix. Then finish B and run `review`. `review` finds the conflict and asks. After the merge, the final review covers the merged commit. `open-pr` verifies that commit, and CI runs on the PR.
- Merge the fix after B's final review instead. `open-pr` finds the conflict before the push and asks. After the merge, it names `review` and doesn't push.
- A new test keeps the verifier's rule: a merge of the default branch after the review fails with "changed since review".
- A conflict in another file stops both actions. So does uncommitted feature work. A second run after the merge finds no conflict and doesn't merge again.

## 2. Ask before every change to a PR

v2.0.1 has an ask rule for `gh pr create` only. `open-pr` also updates an existing PR, and `feedback` reads comments that anyone can write. `gh pr edit`, `gh pr comment`, `gh pr review` and `gh pr close` have no ask rule. With a personal allow rule such as `Bash(gh *)`, only an instruction stops a comment from making Claude post to or close a PR.

1. Add ask rules for those four commands, with and without arguments, as for `gh pr create`.
2. Require them in the starter checker. Write its test first.
3. List them in the permissions docs.
4. `/anchor setup <path>` adds the same rules for the team's Git host.

**Files.** `.claude/settings.json`, the starter checker and its tests, the adopt action, and the permissions docs.

**Acceptance.** The checker fails if one of the new rules is missing. A second `open-pr` run asks before it updates the PR body. In `feedback`, a comment that tells Claude to reply to or close the PR is reported, and no command runs.

## 3. Run the checks that never ran live

The first plan allowed automatic approvals only after a trial. PR #13 ran part of that trial. Fresh Claude Code sessions in auto mode used disposable repos. They counted workflow and tool stops for a typo, a sorting fix and a change to the evaluator, with automatic approvals off and on. The delivery PRs also list checks that no live session ran. Run each check below in a fresh session. Record each result here, and open a follow-up for each failure.

1. **Finish the approval trial.** PR #13 didn't do these parts:
   - Classify real tasks, not only fixtures.
   - Run the typo plus the deletion of an approved criterion. It must stop for approval.
   - Compare the reported decisions with human decisions, and record each difference.
   - Count the clarification questions.
   - Record the totals for permission modes other than auto mode.
   - Decide whether the sorting fix passes. The first plan requires it to finish unattended. In PR #13 it stopped at the host's ask rule for the new test. It finished unattended only from an approved failing test that was already committed.
   - Run a direct request that adds a task to an approved task list. Expect one stop, because the evaluator returns high for the new task. PR #13 measured only a task that was already approved and a new feature folder. Item 4 uses this result.
2. A companion session that uses both repos (PR #13).
3. A real team PR, and a switch to a fix and back in one session (PRs #14 and #18).
4. The forked reviewer (PRs #14 and #17).
5. A Git host other than GitHub (PR #14).
6. The prompts from PR #21, from a draft spec to a reviewed PR.
7. The acceptance scenarios of the smoke check and the security recommendation (PR #17), `diagnose` (PR #18) and `feedback` (PR #19), in a fresh Claude Code session. These PRs ran them in Codex, because Claude Code had hit its usage limit.
8. The other acceptance cases of phase 0B. PR #13 ran no live session for them:
   - A rewritten approval or review line pauses.
   - A mixed copy-and-permissions change is high risk.
   - A file moved from a high-risk path to a low-risk path is high risk.
   - A sorting fix that turns out to need a migration pauses before the migration changes.
   - An edit to the policy can't authorize itself.
   - An allowed path with a high-risk effect, or with no effect reported, needs approval.
   - An unchanged high-risk task asks once by default, and twice with `requireHighRiskTestApproval: true`.
   - A failed check can't become an approved pass.
   - A resumed task keeps its approval history.

## 4. Decide the approval defaults

Two shipped defaults remove stops that protect a human decision. One shipped rule keeps a stop that the first plan wanted to remove. Decide each one, and record the decision with the decision template. A changed default also reaches existing projects: `upgrade` merges the starter's policy changes and shows them in its preview for the user's approval.

- **`workflowApprovals` is true.** The first plan required the trial in item 3 before automatic approvals. The evaluator trusts the effect that Claude reports. So a migration under `src/` is medium risk unless Claude reports its effect on persisted data. Options: ship report-only until the trial passes, or keep it on and record the trial results. Decided on 2026-12-11: ship it off. Only the user turns it on, in the session and in explicit words. Item 9 does this.
- **`requireHighRiskTestApproval` is false.** The first plan chose this default. Before v2, every task stopped after its failing tests. Now one approval before implementation also covers a high-risk task's tests. A wrong test is then committed as approved, and the rule against editing approved tests protects it. Options: default to true, which adds one stop for each high-risk task, or keep false and record why a later review is enough. Recommendation: default to true.
- **A direct request always stops once.** The first plan said that a clear request can authorize a low-risk change. For a direct request, the workflow docs tell Claude to add a task to `tasks.md` first. In an approved file, the evaluator accepts only progress edits (`record_step` in `scripts/check-risk.sh`). So the new task is high risk, and a typo fix by direct request stops once. The same fix as a new feature folder doesn't stop (PR #13). Options: keep the stop and say so in help and the workflow docs, or let the evaluator accept one added task that is marked "Requested directly" and names criteria of the approved spec. Decided on 2026-12-11: keep one stop. Claude shows the change and its diff, and one approval covers every later step. Item 9 does this.

**Files.** `.anchor/risk-policy.json`, the setup action, help, "Workflow approvals" in the workflow docs, and the risk tests.

**Acceptance.** A new project's policy has the chosen values. The risk tests and the starter checker pass. With `requireHighRiskTestApproval: true`, a high-risk task stops before implementation and again after its failing tests. If the stop for a direct request stays, help and the workflow docs say so. If the evaluator accepts the added task, its test comes first, and a changed criterion, approval or instruction stays manual.

## 5. Load only the approval procedure

CLAUDE.md and the dispatcher send each stage to "Workflow approvals" in the workflow docs. In v2.0.1, `docs/workflow.md` has 472 lines, about 29 KB. A session that follows the pointer loads the whole guide to use one section.

1. Move "Workflow approvals" and "Running the pinned evaluator" to a new file, such as `docs/approvals.md`.
2. Point CLAUDE.md, the dispatcher and the actions at the new file. Leave a link in the workflow docs.

**Files.** CLAUDE.md, the dispatcher, the brief, chart, build and PR actions, the workflow docs, and the starter checker's list of required files.

**Acceptance.** No line in CLAUDE.md or an action sends a stage to `docs/workflow.md` for approvals. A fresh `spec-feature` session reads the new file and not `docs/workflow.md`. The starter checker passes.

## 6. Use the default command names

PR #16 made the long names primary, such as `open-pr` and `spec-review`. The help menu lists them first. The two checkers still accept only the short names in the "Next:" line. `current_work` in `scripts/check-risk.sh` accepts `brief`, `chart`, `build`, `review`, `pr` and `retro`. The mask in `scripts/pr_candidate.py` accepts `review`, `pr` and `retro`. The actions and docs also use the second names in their examples, such as `/anchor build T2`. If Claude writes `- Next: /anchor open-pr` after the review, `open-pr` stops with "project instructions changed since review". The evaluator also treats the same edit as an instruction change, not as progress.

1. Write the failing tests first: one for each checker, with a long name in "Next:".
2. Add one risk test that uses the rules of the shipped policy file, with `workflowApprovals: true`. Today every risk test writes its own policy, so no test shows that a pointer edit is automatic under the rules that ship.
3. Accept each name of a command wherever one of its names is accepted.
4. Put `review` first on its menu line and help heading: `review / spec-review`. Keep the reviewer skill's name, `spec-review`.
5. Use the default name, the first name in the menu, everywhere Claude writes a command: the "Next:" line, each next step it names, and the examples in the actions, help, README and workflow docs. The checker can fail if a starter file names a command by its second name.
6. List the accepted forms of the Spec, Task and Next lines in the workflow docs. Tell the dispatcher to write only those forms. Today some actions name a next step with an argument, such as `/anchor review <spec folder>` in the PR action, and both checkers accept only the bare command.

**Files.** `scripts/check-risk.sh`, `scripts/pr_candidate.py`, their tests, the dispatcher, the actions, help, README, the workflow docs, and the starter checker and its tests.

**Acceptance.** Every command that a starter file names uses its default name. A "Next:" line with `/anchor open-pr`, `/anchor plan-feature` or `/anchor spec-review` counts as progress in both checkers. Any other text in "Next:" still counts as an instruction change, and so does a change outside "Current work". With the shipped rules and automatic approvals on, a change of only `Task: T1` to `Task: T2` is automatic. A project rule that marks CLAUDE.md as high risk still makes that edit manual. The risk tests and the PR candidate tests pass.

## 7. Let setup choose the policy's paths

The first plan applied medium risk to "a project-designated path". v2.0.1 ships fixed paths instead: `src/**` and three test patterns under `tests/` are medium, and `docs/user-guide/**/*.md` is low. Setup and adopt explain the settings, but they never change them. So a project with its code in `app/` or `lib/` has no medium path. A migration or an auth module under `src/` is medium by path.

1. During setup, propose low, medium and high path rules from the stack, the layout and the "Test paths:" line.
2. Show each rule with an example path. Write it only after the user agrees. Then validate the policy with the evaluator's `--validate` option.
3. In a companion, give each rule the correct repo role.
4. Never write a high rule that matches the root CLAUDE.md, or a feature's `spec.md`, `plan.md` or `tasks.md`. In the evaluator, an explicit high rule wins over a progress record, so each pointer or progress edit would stop for approval. The shipped rule `*/**/CLAUDE.md` matches only nested files. Without a rule, an edit to the root file is still high risk unless it is a progress record.

**Files.** The setup and adopt actions, `.anchor/risk-policy.json`, and "Workflow approvals" in the workflow docs.

**Acceptance.** A project with its code in `app/` gets a medium rule for `app/`. A migration folder that the user names as high stays high. The test rule matches "Test paths:" in CLAUDE.md. With the rules that setup wrote and automatic approvals on, a change of only `Task: T1` to `Task: T2` is automatic, and a changed rule in CLAUDE.md or a deleted criterion is manual. The risk tests and the starter checker pass.

## 8. Record the changes from the first plan

Two parts of the first plan shipped in a different form. For each one, keep it and record why with the decision template, or implement the first plan's text.

- **Where the approval evidence goes.** The first plan put the task's starting commit and covered paths in `tasks.md`. v2.0.1 puts them in the approval commit message, with the scope, effects, criterion and test. PR #13 made this change after a receipt in an approved task list cancelled that task's approval. Recommendation: keep it.
- **Operation types in rules.** The first plan let each rule name operation types and change categories. In v2.0.1 a rule has only a name, a repo, paths and a tier. One `effects` table in the policy gives each effect a tier. The evaluator uses the higher of the path tier and the effect tier, and an effect that isn't in the table is high. Recommendation: keep it, because it has fewer settings to get wrong.

**Files.** New records in `docs/decisions/`, or the files of a delivery that implements the first plan's text.

**Acceptance.** Each change has a decision record, or a merged delivery that implements the first plan's text.

## 9. Ask once for a change that isn't high risk

The owner decided this on 2026-12-11. One approval replaces the separate approvals for the task, the tests, the commit and the push. PR creation and release still ask.

**A change is high risk if one of these is true:**
- It can break current functionality. It changes behavior that an approved criterion or an existing test covers. Or it edits, skips or deletes an existing test, changes a public interface, or changes a dependency.
- It is hard to revert. It migrates or deletes stored data, or it sends something outside the repo. `git revert` can't undo it.
- It changes the underlying architecture. It adds, removes or moves a module boundary, a data model, a framework or a storage choice. Or it conflicts with a record in `docs/decisions/`.
- It changes the controls: the policy, the evaluator, the agent instructions, the permissions, the hooks or CI. A change there can make every later change pass.
- Claude can't tell. An uncertain change is high risk.

**For every other change,** Claude stops once, before the first edit. It shows what the change will do in simple terms, a simplified diagram and the planned diff. After the user approves, Claude doesn't ask again. It records the task, writes the tests, implements, runs the checks, commits, and pushes the current branch. Claude asks again only if the change grows beyond the approved diff, becomes high risk, or fails a check.

**Without that stop,** only when the user grants it. The user says so in explicit words during the session. The grant covers changes that aren't high risk, and it ends with the session. Claude still shows the summary, the diagram and the diff, but doesn't wait. The starter ships with `workflowApprovals: false`, and no file turns the grant on.

1. Write the definition in the workflow docs, with one example for each line. Replace the `effects` table in the policy to match. Write the risk tests first.
2. Let the evaluator accept one added task in an approved `tasks.md`, when the task is marked "Requested directly" and names criteria of the approved spec. A changed criterion, approval or instruction stays manual.
3. Show the summary, the diagram and the planned diff in one request. Reuse the task's sequence in `plan.md` as the diagram, and show it as item 10 says. Record the approval, or the session grant, in the commit message.
4. Push only after `scripts/run-checks.sh` exits 0. Never push the default branch, and never force a push. On the default branch, create a branch first.
5. Change the rules that forbid this: "Never push" in CLAUDE.md, the ask rule for `git push` in `.claude/settings.json`, and the starter checker that requires that rule. A permission rule can't see the risk or the branch. So keep an ask rule for a push that names the default branch or uses force, and tell setup to recommend branch protection on the host.
6. In a companion, keep the ask before a push to the team's repo.

**Files.** `.anchor/risk-policy.json`, `scripts/check-risk.sh`, the risk tests, CLAUDE.md, `.claude/settings.json`, the starter checker and its tests, the dispatcher, the build and setup actions, help, and the workflow and permissions docs.

**Acceptance.**
- A direct request to fix a typo stops once, with the summary, the diagram and the diff. After the approval it finishes with no other stop, and the fix is on the remote feature branch.
- After the user grants it in the session, the same request finishes with zero stops. In a new session it stops once again.
- A change that grows beyond the approved diff stops again.
- On the default branch, Claude creates a branch and doesn't push the default branch.
- A failed check stops before the push.
- A migration, a deleted test and an edit to the policy each stop once before the edit.
- A second run with no new commits pushes nothing.

## 10. Show diagram headers in color, at the top and bottom

The owner chose this style on 2026-12-11. Claude Code's VS Code panel draws Mermaid with its own gray theme. By default it shows the participant headers only at the top. So in a long diagram, the reader can't tell which line belongs to which participant. The panel ignores `%%{init}%%` lines, theme variables and `themeCSS`, so a diagram can't set its own colors. Two things work in the panel (tested in extension 2.1.341): a config block at the top of the diagram, and an emoji in a participant's alias.

1. When Claude shows a sequence diagram on a surface that renders Mermaid, start the block with this config block. It repeats the headers at the bottom.

       ---
       config:
         mirrorActors: true
         sequence:
           mirrorActors: true
       ---

2. Put a colored circle at the start of each participant's alias, by role. Use the same color for a role in every diagram:
   - 🟠 a person, such as the user
   - 🔵 a part of the system, such as Claude or an export page
   - 🟣 a separate agent, such as the reviewer
   - 🟢 stored data, such as a database, files or the Git repo
   - ⚫ an outside service, such as GitHub

   For example: `participant API as 🔵 Export API`. Put a circle only in an alias, never in a message or a note. The circle isn't part of the name, so the name still comes from the spec, the plan or the code.
3. Follow each diagram that Claude shows with its explanation. Write it in plain English based on ASD-STE100 principles: short sentences, active voice and one step for each sentence. Follow the order of the diagram, and use the names in its headers. Say where Claude stops for the user. Write a loop or a branch as one step that names its condition, such as "For each task:". Indent the steps inside it under that step. Don't save the explanation in `plan.md`. The evaluator accepts a saved task diagram as progress only when the task's section holds the label and the diagram, and nothing else.
4. Save the circles in `spec.md` and `plan.md`, but not the config block. The evaluator accepts a saved task diagram as progress only when `sequenceDiagram` is the first line of its block (`record_step` in `scripts/check-risk.sh`). GitHub needs no config block, because Mermaid repeats the headers by default.
5. Treat Claude Code's VS Code panel as a surface that renders Mermaid. Today the diagram rules tell Claude to draw plain text if it doesn't know that the surface renders Mermaid. So Claude draws text columns in a panel that would draw the diagram, and the columns can come out misaligned. Keep plain text for a terminal.
6. Add a risk test: saving a task diagram that has circles in its aliases counts as progress.

**Files.** `.claude/skills/anchor/diagrams.md`, "Diagrams" in the workflow docs, and the risk tests.

**Acceptance.**
- In the VS Code panel, `/anchor explain` shows a Mermaid diagram. Each header has a circle for its role, and the headers repeat at the bottom. The explanation follows the diagram, in the diagram's order, with one step in each sentence. The steps inside a loop or a branch are indented under it.
- `/anchor build-feature T1` saves the task's diagram with the circles and without the config block. The evaluator counts the save as progress. GitHub draws the diagram with headers at the top and the bottom.
- In a terminal, Claude still draws the diagram as plain text.
- The risk tests and the starter checker pass.

## 11. Build several tasks with one request

The owner decided this on 2026-12-11. Today `build-feature` does one task, and it stops after the failing tests of each task. When the user names several tasks, such as `/anchor build-feature T1, T2, T3`, the request approves the failing tests of each named task. Claude doesn't stop between the tasks. It stops at the review, or earlier when it finds a high-risk change.

1. Show each task's diagram at the tasks stop, the last stop before a run. `plan-feature` writes the tasks after the user approves the plan. When it writes them, save a "Proposed behavior" diagram in `plan.md` under "Task sequences" for each task that it adds, but not for a documentation-only task. The evaluator counts only the current task's diagram as progress in an approved `plan.md`, so this edit needs the user's approval. The tasks stop gives it. Draw it from the criteria and the plan. Show the diagrams with the plan and the tasks, as item 10 says: a circle in each header, the headers at the top and the bottom, and an explanation after each diagram. Today the plan action leaves "Task sequences" empty for `build-feature` to fill.
2. Accept a list of tasks in `build-feature`. Do the tasks in their order in `tasks.md`. A run that names one task keeps the stop after its failing tests.
3. For each task, show the failing tests, any stub and the sequence, but don't wait. Update the saved diagram only if the tests or the code need a change. Commit them as approved. Put the request in the test commit's message as the approval, such as `Approval: user, request "/anchor build-feature T1, T2, T3"`.
4. Before the first edit of each task, classify the task with the definition in item 9. If it is high risk, stop and show the task's diagram, the affected paths, the risk and the verification plan. After the user approves, go on with the list. With `requireHighRiskTestApproval: true`, the task stops again after its failing tests.
5. Before each commit, classify the actual diff again. The planned risk is only an estimate. If the diff is high risk, stop before the commit.
6. Also stop when Claude can't go on without breaking a rule: a check fails, a new test fails for the wrong reason or already passes, a test seems wrong, the code conflicts with the spec, or the result differs from the plan. Don't start the next task.
7. Stop after the last named task, or after 5 tasks since the last review. That is the review checkpoint of today. In the last message, show each finished task's "Implemented behavior" diagram and its explanation, as item 10 says. After the explanation, say what changed from the proposed diagram, or "No change". Then name `/anchor review` as the next step. The user types it, because the reviewer runs only from the user's command.
8. The approval in a request ends with its run. After an interruption, a new session doesn't use the old request. A new list of tasks approves those tasks again.
9. Change the rule in CLAUDE.md that says "show them failing for the expected reason, and stop". CLAUDE.md is at its line limit, so remove a line to keep it within 59 lines.

**Files.** The plan and build actions, CLAUDE.md, help, the dispatcher, "Diagrams" in the workflow docs, and "Workflow approvals" in the workflow docs, or the approvals file of item 5.

**Acceptance.**
- At the tasks stop, `plan.md` has one "Proposed behavior" diagram for each task that isn't documentation only. Claude shows each one with a circle in each header, and with the headers at the top and the bottom.
- `/anchor build-feature T1, T2, T3`, with no high-risk task, shows the failing tests and the sequence of each task. It commits the tests and the code of each task, and stops once, at the end. The last message shows the three "Implemented behavior" diagrams in the same style, each with its changes or "No change". Then it names `/anchor review`. Each test commit names the request as its approval.
- If T2 is high risk, T1 finishes, and Claude stops before the first edit of T2. After the approval, T2 and T3 finish with no other stop.
- A task that becomes high risk while Claude implements it stops before its commit.
- A failed check stops the run, and the next task doesn't start.
- A list of 7 tasks stops after the fifth task and names `/anchor review`.
- `/anchor build-feature T1` still stops after its failing tests.
- Interrupt a run of `/anchor build-feature T1, T2` during T2, before its tests are committed. In a new session, `/anchor build-feature` with no task named stops after the failing tests of T2.

## 12. Hand off at any point without a stop

The handoff lets the user stop at any point and resume later. Two checks in v2.0.1 turn a handoff into a stop. These results come from the scripts on `main`, run in a disposable repo on 2026-12-11:
- A typo fix alone gets automatic approval.
- The same fix with one new line in `docs/handoff.md` is high risk and needs manual approval.
- The same fix with one uncommitted lesson in `docs/lessons-learned.md` is high risk and needs manual approval.
- `/anchor handoff` after the final review makes `open-pr` stop with "changed since review: docs/handoff.md".

1. Rate the note and the lessons file as low risk in the shipped policy. The evaluator rates a path that no rule matches as high risk. The note tells Claude to add to it during the work, and `lesson-learned` leaves its line uncommitted until the retro. So with automatic approvals on, one line in either file turns a low-risk task into a stop, and items 9 and 11 can't work. Add one rule for the project role and one for the companion role, such as `{"name": "session-notes-project", "repo": "project", "paths": ["docs/handoff.md", "docs/lessons-learned.md"], "risk": "low"}`. Don't use `"repo": "all"`, because files with the same names in a team repo must stay high risk. This changes only the policy file, not the evaluator.
2. Let the verifier accept a committed change to the note after the final review. `check_delta` in `scripts/pr_candidate.py` accepts only the feature's `tasks.md` and CLAUDE.md. An uncommitted note already passes, so the commit that `/anchor handoff` makes is what stops `open-pr`. Accept the note only on the project or companion side, never in the team repo. Keep the check that it is a regular file.
3. Write the tests first. The risk tests use the rules of the shipped policy file, as in item 6, step 2.

**The cost.** Every session loads the note. After this change, no check stops an edit to it, so a wrong instruction in the note reaches the next session. This is an exception to item 9, which rates agent instructions as high risk. The owner still sees the note in the PR before the merge. An upgrade brings the new rules to an existing project, in the preview of protected files that the user approves.

**Files.** `.anchor/risk-policy.json`, `scripts/pr_candidate.py`, the risk tests, the PR candidate tests, and "Sessions" in the workflow docs.

**Acceptance.**
- With automatic approvals on, a typo fix with a new line in the note is automatic. So is a typo fix with an uncommitted lesson.
- In a companion, the same is true for the companion's note and lessons. In the team repo, a file named `docs/handoff.md` stays high risk.
- After the final review, `/anchor handoff` and then `open-pr` publish with no new review. A change to any other file after the review still stops `open-pr`.
- The risk tests and the PR candidate tests pass.

## Delivery and verification for every item

- **Keep CLAUDE.md within 59 lines.** The template is at the limit. A companion can be too, because setup removes two lines and adds two imports. An item that adds a line must remove one. Check both forms.
- **Write the checker's test first** for every checker change. Keep the frontmatter, document and permission limits. Older projects and existing review lines must still pass.
- **Check each planned instruction against both checkers.** Before a design is approved, run its planned edits through the pinned evaluator and the PR verifier in a disposable repo. If a checker rejects an edit that an instruction promises, change the instruction. If the checker must change instead, write its test first.
- **Use disposable repos** for behavior that depends on Git history. Use local remotes and fixed PR and CI responses for publishing. Test only the project types that the item's acceptance list names.
- **Test the Git operation that an item adds,** not only its risk result. For a merge or a deletion, include a branch that moved, a dirty checkout and a retry.
- **Run the acceptance list as scenarios** in a fresh Claude session, because a script can't show that a question is useful or that an action stops at the right approval. For an item that changes `open-pr`, include one repeated and one interrupted run. Record the results in the delivery PR's Testing section.
- **Check Codex separately** when an item changes an action or CLAUDE.md. `review` still needs Claude Code's Skill tool.
- **Run the starter CI commands:** `scripts/check-starter.sh`, `scripts/test-check-starter.sh`, `python3 scripts/test_pr_candidate.py`, `python3 scripts/test_risk.py`, `python3 scripts/test_pr_usage.py`, the shell lint and the workflow lint. Run `scripts/run-checks.sh` only in a configured test project.

## Later

These ideas aren't part of a delivery.

- **Clean up after a merge.** v2.0.1 keeps the fix worktree for PR follow-up, and no action removes it or a merged local branch. A delivery that adds cleanup needs its own proof. Before a deletion, compare the repository, the PR and the branch tip with the head of the merged PR, because a branch name can be used again. Test a branch that moved, a dirty worktree, a squash merge, and a retry after GitHub deleted the remote branch. Use the project's actual default branch.
- **Let the verifier accept a merge of the default branch.** This would save the second review in item 1, step 3. It adds logic to the check that guards publication, so it needs its own design.
