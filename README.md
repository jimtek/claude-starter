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
   [docs/permissions.md](docs/permissions.md).

## Workflow
`/spec` → `/feature-plan` → `/test-first` (once per task) → `/spec-review` (every
5 tasks, and at the end) → `/retro`

You type each command, and approve each stage before the next begins. The
"Next:" line in CLAUDE.md names the command to run next, so you can pick up in
a new session. Details: [docs/workflow.md](docs/workflow.md).

Type `/test-feature T2` to run only one task's tests.

Type `/handoff` before stopping partway, so the next session can pick up.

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
