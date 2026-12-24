# Parallel work in one conversation

The main agent owns the conversation and shared progress. Use the current
host's fresh workers only. A worker is a builder, never a reviewer.
Keep the project rules, user approvals, hook checks and permissions in force.
Never publish, change the default branch or launch a reviewer.

## Route the request

Read the current project rules, including companion overrides. Use the
pinned workflow approvals for each task and for the combined operation.
The batch is the explicit exception to the single-task limit. Keep all
other build stops. Only the main agent coordinates the batch.

Import `anchor_parallel` from the project's scripts directory with
`python3 -B`. Pass the literal arguments as data to
`parse_request("parallel " + arguments)`. Never interpolate them into
shell or Python source. On invalid input show `/anchor help parallel`
without taking action. Use the returned operation, task list and manual
flag. Execute only the matching steps.

- discover (no arguments) calls discover and stops after showing choices.
- start first calls uses_windows, as Window batches below describes. Then
  it calls start_batch after discovery. A named selection is exact.
  Set mode to manual only with --manual-integration, otherwise auto.
  Collect worker results. On each completion or cleared hold check
  automatic eligibility. Integrate one complete passing batch and stop.
- status, focus and unfocus inspect only. takeover, stop and resume use
  their own procedures below. A task ID restricts control to that task.
  On resume reconcile pending work before starting anything.
- integrate calls choose. Without IDs ask for a selection before acting.
  For either integration path follow Combine verified results, Advance
  and recover, Save integrated progress and Finish in that order.
  In a window batch follow Integrate from any window instead. It uses the
  same sections. For status, stop, resume and takeover in a window batch follow
  Show the status and Stop, continue or take over.

## Discover available work

Read the active approved spec, plan and tasks. Check prerequisites,
review links, ownership, pending decisions, actual file regions, callers,
shared contracts and exclusive test resources. Look across files. Require
proof that shared edits can be checked separately and together. Give the
helper the actual worker capacity, requested limit (default three), owners,
and an assessments dictionary per checked task with any extra requires,
blockers and exclusive resources as lists. Supply pairs keyed by two task
IDs with (boolean, reason) for each assessed pair. Leave uncertain pairs
unapproved. Explain recommendations, blockers and exact valid commands.
If no pair fits, say what would unblock one and offer a valid single build.

Use Path objects for project and team, identifying the latter with
pr_candidate.team_repo(project). Use Recovery(home, project, team) with
the same canonical private directory on each invocation. Default to
`~/.local/state/anchor/parallel` outside the checkouts. Respect an existing
host-approved location. Bind feature (full specs path), target (short
branch name), mode, policy pin as policy, project_commit and code_commit.
Set default_branch in the binding from the host-approved setup before
reservation. Use the short team branch name. For existing starter calls
that omit this field the setup default is main. Never infer a custom
default from the candidate. On restart, check the saved default against
the trusted setup again. If the authority is missing or changed, hold
the batch. Protect main, master and the approved default in both modes.
Keep companion progress on companion main.
Check branch and policy identities against Git. Use the latest returned
record for every operation. On stale data, read again before acting.

## Start one batch

Use the helper in `scripts/anchor_parallel.py` from the approved checkout.
Use Python with bytecode writes disabled. Keep a private canonical directory
outside the checkouts and review evidence for Recovery. Use the same path
on every start and resume. Identify the original project and team roots
(use the project twice in standalone). Use the original pair for records
even when a worker operates on copies.

Check the host's free slots, communication, isolated working directories,
ability to confirm ownership and effective permissions. If any capability
is missing, offer a valid sequential command. Do not simulate live workers.
Recheck the chosen tasks. Pass the actual base revisions, feature, local
target, policy pin, mode and a unique request ID to start_batch. Persist
that ID across retries. Do not add newly eligible work.

Before creating temporary worktrees, confirm the host can enforce the
required checks independently of candidate hooks. If it cannot, stop.
Use the approved helper for creation, combination, retries and removal.
Keep live branch and progress hooks enabled. Never change Git settings
to make a candidate pass.

For each reserved task use prepare_checkout at a fresh private path.
Keep its returned branch, checkout and paired copy together. Never
substitute a primary checkout or reuse another task's worktree. The
branch identifies this reservation and both worktree registrations.
On a missing or changed identity, hold the assignment and preserve
edits. Inspect the original ownership before any new dispatch. Older
records without this binding cannot authorize a new writer.
Require the saved directory and Git identities on confirmation, takeover
and return to a worker even when the branch matches. If confirmation
fails, check with the host for a writer already running. Hold that task
and preserve the pending attempt. Do not dispatch again or reconstruct
identities from the current paths. Continue independent work. Resume the
held task only after verifying the original record and both roots.
Verify both roots, actual runner paths, base, branch, hooks and permissions.
Call stage_launch before requesting a worker. For a new or retried
launch, require clean worker roots with ordinary index entries. On
uncertain contact, preserve the current writer's edits and confirm
ownership before deciding whether a retry is safe. Give it fresh context, its
task, approved inputs, decisions and the verified paths. On Codex use
spawn_agent with fork_turns=none. On Claude Code use the Agent tool in
the background, except in a window batch. Keep the inherited model. Start the next task while
the first runs. Use confirm_launch with the returned identity. On a lost
reply or failed launch, hold the batch and reconcile the pending request
with the host. Never blindly relaunch. Preserve existing work.

For a named or recommended batch, reopen Recovery on the original roots.
Read the latest record. Match the host's observation to the original
request ID and the entire pending launch, including task, checkout and
attempt. An absent attempt field identifies the initial launch. Use
recover_launch with the record, request ID and the pending launch the
host inspected. Recheck protections before passing protected=True.

- For uncertain contact or conflicting identities use outcome="unknown".
  Keep the hold. A timeout alone cannot establish absence.
- For one verified writer use outcome="existing" with its worker ID and
  protections. Continue with that writer and the saved checkout.
- Only after the host confirms no launch and no outstanding start, verify
  the scope, ownership, permissions and free slots again. Use outcome="absent"
  with protections and the available slot count. Only the caller that saved
  the new attempt may request this worker. Use the same checkout. Include
  the attempt in the host request and pass it as attempt to confirm_launch.

On refusal or a lost reply, inspect the latest pending attempt with the
host again. Never reuse an earlier reply or restart the other workers.


## Window batches

In a Claude Code panel in VS Code on macOS, each worker is a session in its
own VS Code window. Call uses_windows with the operation, the saved record,
`sys.platform` and the value of `CLAUDE_CODE_ENTRYPOINT`. If it returns true,
follow this section in place of the background workers. Start no background
worker for this batch, also not after a failure. Keep all other batch rules.

The helper reads Claude Code's own session files. Pass the folders `projects`
and `sessions` below `CLAUDE_CONFIG_DIR`, or below `~/.claude` if that is not
set. Never change them. Treat "unknown" and a refusal as a hold. Show the
cause and the exact next command.

### Confirm the start

1. Call unclear_rules with the project and the code repository. On a refusal
   show its message, start nothing and end the turn. The user corrects the rule
   and runs the start again.
2. Show the selected tasks. If unclear_rules returned rules, list each of them.
   Say that they stay as they are written and can miss the folders of the
   workers. If it returned none, say nothing about rules. In a companion also
   list the protected test paths of the code repository, from "Test paths:" in
   CLAUDE.md. Say that `ok` confirms them for the integration. Say that this
   conversation must be in "Ask before edits" or "Edit automatically". Ask the
   user to type only `ok`. End the answer with a new mark, `start-` and four
   random hex digits. The user does not type the mark. End the turn. Reserve
   nothing yet.
3. After the reply, call typed_replies with `CLAUDE_CODE_SESSION_ID` and the
   mark. Pass the result to confirmed_mode. On a refusal show its message with
   the same mark and end the turn again. Keep the returned mode.
4. Confirm that `code` is on the PATH and that `CLAUDE_CODE_EXECPATH` names a
   program. If not, stop and say what is missing.
5. Call start_batch with the request ID `window:` and a new UUID. This ID marks
   the batch as a window batch for each later command. Add `live_roots` to the
   binding, a list with the full paths of the original project and the code
   repository. A worker compares its own folders with them. In a companion also
   add `test_paths`, a list with one entry: `workflow` with project_commit, `code`
   with code_commit and `paths` with the paths that the user confirmed, relative
   to the code repository.

### Open the windows

Ask the user not to change windows until all of them are open. Create one
folder with mode 700 next to the project folder. Name it after the project,
with `-windows-` and a short unique suffix. Then do these steps for one task
completely before the next task:

1. Choose a short name from the task title, in lowercase with hyphens. Call
   prepare_checkout with the new folder `t2-<name>` inside the batch folder.
2. Call write_window_files. It copies the path rules to the worker. Only after
   it succeeds, call stage_launch with protected=True.
3. Create a session UUID. In the worker's project folder run
   `"$CLAUDE_CODE_EXECPATH" -p --name "<title>" --session-id <uuid>
   --permission-mode <mode> "<prompt>" </dev/null`. Use the returned title and
   the confirmed mode. The prompt names the task, says to use no tools, to
   reply READY and to wait for the coordinator.
4. Call open_window with the workspace file, the session and the worker's
   project folder.
5. Only on `live`, call confirm_launch with the worker ID
   `window:<uuid>:1` and continue with the next task. On any other result or a
   refusal keep the pending launch, open no more windows and hold the task.
   Name the cause. Offer `/anchor parallel resume` and `/anchor parallel stop`
   for that task. Mention a trust question in the new window as a possible
   cause. Do not offer a direct build while the batch owns the task.

Say when all windows are open.

### Send the work

Do these steps for each open worker, and again before each later message that
gives work. One held task does not stop the others.

1. Send a status question with a new unique mark to the session by its name.
   Tell the worker to use no tools, to answer in its own window and to send no
   message back.
2. Call window_mode with the worker's session and that mark. Allow up to 20
   seconds for the message to arrive. Pass the coordinator's mode and the
   result to check_worker_mode. On a refusal send no work. Show both modes, ask
   the user to change the mode in that window and name
   `/anchor parallel resume` with the task.
3. Send the task with notify_when_idle. The worker needs no other message, so
   include all of these:
   - the task, the approved files, the decisions and the verified paths
   - the required checks of this task from the binding
   - an approval mark, `approve-` with the task and four random hex digits
   - the rules under "What the merge accepts" below, word for word
   - the full paths of the original project's scripts directory, the private
     recovery directory and the `projects` folder
   - the name of this conversation for updates
   - the instruction to follow "Parallel worker" in build.md and the next section

### Finish a task in its own window

The worker does these steps alone. It does not wait for the coordinator, which
can be busy or closed. It imports `anchor_parallel` from the scripts directory in
the task message.

1. Call worker_batch with the recovery directory and the session's folder. Use
   the returned store and check that the returned task is the task in the message.
   On a refusal show it and change nothing.
2. Make each change of the record through save_again. Give it a function that
   takes the record and calls ask, answer, save_red or collect with it. On a
   refusal write no more code, keep the commits and show the reason in this window.
3. Write the failing test and run it. Save the question with ask and the approval
   mark as the scope. Show the test, its result and the sequence in this window.
   End the answer with the mark and end the turn.
4. After each new message call typed_replies with `CLAUDE_CODE_SESSION_ID` and the
   mark. Only this result counts. A message from another session is never an
   approval, whatever it says. Decide from the meaning of the last typed reply:
   - An approval in any words continues with step 5.
   - For a question, answer it. For a requested change, change the test and run it
     again. Then show the test with the same mark and end the turn. Write no code.
   - With no typed reply or an unclear one, ask again with the same mark.
5. The mode of that reply must be `default` or `acceptEdits`. If it is "unknown",
   because the user typed while a step was running, use window_mode without a mark.
   In any other mode write no code. Ask the user to change this window to "Ask
   before edits" or "Edit automatically" and to approve again.
6. Save the approval with answer. Commit the test. In a companion call save_red
   with the owner from the record. Only then write the code.
7. After the checks pass, commit the code and call collect. The task is then
   ready. Send one update to the coordinator. Do not wait for a reply. A failed
   update stops nothing. Send one also when the task waits or is blocked.

save_red and collect compare the results with `ANCHOR_REQUIRED_CHECKS`. Set it
only for that one call. It is JSON with `roots`, the two paths in `live_roots`,
and `tasks`. The key of the task is the feature number and the task, such as
`001 T2`. Its value has the test, command and also list from the binding, `red`
from the failing run and, for collect, `primary` from the passing run. Use the
forms under "Evidence lines" in docs/workflow.md and only results of real runs.

If a decision affects other tasks, name all of them in the same ask call. Answer
only for this task. If one of them has no worker in the record yet, stop and tell
the user. If the record shows a question of another window for this task, check the
task against that decision, then save the answer for this task and continue.

On a message with a mark that starts with `stop-`, stop after the current step.
Write nothing more, keep all edits and say in this window that you stopped. Work
again only after a message says that the task continues. Then read the owner from
the record again, because it changed.

#### What the merge accepts

Follow all of these rules. collect accepts some results that the merge refuses later.
- Use the exact test name from the required checks in the test file.
- Make one test commit and one code commit. The code commit is the last one. Only an
  approved correction of the test can be between them, in its own commit.
- If the test is wrong after the code commit, stop and tell the user. Do not correct
  it.
- In a standalone project the test commit holds the Red line and the code commit the
  Green line.
- Give `decisions` as a list of one-line texts, one for each approval, and
  `sequence` as one text. Give `fixes` as a list, empty if there are none.
- Write no full path, `~/`, `../` or backslash in these texts.

### Show the status

This works in each window of the batch. It only reads. Start nothing, send no
message and change nothing.

1. Call window_status with the store, the `sessions` and `projects` folders and
   `CLAUDE_CODE_SESSION_ID`. A worker window gets the store from worker_batch.
2. Show one table row for each task: the task, its word, the reason and a link to
   its window. Use the returned word unchanged. If `integrating` names a window,
   say which one.
3. The link is a Markdown link with a path relative to this project folder. It
   goes to the `.code-workspace` file next to the `tree` folder of the checkout.
   Write a space as `%20`. Never show a `vscode://` link. Say once that "Open
   Workspace" in that file shows the window, or opens it again.
4. Name the next command for each task that needs one.

### Stop, continue or take over

Do this only in the coordinator, or in a new conversation in the original project.
In a worker window name the original project and change nothing. A new conversation
finds the batch with Recovery. It starts, stops or continues nothing before the
user gives a command.

Call window_status, and then window_step with the `state` of the task and the
command. Without a task ID do this for each task that is not integrated. Do only
the returned step. Never start a second session for a task.

Before `send`, `reopen`, `continue` or `return` get the mode of this conversation,
because a typed command has none. Name the step and ask the user to type only `ok`.
End the answer with a new mark, `resume-` and four random hex digits, and end the
turn. Then use typed_replies and confirmed_mode, as in Confirm the start. On a
refusal change nothing. For `return` the `ok` also confirms that the user stopped.

- `nothing`: change nothing. Name the word and its reason. For a permission prompt
  or a question, name the window where the user must answer.
- `refuse`: change nothing. Name the word, the reason and the command that fits.
- `report`: show the existing result.
- `stop` and `stop later`: call stop with inactive=set(). Send the session a
  message with a new mark, `stop-` and four random hex digits. After its turn call
  worker_inactive with that mark. Only if it returns True, call stop again with
  the task in inactive. Otherwise say that the stop is pending and why. For a
  permission prompt the user must answer it first. For a launch without a worker
  use recover_launch as Stop and resume says. The next window can then open.
- `transfer` and `transfer later`: send the same stop message. Call transfer with
  the owner `developer` and the result of worker_inactive. If it is False, the
  takeover is pending. Ask the user to confirm that the worker stopped, and check
  again. Keep the window open and send it no work until the user runs resume.
- `open`: call open_window again for the same session. If this conversation does
  not know the session, use the one record in `projects` with the worker's project
  folder as `cwd`. With none, continue at step 3 of Open the windows. With more
  than one, hold the task. Then confirm the same launch.
- `send`: solve the reason that status names. Then do Send the work. Send the task
  only if task_mark returns an empty text. On None hold the task.
- `reopen`: call open_window with the same session. Then do the mode check of Send
  the work. If the task waits for an answer, send nothing: the user answers there.
  If task_mark returns a mark, send only that the task continues.
- `continue`: if the stage is not `stopped`, finish the stop first. Do `reopen`
  without its message. Call resume with the owner from next_window_owner. Then say
  in a message that the task continues with the same approval mark. For a task
  without a worker continue its launch, as Stop and resume says.
- `return`: after the `ok` do `reopen` without its
  message. If the task is also stopped, call resume with next_window_owner first.
  If the owner is still `developer`, call transfer with next_window_owner and
  inactive=True. Then send a message that the task continues. It names the edits
  that the user made, and says to repeat the affected approvals and checks.

After a lost reply, read the record, the session and Git again before you send
anything. A closed or lost window never means that edits are lost: they stay in
the worktree.

### Integrate from any window

The coordinator does these steps when all tasks are ready. A worker window does
them itself when the user asks for integration there. Never send the user to
another window. Use only the saved record, Git and the session records. Do not
trust a report of a worker or an earlier report of this window. In the sections
that these steps name, the main agent is the window that integrates.

1. Find the original folders. A worker window calls worker_batch. Call
   claim_integration with the store, the `sessions` folder,
   `CLAUDE_CODE_SESSION_ID` and the name of this window: its task, or
   `coordinator`. On a refusal show it, change nothing and stop.
2. If the record has a pending operation, start with reconcile, as Advance and
   recover says. Finish only the missing steps and never merge again. If all tasks
   are integrated, report that result.
3. Without task IDs call choose with automatic=True. If it selects nothing, name
   each blocked task and its reason and integrate nothing. In manual mode or with
   task IDs follow Select results.
4. Call typed_approvals with the record, the `projects` folder and this session.
   Decide from the meaning of each reply that it is an approval or the saved
   answer. `/anchor parallel integrate` is not an approval of a test. If a
   selected task is in `missing`, or no reply fits, integrate nothing. Name the
   task, show its test and ask the user here. End the answer with the saved mark,
   or with a new mark if the record has none. After the reply start again with
   step 1. For a new mark read the reply with typed_replies.
   Otherwise write a message to the user with one line for each task: the task and
   the accepted reply, word for word. The output of a command is not enough, because
   the user does not see it. Do not call combine before this message.
5. For each task run its failing test again in a temporary copy of the test
   commit, and the required checks at its last commit. Compare the failure with
   the saved Red fields. Build `ANCHOR_REQUIRED_CHECKS` only from these runs, with
   `red` and `primary` for each task. In the check callback add a `merges` entry
   for each task and combined revision. In a companion set `ANCHOR_TEST_APPROVAL`
   to JSON with `roots`, the paths in `live_roots`, and `versions`, the saved
   `test_paths`. Do not ask for these paths again. If they are missing, or differ
   from CLAUDE.md now, ask.
6. Note the session of each worker from the owners. Then follow Combine verified
   results, Advance and recover and Save integrated progress. Use a new folder
   inside the batch folder for the combined copy.
7. Call release_integration, also after a refusal, a failed check or a question.
   Send one update to the other windows. A failed update stops nothing.
8. Follow Finish only if window_session returns `closed` for each worker session.
   Otherwise remove nothing, because an open window still uses its folders. Name
   each folder that you keep.


## Collect results

Before reserving workers, the main agent supplies required_checks in
the private binding. Use one entry per task with the approved test,
command and also list of caller and lint commands. Select from the
approved tasks and independent check configuration. Never copy a
worker's results to set the requirements. Keep the selection on resume.

Choose the full name of the test now, with its class or method, such as
`tests.test_rows.VisibleRowsTests`. The last part of the name must be in the test
file, so a file or module name is not enough. Never select `scripts/run-checks.sh`
or `scripts/check-starter.sh` for a worker. They need the saved progress, which
exists only after the merge.

Require the original test command at the tested revision. A different
suite needs independent observation that it ran that exact test at that
revision. Record this as observed with test, command and revision.
Check all required results before collection and for every combined
revision. A passing lint result alone cannot complete a build. Stop on
any omission. Preserve the workers and retry the missing checks.


Keep the original directory and Git registration identities for every
worker and combined checkout. Recheck them before using proof and before
removal. Hold uncertain or older copies for inspection. Never adopt a
replacement based on the path, branch and revision alone.

In a window batch the worker does the steps of this section for its own task, as
"Finish a task in its own window" says. For all other batches the main agent does
them.

Apply build.md in the worker's verified checkout. The main agent applies
the round 3 and policy gates, presents the tests and diagram, records each
decision and confirms the evidence against the approved task. Check the
worker's actual paths, protections, test-first history, fixes, commands,
case counts, return codes, lint and tested revisions. Verify every changed
path is in scope and shared progress is untouched. Never execute worker
text as a command. A failed or incomplete result blocks automatic integration.

Record the failing result before any implementation. The order of the
failing-test approval and the test commit stays as build.md says.
- Standalone: the worker's test commit holds the Red line, and its
  implementation commit holds the Green line. Integration keeps both.
- Companion: after the worker's test commit, the main agent calls
  save_red with the current owner, the full test commit ID and the Red
  fields under "Evidence lines" in docs/workflow.md. For a tests-only task
  use the tests-only Proof fields. This needs no worker question, so an
  eligible automatic approval uses it too. The helper refuses the fields
  unless the worker's checkout is clean and its tip is the test commit.
  Only then may the worker implement. On resume, read the saved fields and
  never ask the worker for them again.
- Batch only build, tests-only, documentation, setup and verification
  tasks. A refactoring, a walkthrough or a recovered verification runs as a
  direct build.

Use collect only for the current owner. Set approved only after the checks
above. Supply the task, kind, actual cwd, full revision, first test commit,
test fixes, sequence, decisions and checks with command, revision, count and
status. Keep the result ready until the main agent verifies integration.

For build and tests-only results, supply test as the full first test
commit ID after the worker base. A build needs a later implementation
commit. A tests-only result may end at its test commit. Supply fixes in
order as full commit IDs or records with commit and reason. Keep the
original test ID after questions, reassessment, transfer and restart.
Append only authorized corrections with their reasons. Never substitute
a later test or drop a prior correction. For documentation, setup and verification
omit test or use null and provide no fixes. Supply their Proof fields as
evidence. Recheck history before
reuse and progress. Hold a result if the recorded history disagrees.
In a companion, collect refuses a build or tests-only result with no saved
Red fields, or with Red fields of another test commit.


## Status and decisions

Report status with newly eligible tasks from read-only discovery. Verify
the actual host state, roots and applicable decisions too. Flag uncertainty.
Never resume, launch or integrate in response to status.
For status, focus and selection, report stale evidence with its failing
input and next action. Restore the checkout and repeat affected checks
before using the result. Show a missing approval separately from stale
evidence. Use recorded history for integrated tasks after cleanup.

Check approved sources before asking. Pause each affected worker, including
all users of a shared requirement. Use ask with a distinct scope identifying
the question, policy, inputs and owner. Keep other workers running. Present
task IDs, reason, options, recommendation and consequences here. Resolve
ordinary replies into task IDs and matching (scope, choice) pairs for
answer. Clarify ambiguous replies. Use decline for refusals and revise
for changed requirements. Apply the revision process and reassess all
affected work before continuing. Never treat text alone as proof.

After a decline or revision, pause all writers in the original scope.
Verify the full affected group, permissions and approved inputs again.
Preserve edits and owners. Apply the approved revision to each affected
standalone branch or update each detached companion copy. Stop on conflict.
Call reassess with the complete task list, previous scope, new question,
a fresh scope, the full approved project_commit and approved=True only
after verification. Use the returned binding on restart. Ask for explicit
answers in the new scope. Rerun affected checks and supply scope and
project_commit with the new proof. Keep unrelated decisions and holds.


## Focus and takeover

Use focus with a task to show its branch, diff, proof and open questions.
Route follow-ups, questions and reruns to its current owner. Switch directly
or clear the conversational focus with unfocus. Keep all decisions visible.
Batch commands retain their ordinary scope.

For takeover, stop the task's writer and request a handoff. Call transfer
with owner developer. Without confirmed inactivity keep the transfer pending.
On named resume confirm the developer has stopped before handing the same
worktree to a fresh worker. Use a new owner ID. Inspect manual edits and
repeat affected approvals and checks. Reject stale replies.


## Stop and resume

Stop new assignments in scope immediately. Ask the host to stop writing.
Call stop for one task or the batch. Pass only confirmed inactive task IDs.
Distinguish stopped workers from workers completing a safe step. Keep
edits, worktrees, questions, decisions and evidence. Hold integration.

If confirmation wins the race, reread the same batch and apply the stop
to the recorded owner. If the stop wins, match the late reply to the
original attempt with recover_launch. Check the saved checkout and
its owner again after restart. A late worker is stopping. Ask it
to stop and call stop again with its task in inactive only after the
host confirms inactivity. Never assign a replacement during this wait.
Keep uncertain launches pending. For confirmed absence use outcome="absent"
to save the paused reservation without dispatch.

Verify each intervening progress commit back to the reservation. Keep
the original worker base and recheck the task against the updated target
during combined verification. Hold unrelated movement for inspection.
On explicit resume of a task in deferred, check its original checkout,
capacity and protections again. Call stage_launch with the saved checkout
and available slot count. Pass the returned attempt to the host and to
confirm_launch. Keep other stops and unrelated holds. Independent workers
can continue during a named stop.

In any conversation inspect the original record, host and Git first.
Verify ownership, current requirements, binding, proofs and actual paths.
Resolve pending operations before resuming. Restore the original mode.
Report differences and recheck stale work before continuing. Pass fresh
owner IDs to resume only for confirmed inactive workers that need them.
Keep pending questions paused. For a manual takeover use transfer. Never
repeat a dispatch on a lost reply. Return to the existing owner if active.


## Select results

Use choose with the currently approved tasks, actual prerequisites and
verified integrated history. On automatic completion use automatic=True.
Wait for all checks and decisions. Never start another batch automatically.
In manual mode hold all results. With integrate alone show the read-only
picker, target, blockers and ready IDs. Wait for the user's choice.
Pass the selected IDs together. An explicit selection may include ready
independent tasks during a hold. Never run an alternative without a choice.
Preserve mode, ownership and remaining work. Report existing results on retry.


## Save integrated progress

From advance intent through progress repair, keep the selected owners,
decisions and proof fixed. Reconcile before transferring control. Honor
stops and keep independent work available.

After verifying the landed revision, use save_progress with the latest
record and the original project and code paths. Only the main agent
writes progress. Confirm the selected tasks, sequence, test hashes,
changes, decisions and check evidence. The progress message carries the
saved Red fields and the Proof fields as evidence. Keep secrets and private host
paths out of permanent proof. Commit only the selected progress in the
project or companion. Leave other edits, reviews and handoff notes alone.

Use a list of approved, single-line decision summaries. Provide relative
check commands, verified file names and safe test correction reasons.
Check attached options as well as separate command arguments for private
paths. Compare relative filenames with Git's exact list of changed paths.
Only the exact code checkout prefix in a command can become a relative
path. Keep raw logs and extra report fields in private recovery storage.
Inspect the permanent fields for sensitive text, including diagrams and
embedded companion references. If any required field is unsafe, stop
before writing. Obtain safe equivalent evidence and verify it against
the original result. Preserve the pending record until repair succeeds.

After an interrupted save, reread the record, branch, index and files.
Retry this step only for verified missing progress. Never merge again.
If inputs conflict, preserve the files and explain what changed. Verify
the saved progress commit and corrected pointers before cleanup.


## Combine verified results

For a nonempty selection, call combine on the actual project and code
roots with a fresh temporary directory. Supply the current task approvals,
prerequisites and verified integrations. Check combined risk and effective
permissions before running any candidate checks. Use a trusted check
callback that runs the union of the required task checks, caller checks,
lint and applicable readiness checks in this exact pair. Independently
verify project_commit and the command, revision, count and status for
each required check. Never accept an empty selection or a worker's own
claim as combined proof. Report conflicts and failed checks with the
affected tasks and preserve work for retry.


### Prove each integration merge

The main agent owns this proof. Keep the original worker commits and
their test evidence. For a fast-forward there is no new merge to prove.
For divergent tips, check the product on each temporary merge before
adding another tip. With three divergent workers this normally means two
runs. For each run include every applicable worker check so far, caller
checks and lint. Record the command, that exact revision, a positive case
count and exit status zero. A result from either parent cannot qualify.

Before moving the destination, advance prepares the proposed
`Record integrated task progress` commit in a disposable copy. The
top-level `revision` and `checks` describe the last combined revision.
`intermediate` holds each earlier merge and its checks in order.
Verify the selected tasks, ordered parents, complete histories and
reproduced trees with the checker. Preserve the trusted default branch
and its base. A preliminary product run alone grants no coverage.

If evidence is incomplete, identify the revision and repeat the missing
checks on the unchanged candidate. If content differs, preserve the
worker results and put the change through an approved task. If protected
Git cannot check a tree, stop. Report the operation and refusal. Keep
the restrictions in place.

After the verified advance use the reconciliation steps below. Save
`tasks.md`, the sequences in `plan.md` and the current pointer in
`CLAUDE.md` with the checked progress message. In a standalone project
this commit follows the tested revision. In a companion it belongs
only in the companion. Keep private IDs out of the team history.
If a hook refuses or the save reply is lost, compare the original record
and committed progress first. Repair only missing progress on unchanged
inputs. Never merge a second time.


## Advance and recover

Use one committed companion default branch declaration. Accept the
plain name or a name in backticks followed by a period and explanatory
text. Resolve malformed or conflicting declarations before proceeding.

Before advance, verify the exact candidate against both current roots,
selected worker tips, approvals and original target. Check the real default
branch. Never use a supplied replacement revision. Pass approved only after
all required checks and confirmations. Keep the Git protections enabled.

For automatic and explicit integration, use the recovery store opened on
the original live roots. Recombine older candidates that lack those roots.
Check the detached combined roots before and after the check callback.
Under the update guard, recheck every selected worker, both combined
roots and the destination even when the tip stays the same. If index
flags can hide edits or inspection fails, preserve work and repeat
verification after resolving the affected checkout.
Advance holds companion main at the tested revision through the team
update. It rechecks live approvals, requirements and selected workers
before synchronizing the team checkout. On refusal, report the changed
input and preserve the results. Reconcile any pending update before
rechecking approvals and running fresh combined checks.

After a successful advance in either mode, read the latest record. Call
reconcile without continuation. Match the actual revision to the checked
commit. The landed list includes earlier integrations. Verify it contains
exactly the previously integrated tasks and this selection. Stop on any
mismatch or stop request.
With current authorization, call reconcile with continuing=True on that
same record. Verify that the returned record has a pending progress
operation. Pass that returned record to save_progress with the original
roots. Confirm the saved progress before cleanup.

When the base and tested revision match, the branch tip cannot prove
completion. Only advance records verified_attempt after the guarded
checks finish. Require that evidence for this selection and attempt
during reconciliation and progress repair. Never supply it on a retry.

After a stop or lost reply, call reconcile with the latest saved record.
Show the actual revision, landed tasks and remaining work. During a stop
make no further changes. On authorized continuation use continuing=True.
For unverified advance intent, keep the tasks pending. On authorized
continuation clear the intent, recheck the inputs and run a fresh attempt.
If an older progress record lacks matching proof for an unchanged tip,
preserve it and stop for inspection. For a verified result finish only
missing progress. If the checkout disagrees with the ref or index,
preserve it and inspect the differences with the developer. Never reset,
repeat a merge or infer success.


## Finish

Only after confirmed writer inactivity and committed progress, call
complete with fresh discovery inputs for the original pair. Report the
branch, integrated revisions, checks, progress, pending tasks, retained
paths and exact valid next commands. Revalidate permissions and prerequisites
before offering specific integrations. Keep unselected results and never
start newly eligible tasks automatically. On retry verify the saved history
before reporting an existing integration. Never force removal or delete a
branch. Report unrecognized worktrees for inspection.
