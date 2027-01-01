Path: the arguments. Read `.claude/skills/anchor/actions/adopt.md` and follow it
instead of this file if any of these is true:
- I gave a path, or typed `adopt`
- `docs/adopted-repo.md` exists
- "Next:" in CLAUDE.md is `/anchor setup` with a path

Follow “Local final reviews” in docs/workflow.md as part of this action.
Preserve project checks and both Codex links. Include independent controls,
worker image and policy in the approved scope. Install the controller in
step 9, also on a resumed action. Reuse existing registrations. Keep explicit
authentication requirements. Stop on a missing existing registration.

Otherwise, set up a new project in this folder:

If SPEC.md says `Status: approved`, don't assume the setup works: run
`scripts/check-starter.sh` and `python3 scripts/setup_status.py`. Show me the
table, tell me what's missing or failing, and ask what to change. Set "Next:" to
the value that the table prints, unless that is `unchanged`. If an earlier setup
stopped partway, SPEC.md is still a draft: check which steps below are done and
continue from the first that isn't.

Repair after the approval: the checker refuses a separate commit that changes a
project file after the commit that approved SPEC.md. Show me the repair, then:
- Before the merge, put the setup and the repair in one commit on a new branch from
  `main`. Keep the old branch. If its PR is open, ask me before you open a new PR
  and close the old one.
- After the merge, make the repair a setup task in the next feature, with
  `Tests: scripts/run-checks.sh` and no criteria. Record its proof as “Evidence
  lines” in docs/workflow.md says.

Before the interview:
- Run `python3 scripts/setup_status.py --early`, with `--image` and the approved
  image ID if there is one. Show me each red part and its repair. I repair it now,
  or I continue and accept that it stays red. If it names another Docker context
  that works, use that one with `--context`, but only after I approve it. Never
  change my active context. If no worker image is approved, follow “Build a worker
  image” in docs/workflow.md with this project's tools.
- If on `main`, create the branch `chore/kickoff`.
- Turn on the Git hook that blocks commits on `main`:
  `git config core.hooksPath .githooks`.
- Show me the name and email Git will put on commits. If either is missing, or I
  want another, ask for it and set it for this repo only. Mention that GitHub's
  no-reply address keeps a real one out of the history.

Read `docs/interviews.md` and follow it. The parts are:

| Part | Name | Covers |
|---|---|---|
| 1 | Project | project name, purpose, users |
| 2 | Scope | scope, out of scope |
| 3 | Goal and limits | current goal (a deadline as a date), constraints, stack, success criteria |
| 4 | Checks | test, lint, build and entry-point smoke commands; where tests and test config live; whether GitHub runs the checks on each pull request (recommend yes) |
| 5 | Protections and review | steps 2 to 11; no new interview topics |

- In parts 1 to 3, if I say "later" to anything but the stack, write
  "To be decided" and don't ask it again in this run.
- Part 4 holds the setup questions. Give 2 to 4 options in all for each,
  counting "None" and "Choose for me". Make them fit the stack, and offer "None"
  only where it's a real answer.
- Don't offer "Can't answer yet" for the stack: it can't be "later".

1. Interview me through parts 1 to 4, in order. If resuming, start at the first
   part with a gap. After part 4, summarize what you have, including anything
   left to be decided, and ask what's wrong or missing. If I name something, go
   back to its part.
2. Finish SPEC.md (one page) and every placeholder in CLAUDE.md. Remove the
   line in CLAUDE.md that asks for `/anchor setup`. Fill in REVIEW.md from SPEC.md:
   the worst failures for these users, and the code that will be high risk, such as
   saved data, security, deletion and permissions. I check it in step 10.
3. Read `.claude/settings.json` and tell me in plain words which paths Claude
   can't read or change, which it can read but not change, and which it must
   ask about before changing. Suggest additions for this stack, such as
   credential or state files, and ask what I'd like to change. Tell me that
   `docs/permissions.md` explains how to change these rules later.
   Then list the plugins I have on: the `enabledPlugins` key of
   `~/.claude/settings.json`, and nothing else in that file. Suggest turning off
   here any that bring their own spec, plan or test-first process, since they
   compete with this one, and any this project won't use. Every plugin that runs
   at session start costs context in each session. For those I agree to, set
   `"enabledPlugins": {"name@marketplace": false}` in `.claude/settings.json`,
   which overrides my own settings for this project only. Never turn one on.
   Suggest a stack-specific skill only when it serves a concrete task in the
   planned work. Explain which task it helps and leave the choice to me. Skip
   general workflow, test-first and review packs that duplicate Anchor.
4. Set "Test paths:" in CLAUDE.md to the paths of the tests and test config,
   separated by commas, and propose matching `Edit(...)` ask rules. Change
   `.claude/settings.json` only after I agree to each change.
   Bind my approved relative patterns to the registered roots and setup
   commit as described in docs/permissions.md. Use the approved base for
   standalone checks. Require my decision before any later change. Never
   use new paths to reclassify earlier code.
5. Add the stack's dependency, build, cache and tool output folders to
   `.gitignore`, and make the linter skip them too: some linters read folders
   Git ignores. Also make the linter and the type checker skip the starter's own
   files, such as the Python files in `scripts/` and `.github/`: they stay as
   the starter ships them.
   Set up the test runner. If it fails when there are no tests,
   add one test that only proves it runs. This harness counts as a project
   check. Report that it verifies the test infrastructure only. Each feature
   still needs its own evidence. Fill in `scripts/run-checks.sh`, delete
   inapplicable lines and run it. Keep at least one real project command.
   Fix the setup until it passes.
   Each command must work on this computer, on GitHub and in the review
   container, which has only the files from Git. Call tools by name, such as
   `pytest`, never by a path such as `.venv/bin/pytest`. If the project has its own
   tool folder, put it first on the `PATH` in `scripts/run-checks.sh`.
   The container mounts the project read-only. If the project keeps its packages
   in the project folder, or a tool writes there, follow “Build a worker image”
   in docs/workflow.md.
   Replace `{{SMOKE_COMMAND}}` with one quoted command on the existing line,
   for example `check smoke 'python3 scripts/smoke.py'` for a Python project.
   Exercise the real entry point as a user or consumer would. Check
   an observable result, such as a CLI's output for a small fixture, an import
   through a library's public API, or a response from a local service. A
   multi-step check belongs in a project script called by that line. Create its
   own starting state, return nonzero on failure, and clean up files and
   processes even on failure. If nothing runs yet, delete the smoke line. The
   first feature that introduces an entry point adds it as a task. If a check
   needs a person or special hardware, put it in the feature's test strategy.
   Then prove that each check can fail. One at a time, add a temporary file with
   a mistake the check must catch, run `scripts/run-checks.sh`, see that check
   fail and delete the file: a failing test, a lint error and a build or type
   error. For smoke, try a broken entry point or wrong result in a disposable
   copy, then verify the working version passes. If code runs in more than one
   place, such as a browser and a server,
   also use a name in each that exists only in the other. Fix any check that
   accepts a mistake, and show me a table of the results.
   If the stack saves data, prove that too, with the exact libraries and versions
   chosen: a throwaway script that opens the database, writes, closes it, opens
   it again and reads. If it fails, come back to me about the stack now, not
   during the first feature.
   Keep throwaway scripts, screenshots and test databases outside the repo. If a
   tool can only write inside it, give it a folder that Git and the linter skip.
   Delete `.github/workflows/starter-checks.yml`, which only tests the template.
   Keep `.github/pull_request_template.md`.
   Unless I said no in part 4 or the project won't be on GitHub, write
   `.github/workflows/checks.yml`: on each pull request, with
   `permissions: contents: read`, check out the code with its full history
   (`fetch-depth: 0` for `actions/checkout`), install the stack's version
   and locked dependencies, and run `scripts/run-checks.sh`. Don't repeat its
   commands in the workflow, so that GitHub and this computer run the same checks.
   The workflow evidence check reads Git history, so a shallow clone fails it.
   Use Linux unless the project needs another system. Tell me a failed check
   only blocks merging if branch protection requires it, which private repos on
   GitHub's free plan don't have.
6. Record the stack choice in `docs/decisions/`, using `0000-template.md`.
7. Ask whether to replace README.md with a project README. The workflow stays in
   `docs/workflow.md`. If you replace README.md, keep the “Use the skills in OpenAI
   Codex” section, including the setup commands.
8. If the project uses GitHub and has no repo of its own, create it. If `origin`
   is the starter, ask me before you rename that remote to `starter` and disable
   its push URL. Show me the owner, the name, the visibility (propose private) and
   the commit of `main` to push. One approval covers the new repo and this first
   push. Before you create it, and again after a lost reply, look for it with
   `gh repo view <owner>/<name>`. Never create a second one. Use its HTTPS address
   as `origin`, push `main` and fetch it. If I say no, create and push nothing. The
   part stays red, and the setup cannot be approved until the repo exists: the
   checks compare it with the repo's `main`. On another Git host, ask me to create
   the repo and to give you its address.
9. Install the controller, as “Local final reviews” in docs/workflow.md says.
   Get the proof for its own tests with `prove`. If there is none, show me the
   expected time and let me choose: look for the proof again, run the tests here
   with `prove --run`, or stop with a red part. Then run the `setup`
   installation with the approved image and Docker context. If it refuses, show
   me why. An active controller stays as it is. Report mode, pin and retry command.
10. Run `scripts/check-starter.sh` and `python3 scripts/setup_status.py --full`.
    Check the project commands here and in the review container where applicable.
    A working smoke check alone can miss a tool that the worker needs.
    Add `--home` if the installation is not in the usual place.
    If the controller is not installed, add the approved values with
    `--image` and `--context`. Show me what
    changed, the output of the checker and the whole table, and stop. If a part is
    red, say "Setup incomplete" and name each repair. Retry the full table after repair.
11. After I approve, set `Status: approved` in SPEC.md and set "Next:" in
    CLAUDE.md to the value that the table printed: `/anchor brief`, or
    `/anchor setup` if a part is red. Add no feature name. The project checks on
    this computer must pass, and the repo must exist. Other red parts don't stop
    the commit. Commit on this branch, then run `scripts/check-starter.sh`. It
    reads the approval from the commit, so it cannot pass before. If it fails,
    follow “Repair after the approval” before any push. Offer to push and open a
    PR, and name each red part in its text. If there's a `checks.yml`, wait for
    its run on the PR to finish; "no checks reported" isn't a pass. If it fails,
    show me why and follow “Repair after the approval”. Once it passes, give me
    the link and tell me the next step is to merge the PR on GitHub, then run
    `/anchor brief <first feature>` on a new branch from `main`. If a part is red,
    the next step is its repair and `/anchor setup`.

At setup handoff, explain the project’s workflow approval settings, medium-risk
evidence and high-risk stops. Name any host or team permissions that can still
prompt for a test edit, Git command or check. Keep those permissions in force.
