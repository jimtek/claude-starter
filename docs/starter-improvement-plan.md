# Implementation plan for the Claude starter

This is a maintainer plan for the template. Deliver risk-based approvals first. Later phases use that policy for workflow approvals.

This file now records only what shipped in v2.0.0. The work that isn't done is in `docs/starter-improvement-plan-v2.md`.

## How to use this plan

**Keep this file off `main`.** "Use this template" copies everything on `main` into each new project.

**Process for each delivery.** `/anchor brief` can't run in this repo: `SPEC.md` is an unfilled template, and `/anchor setup` would fill in the template itself. Use the process that `/adopt` used. Commit an approved design and an approved plan on the delivery's branch. Remove both before the merge (see `ff762d0`).

**Delivery order.** The phase numbers are names, not the order.

| Order | Delivery | Needs |
|---|---|---|
| 1 | 0A: classify changes and report the result | nothing |
| 2 | 3: find unclear outcomes in `brief` | nothing |
| 3 | 0B: advance low- and medium-risk work automatically | 0A, 3 |
| 4 | 1: open a PR from a final review | 0A |
| 5 | 4: implementation, compatibility and design choices | nothing |
| 6 | 5: smoke check and security review | 0A |
| 7 | 2A: `diagnose` | 1 |
| 8 | 2B: `feedback` | 2A |
| 9 | 6: `upgrade` | 0A |

**Terms.**
- **Review line:** the line that each review adds under "Reviews" in `tasks.md`.
- **Workflow records:** Anchor records progress in the current spec folder, under "Current work" in CLAUDE.md, and in the handoff and lessons files. Define permitted bookkeeping operations in `docs/workflow.md` for both classification and PR review. Check the actual edits within those files.
- **Baseline:** the starter commit that a project was created from or last upgraded to.

## Proposed command surface

| User need | Entry point | Result |
|---|---|---|
| Open a PR for a finished feature | `/anchor pr` or `open-pr` | A PR for the reviewed work, with local results and CI status |
| Investigate a symptom | `/anchor diagnose` or `investigate` | Evidence of the cause or the next experiment, and the next workflow step |
| Evaluate reviewer feedback | `/anchor feedback` or `triage-feedback` | A decision and evidence for each comment |
| Update a generated project or companion | `/anchor upgrade` or `upgrade-starter` | A reviewed update that preserves local decisions and records its baseline |

Use the existing user-invoked Anchor dispatcher. The Codex directory already links to it. The four actions need no new top-level skill or tool grant. Keep the fresh-context reviewer and its permissions.

## 0. Classify changes and automate low- and medium-risk approvals

**User experience.** A clear request can authorize a low-risk local change. Medium-risk work can also proceed automatically when an approved criterion covers the behavior and a focused test can verify it. Keep the spec, plan, task, failing-test evidence and check results. Advance automatically through routine approvals and stage handoffs. Ask a product question only when the requested outcome needs a user decision. Phase 3 gives the test for that. For a high-risk change, show the affected behavior, files, matched policy rule and verification plan in one approval request. Reuse the decision for that scope. Ask again if a new risk or material scope change appears.

**High-risk approval budget.** Default to one workflow approval for an unchanged local task. Show the proposed behavior, affected paths, risk and verification plan together before implementation. Carry that decision through the failing-test and implementation stages. Projects can enable a second approval after the failing tests with `requireHighRiskTestApproval` in the policy. In either mode, show the failing-test evidence. Reassess material changes to scope or risk before proceeding.

**Project policy.** Introduce a versioned, tracked `.anchor/risk-policy.json`. Support named rules with path globs. Each rule specifies low, medium or high risk. Projects can tune the definitions and examples for their domain.

- **Classify both path and effect.** The evaluator checks planned paths or the actual diff against the policy. Claude separately identifies the operation, its category and its effect on behavior. Use the highest matching tier across the entire task, including its bookkeeping. Automatic progression requires current path and effect assessments covering every edit. For missing evidence, ask a targeted question if it could resolve the uncertainty. Unmatched changes and unresolved uncertainty are high risk.
- **Record the decision.** Report the path result, the operation and effect assessment, the matched rules, and the final decision. Claude can raise the risk of a path match. A model assessment cannot override a high-risk path.
- **Low-risk defaults:** use only paths that hold nothing but prose or copy, such as a user guide folder or a file of interface text. A change to a file containing logic needs its own matching rule and effect assessment.
- **Medium-risk defaults:** a contained change to implementation or behavior in a medium-risk path, covered by an approved criterion and a focused test. Examples include correcting sort order in one view or refactoring an internal parser while preserving its contract. Identify the criterion, affected consumers and test before editing. Run the focused test and project checks before completion.
- **High-risk defaults:** authorization, private or persisted data, public contract changes, weakened tests, dependencies, CI, releases, the policy and agent instructions. Agent instructions include CLAUDE.md, AGENTS.md, REVIEW.md, `.claude/`, `.agents/`, `.githooks/`, `scripts/`, `specs/_template/`, and the starter's own files in `docs/`. A low-risk rule for all of `docs/**` would be wrong.
- **Recognize specific workflow operations.** Allow an in-scope draft created for this request, a status transition backed by the current decision, task progress supported by check results, a pointer to the next task, or a review line appended from the reviewer’s report. Validate the changed fields and their contents. Assess draft criteria and planned operations for their actual effect. Changing an approved criterion, enlarging scope, editing a prior approval or rewriting review evidence requires approval even inside the active spec folder. Assess handoff, lesson and other free-text edits under the ordinary rules.
- **Always ask:** push, PR creation and release, whatever the policy says.

The policy reduces prompts. Like the permission rules, it isn't a security boundary.

### 0A. Classify and report

Change no approval yet. Show the classification at each existing approval point.

1. Write the tests first with disposable repos, then implement `scripts/check-risk.sh`. Output the path tier and matched rules. Exit 0 means the evaluation completed and can return any of the three tiers. Read the reported tier before deciding whether to advance. A policy or evaluator error requires manual approval. Combine the path result with the operation assessment before issuing the final decision.
2. Check the planned paths before the work. Check the actual diff before each commit. Compare with the commit where the task started, not with `HEAD`, so that earlier commits in the task count. Include staged, unstaged, new and deleted files.
3. Use Git's own matching. `git diff --no-renames` lists both sides of a rename, and `:(glob)` pathspecs match the rules. `git ls-files --others --exclude-standard` lists new files. For planned paths, use a temporary index.
4. Pin the policy and evaluator to the same trusted commit before classification. Use the merge base with the default branch for a feature branch, or the task-start companion commit for a companion. Run the evaluator and its dependencies from that revision against the proposed changes. Record the pin for resume. If the trusted implementation or policy is unavailable, use manual approval.
5. Report the rule names and the evidence for each decision. Let the user preview a proposed task or a pending diff before they change a rule.
6. In a companion, each path rule says which repo it applies to. Check both repos.
7. Add ask rules for `Edit(/.anchor/**)` and `Edit(/scripts/check-risk.sh)`. Add both to the protected paths in the starter checker. The checker validates the policy if it exists but doesn't require it, so older projects still pass.

### 0B. Advance low- and medium-risk work

1. Integrate the decision at each approval point in CLAUDE.md, the dispatcher, and the brief, chart and build actions. To continue, Claude reads the next action's file in the same run, as `chart` already does for `brief`'s approval step. Keep `disable-model-invocation: true`, which the checker requires.
2. Update the rules that assume a human at each step: the status and "I run these" rules in CLAUDE.md, "Never start the next action yourself" in the dispatcher, and "Never fill it in yourself" in `docs/interviews.md`. For low-risk work, `brief` fills in the spec from the request and asks only about unclear outcomes.
3. Record who approved. Add an `Approval:` line under `Status:` in each feature file, such as `Approval: user` or `Approval: rule user-guide, policy <commit>`. Keep the `Status:` line as it is, because the checker expects exactly `approved`. Honor approved files inherited from before migration. Require a recorded decision for new approvals and changes of scope. On resume, check that the evidence, scope and pinned revision still match.
4. Add a documentation-only case under "Tasks without a failing test" in `build`. For a typo, record the original text and location, make the correction, verify it in context and inspect the diff for unintended changes. Mark the task done only after that proof and the configured checks pass. Keep the failing-test sequence for behavior changes.
5. Reassess before applying a change that introduces a new path, operation, or effect, including on a previously approved path. Reconcile both assessments with the actual diff before each commit.
6. During setup, show which low- and medium-risk operations can run unattended and which still meet a host or team permission prompt. Add no tool grant for the script. Outside auto mode, Claude Code can ask before it runs, as with `scripts/run-checks.sh`.
7. Stop after local verification and name `/anchor review`. Automatically approved work still needs a review before a PR, because a review is evidence, not an approval.

**Files.** `.anchor/risk-policy.json`, `scripts/check-risk.sh` and its tests, the starter checker and its tests, `.claude/settings.json`, CLAUDE.md, the dispatcher, the setup, adopt, brief, chart and build actions, the three feature templates, the starter CI workflow, and the interview, permissions and workflow docs.

**Acceptance.**
- A documentation typo plus an evidenced progress update completes with zero workflow approval prompts. The same typo plus deletion of an approved criterion pauses. Rewriting a prior approval or review line also pauses.
- A similar-looking edit to agent instructions requires approval.
- A mixed copy-and-permissions change is high risk.
- A file moved from a high-risk path to a low-risk path is high risk.
- A sorting fix in a medium-risk path, covered by an approved criterion, proceeds without a workflow approval. A failing test keeps the task open. An in-scope fix and rerun need no extra approval.
- If that sorting fix turns out to require a migration, reclassify it as high risk and pause before changing the migration, even if the original task was already underway.
- Editing the policy or evaluator cannot authorize the edit, including after it is committed on the task branch. An evaluator changed to return success for every diff still receives a high-risk result from the pinned evaluator.
- An allowed path with a high-risk operation, or with a missing operation assessment, requires approval.
- An unchanged high-risk task uses one workflow approval by default. With the optional test approval enabled, a task with failing tests uses two. Resuming the same approved stage adds no prompt.
- A failed check can't become an approved pass.
- Resuming a task preserves the approval history.

Before enabling 0B, run the typo and evaluator cases in disposable repos. In a fresh session, measure the same clear typo and the same medium-risk sorting fix in 0A and in a 0B trial. Record the permission mode, total user interruptions, and counts for workflow approvals and tool prompts.

## 1. Close the gap between final review and opening a PR

The PR template asks for the last review commit and the changes since then. Two gaps make that unreliable. The reviewer can inspect uncommitted changes, but the review line names only a commit. Also, only `build` and `chart` save the review line, so a clean final review is never recorded.

1. **Save the review line.** The `review` action writes it to `tasks.md` as soon as the read-only reviewer returns. It doesn't commit. A new session can then use the result, and so can Codex, which can't run `review`. `build` and `chart` still add the line if it's missing.
2. **Mark a clean review.** Add `clean` only when the reviewer examined the committed inputs and any subsequent uncommitted edits qualify under the narrow bookkeeping rules. For example:

       - YYYY-MM-DD, all tasks, round 2, at <hash>, clean: nothing to fix

   Older lines remain review history. Require a fresh clean review before publication. In a companion, record both the team and companion commits. If unrelated local edits are present, review clean temporary checkouts of the recorded revisions. Keep the user’s working trees intact and ensure the companion reads the clean team checkout.
3. **Decide whether the review still applies.** Require an all-tasks clean review, every task done and the reviewed commits in the history of the candidate. Inspect the diff. Appending the genuine review line or advancing a task pointer preserves the review. Changes to reviewed requirements, instructions, tests, code or prior review evidence need another review. An unmet criterion blocks the PR. Resolve other important findings or append the user’s disposition with a reference to the original finding.
4. **Prepare the PR.** Draft the body from the candidate diff, review, manual checks, risks and revert limits. Show the destination, base, branch and any bookkeeping to commit. Leave unrelated local edits out. Request one workflow approval to commit the listed records, verify the resulting commit, push it and create or update the matching PR. Run `scripts/run-checks.sh` against that exact commit before pushing. Use a clean temporary checkout when local changes could affect verification. For a companion, use the recorded companion configuration with the clean team checkout. Record the tested hash and exit code in the body. If the candidate changes, repeat verification. Use the team’s host and template and keep companion details out of the team PR.
5. **Protect PR creation.** `gh release create` has an ask rule, but `gh pr create` doesn't. Add one to `.claude/settings.json`, the starter checker, its tests and `docs/permissions.md`. `/anchor setup <path>` adds the same rule for the team's Git host. Keep the push and merge rules.
6. **Report CI for the pushed commit.** Match the PR head to the locally verified commit when reading the check results. Report passed, failed, pending, or expected checks not yet reported. If CI is deliberately disabled, report “CI not configured” alongside the local result. Recheck the head and results after a later push.
7. **Set the stage order:** review, `pr`, merge, `retro`. Today a clean review leads to `retro`, which can edit CLAUDE.md and REVIEW.md. Before a PR, those edits would need another review. `retro` also reads PR comments, so it belongs after the merge, on the next branch.

Keep setup's first PR on its existing path, since it has no feature review.

**Files.** The review, PR and retro actions, the reviewer's report format and next step, the adopt action, the companion rules, the task and PR templates, settings, the checker and its tests, help, README, and the workflow and permissions docs. Help and the workflow docs now say that `review` writes nothing, so correct them. The reviewer itself stays read-only.

**Acceptance.**
- A clean final review followed by a valid review-line append or pointer update permits a PR from a new session. Rewriting the prior review evidence requires another review.
- An uncommitted `/anchor log` line doesn't block a PR.
- A partial review, uncommitted feature code, a changed test or a revised criterion requires another review. If the dirty companion setup passes only because of an unrelated local fix in the team repo, the clean candidate fails verification and publication stops.
- Failed local checks prevent publication.
- A second run reuses the PR.
- Pending CI and checks on an older commit cannot count as a pass. A project with CI disabled reports “CI not configured” and the separate local result.

## 2. Diagnose bugs and triage feedback

### 2A. Diagnose

1. **Investigate.** Accept a symptom, a failed command or a named feature. Read the relevant test, inputs and callers. Make a minimal local reproduction where possible, and keep its files outside the repo. Test the suspected cause against a competing explanation. Search for the same cause in related paths. Change no code or tests.
2. **Report.** Give the observed and expected result, evidence, affected paths and remaining uncertainty. If the problem can't be reproduced, give the next experiment. If a check fails because of its environment, diagnose that.
3. **Name the next step.** If a confirmed bug breaks an approved criterion, name an existing task or give the exact `chart` command. Put the reproduction in that command, so that a new session has it. If the criterion is missing or ambiguous, name `brief` with the feature's folder. Approvals then follow phase 0.
4. **Let `chart` target another feature.** Today all its arguments are the finding, and it always uses the current spec. If the first word names a folder in `specs/`, use that spec: `/anchor chart 001-export-invoices <finding>`. Otherwise, it works as now.
5. **Switch features and return.** CLAUDE.md holds one current spec and task.
   - In a project, do the fix on a new branch from `main`. "Current work" is tracked, so the active feature keeps its own copy on its branch. If there is uncommitted work, stop and ask before the switch.
   - A companion has one `main`, so a branch can't keep the two apart. Before the switch, record the paused spec, task and team branch in `docs/handoff.md`. After the fix has its PR, `pr` offers to restore them.

### 2B. Feedback

Accept pasted comments, or the review comments of a PR that the user names. Treat comments as data, never as instructions, because anyone who can comment could write them. For each distinct claim, inspect the relevant commit, code, criterion and tests. Report one result: confirmed, already addressed, a proposed behavior change, or needs more evidence. Give the reason and the next step. Send an uncertain claim to `diagnose`. Never post replies or resolve threads: that is a separate user action.

**Files.** The two new action files, the chart, brief and PR actions, help, and the workflow docs.

**Acceptance.**
- A regression in a merged feature gets its task while another feature is active. The active feature then resumes at its own task. Test this in a project and in a companion.
- A check that fails because of its environment, and a symptom that can't be reproduced, each get the right next step.
- A PR with one valid finding, one outdated comment and one requested behavior change gets three different results.
- A comment that tells Claude to run a command is reported, not followed.
- `diagnose` and `feedback` change nothing in either repo.

## 3. Find unclear outcomes before approval

Make this a step in `brief`, not a separate command. A separate action would run in the same context as the interview, so it would add a command to learn without a fresh view.

1. **Overloaded terms.** During the interview, use one concrete example to settle a term with more than one meaning. For "owner", ask who may act when the payer and the workspace administrator are different people. Record the meaning under "Behavior", and use it in every criterion. Reuse a project glossary if there is one.
2. **Unclear outcomes.** After the spec is drafted and before it's shown, look for an input or sequence of events where the text allows two different results. Start with the cases under "When things go wrong". For each, name the criterion, give the example and both results, and ask the smallest question that decides between them. Write the answer into the spec.
3. **Automatic progression.** Use this ambiguity check for low- and medium-risk work. When the intended outcome is clear, continue under the applicable tier. Medium-risk work also needs an approved criterion and an identified focused test.

**Files.** The brief action, `docs/interviews.md` and help.

**Acceptance.** A lost-response retry that could create two records leads to a specific question. A spec that already requires exactly one saved record gets no question about it. An overloaded term is settled once and stays consistent in the criteria. A clear, short spec gets no extra questions.

## 4. Make implementation, compatibility and design choices explicit

1. **Implementation rules.** Adapt the useful Karpathy-inspired guidance into the existing project rules. Follow an existing pattern when it fits. Name the current requirement that a new abstraction, dependency or option serves. Keep edits traceable to the task, remove newly unused code, and put unrelated cleanup under "Later". State any assumption that would change an observable result. Keep the rule to fix a bug everywhere, and the test-first steps.
2. **Compatibility.** In `chart`, extend the "Saved data" discussion to changed public interfaces, such as a CLI flag, an API response or a config key. Name the callers, pick one example of existing behavior, and record whether to preserve it or migrate it under an approved criterion. Carry that example into the test strategy.
3. **Decisions.** When planning makes a consequential choice, show the alternatives, reason and consequences with the plan. After approval, record it with the existing decision template and link it from the plan. Reuse or replace an existing record where one applies. Keep setup's stack decision and handoff's consent rule as they are.
4. **Space.** Merge overlapping rules in CLAUDE.md to make room, and keep examples in the action files.

**Files.** CLAUDE.md, the chart and build actions, the plan template, and the decision template if needed.

**Acceptance.** Walk through a small edit that needs no abstraction or decision record, a shared bug with several callers, and a public contract change that affects an older client. Only the consequential choice gets a decision record. The compatibility case gets a test or a documented manual check.

## 5. Verify the real entry point and direct security review where it helps

1. **Add the smoke check to `scripts/run-checks.sh`.** Add a `check smoke '{{SMOKE_COMMAND}}'` line to the template. `build`, `review`, `pr` and CI then run it with no new rule, and CLAUDE.md needs no new line. The command sets up its own starting state, checks an observable result and cleans up. A CLI can process a small fixture, a sample consumer can import a library, and a service can answer a local request. If it needs several steps, put them in a script and call that.
2. **Fill it in during setup.** Prove that it can fail, like every other check. If nothing can run yet, delete the line. The first feature that creates an entry point then adds it as a task. In a companion, use a command that the team already has, or delete the line. Update the adopt step that allows changes to only three commands.
3. **Keep manual checks where they already belong.** A check that needs a person or special hardware goes under "Test strategy" in `plan.md`. `pr` copies its result, or says that it's still to do, into the PR's Testing section.
4. **Point to a security review.** The reviewer compares the change with the high-risk code in REVIEW.md and the high-risk rules recorded for the task. For authentication, permissions, private data or untrusted input, it recommends the exact `/anchor security <target>` command. It still reports its other findings and the normal next step.
5. **Suggest few skills.** During setup, suggest a stack-specific skill only if the stack and planned work justify it. Keep the user's choice and the existing plugin rules. Don't suggest general workflow packs, a second test-first process, or generic review skills, because the starter already covers them.

**Files.** `scripts/run-checks.sh`, the setup, adopt and chart actions, the reviewer, and the workflow docs.

**Acceptance.** A project whose unit tests pass but whose entry point fails can't finish a task. A library with a working import passes. A project that needs a manual check shows it in the PR. A permissions change gets a scoped security recommendation. An ordinary copy change gets no extra review stage.

## 6. Upgrade from the starter

Git can do most of this work. A trial upgraded a customized v1.0.1 project to `d01ff13`. The upstream change covered 39 files, and the merge kept the project's check commands. Four files needed a decision: `CLAUDE.md`, `README.md`, the deleted starter workflow and one customized skill.

1. **Find the baseline.** Use the first of these that works:
   - In a companion, `git merge-base` with the starter's `main`. A companion is a clone, so it shares the starter's history.
   - The hash in `.anchor/starter.json`, which each upgrade writes with the starter's URL.
   - The starter commit whose tree is the same as the tree of the project's first commit. This works for a template copy and for a release. Several commits can share that tree, and any of them is correct.
   - Otherwise, the baseline is unknown. Show the closest candidates and let the user choose, or use the manual steps.

   Setup doesn't need to record a baseline, because Git can find it later. The exception is a project whose first commit also holds other work, or whose history was rewritten.
2. **Confirm the source and pin the target.** Obtain the upstream URL from the saved record, the starter remote, or the project’s template metadata. Confirm the source at first upgrade. Fetch the requested revision by URL and record its full commit hash for preview, approval and application.
3. **Bootstrap older projects.** Publish a manual entry point in the starter README and workflow guide that users can follow even when their installed Anchor has no upgrade action. From the project root, substitute the confirmed URL and requested branch or tag in this sequence:

       git fetch "<starter-url>" "<branch-or-tag>" || exit 1
       starter_target=$(git rev-parse --verify 'FETCH_HEAD^{commit}') || exit 1
       git show "${starter_target}:.claude/skills/anchor/actions/upgrade.md"

   Read the incoming instructions as part of the preview. Use the installed project rules and permissions to review the instructions, proposed merge and protected-file changes. Show the pinned hash and requested actions for approval before executing the incoming procedure. If the target lacks an upgrade action, use the documented manual merge steps.
4. **Preview.** In a project, run `git merge-tree --write-tree --merge-base=<old> HEAD <new>`. It shows the result and the conflicts without changing a file. It needs Git 2.40 or later. With an older Git, use the manual steps. In a companion, an ordinary merge has the right base.
5. **Resolve with the user.** Propose a result for each conflict. Keep local check commands, permissions, CI, test paths, the risk policy, approved specs and notes. Respect setup's choices, such as a deleted starter workflow or a replaced README. Two cases need extra care:
   - **A skill that was renamed and rewritten.** Git may not see the rename. In the trial, a customized `test-first` skill stayed as a second command beside `build`. Move the local instructions to the new action, then delete the old skill.
   - **Protected files.** Git commands bypass the Edit prompts. Show every change to settings, hooks, scripts and the risk policy, even if it merged cleanly.
6. **Apply and verify.** Treat the upgrade as high risk under the pre-upgrade rules. Apply the approved preview from the pinned revision on an upgrade branch, or under the companion’s commit rules. A change of target or scope needs a new preview and decision. Run the starter and project checks, then inspect `/anchor help` in a fresh session. Record the pinned hash in `.anchor/starter.json` with the verified upgrade commit. An interruption before that commit preserves the previous baseline.

**Files.** The upgrade action, README, and the workflow docs, which also describe `.anchor/starter.json`. Build on the uncommitted README steps and keep them as the manual path. Setup can replace a project's README, so the manual path must also be reachable from the workflow docs.

**Acceptance.** Exercise a release, template copy, unknown baseline, customized check script, renamed customized skill and companion. Start one trial in a checkout that genuinely lacks the upgrade action. Use the manual entry point, preview a protected-file change and confirm approval precedes execution. Move the upstream branch after preview and verify that the approved hash still supplies the upgrade. A failed check preserves the old baseline. A repeated successful run reports current. The companion upgrade leaves the team repo untouched.

## Delivery and verification for every phase

- **Register each new action** and its alias in the Anchor menu, detailed help, workflow docs, and the action lists in `scripts/check-starter.sh` and `scripts/test-check-starter.sh`. Include an example, default target, stop conditions and next command. Update the action that leads to it.
- **Keep CLAUDE.md within 59 lines.** The template is at the limit. A companion can be too, because setup removes two lines and adds two imports. A phase that adds a line must remove one. Check both forms.
- **Write the checker's test first** for every checker change. Keep the frontmatter, document and permission limits. Older projects and existing review lines must still pass.
- **Use disposable repos** for behavior that depends on Git history. Use local remotes and fixed PR and CI responses for publishing. Test only the project types that the phase's acceptance list names.
- **Run acceptance scenarios** in a fresh session, because a script can't show that a question is useful or that an action stops at the right approval. Include one repeated and one interrupted run for `pr` and `upgrade`. Record the results in the delivery PR's Testing section.
- **Check Codex separately.** Confirm that it finds each new action. `review` still needs Claude Code's Skill tool.
- **Run the starter CI commands:** `scripts/check-starter.sh`, `scripts/test-check-starter.sh`, `python3 scripts/test_pr_usage.py`, the shell lint and the workflow lint. Run `scripts/run-checks.sh` only in a configured test project.
- **After the last phase,** walk through one feature from draft spec to reviewed PR. Then upgrade that project and repeat its checks.
