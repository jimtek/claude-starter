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
3. Type `/kickoff`. Among other things, it shows which files and folders Claude
   can't read or change. To change them later, see
   [docs/permissions.md](docs/permissions.md). It also sets up a GitHub workflow
   that runs the project's checks on each pull request, unless you say no.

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
accept the trust prompt. Type `/adopt ../acme-api`. `/adopt` reads the team's
repo, asks you questions, and points the checks at it. It replaces `/kickoff`.

- The team's repo gets only code, tests, commits and pull requests. Specs,
  plans, tasks, lessons and notes stay in the companion, which has its own Git
  history.
- Each of the team's repos needs its own companion.
- The companion can hold company information. Keep it local, or back it up only
  where your employer allows. `/adopt` turns off pushing to the `starter`
  remote.
- If you move a folder, open the companion where it is now and type `/adopt
  <path to the team's repo>`. Do this also if both folders moved. `/adopt`
  shows each change first. Then start a new session. Until you do, the rules
  for the team's tests and secret files protect nothing.

Details: [docs/workflow.md](docs/workflow.md#existing-repos).

## Workflow
`/spec` → `/feature-plan` → `/test-first` (once per task) → `/spec-review` (every
5 tasks, and at the end) → `/retro`

You type each command, and approve each stage before the next begins. The
"Next:" line in CLAUDE.md names the command to run next, so you can pick up in
a new session. Details: [docs/workflow.md](docs/workflow.md).

Type `/test-feature T2` to run only one task's tests.

Type `/handoff` before stopping partway, so the next session can pick up.

Type `/create-release v1.0.0` on `main` to publish a version on GitHub.

Run `python3 scripts/pr_usage.py` to estimate the Claude Code tokens used for the
current branch's PR. It saves the result in `pr-usage.md`, which Git ignores.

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
Apply the `starter` lessons from `/retro` here. To change
`scripts/check-starter.sh`, change its tests in `scripts/test-check-starter.sh`
first. Then run both:

    scripts/check-starter.sh
    scripts/test-check-starter.sh

The checker needs `jq` or `python3`; its tests need `python3`.

To change `scripts/pr_usage.py`, change its tests first. Then run
`python3 scripts/test_pr_usage.py`.

On each pull request, `.github/workflows/starter-checks.yml` runs all three, and
lints the shell scripts and workflows. It runs only in `jimtek/claude-starter`: if you
host your own copy of the template, change that name in the file.
