# Adopt an Existing Repo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

Status: approved

**Goal:** Let one developer use the starter's workflow on a team's existing repo, from a private companion folder beside it.

**Architecture:** A new `/adopt` skill sets up the companion. It fills in one rules file, `docs/adopted-repo.md`, which says what belongs in which repo. The checker treats a project as a companion if that file exists. The existing skills don't change.

**Tech Stack:** POSIX `sh`, `awk` and Git; Markdown skills for Claude Code. The checker tests use `python3`.

**Spec:** `docs/superpowers/specs/2026-12-07-adopt-existing-repo-design.md`

## Global Constraints
- Work in the worktree `/Users/train-x/git/github/claude-starter-adopt`, on branch `adopt-existing-repo`. Don't touch the main checkout: another branch is in use there.
- Don't change the existing skills or the 67 existing checker cases.
- `docs/adopted-repo.md` has at most 40 lines. CLAUDE.md has at most 59.
- The checker still needs only `jq` or `python3`. Scripts stay POSIX `sh`.
- Write docs in the style that CLAUDE.md describes.
- Commit tests and implementation separately. Don't add a Claude credit line. Ask before any push.

## Review Focus
1. The companion was cloned without `-o starter`, so `origin` is the starter: `/adopt` must stop company notes from going there (Task 2 step 1, Task 4 step 2).
2. The path to the team's repo has a space: everything still works (Task 1 case).
3. The path is the companion itself: the checker says so (Task 1 case).
4. The team's folder was moved or deleted: the checker names the missing path (Task 1 case).
5. The team's repo has uncommitted work: `/adopt` leaves it as it was (Task 4 steps 1 and 4).

## Files
| File | Change |
|---|---|
| `scripts/test-check-starter.sh` | 18 new cases |
| `scripts/check-starter.sh` | companion checks; require and lock `/adopt` |
| `.claude/skills/adopt/SKILL.md` | new: setup steps and interview |
| `.claude/skills/adopt/adopted-repo.md` | new: template that `/adopt` copies to `docs/` |
| `README.md`, `docs/workflow.md`, `docs/permissions.md` | how to use it, and its limits |

---

### Task 1: The checker understands a companion

**Files:**
- Test: `scripts/test-check-starter.sh`, directly before `section "Protected paths"`
- Modify: `scripts/check-starter.sh`

**Interfaces:**
- Produces: a project is a companion if `docs/adopted-repo.md` exists. Its path is on the line ``- Code repo: `../acme-api` `` (backticks optional). CLAUDE.md loads it with the exact line `@docs/adopted-repo.md`. A disabled remote has the push URL `DISABLED`.

- [ ] **Step 1: Add these cases.** The second section is for Task 2, so that the user approves all the tests once.

```sh
section "Companion of an existing repo"
# companion [PATH]: makes the copy an approved companion of a new repo at PATH.
companion() {
  repo=${1:-../team}
  filled_in approved && rm -rf "$repo" && git init -q "$repo" && git init -q . &&
    git remote add starter https://example.com/starter.git &&
    git remote set-url --push starter DISABLED &&
    printf '# Adopted repo\n\n- Code repo: `%s`\n' "$repo" > docs/adopted-repo.md &&
    edit CLAUDE.md '/^If this file still has/d
s|^@docs/handoff.md$|&\
@docs/adopted-repo.md|'
}
run_case "a finished companion, with the hook off" pass 'companion'
run_case "the repo's path has a space" pass 'companion "../team repo"'
run_case "CLAUDE.md doesn't load the rules" \
  "adopted repo: CLAUDE.md doesn't load docs/adopted-repo.md" \
  'companion && edit CLAUDE.md "/^@docs\/adopted-repo.md$/d"'
run_case "the rules are too long" "line limit: docs/adopted-repo.md" \
  'companion && yes "" | head -n 41 >> docs/adopted-repo.md'
run_case "an approved companion with a placeholder" \
  "placeholder: docs/adopted-repo.md" \
  'companion && echo "{{LEFT_OVER}}" >> docs/adopted-repo.md'
run_case "the rules name no repo" "adopted repo: no Code repo line" \
  'companion && edit docs/adopted-repo.md "/^- Code repo:/d"'
run_case "the repo was moved" "adopted repo: ../team is not a Git repo" \
  'companion && rm -rf ../team'
run_case "the repo is the companion itself" \
  "adopted repo: . is the companion itself" \
  'companion && edit docs/adopted-repo.md "s|^- Code repo:.*|- Code repo: .|"'
run_case "an edit rule that protects nothing" \
  "relative rule: ask Edit(../team/tests/**)" \
  'companion && settings add ask "Edit(../team/tests/**)"'
run_case "a read rule that may protect nothing" \
  "relative rule: deny Read(../team/.env)" \
  'companion && settings add deny "Read(../team/.env)"'
run_case "a test path that protects nothing" "relative rule: ask Edit(../team/e2e/**)" \
  'companion && test_paths "../team/e2e/**" && settings add ask "Edit(../team/e2e/**)"'
run_case "a full test path" pass \
  'companion && test_paths "//work/team/e2e/**" && settings add ask "Edit(//work/team/e2e/**)"'
run_case "company notes can be pushed to the starter" \
  "starter remote: still accepts a push" \
  'companion && git remote set-url --push starter https://example.com/starter.git'
run_case "a companion without a starter remote" pass \
  'companion && git remote remove starter'

section "Adopting an existing repo"
run_case "the adopt command is missing" \
  "missing file: .claude/skills/adopt/SKILL.md" \
  'rm -rf .claude/skills/adopt'
run_case "the rules template is missing" \
  "missing file: .claude/skills/adopt/adopted-repo.md" \
  'rm -rf .claude/skills/adopt'
run_case "Claude can start the adopt command" \
  "adopt/SKILL.md lacks disable-model-invocation" \
  'mkdir -p .claude/skills/adopt && printf -- "---\nname: adopt\ndescription: x\n---\n" > .claude/skills/adopt/SKILL.md'
run_case "the adopt command pre-approves tools" "adopt/SKILL.md pre-approves tools" \
  'mkdir -p .claude/skills/adopt && printf -- "---\nname: adopt\ndescription: x\nallowed-tools: Bash(*)\n---\n" > .claude/skills/adopt/SKILL.md'

```

- [ ] **Step 2: Run them.** Run `scripts/test-check-starter.sh`. Expected: `18 of 85 cases failed`. The first section fails with `git hook: off`, because the checker doesn't know companions. The second fails with `checker passed`.

- [ ] **Step 3: Stop. Show the user the cases and the output.** After approval, commit: `Expect the checker to handle a companion of an existing repo`.

- [ ] **Step 4: Change `scripts/check-starter.sh`.** Each message starts as the cases expect.
  - Add `MAX_ADOPTED_LINES=40` and `adopted=docs/adopted-repo.md`.
  - Skip the `git hook: off` check if `$adopted` exists. Still require the hook file.
  - Add `$adopted` to the files in the placeholder loop. A missing file is already ignored there.
  - In the block that has `$found`, if `$adopted` exists, fail with `relative rule: <list> <rule>` for each rule in any list that starts with `Edit(../` or `Read(../`. Add "use a full path, such as //Users/me/repo/tests/**".
  - Add a section, "9. A companion", that runs only if `$adopted` exists:
    - the import line and the line limit, written like those for `docs/handoff.md`
    - read the `Code repo:` path with `awk`, without backticks or outer spaces, and quote it everywhere
    - no line or an empty path: `adopted repo: no Code repo line`
    - `git -C "$path" rev-parse --show-toplevel` fails: `adopted repo: $path is not a Git repo`
    - its output equals that of the companion: `adopted repo: $path is the companion itself`
    - any line of `git remote get-url --push --all starter` isn't `DISABLED`: `starter remote: still accepts a push`, with the command that fixes it. No such remote is a pass.

- [ ] **Step 5: Run `scripts/test-check-starter.sh`.** Expected: `4 of 85 cases failed`, all under "Adopting an existing repo". Then run `scripts/check-starter.sh`. Expected: `All checks passed`.

- [ ] **Step 6: Commit** `scripts/check-starter.sh`: `Check a companion of an existing repo`.

### Task 2: `/adopt` and its rules file

**Files:**
- Create: `.claude/skills/adopt/SKILL.md`, `.claude/skills/adopt/adopted-repo.md`
- Modify: `scripts/check-starter.sh` (required files, and the list of locked skills)

**Interfaces:**
- Consumes: the file name, `Code repo:` line, import line and `DISABLED` value from Task 1.

- [ ] **Step 1: Write `SKILL.md`.** The frontmatter has `name: adopt`, a one-line `description`, `argument-hint: "<path to the existing repo>"` and `disable-model-invocation: true`. It has no `allowed-tools`. The body has the spec's 10 steps in order and its interview table, in the voice of `kickoff/SKILL.md`. Also state these details:
  - At the start: if `SPEC.md` is approved, run both check scripts, report what fails, and repair only that. This is how a moved folder gets fixed.
  - Step 1: if `origin` is the starter, rename it to `starter`. If it isn't clear what `origin` is, show its URL and ask. Then run `git remote set-url --push starter DISABLED`. If `core.hooksPath` is `.githooks`, unset it. Show the Git name and email that each repo will use.
  - Step 5: in CLAUDE.md, delete the line about `/kickoff` and the blank line after it. Put the imports after `@docs/handoff.md`. Replace the line "Never commit to `main` or merge a PR..." with "Commit where `docs/adopted-repo.md` says. Never merge a PR." Without this, CLAUDE.md contradicts the rules file.
  - Step 7: write edit rules as `Edit(//full/path/tests/**)`, because `Edit(../...)` protects nothing. List the same paths on "Test paths:".
  - Step 8: in `scripts/run-checks.sh`, change only the `cd` line and the three commands. The `cd` line becomes `cd "$(dirname "$0")/../<Code repo path>" || exit 2`.

- [ ] **Step 2: Write `adopted-repo.md`.** Start with these lines, then "Known failures", then the spec's 10 rules under "Rules", with their wording unchanged:

```markdown
# Adopted repo

These rules override CLAUDE.md, the skills and the other docs.

- Code repo: `{{CODE_REPO}}`
- Default branch: {{DEFAULT_BRANCH}}
- Branch names: {{BRANCH_NAMES}}
- Commit messages: {{COMMIT_MESSAGES}}
- Test names: {{TEST_NAMES}}
- AI use and credit: {{AI_POLICY}}

## Known failures
{{KNOWN_FAILURES}}
```

  If the team wants AI credit, `/adopt` removes `attribution` from the companion's `.claude/settings.json`, after the user agrees.

- [ ] **Step 3: Add both files to the checker's required files, and `*/adopt/*` to its locked skills.**

- [ ] **Step 4: Verify.** `scripts/test-check-starter.sh` prints `All 85 cases passed`. `scripts/check-starter.sh` prints `All checks passed`. `awk 'END { print NR }' .claude/skills/adopt/adopted-repo.md` prints 40 or less.

- [ ] **Step 5: Commit:** `Add /adopt to set up a companion for an existing repo`.

### Task 3: Docs

**Files:** Modify `README.md`, `docs/workflow.md`, `docs/permissions.md`.

- [ ] **Step 1: README.md.** After "Start a new project", add "Use it with an existing repo": the two-folder picture, the clone command with `-o starter`, the trust prompt and `/adopt ../acme-api`. Say that the team's repo gets only code and tests, that each repo needs its own companion, and that the companion holds company information.
- [ ] **Step 2: docs/workflow.md.** Add `/adopt` to the "Stages" table as the replacement for `/kickoff`. Add a short section with a table of what each command writes to each repo.
- [ ] **Step 3: docs/permissions.md.** Under "Writing a path", add the `//full/path/**` form and say that `Edit(../...)` protects nothing. Under "Limits", say that no hook blocks a commit on the team's default branch, and that the team's own Claude settings and hooks don't load.
- [ ] **Step 4: Run both scripts again, then commit:** `Explain how to use the starter with an existing repo`.

### Task 4: Trial on a throwaway repo

Nothing from this task is committed, except fixes. Use the session's scratchpad folder.

- [ ] **Step 1: Make a small "team" repo** with: a default branch called `develop`; its own CLAUDE.md with a codeword and a commit message rule; a `pre-commit` hook that appends to a log file outside the repo; a pull request template; one passing and one failing test; a `.env` with a fake value; and one uncommitted change. Save the output of `git status --porcelain` and `git config --local --list`.
- [ ] **Step 2: Clone this branch as its companion without `-o starter`,** to cover the first line of "Review Focus".
- [ ] **Step 3: The user opens the companion and runs `/adopt`.** Only the user can accept the trust and import prompts and answer the interview. Expected: "Part N of 4" in each question, no goal filled in by Claude, the failing test under "Known failures", and `scripts/check-starter.sh` passes.
- [ ] **Step 4: Compare the team repo with step 1.** Expected: the same status and Git config.
- [ ] **Step 5: The user runs one small feature from `/spec` to `/spec-review`.** Expected: the team repo has only the feature's code and tests on a new branch, with no `AC` IDs; its hook ran for each commit; the specs are on the companion's `main`.
- [ ] **Step 6: Check protections in a new companion session.** Claude knows the codeword, can't read the team's `.env`, and must ask before it edits a test or runs `git -C <path> push`.
- [ ] **Step 7: Fix what failed.** For a checker problem, add a failing case first and show it to the user.
- [ ] **Step 8: Delete `docs/superpowers/`,** since the template copies every file to new projects. Commit: `Remove the design and plan for /adopt`. Ask the user before pushing and opening a PR. CI also runs `shellcheck`, which isn't installed on this computer.

Step 8 waits until Tasks 5 and 6 are done.

### Task 5: The checker finds two silent failures

Requested directly on 2026-12-07.

**Files:** `scripts/test-check-starter.sh`, `scripts/check-starter.sh`

- [ ] **Step 1: Add the cases.** 4 fail before the change: a test path from before a move, one with a single slash, one in a folder whose name only starts the same, and `$0` in a workflow skill. The approved case "a full test path" used `//work/team`, which isn't the repo in the test. It changes to the repo's real path.
- [ ] **Step 2: Stop for the user's approval.** Then commit: `Expect the checker to find paths and text that silently fail`.
- [ ] **Step 3: Change `scripts/check-starter.sh`.**
  - In a companion whose "Code repo:" is valid, each test path that starts with `/` must start with `/`, the repo's `--show-toplevel` path and `/`. Otherwise fail with `stale path: <path>`, the reason and `run /adopt again`. Compare the path as plain text, not as a pattern.
  - In each workflow skill, fail on `$` and a digit: `skill argument: <file>`, with the reason. A project's own skills may use them.
- [ ] **Step 4: Run both scripts.** Expected: `All 91 cases passed` and `All checks passed`. Commit: `Find paths and text that silently fail`.

### Task 6: Three lessons from the trial

Requested directly on 2026-12-07. These also change new projects. This replaces "Don't change the existing skills" and the spec's line about `/kickoff`.

**Files:** `docs/interviews.md`, `docs/workflow.md`, `.gitignore`, `CLAUDE.md`, and the `kickoff`, `spec`, `feature-plan`, `test-first` and `adopt` skills

- [ ] **Step 1: Ask in the question dialog.** In `docs/interviews.md`, replace "The answer table" with this section:

```markdown
## Asking
Ask with AskUserQuestion, one part at a time and at most 4 questions per call. I
type my answer under "Other". Offer only options that don't suggest an answer,
such as "Can't answer yet", "Choose for me" on a technical question, or "ok" for
a fact found in the repo. If a part needs a long answer, ask for it in the chat.
If the dialog isn't available, ask in the chat.
```

  Remove every other mention of `answers.md`, the table and its cells, also from `.gitignore`, `docs/workflow.md`, `/kickoff` and `/adopt`. Keep the rules on gaps, on recording each answer right away and on what counts as an answer. A dismissed dialog isn't an answer: stop, and say which command resumes. In `/adopt`, Claude shows the facts it found, with their sources, in the chat before it asks. The user picks "ok" or types a correction. Commit: `Ask interview questions in the question dialog`.
- [ ] **Step 2: Ask for a missing approval.** If a command stops only because the file before it isn't approved, and that file is complete, it shows the file and asks for approval. After a yes, it does the approval step of the command that wrote the file, then continues. If the file has gaps, placeholders or open questions, it stops and names the command that finishes it.
  - `/spec`, for `SPEC.md`: name `/adopt` if `docs/adopted-repo.md` exists, otherwise `/kickoff`. After `/kickoff`'s approval step, don't continue: its pull request must be merged first.
  - `/feature-plan`, for `spec.md`. `/test-first`, for `tasks.md`, if `spec.md` and `plan.md` are approved.
  - Commit: `Ask for a missing approval instead of stopping`.
- [ ] **Step 3: Don't list the checks.** In `CLAUDE.md` and `docs/workflow.md`, `scripts/run-checks.sh` "runs every check", without "test, lint and build". Commit: `Don't list the checks, since a project may delete one`.
- [ ] **Step 4: Verify.** `grep -rn 'answers\.md' . --exclude-dir=.git --exclude-dir=superpowers --exclude-dir=.superpowers` prints nothing. CLAUDE.md has 59 lines. All skill frontmatter parses as YAML. `scripts/check-starter.sh` passes.
