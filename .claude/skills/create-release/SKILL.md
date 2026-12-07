---
name: create-release
description: Publish a version of this repo on GitHub, with a tag and release notes, after the checks pass and I approve it.
argument-hint: "[version, such as v1.2.0]"
disable-model-invocation: true
---

Version I want: $ARGUMENTS

If a step fails, stop and tell me why. Don't switch branches, pull, stash, commit
or change a tag to get past it.

1. Check the state. Run `git fetch origin --tags`, then confirm that:
   - the branch is `main`
   - `git status --porcelain` prints nothing
   - `git rev-parse HEAD` and `git rev-parse origin/main` print the same commit
2. Find the last release: the highest tag of the form `v1.2.3`. Read what changed
   since then, or everything if there isn't one.
   - If I gave a version, it must have that form, be higher than the last release
     and not exist as a tag.
   - If I didn't, suggest one and say why. Raise the first number if people must
     change something to update, the second for new features and the third for
     fixes only. Suggest `v1.0.0` for a first release.
3. Run `scripts/run-checks.sh`, unpiped. It must exit 0.
   If it still has double-brace placeholders, run
   `gh repo view --json isTemplate` instead. If that says `true`, this is the
   starter: run `scripts/check-starter.sh`, `scripts/test-check-starter.sh` and
   `python3 scripts/test_pr_usage.py`, and all must exit 0. If it says `false`,
   tell me to run /kickoff first.
4. Show me the version, the commit, the check results and draft notes: what
   changed for the people who use it, and anything they must do to update. Then
   stop and wait. Typing this command isn't approval to publish: I must say yes
   to what you showed me. If I change anything, show it again.
5. After I say yes, save the notes to a file outside the repo and run:

       gh release create <version> --target <full commit> --title <version> --notes-file <file>

6. Run `git fetch origin --tags` and confirm that
   `git rev-parse '<version>^{commit}'` prints the commit I approved. Give me the
   link to the release.

Never move or delete a published tag: people may already use it. To fix a
release, publish a new version.
