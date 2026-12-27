Set up this companion for a team's existing repo.

Path: the arguments (if blank, use the "Code repo:" line in
`docs/adopted-repo.md`; if there is none, use the path on the "Next:" line in
CLAUDE.md; if there is none, ask me).

"The companion" is this folder, a clone of the starter. "The team's repo" is that
path. Change no branch or Git config there. Write no file there, except what its
own checks write and what an install I approved writes. Run Git there with
`git -C <path>`. Build every full path from `git -C <path> rev-parse
--show-toplevel`.

If SPEC.md says `Status: approved`, don't assume the setup works: run
`scripts/check-starter.sh` and `python3 scripts/setup_status.py`. Show me the
table and tell me what fails. Set "Next:" to the value that it prints, unless
that is `unchanged`.
- Resolve the path I gave, "Code repo:" and each relative `additionalDirectories`
  entry to full paths. A relative path counts from the companion. The folder
  moved if they name different folders, or if a folder that one of them names is
  gone. It also moved if a full path that an earlier run wrote (in the Edit and Read
  rules or in "Test paths:") doesn't start with the repo's current full path.
  This happens when both folders move together. If I gave no path and the folder
  is gone, ask me for the new one.
- If the folder moved, update these seven: "Code repo:", the `cd` line in
  `scripts/run-checks.sh`, "Test paths:", the Edit rules, the Read rules,
  `additionalDirectories` in `.claude/settings.json`, and the team's import in
  CLAUDE.md. Show me each change and ask first. Confirm repository identity
  and the new registration. For the status call use the host's pending
  `relocate` approval under “Pending companion status” in docs/workflow.md.
  Run both scripts again. Once they
  pass, commit the repair in the companion and don't push. Ask me to start a new
  session.
- Otherwise, repair only what fails.

If an earlier run stopped partway, SPEC.md is still a draft: check which steps
below are done and continue from the first that isn't. Step 10 isn't done until I
approve: run it again and show me the result. If a new session doesn't have my
answers to parts 3 and 4, ask for them again before step 5.

Before step 1:
- Run `python3 scripts/setup_status.py --early`, with `--image` and the approved
  image ID if there is one. Show me each red part and its repair. I repair it now,
  or I continue and accept that it stays red. If it names another Docker context
  that works, use that one with `--context`, but only after I approve it. Never
  change my active context. If no worker image is approved, follow “Build a worker
  image” in docs/workflow.md with this project's tools. If the team's repo is on
  another Git host, the GitHub login is not needed.

1. Check that the path is a Git repo and isn't the companion.
   - Look at every remote in `git remote -v`. If `starter` exists, don't rename
     it. If another remote points at the starter, run `git remote rename <name>
     starter`. If it's not clear what a remote is, show me its URL and ask.
   - If a `starter` remote exists, run `git remote set-url --push starter
     DISABLED`, so that nothing from the companion goes to the starter. If no
     remote points at the starter, there is nothing to disable.
   - If `git config core.hooksPath` is `.githooks`, unset it. The hook belongs to
     the starter.
   - In each repo, read `git config user.name` and `git config user.email`. Always
     show me what each repo will use, because a personal address may be wrong for
     the team. If one prints nothing, tell me that Git would make it up from the
     computer's account, and ask what to use. Set it for the companion only. For
     the team's repo, give me the exact `git -C <path> config ...` commands to run
     myself. Mention that the team may expect my work address.
   - Edit CLAUDE.md. Delete the line that asks for `/anchor setup` and the blank
     line after it. Set "Next:" to `/anchor setup <path>`, so that a new session
     resumes here.
2. Add the path to `additionalDirectories` in `.claude/settings.json`, after I
   agree. If you still can't read the team's repo, ask me to start a new session
   and type `/anchor setup <path>` again, because no path is stored yet.
3. Read the team's README, contributing guide, CI files, configs, pull request
   template, `CLAUDE.md` or `AGENTS.md`, and the last 30 commits. Note where each
   fact comes from. Don't read secrets.
4. Read `docs/interviews.md` and follow it, with the changes below. Then finish
   SPEC.md (one page), REVIEW.md and every placeholder in CLAUDE.md. Put each
   CLAUDE.md answer on one line, because CLAUDE.md has a line limit. The "One
   test file" command must run from the companion, such as `cd ../acme-api &&
   npx jest <file>`, with quotes if the path has a space. Otherwise
   `/anchor test` looks for tests in the companion. In REVIEW.md, write the
   worst failures for this repo's users, and the code that is high risk. Steps 5
   to 8 use the answers from parts 3 and 4.
5. Copy `.claude/skills/anchor/adopted-repo.md` to `docs/adopted-repo.md` and
   fill it in from the answers. Use one line per answer and per known failure, because
   the file has a 40-line limit. In "Code repo:", write only the path, relative to
   the companion, such as `../acme-api`. Use no `~` and add no note after it. Then
   edit CLAUDE.md:
   - After `@docs/handoff.md`, add `@docs/adopted-repo.md`. Then add an import of
     the team's `CLAUDE.md` (or `AGENTS.md`, if there is no `CLAUDE.md`), such as
     `@../acme-api/CLAUDE.md`. Claude Code asks me to approve that import. If the
     path has a space, write `\ ` for it. We haven't confirmed that Claude Code
     accepts this: tell me to check in the next session that the import loaded.
   - Replace the line "Never commit to `main` or merge a PR..." with "Commit
     where `docs/adopted-repo.md` says. Never merge a PR." The old line
     contradicts the rules file.
   If the team wants AI credit, remove `attribution` from `.claude/settings.json`,
   after I agree.
6. List the Claude skills, hooks and permission rules in the team's repo. They
   don't load from a second folder. Suggest a stack-specific skill only for a
   concrete planned task. Skip skills that duplicate Anchor. Copy only what I
   choose, into the companion.
7. Make the changes to `.claude/settings.json` that I approved in part 4. Don't
   ask again.
   - Ask rules for the team's tests and test config. Write each as
     `Edit(//full/path/tests/**)`, with the full path from the root. `Edit(../...)`
     protects nothing. Set "Test paths:" in CLAUDE.md to the same paths.
     Keep the approved team-relative patterns and both starting revisions
     with the host registration. On relocation verify the same repositories,
     confirm the new roots and update the full paths together. Retain the
     original history. If the host lacks approval, stop and recover my
     decision before protected verification. See docs/permissions.md.
   - Deny rules for the team's secret files, such as `Read(//full/path/.env)`.
   - Deny rules for the merge commands of the team's Git host. The starter
     already denies `gh pr merge`. Add ask rules for creating a PR on the team’s
     host, including its creation command with and without arguments.
Follow “Local final reviews” in docs/workflow.md as part of this action.
Preserve project checks and both Codex links. Include independent controls,
worker image and policy in the approved scope. Install the controller in
step 9, also on a resumed action. Reuse existing registrations. Keep explicit
authentication requirements. Stop on a missing existing registration.

8. In `scripts/run-checks.sh`, change only the `cd` line and the applicable check commands.
   In the `cd` line, replace only the `/..` after the closing parenthesis with
   `/../<Code repo path>`, and leave the rest of the line as it is. For
   `../acme-api`, that part becomes `/../../acme-api`.
   When the agreed team repo is the starter itself, include its controller
   suite in part 4. After the runner changes to the team root, add this
   required team check alongside the approved commands.

       check starter-controller 'python3 -B scripts/test_anchor_local.py'

   Verify that the tests and their imports come from the team revision.
   Keep an approved parallel test helper when present, as described in
   “Checking the starter as the team repo” in docs/workflow.md. Do not
   add this check to an ordinary application.

   Use the commands I approved in part 4. Drop test, lint or build lines
   without a matching CI command. For smoke, use an existing team command
   that exercises the entry point locally and checks its result. Drop the
   smoke line if the team has no such command. If no approved team command
   remains, report incomplete verification. Return to part 4 for a team
   command and rerun the checks. Never substitute a starter test or a
   placeholder. Ask me before installing
   anything I didn't approve. Run the script, then `git -C <path> status --short`, and tell me if the run left new
   files. If something new fails, propose a narrower command
   that uses the tool's own options. Write what any narrower command leaves out
   under "Known failures" in `docs/adopted-repo.md`, or "None". Don't add
   deliberate mistakes to the team's repo, as the setup of a new project does.
9. Install the controller, as “Local final reviews” in docs/workflow.md says.
   Get the proof for its own tests with `prove`. If there is none, show me the
   expected time and let me choose: look for the proof again, run the tests here
   with `prove --run`, or stop with a red part. Then run the `adopt`
   installation with the approved image and Docker context. If it refuses, show
   me why. An active controller stays as it is. Report mode, pin and retry command.
10. Delete `.github/workflows/starter-checks.yml`. For the status call have
    the registered host supply the pending `adopt` input for the approved
    files under “Pending companion status” in docs/workflow.md. Do not
    create a decision from the candidate. Require the host decision in both
    local and authenticated modes. Run `scripts/check-starter.sh`
    and `python3 scripts/setup_status.py --full`. Verify the approved team commands
    here and in the review container where applicable. Retry the full table after
    repair. Add `--home` if the installation is not in the usual place.
    If the controller is not installed, add the approved values with
    `--image` and `--context`. Show me what changed in the companion, the
    output of the checker, the whole table, `git -C <path> status --short`, and the
    Git name and email of each repo. If a part is red, say "Setup incomplete"
    and name each repair. Then stop with this request: "Setup isn't finished. Reply
    "approved" and I'll mark it approved and commit it."
11. After I approve, set `Status: approved` in SPEC.md and set "Next:" in
    CLAUDE.md to the value that the table printed: `/anchor brief`, or
    `/anchor setup` if a part is red. Add no feature name. The project checks on
    this computer must pass. Other red parts don't stop the commit. Run
    `scripts/check-starter.sh` again and commit in the companion once it passes.
    Don't push. Tell me the next step: `/anchor brief <first feature>`, or the
    repair and `/anchor setup`.

## The interview

| Part | Name | You bring | I answer |
|---|---|---|---|
| 1 | Project | a draft of the purpose, users, stack and scope, with the source of each fact | what is wrong or missing |
| 2 | Your work | nothing | current goal (a deadline as a date), areas to avoid, the worst things to break |
| 3 | Team rules | the branch, commit, test and pull request rules you found | unwritten rules, and any policy on AI use or credit |
| 4 | Checks and protections | the commands from CI, a narrower command for each check that fails, the files to protect, and the merge commands to deny | yes or no to each proposal |

- These parts replace the parts in `setup.md`. Show "Part 1 of 4" and so on.
- This overrides one rule in `docs/interviews.md`. You may draft facts that you
  found in the team's repo. Before you ask, show them in the chat, each with its
  source. Then ask me about each one, with "ok" as an option. I pick "ok" or
  type a correction. A fact I haven't confirmed isn't an answer. Never draft my
  goals or the team's unwritten rules.
- Part 4 holds the setup questions. Its options may suggest answers.
- Parts 3 and 4 have no file until steps 5 to 8. This is the exception to
  writing each answer at once: keep them in the chat.
- In parts 1 to 3, if I say "later", write "To be decided" and don't ask again
  in this run.
- Before part 4, pick the test, lint and build commands from CI and look for an
  existing local smoke command in the team's scripts or CI. Show me
  those exact commands and the install they need, in one question. Run them once,
  only after I say yes. Never run a CI command that deploys, publishes, releases,
  or changes a database or service outside this computer. If a test needs such a
  service, tell me and ask. If I say no, part 4 says the commands haven't been run.
- Before you propose to skip a failing test, try a few other inputs on that code,
  without changing the team's repo. Record the worst wrong result under "Known
  failures", because a test name can hide a worse problem. Never deploy,
  publish, release or change a database or service outside this computer, and ask
  if a test needs one. This applies to these runs, and to step 8 when it finds a
  new failure. Keep scratch files outside the team's repo.

At setup handoff, explain the project’s workflow approval settings, medium-risk
evidence and high-risk stops. Name any host or team permissions that can still
prompt for a test edit, Git command or check. Keep those permissions in force.
