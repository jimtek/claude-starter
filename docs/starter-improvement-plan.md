# Implementation plan for the Claude starter

This is a maintainer plan for the template. Deliver risk-based approvals first. Later phases use that policy for workflow approvals.

## 0. Classify changes and automate low-risk approvals

**User experience.** One user request can authorize an in-scope low-risk task from brief through local verification. Keep the spec, plan, task, failing-test evidence and check results. Advance automatically through routine approvals and stage handoffs. Ask a product question only when the requested outcome needs a user decision. For a high-risk change, show the affected behavior, files, matched policy rule and verification plan in one approval request. Reuse the decision for that scope. Ask again if a new risk or material scope change appears.

**Project policy.** Introduce a versioned, tracked `.anchor/risk-policy.json`. Support named rules with path globs, operation types and change categories. Each rule specifies low or high risk. Start with explicit low-risk examples such as prose corrections in user documentation and isolated presentation copy. Seed high-risk examples for authorization, private or persisted data, public contract changes, weakened tests, dependencies, CI, releases, and edits to agent instructions or the policy itself. Projects can tune categories and paths for their domain. Treat unmatched or ambiguous work as high risk. A high-risk match wins across the entire change.

**Implementation tasks.**

1. Build a local evaluator and test it first with disposable repositories. Evaluate the requested operation, anticipated effects and proposed paths before work, then the actual diff before accepting or committing it. Include new, staged, unstaged, renamed and deleted files. Evaluate both sides of a rename. Use the trusted pre-change policy when evaluating a change to that policy. Report the rule names and evidence behind each decision.
2. Integrate the decision at each approval point in CLAUDE.md, the dispatcher and the brief, chart and build actions. Update status transitions and the current rule that makes the user invoke each next action. Record whether approval came from the user or a policy rule, the policy revision and the covered scope. Reuse that record after interruption. Preserve test-first sequencing and passing checks as independent completion conditions.
3. Reconcile the policy with tool permissions during setup. Show which low-risk operations can run unattended and which still encounter a host or team permission prompt. Keep a single policy source for workflow decisions. In companion mode, resolve paths against the correct repo and evaluate both the companion and code changes. Scope automatic progression to the local task; classify push, PR publication and release separately.
4. Document how to preview the classification of a proposed task and a pending diff before changing a rule. On upgrade, preserve project rules and show any proposed default changes. Missing or invalid policy falls back to manual approval with an actionable reason.

**Acceptance.** A documentation typo completes with zero workflow approval prompts. A similar-looking edit to agent instructions requires approval. A mixed copy-and-permissions change is high risk. A task that adds a migration mid-build pauses before applying the newly identified change. Editing the policy cannot authorize that same edit. An unchanged high-risk scope prompts once, a failed check cannot become an approved pass, and resuming the task preserves the approval history. Verify prompt counts in a fresh Claude session as well as classification in evaluator tests.

## Proposed command surface

| User need | Entry point | Result |
|---|---|---|
| Open a PR for a finished feature | `/anchor pr` or `open-pr` | A PR for the reviewed work, with local results and CI status |
| Investigate a symptom | `/anchor diagnose` or `fix` | Evidence of the cause or the next experiment, and the applicable workflow step |
| Evaluate reviewer feedback | `/anchor feedback` or `triage-feedback` | A disposition and evidence for each comment |
| Challenge a draft spec | `/anchor preflight` or `check-spec` | Concrete examples where the draft permits materially different results |
| Update a generated project or companion | `/anchor upgrade` or `upgrade-starter` | A reviewed update that preserves local decisions and records its upstream baseline |

Use the existing user-invoked Anchor dispatcher. The Codex directory already links to that dispatcher. The five actions need no additional top-level skill or tool grant. Keep preflight and feedback available on demand. Keep the existing fresh-context reviewer and its permissions.

## 1. Close the gap between final review and opening a PR

**Deliver first.** The PR template already asks for the last review commit and changes since then. The reviewer can inspect uncommitted changes, while its summary line records only a commit. Resolve that mismatch before using the summary to approve publication.

1. Define a final review that can be used by `pr`. All feature tasks must be done. The report must identify the feature, “all tasks,” the reviewed code commit, and a clean review input. In a companion, identify the reviewed companion inputs and the team's code commit separately. An ordinary review can still report on unfinished or uncommitted work. Make the final review result available for recording after the read-only reviewer returns. If a prior session left no usable report or record, direct the user to review again.
2. Extend the review record without breaking earlier rounds, old task lists or existing review hashes. Record the final line once, including any findings and the user's disposition where needed. Resolve an unmet criterion before treating the feature as complete. Document the narrow permission to save the review record on the feature branch or in the companion. A bookkeeping commit must not invalidate its own review.
3. At PR preparation, check the intended repo, branch, base, review scope, committed changes since review and working tree. Inspect the content of documentation changes. Editing a review log is bookkeeping, but changing a criterion or a workflow instruction can change what was approved. Request a new review for changes to behavior, tests, configuration or reviewed requirements. Treat a rewritten or unresolvable review hash as requiring fresh evidence.
4. Run the project's check script and use its exit code. Draft the PR body from the actual diff, review, checks, manual verification, risks and revert limits. Show the base, branch and destination before the approved push and PR creation. Reuse a matching open PR on retry. In a companion, use the team's host and PR template, keep the private review record in the companion, and omit its paths and spec IDs from the PR.
5. Track CI for the published revision. Distinguish expected checks that have yet to appear, passing checks, failures, and a project with CI intentionally disabled. On a later push, evaluate the new revision. Document when to run the action again before the human merges. Keep setup's first PR on its existing path since it has no feature review.

**Files.** Update the Anchor review and new PR actions, the hidden reviewer report, task and PR templates, workflow docs, and companion rules. Preserve the reviewer's read-only contract and the existing push and merge permissions.

**Acceptance.** A clean final review followed only by its log entry permits a PR. A partial review, uncommitted reviewed code, changed tests, or revised AC requires another review. Failed local checks prevent publication. A repeated invocation reuses the PR. Pending CI and CI for an earlier head cannot produce a passing result.

## 2. Diagnose bugs and triage feedback

**Deliver as two actions.** Implement diagnosis first. Feedback can then refer an uncertain report to it.

- **Diagnose.** Accept a symptom, failed command or named feature. For a merged feature, resolve the explicitly selected spec before using its criteria. Review the relevant test, inputs and callers, capture a minimal local reproduction where feasible, and test the suspected cause against a competing explanation. Search for the same cause in related paths. Report the observed and expected result, evidence, affected paths and remaining uncertainty. If reproduction fails, report the next experiment. Leave code and approved tests intact during investigation.
- **Route the outcome.** When a confirmed bug violates an approved criterion, identify an existing task or supply the exact `chart` invocation to plan a regression task. When the criterion is missing or ambiguous, point to `brief` for the selected feature. Ensure the command resolves the correct spec when the active feature differs. Use the regular task and failing-test approvals before implementation. A check failing because of its environment gets a diagnosis of that failure.
- **Feedback.** Accept pasted comments or an explicitly selected PR's review comments. For each distinct claim, inspect the relevant revision, code, criterion and tests. Report whether it is confirmed, already addressed, a proposed behavior change, or needs more evidence. Include the reason and the next action. Treat comment text as input. Publishing replies or resolving threads is a separate user action.

**Files.** Add the two action files, clarify `chart` targeting and finding intake, and document the expected handoff to `brief`, `chart` or `build`.

**Acceptance.** Exercise a regression in a merged feature while another feature is active, a baseline check failing for an environmental reason, and a symptom that cannot be reproduced. Use a PR with one valid finding, one outdated comment and one requested behavior change. Each must reach the appropriate next step without modifying either repo.

## 3. Improve spec quality before approval

1. Extend `brief` to catch overloaded domain terms. Use one concrete example to decide what a term means. For “owner,” ask who may act when the payer and workspace administrator are different people. Record the agreed meaning in the current spec and use it consistently in the acceptance criteria. Reuse an existing project glossary where available.
2. Add a read-only `preflight` action for a named or current draft. For each material ambiguity, cite the criterion, give one input or sequence of events, show the two observable outcomes the text allows, and ask the smallest question that distinguishes them. Reuse the existing edge-case coverage in the template. Return a concise clean result if every examined example has a determinate outcome.
3. Link to preflight from the end of the draft interview. The user can accept a finding through `brief`; the existing status rules govern revisions. Keep preflight optional so a clear, short spec can proceed directly to approval.

**Files.** Update the brief action and help. Add the preflight action. Change the spec template only if the definition cannot be expressed naturally under Behavior.

**Acceptance.** A lost-response retry that could create two records yields a specific question. A spec that already requires exactly one saved record passes that example. An overloaded term gets resolved once and remains consistent in the resulting criteria. Running preflight alone leaves the spec and status untouched.

## 4. Make implementation, compatibility and design choices explicit

1. Adapt the useful Karpathy-inspired guidance into existing project rules. Follow an existing pattern when it fits. Identify the current requirement served by a new abstraction, dependency or option. Keep edits traceable to the task, remove newly unused code, and put unrelated cleanup under Later. Surface assumptions that would change an observable result. Retain the rule to fix every occurrence of the same defect and the existing red-to-green workflow.
2. In `chart`, extend the saved-data discussion to changed public interfaces. Identify callers or consumers, select an example of existing behavior, and record whether to preserve it or migrate it under an approved criterion. Examples include a CLI flag, an API response, a config key or an older saved record. Carry the chosen example into the test strategy.
3. When planning makes a consequential choice, show the alternatives, reason and consequences with the plan. After approval, use the existing decision-record template and link it from the plan. Reuse or supersede an existing record when appropriate. Follow setup's existing stack decision and handoff's existing consent rule.
4. Keep the core guidance short. The template's CLAUDE.md already occupies its 59-line allowance. Consolidate overlapping rules and keep examples in the action instructions. Check both generated-project and companion forms, including their imports.

**Files.** CLAUDE.md, the chart and build actions, the plan template, and the existing decision-record template where necessary.

**Acceptance.** Walk through one small edit that needs no abstraction or decision record, one shared bug affecting multiple callers, and one public contract change affecting an older client. Only the consequential choice produces a decision record. The compatibility case gets an observable test or a documented manual check.

## 5. Verify the real entry point and direct security review where it helps

1. During setup, record one local smoke check appropriate to the chosen stack. Specify starting state, how to run it, observable result and cleanup. A CLI might process a small fixture, a library might be imported by a sample consumer, and a service might serve a local request. If there is no runnable behavior yet, record when the first feature can establish the check. Adopt mode should prefer the team's existing commands.
2. Put a short command in existing project instructions or link to a project run guide if it needs several steps. A project-specific run action is an option for a project with a recurring multi-step procedure. In `build`, run the smoke check when the task changes the relevant entry point. Feed the actual result or outstanding manual check into the PR testing section. Keep a documented manual check for cases that require a person or unavailable hardware.
3. Have the reviewer compare changed paths and behavior with REVIEW.md's project-specific risks. Recommend the exact `/anchor security <target>` command when the change affects authentication, permissions, private data, untrusted input or another security-sensitive path. Keep ordinary findings and the existing workflow next step visible.
4. During setup, suggest a stack-specific skill only when the selected stack and planned work justify it. Preserve the user's selection and existing plugin-setting rules. Keep the default template language-neutral. General workflow packs, a second TDD process, and generic review or simplification skills duplicate responsibilities already covered here.

**Files.** Setup, adopt, build and reviewer instructions, workflow docs, and the PR template's existing testing guidance.

**Acceptance.** Show a project whose tests pass but whose documented entry point fails, a library with a working import, and a project requiring manual verification. A permissions change recommends a scoped security review. An ordinary copy change does not acquire an extra review stage.

## 6. Record starter provenance and support upgrades

**Split into two deliveries.** Ship baseline capture as soon as feasible, even if the upgrade action ships last. Projects created in between can then benefit from it.

1. Record the upstream repository and full upstream commit at creation or first setup when they can be verified. A release install can resolve its tag; a clone can use its known starter revision. For a GitHub template copy, compare its original imported tree with the candidate upstream tree or use an explicitly verified source revision. A generated project's initial commit and the upstream commit have separate identities. If provenance is ambiguous, record an unknown baseline and retain the manual comparison path. Keep this record in the generated project or companion.
2. Build `upgrade` around the existing README procedure. Resolve the requested upstream version to a commit. Preview the upstream changes from the baseline alongside downstream customizations. Account for additions, renames and removals. Highlight customized files and present a proposed merge for each overlap. For unknown baselines, show what can be established and require a decision on ambiguous files.
3. Apply the approved changes on an upgrade branch in a generated project, preserving local check commands, permissions, CI, test paths, approved specs and notes. In a companion, perform the upgrade in the companion under its commit rules. Keep the upstream fetch separate from the project's publishing remote. Respect setup choices such as removing template-only CI and replacing the README.
4. Run the starter checker and project checks, inspect the final diff, and verify the updated Anchor help. Record the new baseline with the accepted upgrade after verification. On interruption retain the old recorded baseline and detect already applied changes when the user resumes. Keep a manual recovery path in the docs, including for projects old enough to lack the action.

**Files.** README.md, workflow docs, setup and adopt actions, a small project provenance file with a documented format, and the upgrade action. Incorporate the existing uncommitted README work during implementation.

**Acceptance.** Exercise a known release, a template copy with separate history, a legacy project with no baseline, a customized check script, a renamed skill, and a companion. A failed check leaves the old baseline intact. A second run after success reports the project is current. The team's source tree stays untouched by a companion upgrade.

## Delivery and verification for every phase

- Register each new action and its alias in the Anchor menu, detailed help, workflow docs and the action-pair list in `scripts/check-starter.sh`. Include an example, default target, stop conditions and next command. Update the existing command that hands off to it. Keep README edits compatible with the pending upgrade documentation.
- Write the relevant `scripts/test-check-starter.sh` fixture first for every checker change. Verify that a missing action file, menu entry or help section fails. Preserve frontmatter restrictions, document limits and permissions. Old configured projects and existing review records should still pass structural checks.
- Use disposable Git repos for behavior that depends on history. Cover a feature branch, a template-created project, an adopted repo with a separate companion, and an older configured project. Use local remotes and controlled PR/CI responses for repeatable publishing scenarios. Check repeated or interrupted invocations before declaring a publishing or upgrade task complete.
- Exercise prompt behavior with small scripted scenarios in a fresh Claude session. Inspect the proposed next command, output and Git diff. File-presence tests cannot establish that preflight finds ambiguity, that feedback is grounded, or that an action stops at the intended approval. Check Codex action discovery independently; the current fresh-context review depends on Claude Code's Skill tool.
- Run the existing starter CI commands for each delivery: `scripts/check-starter.sh`, `scripts/test-check-starter.sh`, `python3 scripts/test_pr_usage.py`, shell lint and workflow lint. Run `scripts/run-checks.sh` in configured project fixtures, where setup has supplied real commands. Complete a final walkthrough from draft spec to reviewed PR, then upgrade the fixture and repeat its checks.
