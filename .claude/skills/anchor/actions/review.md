Start only when the user requests `/anchor review` or `/anchor spec-review`.
Both accept `[folder] [deep] [compact|standard|detailed]`. Separate the
optional folder from the trailing option words. When the first word is
an option, the folder is omitted. Resolve the folder from the argument
or "Spec:" in CLAUDE.md at the point permitted by the selected mode.
Only the resolved folder goes to `--feature` and the verification commands.

With `--hotfix` as the first word, follow “Hotfix review” below and nothing
else in this file, except the application selection that it names.

## Hotfix review
`/anchor review --hotfix [deep] [compact|standard|detailed]` reviews a branch
that has hotfixes and no feature folder. It saves no entry in a `tasks.md`, and
the controller's isolated checks do not run.

1. Use the code repo. In a companion that is the team's repo. Stop on the default
   branch, a detached head or uncommitted changes. Fetch the default branch.
2. List the commits that the fetched `origin/<default branch>` does not have. A
   local default branch can be old, so do not compare with it. Leave out a merge
   of the default branch. If the list is empty, say so and stop. If a commit has no
   `Hotfix: <reason>` line, name each such commit and stop. That work needs a
   feature: name `/anchor review <spec folder>` or `/anchor spec-feature <change>`.
3. Start a fresh reviewer for this application, as the list after “Use the
   application handling this request” says. Pass `hotfix`, the code root, the full
   hashes of the merge base and the head, the depth and the report size. Give no
   chat history, summary or opinion. If no reviewer can start, report
   **Verification incomplete** and stop.
4. Check that the head did not change. Show the whole report unchanged. Then name
   the next step: `/anchor pr --hotfix` in this session after **Review passed**, or
   a new request with `--hotfix` for each repair.

## Feature review
For every fresh reviewer, pass depth (standard by default, or `deep`) and
report size (the requested size, otherwise let the reviewer choose the
default) as separate instructions alongside the folder and the original
interim task range or required final scope. The word `standard` selects
size even after `deep`. Neither option changes coverage, mode, the entry
format or the controller reply. Keep the original report on a save retry.

If earlier proof is missing, use the full review fallback below when
it can restore coverage. If a required check cannot run, evidence is
unavailable or the returned review falls short of required coverage,
start with the heading **Verification incomplete**.
Give the actual reason, its impact and the exact command to retry after
restoring the prerequisite. Keep the command name, real folder, options
and any task range. Never claim a pass or save a clean final entry.

For an explicit interim review, resolve the folder now. Use the requested
task range and the application selection below. Return the interim report
and save its task-range entry. Skip final registration and publication checks.

For a final request run the installed `status` command in “Local final
reviews” in the trusted docs/workflow.md before candidate discovery.
Then prepare the task results as “Results of each task” below says.
For local mode run the installed `review` command there. Handle its events
using the local instructions below. Stop after the local result. For
authenticated mode retain the protected path below.

For a final review, use the independently installed controller to read the
registered policy before consulting the candidate. Stop on a missing
registration or control. Never switch modes after a failure.

## Results of each task
A final review needs new results for each task that is done. Without them the
protected check refuses the task. Do this before the `review` command or the
authenticated checks, for each done task with a Red line that is not yet on the
default branch.

1. In disposable copies, run the task's test again with the recorded command. Run
   it at the test commit, where it must fail, and at the implementation commit,
   where it must pass. Run each other required command at the implementation
   commit. Take test names, counts and results from these runs, never from the
   commit messages. If a result differs from its record, stop and show both.
2. Write one JSON object with `roots`, the registered project and code roots, and
   `tasks`, keyed as `001 T1`. Each task has `test`, `command`, `also`, `red`,
   `primary` and, for each command in `also`, one entry in `results`. “Matching
   checks” and “Evidence lines” in docs/workflow.md give the fields. Use full
   commit IDs. The `expected` and `failure` texts are the `Expected` field of the
   Red line, but only after the run showed that failure.
3. Save it in a private folder outside both repos. Set the environment variable
   `ANCHOR_REQUIRED_CHECKS` to its content for the `review` command only. Later
   use the same file for `/anchor pr`, while the commits are the same.

A walkthrough has no run here. For the other kinds of task supply the fields that
“Evidence lines” names for the kind.

## Local final review

After installed status selects local mode, resolve the folder. Use the
installed `anchor_local.local_review` with the registered roots, feature
and default branch. The application supplies the callbacks below.
Keep the controller running until it returns the saved result.

Before preflight, handle a local `recovery` event with the `recover`
callback, including when a header or decision ends mid-marker.
Show the file, complete diff, backup destination and revisions
as data. Ask before preserving this file privately and restoring committed
history for a fresh full review. Return true only for that explicit choice.
On refusal keep the file unchanged. Retry `/anchor review <spec folder>`
after interruption. Never reuse orphaned text or decisions as evidence.

The controller checks for an interrupted capture before choosing scope.
It resumes an intact response without dispatch. Damage requires a full
review even on the Accelerated path. Leave unattributed damage in place.
After dispatch, a `recovery` event with `sha256` and `size` identifies
the damaged record. Its key can differ from the fresh full entry's key
when the earlier response was focused. Keep the controller
running. Show the path, byte count, digest, revisions and private backup
location only to the developer. Ask before preserving those exact bytes
and replacing the damaged record with this verified response. Return true
only with consent. Ask separately even if the developer already approved
history recovery on these revisions. Never send this event to a reviewer
or worker.

If the installed command sends `merge`, follow “Local final reviews”
in the installed workflow. Obtain separate consent for the displayed
standalone Current work merge. On a merged result report the kept lines,
revision and checks. Stop before dispatch and show the next review command.

1. In `preflight`, use the private workflow and merge helper in the request.
   Follow the merge and readiness steps below using the installed Git
   session. After any merge or evidence commit start over at the new
   revisions. Run missing readiness checks and post-merge checks through
   `run_checks`. Return the requested heads only after both checks are
   satisfied. On failure stop and describe the retry.
2. In `dispatch`, start a fresh reviewer using the application selection
   below. Give it only the prepared reviewer skill, trusted workflow and
   diagrams, disposable roots, feature, scope, round, heads, checked
   revisions, depth and report size. Do not share the implementation
   conversation. Pass the controller's `verification` summary with the
   isolated results. Show the checks run and reused, their source commits
   and the reason. Reuse never narrows the requested review scope. Require the
   complete report with the labeled dated entry. Resolve any scope
   questions with the user before returning
   the exact response, entry and this request's run ID to the controller.
   Never construct a response yourself or substitute a different reviewer.

Show the returned response unchanged, mode, checked revisions, saved round
and location under Reviews. The controller captures the original and saves
the entry once. On a failed save retain the original and retry the same
command. On a conflict preserve history and inspect the difference. Never
treat local records as authenticated events. A clean review authorizes no
publication. Stop here for local mode.

## Authenticated final review

For authenticated final work, start with “Trusted final review and PR verification” in
the host's trusted docs/workflow.md. Require `pinned prepare` before
resolving the folder or reading candidate instructions. Continue only
from the prepared action. Use the protected invocation of `pinned` and the host Git policy for
every Git call, including status, merge, rollback and evidence commits.
Check the independent pin, policy, evidence source and worker on each
attempt. If any is unavailable, stop, explain how to restore it and
retry with `/anchor review <spec folder>`.

When reading Reviews, count `local full review` and `local focused review`
as final entries alongside older finals. Skip interim task ranges when
numbering final entries. Preserve the label, entry position, round, both
applicable revisions and finding ID when tracing a finding. A local
entry never supplies authenticated coverage. Require a fresh full review
before inheriting coverage in a different mode. A label alone proves
neither authorship nor approval.

Resolve the feature folder now. Only this outer action saves the result.

Before starting or retrying a final review or save, reread the feature's
`tasks.md` and check current revisions and status in the project and, in a
companion, the team's repo. Include this check after a lost reply, restart or
duplicate request. If reading any file or Git revision fails, explain the
reason and exact retry steps, and stop.

Before relying on previous final coverage, follow “Authenticated review
evidence” in the trusted workflow. Run `pinned sources specs/NNN-name`
on committed reports. Compare pending entries directly with host events.
Pass the verified base and scope limits to the reviewer. If a required
report lacks proof, preserve history and require a fresh full review.
After that review, start the chain there. If only a decision lacks proof,
renew just that open eligible decision. Never restart to repair a partial save.

For a final review, inspect the end of `Reviews` in `tasks.md` before running a new round:
- If `Reviews` ends with an unfinished final entry and you have the verified
  original report for those revisions, recheck its inputs and go straight to
  the save step to complete only that exact trailing prefix. If the exact
  report is unavailable, stop, show what is incomplete, and request the
  original report before completing the entry. Never start another round over
  a partial entry or just to finish saving.
- If `Reviews` already ends with a complete valid final entry (and any user
  decisions after it) that covers the current candidate revisions with no
  feature changes since those revisions, reuse that saved report instead of
  starting a duplicate round. Preserve earlier entries and user decisions,
  confirm the saved round and `<spec folder>/tasks.md` under `Reviews`, and
  name the next step.

For a new final review, commit feature inputs and earlier review history
before dispatch. If feature work is uncommitted, offer an interim review or stop
for the user to finish the work. Leave unrelated edits alone. If unsure, ask.
Then check the merge with the private `scripts/merge_check.py`, as "Checking the merge
before the final review" in docs/workflow.md says. Stop where it says to stop:
no final review runs. After a merge, review the merged commit.
Follow "Final review readiness" in docs/workflow.md before dispatch. Stop
on a required blocker. If you commit new evidence, take a fresh snapshot.
For these steps use `pinned isolated-checks merge` immediately after a
merge and `pinned isolated-checks readiness` for missing candidate checks.
Match both hashes. From the original project or companion root run
`pinned snapshot "$private/candidate"` with a new destination outside both
repos. Match both returned hashes with the original
heads. From the returned project root run `pinned next-round specs/NNN-name`
for the real folder. Pass that number to the reviewer. Leave dependency
setup and the full runner inside the worker. Stop on a live path.
If a check, snapshot or `next-round` command fails or the snapshot differs
from the checked inputs, explain the reason and how to retry, remove any
temporary checkouts you created, and stop.

Use the application handling this request to select the reviewer. An installed
CLI or the model name in the conversation does not identify the host.

- Claude Code: invoke the forked spec-review skill with the Skill tool.
- Codex: use spawn_agent with fork_turns=none and omit the model override so the reviewer inherits the caller's model.
- Antigravity: start a fresh reviewer with Google Gemini 4 Carbon, even when the caller uses another model.
  From the review project root, use `agy models` to find the exact Carbon model ID.
  Start `agy --model "$carbon_id" -p "$review_request"`. For a separate code
  root include `--add-dir "$code_root"`. Use a new conversation with the
  existing permissions. If Carbon is unavailable, report that failure.

For final reviews give the reviewer the prepared private
`.claude/skills/spec-review/SKILL.md`, trusted workflow and diagram rules.
Ask for the whole report. Pass the absolute snapshot project, code root,
spec folder, required scope, round, depth, size, both expected hashes
and the host invocation for `pinned isolated-checks review`. Read
candidate data only in those copies.
Keep publication credentials outside the worker. Require the worker's
exit status and both reported hashes. Refuse a missing or mismatched result.
For interim reviews use the project's skill, live project, code root
and spec folder. Request an interim review with the original task range,
depth and size. Give the reviewer no chat history, summary or opinion.
Wait for the report.

If the host is unknown, the selected reviewer fails, or the report is missing,
report **Verification incomplete** as above and
stop without trying another host or model.
Save no review on failure. Remove the temporary checkouts you created.

Show the whole report unchanged. Check the returned entry against its scope,
hashes, finding IDs, criteria and counts. Require the requested final round
for a final review. For a clean entry require all tasks covered, directly or
through linked earlier coverage, clean inputs, successful checks, unchanged
snapshot heads and no tracked changes or new unignored files after the checks.
Recheck the host pin, both original heads and review evidence before saving
or reusing a final report. Stop and show differences on any change.
For a new final entry, also check its scope.
Require `full review` for round 1 and when the committed spec header lacks
exactly one `Brief path: Accelerated` line. Accept `focused review` only on
that Accelerated path after an earlier final entry. Require one Scope line with
criteria, reason, proof and blockers. Each blocker ID must name an Important
finding of the entry. A focused entry needs one Previous line. It must name
the position, round and hashes of the previous final entry exactly, and its
own round must be one more. Each hash it names must be an ancestor of the
snapshot commit in its repo. If these checks fail, report the reason and
request another review.

Before saving or reusing a focused review, follow each link to the full base.
For each Important finding in the entry named by `Previous:`, require
exactly one outcome. Check its own eligible decision, one matching carry
with unchanged description, criteria and blocker status, or a line such as
`  - Resolved I1 [AC2]: T3 export test found the missing column`.
Resolution lines follow `Previous:` and precede new findings. Match each ID
and its criteria to that preceding entry. Require all affected criteria in
scope. Verify the proof source and result against the original problem.
Reject unknown IDs, duplicates, conflicting outcomes and empty proof.
General scope proof cannot close a finding. Keep resolutions out of the
counts and check blocker classes even in older entries.
An older `all tasks` entry with unmet criteria cannot be the base of a
focused review, because it does not record its blockers. If a link builds
on one, drops a finding, the match is ambiguous or the saved evidence
cannot establish coverage,
stop without saving or reusing the report. Name the entry and finding.
Explain the gap and request a fresh full review with
`/anchor review <spec folder>`. On that retry, treat the broken chain
as invalid. Skip reuse and request full coverage.

If the final review report has `Scope question:` lines, ask the user each question before
you save. If the answers keep the agreed scope, save the entry. If an answer
changes the scope, save nothing. Name the next step, such as
`/anchor brief <folder>` to change the spec, then request a new review.

For an interim review, go directly to the save step with the verified task-range entry.
For a final report, after scope confirmation, have the host capture the
authenticated reviewer result before editing the local record. If no event exists after interruption,
recover the original authenticated response or request a fresh review.
Never fill a partial entry without its verified original. Compare
the exact report and revisions. After interruption recover the same event,
finish only the missing save and stop with a diff on disagreement.
Before saving, reread `tasks.md` and recheck both original heads. Save the
exact dated line and all details, including any resolution lines, in one edit at the end of
`Reviews` in the original `tasks.md`. On retry of the same verified report,
keep a complete matching entry even if user decisions follow it. Complete only
an exact unfinished prefix at the end. If the entry conflicts or other review
history or revisions changed during the run, stop without editing and show the
difference. Never replace earlier entries or user decisions. If writing
`tasks.md` fails, explain the reason, keep the verified report in the reply,
and give exact retry steps to finish saving without running another round.
Confirm the saved round and `<spec folder>/tasks.md` under `Reviews` after
saving, completing or reusing the entry. Leave the result uncommitted. Remove
only the temporary checkouts you created.
