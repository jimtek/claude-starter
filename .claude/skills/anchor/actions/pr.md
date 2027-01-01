With `--hotfix` as the argument, follow “Hotfix publication” and nothing else
in this file.

## Hotfix publication
`/anchor pr --hotfix` publishes a branch that has hotfixes and no feature folder.

1. Use the code repo, its rules and its pull request template. In a companion that
   is the team's repo. Stop on the default branch, a detached head or uncommitted
   changes. Fetch the default branch and the remote branch. Each commit that the
   fetched `origin/<default branch>` does not have needs a `Hotfix: <reason>` line, except a merge of
   the default branch. Otherwise name the commit and stop.
2. Find the report of `/anchor review --hotfix` in this session. Its head must be
   the present head. If not, or after **Verification incomplete**, name
   `/anchor review --hotfix` and stop. A user's word does not replace the report.
   After **Review passed** go on. After **Changes required** or **Decision
   required** [the owner decides](../../../../docs/workflow.md#the-owner-decides).
   For each open Important finding say what can happen, how likely it is, the worst
   result, the cost of a fix and your recommendation. Ask me to fix it now, park it
   or accept it. If I want a fix now, ask for a request with `--hotfix` and stop.
3. Run `scripts/run-checks.sh`. Stop on a failure.
4. Show the remote, base branch, source branch, head, commits, title and body. Say
   in the body that this is a hotfix, what was broken, which checks passed and what
   no test covers. If I parked or accepted a finding, add the section “Known issues
   and risks” from step 3 of “Feature publication” directly before Risk. Count the
   findings yourself, because the controller does not run. No `tasks.md` holds
   these decisions, so this section is their record. In a companion keep private paths and spec IDs out. Ask once for
   approval to push and to open or update this PR. Stop here for the answer. An
   earlier request is not this approval. If I say no, push nothing.
5. After a yes, check that the head and the remote branch did not change. Push only
   this branch, without force. Look for an open PR with the same head and base. Reuse
   it, or create one with `--body-file`. After a lost reply, look again first.
6. Give me the link and the state of CI. I merge the PR.

## Feature publication
For a final request run the installed `status` command in “Local final
reviews” in the trusted docs/workflow.md before candidate discovery.
For local mode run the installed `pr` command there. Handle its events
using the local instructions below. Stop after the local result. For
authenticated mode retain the protected path below.

For the setup PR follow setup.md. For a feature PR read the mode from the independent installation.
## Local publication

Use the installed controller's `publish_local` for the whole operation.
Supply the registered pair, feature, default branch and public title and
body. Apply the Risk guidance in step 3 below to each local draft. Follow
the template, merge and testing guidance below. Check the merge with the
installed scripts/merge_check.py before approval. If a merge is needed,
follow the installed workflow's `merge` event procedure.
Ask separately for the displayed standalone Current work merge. Stop after
the merge checks. Show the new revision, kept lines and required review
command. Never take publication approval as merge consent. Keep
companion paths, private spec IDs and review records out of both public
fields. Prepare one exact saved review entry plus its approved decisions
or start with committed bookkeeping. Keep other changes separate.

For an intentional edit, read the open PR before drafting. Preserve human
edits. Include the exact original lookup record as `existing` alongside
the proposed title and body in the `draft` reply. Without this record,
different text stops publication. If the PR changed, refresh the draft.

Use the registered GitHub HTTPS origin and the host's GitHub CLI for
private access. The adapter restricts its credential helper to that exact
destination. Keep credentials out of the controller input, hooks and
worker. Restore the host registration or sign in separately if needed.
Never change the disabled starter push URL or enable a starter hook on
companion main. Active hooks must pass in isolation.

The trusted application supplies three callbacks.

- `lookup(route)` queries open requests for the same destination repository,
  head and base. Return null for confirmed absence only. Otherwise return
  one record with route, number, title, body and revision from headRefOid.
  Stop on ambiguous results, errors or conflicting human edits.
- `approve(scope)` shows the entire proposal including the private diff,
  both branches and revisions, destination, mode and public text. For an
  update show the PR number and both versions of the title and body. Show
  `remote_ref` and `remote_head`. Display an all-zero head as “branch
  absent”. Approval covers only that exact starting state. Ask the
  user once to commit this bookkeeping, verify, push and create or update
  this PR. Return true only for that explicit decision. Never accept
  findings, authorize a merge or reuse the decision on a retry.
- `submit(route, previous, title, body, revision)` rechecks the host before
  writing. Create only on confirmed absence. Update only the exact matching
  previous request, preserving human edits. Its head can reflect the
  approved push. Check the number, route, revision and both fields again
  before writing. Never retry a write internally.
  Signal a timeout on a lost response so the controller checks the remote.
  After a refusal inspect the reported state and rerun `/anchor pr` with
  fresh approval. Confirm CI for the returned revision as in step 6 below.

Require the private original, decisions and same-mode review chain.
If review authority is missing, preserve the history and request a fresh
full review. Never switch modes or substitute local diagnostics.

After approved bookkeeping, the controller checks every intervening
parent and both revisions. For this approved publication only, it can
reuse all proven checks, including mandatory groups. See “Targeted local
follow-up checks” in the installed workflow. Uncertain check coverage
requires a full isolated run. Direct `verify_local` still runs in full.
Stop on failure or a changed input. The controller rechecks the proof
and destination after hooks before it permits a push. Verification alone
grants no publication approval.

## Authenticated publication

For authenticated mode start with “Trusted
final review and PR verification” in the host's trusted docs/workflow.md.
Require `pinned prepare` before resolving the folder or reading candidate
files. Continue only from the prepared action, workflow and helpers.
If the trusted source, pin or worker is unavailable, explain how to
restore it and retry with `/anchor pr <spec folder>`. Do not publish.

When reading Reviews, count `local full review` and `local focused review`
as final entries alongside older finals. Skip interim task ranges when
numbering final entries. Preserve the label, entry position, round, both
applicable revisions and finding ID when tracing a finding. A local
entry never supplies authenticated coverage. Require a fresh full review
before inheriting coverage in a different mode. A label alone proves
neither authorship nor approval.

Use the protected invocation of `pinned`. Require the host Git policy
for all Git operations from discovery through push, including bookkeeping
and rollback. Require isolated hook results for the precise proposed
update. Stop on refusal or changed inputs. Never grant a local diagnostic
permission to publish.

Feature: the arguments, or the current spec folder in CLAUDE.md. Open or
update one PR. The user merges it.

1. On every run, including after a lost reply, restart or duplicate request,
   reread `spec.md`, `plan.md`, `tasks.md` and `CLAUDE.md` and check current
   revisions and status in each applicable repo. If any read or Git check
   fails, explain the reason and exact retry steps, and stop. Resolve the
   code repo, feature branch, intended base branch, publishing remote and
   host. In a companion, publish only in the team's repo. Use its rules and
   template. Stop on a detached head or the default branch. Inspect the
   branch diff against the intended base and the status, including staged and
   untracked paths. Identify the feature changes in that diff. An uncommitted
   feature change requires a commit and a new final review. Leave unrelated
   local work out, including an uncommitted lesson. Ask when its relationship
   to the feature is unclear.
2. Read the complete latest final entry under `Reviews` in `tasks.md`,
   including `Scope:`, any `Previous:` and `Resolved` lines, findings and recorded
   decisions. Old entries remain history. Never infer a clean review from a
   passing test run. If `Reviews` ends with an unfinished partial entry, do
   not overwrite it or publish: complete only an exact trailing prefix when
   the verified original report is available and confirm its round and
   location, otherwise stop, show what is incomplete, and request that report
   or `/anchor review <spec folder>`. Require all tasks done and a clean
   final review (`all tasks`, `full review`, or `focused review` on
   `Brief path: Accelerated` linked back to a full base) covering the
   committed work with intact prior review evidence. If the review is missing,
   stale or leaves an unreviewed feature change or coverage gap, explain why,
   name `/anchor review <spec folder>` and stop. If this host cannot start
   the reviewer, use a verified saved final entry if available; if a new
   review is required, report the blocker and ask for that review on a
   supported host.
   Follow “Authenticated review evidence” in the trusted workflow.
   Run `pinned sources specs/NNN-name` on committed reports. Compare
   pending records directly with host events. Require a fresh full review
   for an unverifiable required report. Only renew unverified decisions
   for open eligible findings. Preserve original records.
   For a focused review, follow every link to the full base before asking
   to publish. Trace each Important finding by entry, revisions and ID.
   Require one outcome per finding in the entry named by `Previous:`:
   its own eligible decision, a single carry with unchanged criteria,
   description and blocker status, or a separate `Resolved I1 [AC2]: ...`
   line after `Previous:` and before current findings. Match the prior ID
   and criteria. Check every affected criterion in scope and verify the
   source and result against the original finding. Reject missing proof,
   duplicates, unknown IDs and conflicts. Report the entry and finding on
   failure. General scope proof cannot substitute for a resolution.
   An older all-tasks entry with unmet criteria cannot be the base of a
   focused review, because it does not record its blockers. If a focused
   review builds on one, a finding disappears or proof cannot be established,
   stop and request a fresh full review with `/anchor review <spec folder>`.
   Check `Blockers:` on the `Scope:` line and the blocker
   classes: unmet criteria, regressions, security issues, data-loss risks and
   missing required proof. [The owner decides](../../../../docs/workflow.md#the-owner-decides)
   on each blocker: fix now, park or accept. Record a decision to park or accept
   a blocker in the same way as each other decision. If a blocker without a
   decision remains in the latest final entry, give the risk and one recommendation, name
   `/anchor chart <finding>` and stop. For each other Important finding
   without a matching decision, use the saved details or verified report to
   offer `/anchor chart <finding>` or ask for the user's explicit decision and
   reason for that finding. If a finding is unclear, request the report or
   `/anchor review <spec folder>`. Require an explicit decision for every
   Important finding before asking to publish. Never interpret
   approval to publish as acceptance of a finding. Before the local save,
   have the host capture the authenticated decision first. Recover the
   matching event on retry and complete only the missing save. If no
   authenticated event exists, ask again for that outstanding decision. Reread `tasks.md` before
   writing decisions; on a concurrent conflict in `tasks.md` or revisions,
   stop and show the differences. If writing `tasks.md` fails, explain the
   reason and exact retry steps, and stop. After the final entry and its
   details, record each parked or accepted finding in ID order
   as `- Accepted <code hash> round <round> I1: <finding and user's reason>`.
   Preserve earlier entries and matching decisions on retry, and confirm the
   round and `<spec folder>/tasks.md` under `Reviews` when saving decisions.
3. Draft the PR from the actual changes. Include reading order, local test
   evidence, risk and rollback limits. For an Accelerated feature, explain
   in Risk how any material limitation from deferred work affects users.
   Use public behavior, such as “Users must start each export manually.”
   If a parked or accepted finding is open, add this section directly before
   Risk. The controller checks the heading and its count, and names the count
   if it is wrong. Without an open finding, leave the section out.

       ## Known issues and risks: 2 open from the review
       | Issue | Probability | Decision |
       |---|---|---|
       | <what can happen> | About 1% in 100 exports. Estimate: <basis> | Parked <date>: <reason> |
       | <what can happen> | Unknown: <why there is no estimate> | Accepted <date>: <reason> |

   Give each open finding one row. Say what the probability refers to and its
   basis. Never invent a number. The probability decides nothing. In a
   companion write each row in new, public words, because the controller
   refuses text copied from a review or a saved decision. One repeated sentence
   is enough. If a later change fixed a finding but no review resolved it, the
   controller still counts it. Keep its row and say that it is fixed. Add that no
   review checked the fix, or that a later review did not report the finding again.
   Omit minor ideas. Never copy the private text of a finding or a decision
   reason into the title or body. In Testing, list each manual check
   from the plan's Test strategy. Give its observed result for this candidate,
   or mark it pending and say what remains to be checked. In a
   companion keep private paths, spec IDs and companion review history out of
   the team PR. Show the destination, base, source branch, body,
   full destination ref, current remote revision or confirmed absence, and
   any pending bookkeeping diff to commit (or note when matching bookkeeping is
   already committed). Ask once for approval to commit any pending bookkeeping
   diff, verify the candidate, push and create or update this PR. Tool
   permissions still apply. If the user declines, stop.
4. Before committing pending bookkeeping, reread `tasks.md` and `CLAUDE.md`
   and recheck repo heads. Commit only the approved review entry with its
   resolutions, findings, dispositions and Current work pointer when not yet committed.
   Isolate these from unrelated edits; if concurrent edits conflict or cannot
   be safely separated, stop and show the differences. If the commit fails,
   explain the reason and exact retry steps, and stop. In a companion commit
   bookkeeping in the companion only. Then check the merge with
   the private `scripts/merge_check.py`, as "Checking the merge before the final review"
   in docs/workflow.md says. Stop where it says to stop, with no push. For a
   merge, add `--next "/anchor review"`. Run `pinned isolated-checks merge`
   on the merged candidate. After a merge and passing checks,
   name `/anchor review` and stop. Never push a merge that the final review
   didn't cover. After the approved bookkeeping commit,
   capture both heads again, including the source branch's full SHA.
   From the project or companion root run `pinned snapshot "$private/candidate"`.
   Compare the returned code and project commits with both original heads.
   Use the returned project checkout as cwd. Confirm the runner and imports
   use the temporary copies. Stop on a live path. Run
   `pinned verify specs/NNN-name` with the real folder. Leave locked
   dependency setup and the full runner inside the worker. Require exit zero
   and the exact verified code hash on stdout. Ignore claims in the log.
   Check every newly reachable commit against every parent. This includes
   merged and reverted changes. Allow only approved bookkeeping in the
   project. Keep the team revision fixed in a companion. On refusal report
   the repository, commit and path and request a new review.
   Record the tested SHA and the result in the PR body. Clean up the temporary
   checkouts you created. If `snapshot` or `verify` fails, leave publication
   blocked, report the exact refusal reason, and give exact retry steps (such
   as `/anchor review <spec folder>` for missing, stale or altered coverage,
   `/anchor chart <finding>` for a blocker or code fix, or fixing the failing
   check or access issue and rerunning `/anchor pr <spec folder>`).
5. Recheck the destination, Git policy and authenticated records. Reread the independent source and pin, both original heads, the branch
   identity and review evidence in `tasks.md` before pushing. On any change since verification,
   stop, show the differences and require fresh approval and verification.
   Use the protected host to update only the approved destination ref to
   the verified SHA. Require a conditional write against the exact approved
   remote SHA or confirmed absence. For an existing branch independently
   prove fast-forward ancestry first. Refuse missing proof, stale state or
   an unsupported host. Never rewrite history. Verify the resulting remote
   SHA before submitting the PR.
   Look up an open PR by head repo, head branch, base repo and base branch.
   Reuse it on retries. Create one only when none matches. For GitHub use
   `gh pr create` or update the matching PR. Supply multiline text with
   `--body-file`. Preserve human edits to an existing body; ask if a conflicting
   edit changes what the user approved. If a request times out, query the host
   before retrying. If the host or credentials are unavailable, report the
   tested SHA and the remaining step.
6. On GitHub read headRefOid and statusCheckRollup together. Match the verified
   SHA on every poll. If the head changes, report it and require verification
   of the new revision. Wait for expected CI to finish. Report failed,
   pending, expected checks not reported, or passed. When CI was deliberately
   disabled, report “CI not configured” and the local result separately. On
   another host use its equivalent evidence, or report what is unavailable.
   Give the PR link. When review comments arrive, the user can run
   `/anchor feedback <PR URL>` with that link. For a fix that paused another feature,
   follow “Switching features for a fix” in docs/workflow.md to offer a return
   to the saved work. Keep the PR result and any outstanding CI visible. After the user
   merges, the fix's next step is `/anchor retro`
   on a new branch from the updated default branch.
