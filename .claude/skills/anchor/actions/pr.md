Feature: the arguments, or the current spec folder in CLAUDE.md. Open or update
one PR. The user merges it. For the setup PR, follow setup.md.

1. Resolve the code repo, feature branch, intended base branch, publishing
   remote and host. In a companion, publish only in the team's repo. Use its
   rules and template. Stop on a detached head or the default branch. Inspect
   the branch diff against the intended base and the status, including staged
   and untracked paths. Identify the feature changes in that diff. An
   uncommitted feature change requires a commit and a new final review.
   Leave unrelated local work out, including an uncommitted lesson. Ask when
   its relationship to the feature is unclear.
2. Read the latest dated line under Reviews in tasks.md. Require all tasks
   done and a clean final review of the committed work. Old lines remain
   history. Never infer a clean review from a passing test run. If the last
   review is missing or stale, name `/anchor review <spec folder>` and stop.
   If this host cannot start the reviewer, use a verified saved final line
   if available. If a new review is required, report the blocker and ask for
   that review on the current host. An unmet criterion must be fixed. For each
   other Important finding, use the saved details or original report to
   offer a fix or ask for the user's decision. If the finding is unclear,
   request the report or a new review. After the final entry and its details,
   record each explicitly accepted finding in report order as
   `- Accepted <code hash> round <round> I1: <finding and user's reason>`.
   Preserve matching decisions on retry. Never interpret approval to
   publish as acceptance of a finding.
3. Draft the PR from the actual changes. Include reading order, local test
   evidence, risk and rollback limits. In Testing, list each manual check
   from the plan's Test strategy. Give its observed result for this candidate,
   or mark it pending and say what remains to be checked. In a
   companion keep private paths, spec IDs and companion review history out of
   the team PR. Show the destination, base, source branch, body, and the exact
   bookkeeping diff to commit. Ask once for approval to commit that diff,
   verify the candidate, push and create or update this PR. Tool permissions
   still apply. If the user declines, stop.
4. Commit only the approved review entry with its findings, dispositions
   and Current work pointer, if needed. Isolate these from unrelated
   edits. If they cannot be safely separated, stop. In a companion commit
   bookkeeping in the companion only. Then check the merge with
   `scripts/merge_check.py`, as "Checking the merge before the final review"
   in docs/workflow.md says. Stop where it says to stop, with no push. For a
   merge, add `--next "/anchor review"`. After a merge and passing checks,
   name `/anchor review` and stop. Never push a merge that the final review
   didn't cover. Capture the source branch's full SHA.
   From the project or companion root run `python3 scripts/pr_candidate.py
   snapshot <new-directory>` in a temporary location outside both repos.
   Its JSON identifies the two checkouts and their full commits. Confirm the
   code hash matches the candidate. Use the returned project checkout as cwd.
   Install any required locked dependencies there according to the project's
   instructions and existing permissions. Check the runner uses only these
   temporary checkouts, including any absolute paths. Stop on a live path.
   Run `python3 scripts/pr_candidate.py verify specs/NNN-name` with the real
   folder. Require exit 0. It checks the review, runs scripts/run-checks.sh
   and prints the tested code SHA. Record it and the result in the PR body.
   Clean up the temporary checkouts. On failure, leave publication pending.
5. Recheck both original heads and the branch identity. If either input moved,
   return to verification and show any scope change. Push the verified SHA to
   the approved source branch with an explicit refspec and a normal push.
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
