# Parallel work in one conversation

The main agent owns the conversation and shared progress. Use the current
host's fresh workers only. A worker is a builder, never a reviewer.
Keep the project rules, user approvals, hook checks and permissions in force.
Never publish, change the default branch or launch a reviewer.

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

For each reserved task use prepare_checkout at a fresh private path.
Verify both roots, actual runner paths, base, branch, hooks and permissions.
Call stage_launch before requesting a worker. Give it fresh context, its
task, approved inputs, decisions and the verified paths. On Codex use
spawn_agent with fork_turns=none. On Claude Code use the Agent tool in
the background. Keep the inherited model. Start the next task while
the first runs. Use confirm_launch with the returned identity. On a lost
reply or failed launch, hold the batch and reconcile the pending request
with the host. Never blindly relaunch. Preserve existing work.
