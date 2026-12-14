Resolve the requested feature folder, or use "Spec:" in CLAUDE.md. For an
interim review, pass the folder to the spec-review skill as usual. Only this
outer action saves the review result.

Before starting or retrying a final review or save, reread the feature's
`tasks.md` and check current revisions and status in the project and, in a
companion, the team's repo. Include this check after a lost reply, restart or
duplicate request. If reading any file or Git revision fails, explain the
reason and exact retry steps, and stop.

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
Then check the merge with `scripts/merge_check.py`, as "Checking the merge
before the final review" in docs/workflow.md says. Stop where it says to stop:
no final review runs. After a merge, review the merged commit.
Follow "Final review readiness" in docs/workflow.md before dispatch. Stop
on a required blocker. If you commit new evidence, take a fresh snapshot.
For committed final work run `python3 scripts/pr_candidate.py snapshot
<new-directory>` outside both repos. Inspect the returned roots and hashes.
Use locked dependencies in the temporary checkouts when required. Check that
the runner and imports resolve to those copies. Stop if they use live inputs.
From the snapshot project run `python3 scripts/pr_candidate.py next-round
specs/NNN-name` for the selected feature. Pass the number to the reviewer.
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

On each host give the reviewer the project's `.claude/skills/spec-review/SKILL.md`
and ask it to follow that skill and return the whole report. Use the skill from
the snapshot project for final reviews. Pass the absolute snapshot project,
code root and spec folder, both hashes if applicable, and the instruction to
read and run checks only in those copies. For an interim review pass the live
project, code root and spec folder and request an interim review. Give the
reviewer no chat history, summary or opinion. Wait for the report.

If the host is unknown, the selected reviewer fails, or the report is missing,
report the reason and how to retry, and stop without trying another host or model.
Save no review on failure. Remove the temporary checkouts you created.

Show the whole report unchanged. Check the returned entry against its scope,
hashes, finding IDs, criteria and counts. Require the requested final round
for a final review. For a clean entry require all tasks covered, directly or
through linked earlier coverage, clean inputs, successful checks, unchanged
snapshot heads and no tracked changes or new unignored files after the checks.
Recheck both original heads. For a new final entry, also check its scope.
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
For an older `all tasks` entry with unmet criteria, require disjoint, known
criteria on the Important findings that together account for the exact
unmet count. Treat them as blockers. If a link drops a finding, the match
is ambiguous or the saved evidence cannot establish coverage,
stop without saving or reusing the report. Name the entry and finding.
Explain the gap and request a fresh full review with
`/anchor review <spec folder>`. On that retry, treat the broken chain
as invalid. Skip reuse and request full coverage.

If the final review report has `Scope question:` lines, ask the user each question before
you save. If the answers keep the agreed scope, save the entry. If an answer
changes the scope, save nothing. Name the next step, such as
`/anchor brief <folder>` to change the spec, then request a new review.

For an interim review, go directly to the save step with the verified task-range entry.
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
