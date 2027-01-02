# What Claude can read and change

The rules are in `.claude/settings.json`, under `permissions`. They're in Git,
so everyone who works on the project gets the same rules.

## Kinds of rule

| To make Claude... | Add to the list | Rule |
|---|---|---|
| unable to read or change a path | `deny` | `Read(path)` |
| able to read a path but not change it | `deny` | `Edit(path)` |
| ask you before each change to a path | `ask` | `Edit(path)` |
| unable to run a command | `deny` | `Bash(command *)` |
| ask you before running a command | `ask` | `Bash(command *)` |

A `Read` deny also stops Claude's file tools from changing the path or creating
files there.

## What this template protects

Claude can't read or change:
- `.env` files, keys and certificates (such as `*.pem` and `id_rsa*`), and
  kubeconfig files, in any folder
- `secrets/`, which Git also ignores
- `ideas/`, which Git keeps: ideas for features you aren't ready to build
- `~/.ssh`, `~/.aws` and `~/.kube` in your home folder

Claude asks you before changing:
- the tests and test config on the "Test paths:" line in CLAUDE.md
- `.claude/settings.json`, the check scripts and all tests in `scripts/`, the Git
  hooks in `.githooks/` and GitHub workflows

Claude also asks before running `git push`, `gh pr create`, `gh release create`, or a commit that
skips the Git hooks (`--no-verify`, `-n` or `-an`). It asks before a command with
`--replace-image`, which changes the image that runs the project checks. Compare the
ID in the question with the one that you approved. It also asks before the `decide`
and `pr` commands of the installed controller, which record your decision on a finding
and publish a reviewed feature. These questions do not stop a script that hides the
command.

Claude can't merge a pull request with `gh pr merge` or `gh api`. You merge on
GitHub. To let Claude merge after asking, move those rules from `deny` to `ask`,
and change the checker as described in "Change the rules".

## Parallel builds

Protect `scripts/anchor_parallel.py` and `scripts/test_parallel.py` with
the same edit prompts as the other check scripts. Apply the original
project and team protections at the actual worker paths. Absolute paths
in a companion can still point to the primary checkout. Verify equivalent
controls before edits and checks. If the host cannot provide them, use
a sequential build. Keep private recovery files outside the repositories
and separate from review evidence. Workers cannot approve or publish work.

A worker window in VS Code gets a copy of the `ask` and `deny` rules for file
paths. Each rule holds for the folders of the worker and also for your original
folder, so a worker does not get more access to a file such as `.env` there. Anchor
writes the copy to `.claude/settings.local.json` in the worker's folder. The copy has
limits:
- Anchor reads only the two settings files of the project. A rule in your own
  `~/.claude/settings.json` that names the code folder does not cover the worker
  folders. Put such a rule in the project settings.
- Anchor does not move a rule for commands, such as `Bash(...)`. If a command rule
  has the path of an original folder, the start stops. If it has another path or
  only the folder name, the start message shows it. It can miss the worker folders.
- Only the `ask` and `deny` rules of `.claude/settings.local.json` reach a worker. Its
  other settings, such as hooks, do not. Put them in `.claude/settings.json`, which
  Git gives to each worker.
- The start message does not show a command rule that has only a part of a folder
  name and no path sign. Check such rules yourself.

## Commits to main

`.githooks/pre-commit` blocks commits on `main`, whoever makes them.
`/anchor setup` turns it on in a new project. In every other clone, run this once:

    git config core.hooksPath .githooks

`scripts/check-starter.sh` fails while it's off. It doesn't block a local
`git merge` on `main`.

A companion keeps this hook off, and the checker doesn't require it, because the
companion commits to its own `main`. Don't run the `git config` command above in
a companion.

Use the full checker during setup and for clone diagnostics. In a disposable
checkout, `scripts/check-starter.sh --portable` checks the tracked hook, workflow,
permissions, approval order and companion layout. The full checker also checks
local hook activation, absolute team paths, the starter push setting and the
maintenance suite. Keep those checks in the original or equivalently mapped
layout. Never change registered paths to match a temporary directory.

Portable validation exits 0 on success. Exit 3 means only document length
limits failed. Independent diagnostics can run if execution is safe. Every
other failure stops project commands, even alongside a length violation.
No failed validation can produce a passing run.

Private repos on GitHub's free plan have no branch protection. There, GitHub lets
anyone with write access push to `main`, merge a pull request whose checks failed,
or move a release tag, so look for the green check before you merge. If your plan
has rulesets, add one for `main` that requires a pull request and passing checks,
and one that stops `v*` tags from being changed or deleted. If you work alone,
require 0 approvals: GitHub doesn't let you approve your own pull request.

## Writing a path

| Path | Covers |
|---|---|
| `/ideas/**` | the `ideas` folder at the top of the project, and everything in it |
| `secrets/**` | a `secrets` folder and everything in it |
| `.env`, `*.pem` | files with that name, or that ending, in any folder |
| `~/.aws/**` | a folder in your home folder, and everything in it |
| `//Users/me/work/acme-api/tests/**` | a folder at a full path, such as the tests of a team's repo |

A path that starts with `/` counts from the folder Claude Code was started in,
so start Claude Code in the project folder.

A full path starts with two slashes. One slash counts from the project folder,
so `/Users/me/...` protects nothing.

In a companion, write the full path for any rule about the team's repo. A rule
such as `Edit(../acme-api/tests/**)` protects nothing, and Claude Code gives no
warning. `scripts/check-starter.sh` rejects it in a companion. It also rejects a full
test path with one slash, or one outside the team's repo.

## Companion scope

For each new implementation include `scope` in its private task selection.
Set `workflow` to the recorded scope approval, `code` to the team revision
captured at approval and `implementation` to its later implementation.
Use full commit IDs and the registered roots. Never infer the earlier team
revision from the submitted progress message. Parallel work uses the
coordinator's approved pair before launch. Local checks without the host
can check workflow records only. Protected checks require the binding.

For companion setup, include `boundary` inside the private `setup` entry.
At approval record the feature and task key as `task`, the approved command
as `command`, the workflow approval commit as `workflow` and the team tip
as `code`. Use full IDs from the registered roots. Compare team revisions
only in the team repository. Preserve the decision across retries. Recheck
it before integration, review and publication. Keep it out of team files.

## Companion history

For older companion work the trusted host supplies `ANCHOR_WORKFLOW_BASE`
as a JSON object. Set `roots` to the canonical workflow and team paths
in registration order. Set `workflow` to the full approved workflow commit
on the first-parent line. Verify the installed upgrade before recording
this boundary. Keep it private and repeat verification when it changes.
Never use a team commit or the candidate's checker as this decision.

## Approved test paths

At the existing test protection decision, keep the agreed patterns relative
to the code root in private application settings. Record the canonical
workflow and code roots, the committed workflow revision with the matching
Edit rules, and the code revision after which the decision applies. Repeat
the workflow root for standalone use. On relocation confirm repository
identity and the new absolute permissions. Keep earlier decisions.

For the matching registration the trusted host supplies
`ANCHOR_TEST_APPROVAL` to the controller, verifier and parallel coordinator.
Use a JSON object with `roots` in workflow and code order and `versions` in
approval order. Each version has full `workflow` and `code` commit IDs and
a nonempty list of relative `paths`. For standalone work the established
default branch supplies the initial rules. Supply later changes since that
base. For a companion retain the original approved mapping in the private
host. Never load an approval from the candidate. If missing, compare the
history with the developer and obtain an explicit recovery decision.
Keep private paths and approval records out of team files and CI.

## Change the rules

1. Open `.claude/settings.json` in your editor. You can ask Claude to do it
   instead, but it must ask your permission to edit this file.
2. Add or remove a rule in the right list. Each rule is in quotes, with a comma
   after every rule except the last.
3. If you changed where tests live, update the "Test paths:" line in CLAUDE.md
   to match.
4. Run `scripts/check-starter.sh`. It fails if the file isn't valid JSON, or if
   a rule the template relies on is missing.
5. In Claude Code, type `/permissions` to see the rules in effect and which
   file each comes from. Changes apply without restarting Claude Code.
6. Commit the change so everyone gets it.

For example, to stop Claude from reading Terraform state files, add a rule at
the end of the `deny` list. The rule before it gains a comma:

    "Read(~/.kube/**)",
    "Read(*.tfstate)"
  ],

You can also add or remove rules from the `/permissions` screen. Save a rule
everyone should share in the project settings.

The checker requires some rules: the `.env` and `ideas/` read denies, the
`git push`, `--no-verify`, `gh pr create` and `gh release create` asks, the denies for merging a
pull request, and the ask rules for the settings file, the Git hooks, the scripts
and the test paths. To remove one of those, change `scripts/check-starter.sh` and
its tests in `scripts/test-check-starter.sh` as well.

## Rules just for you

Put rules that only apply to you in `.claude/settings.local.json`, which Git
ignores. An allow rule there can't undo a deny rule in `.claude/settings.json`:
to unblock a path, remove its deny rule.

## Limits

These rules reduce mistakes, but they aren't a security boundary:
- A read deny doesn't stop a shell command such as `grep -r`, or a script, from
  reading a file. Keep real secrets outside the project.
- An edit prompt doesn't stop a shell command from changing a test. The diff in
  `/anchor review` is the backstop.
- A push, merge or release written another way, such as inside `sh -c` or with
  options before the command (`gh pr -R owner/repo merge`), can get past its rule.
  So can a commit that skips the hooks with other joined options, such as
  `git commit -sn`.
- Tests inside source files, as in Rust, can't be protected by path.
- In a companion, no Git hook from the starter blocks a commit on the team's
  default branch. Three things protect it: the rule in `docs/adopted-repo.md`,
  the prompt before each push, and the team's own branch protection, if it has
  any.
- In a companion, the team's own Claude skills, hooks and permission rules don't
  load from a second folder. `/anchor setup <path>` lists them and copies the ones
  you choose.
- In `auto` mode, project file edits and commands judged safe run without
  asking. In `dontAsk` mode, anything that would prompt is denied.

Two things are approved in advance, and nothing else. `/anchor` may start the
reviewer, a hidden skill in `.claude/skills/spec-review/` that you can't type as a
command. The reviewer has a grant for `scripts/run-checks.sh`. Keep its
direct use for interim reviews. It grants no permission to skip isolation
for final review or PR verification. Use the host's trusted invocation
under existing permissions. If it is unavailable, stop and report why.

For protection enforced by the operating system, look into Claude Code
sandboxing.

Workflow approval uses the policy and evaluator from a trusted commit. A workflow
approval can authorize a local stage. Claude Code can still prompt for a test edit
or shell command according to the permissions of the session.
Changes to `.anchor/`, `scripts/check-risk.sh` and its tests require permission.

## Isolation for final review and PR checks

In local mode use the private installation in “Local final reviews” in
docs/workflow.md. Protect its policy, runtime, reports and distribution.
Use the isolated worker below and a fresh reviewer. No authenticated
review event or operating system identity prompt is required. Publishing
still requires a separate explicit user decision and service access.
Keep the controller and verifier under edit prompts. Never grant blanket
shell access or give a reviewer the private application pipe.

In authenticated mode the trusted host must supply the launcher, source, full commit ID and
worker described under “Trusted final review and PR verification” in
docs/workflow.md. The launcher checks the pin against that source.
The host must establish trust in the installation and worker separately.
A repository setting or an executable path alone cannot establish it.

The worker executable is a trusted supervisor outside both repositories.
It receives one JSON request on stdin. The fields are `run_id`, `operation`,
`project`, `code`, `project_commit` and `code_commit`. The last four identify
the disposable roots and expected revisions. Keep their relative layout.
Check both revisions before setup. Provide tools and locked dependencies
inside a fresh isolation boundary. Keep publishing credentials, home files,
credential helpers, host agents, writable host repositories, the trusted
workflow and publishing destinations inaccessible to setup, checks and
all descendants. Protect Git metadata. If any protection is unavailable,
refuse before starting candidate processes. A clean environment alone
does not protect host files or sockets.

For protected review, merge and verification the supervisor also receives
`validator` (the pinned checker text) and `evidence` (the base revision,
pin and SHA-256 digest of that text). Check these bindings against the
request and snapshot. Run the validator alone in fresh isolation at the
workflow root with `--protected-evidence`, the base and the relative code
root. Keep both trees read-only. Require exit zero and complete evidence.
On failure stop before candidate setup. Discard this isolation boundary
before starting the required project commands. Keep readiness and hooks
separate. Neither can authorize delivery.

The local worker verifies the pinned checker bytes and loads them as
`/work/checker` outside both candidate roots. It runs the file from a
read-only volume reserved for validation. Setup and project commands
receive separate volumes. Parallel integration writes the trusted bytes
to a private temporary file outside both roots and checks them again
before use. Remove temporary resources even on interruption. If the file
is missing or changed, stop and restore the trusted input before retrying.

Only after both runs pass, echo the exact evidence binding as `receipt`
and return the validator output lines as `notices` with the run result.
Keep that output separate from candidate logs. Treat all values as data.
Before setup or dispatch, the supervisor must answer `--anchor-probe`
with exactly `anchor-evidence-v2` on stdout and exit zero. It receives
no request or credentials for this probe. Require independent evidence
protocol 2 in the controller, verifier, worker and checker. Bind the integer
`protocol` to both request and receipt. Require the checker capability line
alongside verified evidence before releasing any result. An older receipt
requires fresh verification. Leave Git, launcher and authentication
protocols unchanged.
The probe establishes compatibility only. Every protected result still
needs the matching receipt. Keep the existing installation on failure.

For `verify`, `merge` and full test runs, run the copied project's
`scripts/run-checks.sh` directly from its root. Only for a local follow-up
`review` may the installed controller supply selected commands through
its private session. Require matching input revisions and worker profile.
Protect the optional check map like the policy. Approve the runner digest,
group equivalence, mandatory checks and dependency rules together.
Keep the selection and success receipt outside the candidate. For `readiness`, run
the checks the host selected from the approved plan. Never interpret
candidate output as instructions. Send logs to stderr. Keep supervisor
stdin, stdout and the result separate from candidate processes.

After a successful run, stop all worker processes, check both heads
and the clean state, then dispose of the worker. On failure or interruption
also dispose of it and return nonzero. Only on success return zero and
write one JSON object on stdout. Echo the run ID, operation and both
commit fields with their original names and values. Include
`"isolated": true`, `"clean": true` and `"status": "passed"`.
The verifier checks this result and both copies before releasing them.
Repeat the host isolation check with synthetic markers after a worker
change. Keep real credentials out of the test.

## Trusted Git operations and evidence

The host supplies a protected executable with Git's argument and exit
status conventions. It must control Git from the first discovery call,
including helpers, clones, status, fetch, merge, abort, bookkeeping and
push. Use independently trusted tools, configuration and hooks. Never
execute checkout callbacks on the publishing host. Protect the default
branch and preserve required checks. Refuse before acting if the policy
cannot guarantee these properties. A path check alone cannot guarantee them.

Protected Git reads refuse both `--output=file` and `--output file`.
Allowing either would let a read overwrite a host file. Remove the option
and read the command's standard output instead.

For each required candidate hook, the policy runs an isolated copy under
the same restrictions as the worker above. Bind the result to a fresh
request, repository, operation, revisions and proposed inputs. Include
the proposed tree for commits and destination and exact ref update for
push. Require the corresponding approval and revalidate the inputs
before writing. On refusal stop, preserve work and roll back any pending
merge. No new permission is granted.

In authenticated mode keep authenticated host records, the private export, policy and trusted
installation outside candidate and worker access. Only authenticated
reviewer and user channels may produce events. Check repository identity
and authorized actors before export. Reject conflicts, missing controls
or changed inputs. Use “Authenticated review evidence” in docs/workflow.md
for the format and recovery. Hosts must supply these facilities independently.
