# Claude starter

A template for starting projects with Claude Code, in any language. It enforces
spec-driven development (spec, plan, tasks, code) and test-first work.

## Set up the template once
Push this repo to GitHub, then tick **Settings → General → Template repository**.

## Start a new project
1. Create it from the template, using **Use this template** on GitHub or:

       gh repo create my-project --private --clone --template OWNER/claude-starter

2. Open the project folder itself in Claude Code, not a folder above it, and
   accept the trust prompt.
3. Type `/anchor setup`. Among other things, it shows which files and folders
   Claude can't read or change. To change them later, see
   [docs/permissions.md](docs/permissions.md). It also sets up a GitHub workflow
   that runs the project's checks on each pull request, unless you say no.

   The final review runs your checks in Docker. Setup first names what is missing,
   such as Docker, the GitHub login or the worker image, and how to repair it. It
   ends with full checks on this computer and in the review container.
   Repeat them with `python3 scripts/setup_status.py --full`.

   For a quick [readiness check](docs/workflow.md#setup-status), run
   `python3 scripts/setup_status.py`. Read the level on each project row.
   Without a smoke command, the table runs full checks.

4. After merging the setup PR, describe your feature with `/anchor brief`.
   For [Golden Paths](docs/interviews.md#accelerated-path), select the
   Accelerated path for that feature. Choose one to three user journeys.
   Anchor keeps recovery and safety checks in scope and leaves agreed
   extras out of the build. Run `/anchor help brief` for details.

       /anchor brief Export filtered rows. Use the Accelerated path for this feature.

### From a release
**Use this template** always copies the latest `main`. To start from a release
instead, replace step 1 with these commands. If the starter is private, you need
access to it.

    gh repo create my-project --private --clone
    cd my-project
    gh release download v1.0.0 --repo OWNER/claude-starter --archive tar.gz --output ../starter.tar.gz
    tar -xzf ../starter.tar.gz --strip-components 1
    git add -A
    git commit -m "Start from claude-starter v1.0.0"
    git branch -M main
    git push -u origin main

## Upgrade a project created from this starter

Run `/anchor upgrade` to preview changes from the starter's main, or
`/anchor upgrade v1.2.0` for a release. Start from the project's clean
default branch or the companion root. The preview shows what will happen
to local skills, permissions and check commands before you approve it.

If your installed version has no upgrade action, confirm the starter URL and
branch or tag, then read the pinned instructions:

    git fetch --no-tags -- "<starter-url>" "<refs/heads/branch-or-refs/tags/tag>" || exit 1
    starter_target=$(git rev-parse --verify 'FETCH_HEAD^{commit}') || exit 1
    git show "${starter_target}:.claude/skills/anchor/actions/upgrade.md"

For example, use `refs/heads/main`. Read the matching workflow guide with
`git show "${starter_target}:docs/workflow.md"`. Use the installed rules to
review and approve the preview. If the target has
no upgrade action, compare versions, carry local changes forward file by file
and run the project's checks before recording the new baseline. The workflow
guide includes the manual procedure. [Upgrade from the starter](docs/workflow.md#upgrade-from-the-starter)

## Use it with an existing repo
To use the workflow in a repo that your team owns, keep the starter's files in a
separate folder, the companion. Put it beside the team's repo:

    ~/work/acme-api/           the team's repo: its code and tests
    ~/work/acme-api-claude/    the companion: specs, plans, tasks and notes

Clone both, in the folder that holds, or will hold, the team's repo. Skip the
first command if you already have the team's repo.

    cd ~/work
    git clone <team-repo-url> acme-api
    git clone -o starter https://github.com/OWNER/claude-starter.git acme-api-claude

Then open `acme-api-claude` itself in Claude Code, not the folder above it, and
accept the trust prompt. Type `/anchor setup ../acme-api`. With a path,
`/anchor setup` reads the team's repo, asks you questions, and points the checks
at it.

- The team's repo gets only code, tests, commits and pull requests. Specs,
  plans, tasks, lessons and notes stay in the companion, which has its own Git
  history.
- Each of the team's repos needs its own companion.
- The companion can hold company information. Keep it local, or back it up only
  where your employer allows. `/anchor setup` turns off pushing to the `starter`
  remote.
- If you move a folder, open the companion where it is now and type
  `/anchor setup <path to the team's repo>`. Do this also if both folders moved. It
  shows each change first. Then start a new session. Until you do, the rules
  for the team's tests and secret files protect nothing.

Details: [docs/workflow.md](docs/workflow.md#existing-repos).

## Use the skills in OpenAI Codex

New projects inherit both Codex skill links from the template. Open the
project root in Codex and type `$anchor help`. If you use a companion,
open the companion root.

For older projects missing both links, run these commands from the same folder:

```bash
mkdir -p .agents/skills
ln -s ../../.claude/skills/anchor .agents/skills/anchor
ln -s ../../.claude/skills/spec-review .agents/skills/spec-review
```

Run `$anchor review` in Codex to start a fresh reviewer with the current model.
In Claude Code, `/anchor review` starts the forked spec-review skill.
For reviews in Google Antigravity, open the same project or companion root
and run `/anchor review`. Anchor starts a fresh Gemini 4 Carbon session
through the Antigravity CLI. Your account needs access to Carbon.
The other `/anchor` commands work in Antigravity too, such as `/anchor build T1-T3`.
If the selected reviewer cannot complete the review, Anchor reports the
failure and leaves the review history untouched.

You can continue a build in another application, for example when your tokens
run out. Close the first session, open the same folder in the other application
and type the same command again. In Codex, start it with `$anchor`, such as
`$anchor build T1-T3`. The build skips the finished tasks and continues at the open
one. Two sessions at the same time would write in the same files.

## Workflow
`/anchor` is the only command to learn. Type `/anchor help` to see every action, or
`/anchor help build-feature` for one action's details and examples.

`/anchor spec-feature` → `/anchor plan-feature` → `/anchor build-feature` (a task or a range) →
`/anchor spec-review` (before publication) → `/anchor open-pr` → merge → `/anchor retro`

Builds run checks without starting reviewers. Request an optional interim
review or the required final review with `/anchor review`. Anchor uses
the reviewer for the application handling that request.

You approve the spec, and then the plan and the task list together. That second
approval covers the tests of each task, so `/anchor build T1-T5` builds five
tasks without a stop for them. The build still stops at a failed check, a file
that the plan does not name or an edit to an approved test.

For other local changes, a new project asks for your approval each time. You can turn on
automatic approvals: set `workflowApprovals` to true in `.anchor/risk-policy.json`.
Then eligible low- and medium-risk work can advance automatically, and
high-risk work waits for your approval. An upgrade keeps your value. The
"Next:" line in CLAUDE.md names the command to run next, so you can pick up in
a new session. Details: [docs/workflow.md](docs/workflow.md).

### Work on independent tasks together

After planning, run `/anchor parallel` to see which tasks can run together.
Run `/anchor parallel start` to let Anchor choose one batch, or name it
with `/anchor parallel start T8 T3`. Workers use separate worktrees.
Track decisions and progress with `/anchor parallel status`. A passing
batch integrates locally. Add `--manual-integration` to hold the results.
See `/anchor help parallel` for takeover, stop, resume and integration.

Use these at any time:
- `/anchor explain how the pre-commit checks work` draws a diagram and explains it.
- `/anchor test-feature T2` runs only one task's tests.
- `/anchor open-pr` verifies the reviewed commit and opens or updates its PR after approval.
- `/anchor security-review` reviews your uncommitted changes for security risks.
- `/anchor lesson-learned <lesson>` records one lesson while it's fresh.
- `/anchor handoff` saves where you are before you stop partway, so the next session
  can pick up.
- `/anchor create-release v1.0.0`, on `main`, publishes a version on GitHub after you
  approve it.

`/anchor build-feature` also draws what each task does, as a Mermaid diagram in `plan.md`.
You see it with the tests in the progress message. If a build stops at the tests, you see
both before the code. See [docs/workflow.md](docs/workflow.md#diagrams).

Either name on a menu line works. Older names such as `/anchor spec`,
`/anchor feature-plan`, `/anchor test-first` and `/anchor adopt` still work,
including with `/anchor help <action>`.

## Personal settings
Keep these out of the repo:
- `~/.claude/CLAUDE.md`: how you like replies, explanations and commit style.
- `~/.claude/settings.json`: permission mode, model, editor preferences. A repo
  can't set `auto` mode. To start in it, set
  `"permissions": {"defaultMode": "auto"}` here. In VS Code you can instead pick
  Auto from the mode indicator.
- `.claude/settings.local.json` (ignored by git): your own rules for one project,
  such as allowing a command you run often.

In a second clone of a project, turn on the hook that blocks commits on `main`:

    git config core.hooksPath .githooks

The template turns off the lines that credit Claude in commits and PRs. To keep
them, remove `attribution` from `.claude/settings.json`.

## Improve the template
Apply the `starter` lessons from `/anchor retro` here. To change
`scripts/check-starter.sh`, change its tests in `scripts/test-check-starter.sh`
first. Then run both:

    scripts/check-starter.sh
    scripts/test-check-starter.sh

The checker needs `jq` or `python3`. Its tests need `python3`.
The test script runs all cases in order by default. Choose one command
below to inspect the cases, focus on a change or share the work.

| Goal | Command |
|---|---|
| List cases in order without running them | `scripts/test-check-starter.sh --list` |
| Match literal text in a section or case name | `scripts/test-check-starter.sh --match "the unchanged starter"` |
| Repeat the second GitHub group on the same revision | `scripts/test-check-starter.sh --shard 2/6` |
| Run all cases with four local workers | `scripts/test-check-starter.sh --jobs 4` |

GitHub splits the list into six groups by position. Group 2 runs cases
2, 8, 14 and so on. Two cases with the same name keep separate positions.
If a group fails, read its first failure, fix the cause and repeat that
group. A passing group covers only its own cases.

On each pull request, `.github/workflows/starter-checks.yml` runs both, and
lints the shell scripts and workflows. It runs only in `jimtek/claude-starter`: if you
host your own copy of the template, change that name in the file.
