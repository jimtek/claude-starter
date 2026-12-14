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

The current interview is the default. Request the Accelerated path for a
short brief with the main behavior, recovery, deferred work and expected
approval stops. The choice applies only to this feature. Say "Return to the
current path" during the brief to switch back and keep your answers.
Approving the brief still leads to planning under the project rules.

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

    /anchor plan-feature [existing spec folder] [finding]

- `existing spec folder` (optional): select this feature. Defaults to the current one.
- `finding` (optional): the problem to fix, in your own words or copied
  from the review. Needs no quotes.
  If omitted: plans the current spec, or continues its plan.

Examples:

    /anchor plan-feature
    /anchor plan-feature export drops the last row when a name has a comma
    /anchor plan-feature 001-export-invoices AC2: one empty row produces two records

## build-feature / build
Build one task. Claude draws the task's sequence, writes failing tests, and shows
the evidence. After workflow approval, it implements the task, then checks
the diagram against the code.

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
Check finished work against its spec, in a fresh context. Looks for bugs, missing
tests, code written only to satisfy tests, and stale diagrams. Saves the returned review line in tasks.md.

    /anchor spec-review [spec folder]

- `spec folder` (optional): a folder in `specs/`.
  If omitted: uses "Spec:" in CLAUDE.md.

Example:

    /anchor spec-review specs/001-export-invoices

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
Verify the committed feature, show the proposed PR, then publish after approval.
Run it again to update the same PR or check its current CI status.

    /anchor open-pr [spec folder]

The default is the current feature. A final review line from Claude Code also
works in Codex. In a companion, the team receives only its own PR.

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
