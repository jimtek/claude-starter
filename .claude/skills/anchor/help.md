# Detailed help

`/anchor help <action>` shows one section. Both names in a heading work the same.

## setup / kickoff
Set up the project and its checks. Claude interviews you, fills in `SPEC.md`,
`REVIEW.md` and CLAUDE.md, and proves that each check can fail. Run it again to
check or repair a setup.

    /anchor setup [path]

- `path` (optional): the folder of a team's existing repo. Give it only in a
  companion, a clone of the starter that sits beside that repo.
  If omitted: sets up a new project in this folder. In a companion that is
  already set up, uses the path saved in `docs/adopted-repo.md`.

Examples:

    /anchor setup
    /anchor setup ../acme-api

## upgrade / upgrade-starter
Preview starter updates while preserving this project's settings and checks.

    /anchor upgrade [branch or tag]
    /anchor upgrade-starter v1.2.0

The default target is the starter's main. Confirm the upstream on first use.
An unknown baseline or unresolved conflict needs your decision. Approve the
pinned preview before it is applied. After a verified project upgrade, open
a PR for its upgrade branch. A companion keeps its upgrade on its own main.

## spec-feature / brief
Write, continue or revise a feature spec. When the same situation could have
two outcomes under the draft, Claude asks which you expect. It checks only
inputs that your request or your answers name. It then applies the project’s
workflow approval policy to the spec.

The current 5-part standard interview is the default (no `Brief path:` line in
`spec.md`) and keeps full final reviews in every round. Request the Accelerated
path to use Golden Paths. Choose one to three user journeys. See the main
failure and recovery for each, required safeguards, deferred work and
expected approval stops. This records `Brief path: Accelerated` in the
`spec.md` header for this feature only and allows focused follow-up final
reviews after round 1 when prior coverage holds. Say "Return to the current
path" during the brief to switch back and keep your answers. Approving the
brief still leads to planning under the project rules.

    /anchor spec-feature [feature or spec folder]

- `feature or spec folder` (optional): a few words about a new feature, or a
  folder in `specs/` to continue or revise. Needs no quotes. Revising an approved
  spec sets it, its plan and its tasks back to draft.
  If omitted: starts a new spec, and the interview asks what it's about.

Examples:

    /anchor spec-feature let users export invoices as CSV
    /anchor brief Export filtered rows. Use the Accelerated path for this feature.
    /anchor spec-feature 001-export-invoices

## plan-feature / chart
Turn the current approved spec into `plan.md` and `tasks.md`, or add a task for a
review finding. The project policy determines which approvals need you.
On the Accelerated path, agreed deferrals stay out of tasks, tests and
implementation. Required recovery and safety checks stay in scope.

    /anchor plan-feature [existing spec folder] [finding]

- `existing spec folder` (optional): select this feature. Defaults to the current one.
- `finding` (optional): the problem to fix, in your own words or copied
  from the review. Needs no quotes.
  If omitted: plans the current spec, or continues its plan.

Examples:

    /anchor plan-feature
    /anchor plan-feature round 3 D1
    /anchor plan-feature export drops the last row when a name has a comma
    /anchor plan-feature 001-export-invoices AC2: one empty row produces two records

For an eligible final finding, check the registered mode. Local planning
uses the installed `decide` command with the original key, finding ID and
your reason. Restricted projects require authenticated decisions. Neither
mode permits accepting a blocker.

For a review finding, `chart` rereads `spec.md`, `plan.md` and `tasks.md`,
matches the saved dated entry and ID (completing an unfinished trailing save
from the verified report first if needed), and links the fix task to the round,
revisions, ID, criteria and expected proof in the task completion commit.
Blockers (`Blockers:` on `Scope:`, or unmet criteria, regressions, security
issues, data-loss risks and missing required proof) cannot be accepted in any
round. Only a non-blocking Important finding can have an individual
`- Accepted ...` decision. Anchor preserves earlier entries and decisions
and confirms the round and `<spec folder>/tasks.md` under `Reviews`.

For an interim target, include the task range and revisions if the
ID repeats. For example, `/anchor chart T4-T4 round 1 D1` links the
saved diagram to a correction even before the first final review.

From round 3, fixing an Important finding requires agreement on one
change of approach before edits or a build referral. Anchor reuses that
agreement on resume. Targeting an optional finding such as D1 or running
only the check for an Unconfirmed finding skips this stop.

## build-parallel / parallel
Coordinate one batch of independent tasks from the active feature.
Use one conversation in Claude Code or Codex. Run `/anchor parallel`
to see compatible groups, blockers and next commands without starting work.

    /anchor parallel
    /anchor parallel start
    /anchor parallel start T8 T3
    /anchor parallel start --manual-integration
    /anchor parallel start T8 T3 --manual-integration
    /anchor parallel status
    /anchor parallel focus T8
    /anchor parallel unfocus
    /anchor parallel takeover T8
    /anchor parallel stop
    /anchor parallel stop T8
    /anchor parallel resume
    /anchor parallel resume T8
    /anchor parallel integrate
    /anchor parallel integrate T8
    /anchor parallel integrate T8 T3

Start chooses up to three available workers by default. Tell Anchor your
limit before starting. A named start runs all requested tasks or none.
If isolation is unavailable, Anchor offers a single-task build.
Workers have separate branches and worktrees. Decisions stay here.
Status only reads. Focus directs questions. Takeover waits for the current
writer to stop. Stop keeps edits. Resume checks saved work in this or a
new conversation on the same host.

Automatic integration waits for the entire batch and combined checks.
Use the manual option to hold the results. Integrate alone shows choices.
Name tasks to integrate selected ready results. Both paths check the same
approvals and update only the local feature branch. No publication follows.

## build-feature / build
Build one task. Run the required checks without starting a reviewer.
If tasks remain, continue with the next build. After the last task,
request a final review before publication.

For a direct build, follow the current task, its purpose and what remains.
If work stops, Anchor explains how to continue. After the last task,
it walks you through the feature and identifies any checks still pending.

Anchor draws the task's sequence, writes failing tests, and shows
the evidence. After workflow approval, it implements the task, then checks
the diagram against the code. For an approved verification-only task on
unchanged code, it runs the required checks and records the tested revision and
observations in the progress commit with `Test commit: none`.

    /anchor build-feature [task]

- `task` (optional): a task ID from the current `tasks.md`, such as `T2`. For a
  task that is already done, it checks the task again and updates its diagram.
  If omitted: uses "Task:" in CLAUDE.md.

Example:

    /anchor build-feature T2

## diagnose / investigate
Investigate a symptom or failed command and report the cause or next experiment.
Uses the current feature unless you name another. With no known symptom, it asks
what failed. It leaves the project and any companion or team checkout untouched.

    /anchor diagnose [symptom, failed command or feature]

Example:

    /anchor investigate 001-export-invoices drops the last record for an empty field

A confirmed criterion failure points to an existing task or a targeted
`/anchor plan-feature` command. An unclear requirement points to
`/anchor spec-feature`. Diagnosis stops after the report.

## test-feature / test
Run only the tests of one task, criterion or spec, and show the result. Changes
nothing.

    /anchor test-feature [target]

- `target` (optional): a task (`T2`), a criterion (`001-AC5`, or `AC5` for the
  current spec) or a spec number (`001`).
  If omitted: uses "Task:" in CLAUDE.md.

Examples:

    /anchor test-feature T2
    /anchor test-feature 001-AC5

## spec-review / review
Request a review in a fresh context with no chat history. Interim reviews
are optional. Codex starts a fresh Codex agent. Claude Code uses its
forked skill. Antigravity uses Gemini 4 Carbon. If the selected reviewer
is unavailable, restore it and retry in the same application.
Looks for unmet criteria, bugs, regressions, security and data-loss risks,
missing tests, code written only for tests, and stale diagrams. Saves the
dated entry, `Scope:`, any `Previous:` link, resolutions and findings under `Reviews`
in `tasks.md` (uncommitted) and confirms the round and location.

    /anchor spec-review [folder] [deep] [compact|standard|detailed]
    /anchor review [folder] [deep] [compact|standard|detailed]

- Omit the folder to use "Spec:" in CLAUDE.md, even with options.
- `deep` adds architecture and maintainability checks and shows new P3
  findings as optional improvements. A final review saves them at either
  depth. An interim review saves none of them.
- Choose `compact` for short phrases, `standard` for short explanations or
  `detailed` for the reasoning behind each conclusion. The default is
  compact for clean reviews and follow-ups, standard otherwise. Size
  changes only the wording. Neither option narrows coverage or changes
  the requested task range.
- Read the outcome first. The summary lists blockers before other findings
  and ends with one command. Details show severity and confidence. The
  review entry comes last. **Ready for PR** requires final coverage and
  gives no permission to publish. A successful interim review says
  **Review passed**. If verification cannot finish, **Verification
  incomplete** gives the reason, impact and retry command.

- **Standard vs. Accelerated scope:** Round 1 on either path and every final
  round on the standard path (any spec without a single `Brief path:
  Accelerated` line in its committed header, including older specs) run a
  `full review` of the whole feature. On `Brief path: Accelerated`, round 2 and
  later can run a `focused review` only when every reviewed revision is an
  ancestor in its repo (both repos in a companion), each focused entry's
  `Previous: entry K, round M, at <hashes>` matches the preceding final entry
  with round `M + 1` back to a `full review` or clean `all tasks` base, saved
  review history is unchanged, and every prior Important finding has a
  verified outcome. An open optional finding alone needs no linked task,
  fix proof or decision. An older `all tasks` entry with unmet criteria
  cannot serve as a base because it does not identify its blockers.
  Request a fresh full review even if later entries describe fixes.
  Scope covers affected criteria for **evidence only** (unchanged spec and
  code), the finding, fix, callers, dependencies and tests for a
  **contained fix**, or every affected area for a **shared change**; missing,
  stale or uncertain coverage falls back to a `full review`. Final reviews
  run checks in an isolated worker on the committed inputs.
  The host supplies the trusted workflow and full pin. If either the pin or
  worker is unavailable, restore it and retry `/anchor review <spec folder>`.
  No clean review is saved. Interim reviews cannot authorize publication.
- **Current work conflicts.** A standalone review or PR can offer to merge
  the displayed base when only Current work conflicts. This needs separate
  consent and clean inputs. After the isolated checks, request
  `/anchor review <spec folder>` for the merged revision. Resolve other
  conflicts yourself, including all conflicts in a companion's team repo.
- **Targeted checks.** Both brief paths allow verified local follow-ups to
  reuse unaffected groups under an approved private map. See “Targeted local
  follow-up checks” in docs/workflow.md. First reviews and uncertain check
  coverage require the full suite. Reviewer coverage stays unchanged.
- **Local final reviews** are the default on new unrestricted installations.
  Setup, adoption and upgrade install the independent controller. Check
  its status for the mode and pin. The fresh reviewer sees disposable
  copies. Match the tested code and companion commits in the report and
  confirm the saved round in Reviews. No signing, macOS identity check
  or authenticated reviewer record is needed in local mode. After a failed
  save retry `/anchor review <spec folder>` on unchanged inputs. Preserve
  conflicting history and require a fresh full review if the original is lost.
  A partial header or decision can also trigger a recovery offer.
  Check the proposed diff and private copy location. Approve recovery only
  to separate that pending text from committed history. Decline to leave
  it in place. Retry the same review command after interruption.
  If a private save was damaged before history changed, retry the same
  command. Even a focused review now needs a fresh full response.
  Anchor leaves unidentified damage intact. For a matching interrupted
  save it asks for separate approval to recover that one record,
  even after you approved history recovery. Check its path,
  digest, size, revisions and backup location. Consent preserves the
  original bytes before replacement. Decline to keep the record intact.
- **Authenticated report sources.** For restricted installations follow “Authenticated review evidence” in docs/workflow.md.
  Verify earlier reports and decisions independently. Keep unverifiable
  reports as history and start a fresh full base. Renew only missing
  decisions for open non-blocking findings. Save authenticated events
  first and finish only the missing save on retry. Use protected Git
  and isolate all candidate hooks. Stop if the host cannot enforce this.
- **Focused resolutions.** At each link, check every Important finding in
  the entry named by `Previous:`. Require exactly one outcome. Keep its own
  eligible decision, carry it with the same description, criteria and blocker
  status, or record its verified resolution directly after `Previous:` and
  before new findings. Each resolution uses the prior ID, all original
  criteria in scope, a proof source and an observed result. For example,
  `  - Resolved I1 [AC2]: T3 export test found the missing column`.
  This resolves only I1. A second finding on AC2 needs its own outcome.
  Count only current findings. Renumber carries in report order without
  changing their criteria, descriptions or blocker status. If the
  old I2 is the only remaining Important finding, it becomes I1. If it
  blocks publication, write `Blockers: I1`. Give its earlier round and ID
  outside the copied line. If a link is missing or ambiguous,
  preserve the records and run `/anchor review <spec folder>` for a full review.
- **Proof, blockers and next steps:** Locate proof in task completion commits
  (`git log -p -- <feature>/tasks.md`), `- Evidence T<N>: ...` lines under
  `Reviews`, and `- Accepted <code hash> round <round> I<N>: <reason>` lines
  for individual decisions. Use older `all tasks` finding details when present.
  For a summary, check matching decisions or linked tasks in `tasks.md`.
  Even with zero unmet criteria, check the original evidence for blockers.
  Unmet criteria, regressions, security issues, data-loss risks and missing
  required proof are **blockers** (`Blockers:` on `Scope:`) and
  cannot be waived; other Important findings require individual user decisions.
  In a final review, agreed deferrals stay deferred unless they expose a
  material risk. An Accelerated review still checks for defects and missing
  proof. `Scope question:` lines pause before saving consequential scope
  changes. Use `/anchor chart <finding>` for blockers or fixes, `/anchor build <task>`
  for open tasks or an untargeted stale `plan.md` diagram, `/anchor brief <spec folder>`
  for spec changes, or `/anchor pr <spec folder>` when coverage is clean and
  decided. Interim reviews report high-impact findings for a task range and
  save the verified entry directly.
- **Retries and guidance changes:** Rereads `tasks.md` and revisions after a
  lost reply, restart or duplicate request; reuses a complete matching entry
  (preserving trailing decisions), completes only an exact unfinished trailing
  prefix from the verified report (or stops to request it), stops with
  differences on conflicts, and gives retry steps on refusals. When guidance
  changes, keep earlier entries and decisions intact and reassess whether their
  revisions, links and proof still hold; run a fresh `full review` when they do
  not.

Examples include

    /anchor spec-review specs/001-export-invoices
    /anchor review deep compact

## security-review / security
Review code or a proposed change for security risks. Only reports.

    /anchor security-review [target]

- `target` (optional): a file, a folder, a component, a branch, a pull request,
  or a description of a change you plan. Needs no quotes.
  If omitted: reviews your uncommitted changes. If there are none, asks what to
  review.

Examples:

    /anchor security-review
    /anchor security-review src/auth/login.ts
    /anchor security-review let users reset a password with a link sent by email

## feedback / triage-feedback
Check each distinct review claim against the relevant revision, criteria and
tests. Paste the comments or name a PR. With no input, Anchor asks which
feedback to check. In a companion a PR number refers to the team's repo.

    /anchor feedback <comments, PR number or PR URL>

Examples:

    /anchor feedback #42
    /anchor triage-feedback The invoice total skips its last item.

The local report gives a verdict, evidence and a next step for each claim.
Uncertain claims point to `/anchor diagnose`. The action stops at the report.
It leaves files, replies and thread status unchanged.

## explain / explain-me
Draw a diagram and explain how something works now. Changes nothing.

    /anchor explain <target or question>

- `target or question` (required): a feature, a task, a file, a workflow, or a
  question in plain words. Needs no quotes.
  If omitted: asks what to draw and explain.

Examples:

    /anchor explain T2
    /anchor explain how the pre-commit checks work
    /anchor explain-me what happens after I approve a spec

## lesson-learned / log
Record one lesson in `docs/lessons-learned.md` while it is fresh. For a wider look
back, use `/anchor retro`.

    /anchor lesson-learned <lesson text>

- `lesson text` (required): one lesson, in your own words. Needs no quotes.
  If omitted: asks for the lesson before it writes anything.

Example:

    /anchor lesson-learned run the database migration before the tests or they fail

## retro / debrief
Look back at recent work. Claude asks what went well, proposes lessons for the
project or the starter, and changes files only after you agree.

    /anchor retro

Takes no arguments. It covers the work since the last retro.

Example:

    /anchor debrief

## handoff / relay
Save where things stand in `docs/handoff.md`, so that another session can
continue. Commits only that note.

    /anchor handoff [note]

- `note` (optional): anything the next session should know. Needs no quotes.
  If omitted: Claude writes the note from this session, Git and CLAUDE.md.

Example:

    /anchor handoff the export test is flaky, start there

## open-pr / pr
Check review coverage and each finding's outcome. Show the proposed PR
and any pending bookkeeping diff. After approval, commit the approved
records and verify the candidate before publishing. Local publication can
reuse all verified groups, including mandatory checks, when only approved
bookkeeping differs. Uncertain check proof requires a full isolated run.
Missing review authority blocks publication.
For Accelerated features, Risk describes how material deferrals affect
users. Private findings and decision reasons stay out of the PR.
Run the action again to update the same PR or check its current CI status.

    /anchor open-pr [spec folder]

The host supplies the trusted source, full pin, isolated worker, Git
policy and mode-specific evidence. Check every commit against every
parent, including merged and reverted changes. Keep the team revision
fixed in a companion. Recheck the destination and policy before push.
Use “Local final reviews” in docs/workflow.md for local mode. One explicit
approval covers the displayed bookkeeping, recheck, push and PR write.
It cannot accept findings or merge. Check the full remote branch ref and
its expected revision or absence. Changes require fresh approval. Only
branch creation and fast-forward updates are allowed. Reconcile timeouts
before retrying. To edit a PR, start with its current text and keep human
edits. Compare the PR number, original text and proposed text before
approval. If someone changes the PR, refresh the draft and approve again.
For authenticated mode use “Trusted final review and PR verification”.
A missing or incompatible pin or unavailable worker blocks publication.
Restore the prerequisite and retry `/anchor pr <spec folder>`. Recheck the
pin, heads and review evidence before pushing. Local verification alone
cannot authorize publication.

The default is the current feature. A verified final entry works across
supported hosts. In a companion, bookkeeping commits stay in the companion and
the team receives only its own PR.

Verification checks the latest clean `full review`, older `all tasks` entry, or
Accelerated `focused review` chain back to a full base across every applicable
repo, checks each finding's outcome as described under review, rejects
unreviewed changes or altered review history, and requires complete check
coverage. Authenticated publication always runs `scripts/run-checks.sh`.
If the chain relies
on an older `all tasks` entry with unmet criteria, stop and request a fresh
full review with `/anchor review <spec folder>`. Blockers (`Blockers:`
on `Scope:`, or unmet criteria, regressions, security issues, data-loss risks
and missing required proof) block publication and cannot be waived. Each
non-blocking Important finding requires its own explicit
`- Accepted <code hash> round <round> I<N>: <finding and user's reason>`
decision; approval to publish never counts as acceptance. Retries reread
records and revisions, preserve earlier reviews and matching decisions, stop
with differences on conflicts, and report the refusal reason and exact retry
steps (such as `/anchor review <spec folder>` or `/anchor chart <finding>`).

Example:

    /anchor open-pr specs/001-export-invoices

## create-release / release
Prepare a release of this repo on GitHub: check the state, run the checks and
draft the notes. Publishes only after you say yes to what it shows.

    /anchor create-release [version]

- `version` (optional): a version such as `v1.2.0`, higher than the last release.
  If omitted: suggests one and says why.

Example:

    /anchor create-release v1.2.0

## help / -h
List all actions, or show help for one action. Changes nothing.

    /anchor help [action]
    /anchor -h [action]
    /anchor <action> -h

- `action` (optional): either name of an action.
  If omitted: lists all actions.

Examples:

    /anchor help test-feature
    /anchor test-feature -h
