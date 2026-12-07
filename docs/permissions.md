# What Claude can read and change

The rules are in `.claude/settings.json`, under `permissions`. They're in Git,
so everyone who works on the project gets the same rules.

## Kinds of rule

| To make Claude... | Add to the list | Rule |
|---|---|---|
| unable to read or change a path | `deny` | `Read(path)` |
| able to read a path but not change it | `deny` | `Edit(path)` |
| ask you before each change to a path | `ask` | `Edit(path)` |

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
- `.claude/settings.json`, the scripts in `scripts/`, the Git hooks in
  `.githooks/` and GitHub workflows

Claude also asks before running `git push`, or a commit that skips the Git hooks
(`--no-verify`, `-n` or `-an`).

## Commits to main

`.githooks/pre-commit` blocks commits on `main`, whoever makes them. `/kickoff`
turns it on. In every other clone, run this once:

    git config core.hooksPath .githooks

`scripts/check-starter.sh` fails while it's off. It doesn't block a local
`git merge` on `main`. If your GitHub plan has branch protection, turn that on
too.

## Writing a path

| Path | Covers |
|---|---|
| `/ideas/**` | the `ideas` folder at the top of the project, and everything in it |
| `secrets/**` | a `secrets` folder and everything in it |
| `.env`, `*.pem` | files with that name, or that ending, in any folder |
| `~/.aws/**` | a folder in your home folder, and everything in it |

A path that starts with `/` counts from the folder Claude Code was started in,
so start Claude Code in the project folder.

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
`git push` and `--no-verify` asks, and the ask rules for the settings file, the
Git hooks, the scripts and the test paths. To remove one of those, change `scripts/check-starter.sh` and its
tests in `scripts/test-check-starter.sh` as well.

## Rules just for you

Put rules that only apply to you in `.claude/settings.local.json`, which Git
ignores. An allow rule there can't undo a deny rule in `.claude/settings.json`:
to unblock a path, remove its deny rule.

## Limits

These rules reduce mistakes, but they aren't a security boundary:
- A read deny doesn't stop a shell command such as `grep -r`, or a script, from
  reading a file. Keep real secrets outside the project.
- An edit prompt doesn't stop a shell command from changing a test. The diff in
  `/spec-review` is the backstop.
- A push written another way, such as inside `sh -c`, can get past the prompt.
  So can a commit that skips the hooks with other joined options, such as
  `git commit -sn`.
- Tests inside source files, as in Rust, can't be protected by path.
- In `auto` mode, project file edits and commands judged safe run without
  asking. In `dontAsk` mode, anything that would prompt is denied.

`/spec-review` may run `scripts/run-checks.sh` without asking, and nothing
else, so a review run with `claude -p` can run the checks. If it can't, pass
`--allowedTools "Bash(scripts/run-checks.sh)"` to `claude -p`.

For protection enforced by the operating system, look into Claude Code
sandboxing.
