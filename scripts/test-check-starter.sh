#!/bin/sh
# Tests scripts/check-starter.sh. Each case copies the files the checker reads
# to a temporary folder, changes one thing and runs the checker on the copy.
# Needs python3. Colors show only in a terminal; set NO_COLOR to turn them off.
# Each case's change is in single quotes on purpose: run_case runs it later.
# shellcheck disable=SC2016
cd "$(dirname "$0")/.." || exit 2
command -v python3 >/dev/null 2>&1 || { echo "Needs python3"; exit 2; }
# The review worker sets these for the code under review. Each case sets its own.
unset ANCHOR_TEAM_TEST_PATHS ANCHOR_PATH_HISTORY ANCHOR_UPGRADE_COMMIT

# Match a literal substring of a section or case name. No arguments runs all cases.
case_filter=''
case_driver=no
case ${1-} in
  --list | --shard | --jobs) exec python3 -B scripts/checker_jobs.py "$@" ;;
  --case-stream) case_driver=yes; shift ;;
esac
if [ "$#" -ne 0 ]; then
  if [ "$#" -ne 2 ] || [ "$1" != --match ] || [ -z "$2" ]; then
    echo "Usage: $0 [--match 'section or case text']" >&2
    exit 2
  fi
  case_filter=$2
fi

tmp=$(mktemp -d) || exit 2
trap 'rm -rf "$tmp"' EXIT
trap 'exit 130' INT TERM
copy=$tmp/copy
passed=0
failed=0

if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
  green=$(printf '\033[32m') red=$(printf '\033[31m')
  bold=$(printf '\033[1m') reset=$(printf '\033[0m')
else
  green='' red='' bold='' reset=''
fi

fresh() {
  rm -rf "$copy" && mkdir -p "$copy/.claude" "$copy/tests" || return 1
  for p in README.md CLAUDE.md SPEC.md REVIEW.md .gitignore docs specs scripts \
    tests/README.md .anchor .claude/settings.json .claude/skills .githooks; do
    if [ -e "$p" ]; then cp -Rp "$p" "$copy/$p" || return 1; fi
  done
}

# Helpers for the changes. Each runs inside the copy.

# edit FILE SED-SCRIPT
edit() { sed "$2" "$1" > "$1.tmp" && mv "$1.tmp" "$1"; }

# settings add LIST RULE | drop RULE | drop-edits
settings() {
  python3 -I -c '
import json, sys
op, args = sys.argv[1], sys.argv[2:]
if op not in ("add", "drop", "drop-edits"):
    sys.exit("unknown settings change: " + op)
path = ".claude/settings.json"
with open(path) as f:
    data = json.load(f)
lists = data.setdefault("permissions", {})

def keep(rule):
    if op == "drop":
        return rule != args[0]
    return not rule.startswith("Edit(")

if op == "add":
    lists.setdefault(args[0], []).append(args[1])
else:
    for name, rules in lists.items():
        if isinstance(rules, list):
            lists[name] = [r for r in rules if keep(r)]
with open(path, "w") as f:
    json.dump(data, f, indent=2)
' "$@"
}

# test_paths VALUE: sets the "Test paths:" line in CLAUDE.md, or removes it
# if VALUE is empty.
test_paths() {
  awk -v value="$1" '
    /^- Test paths:/ { next }
    { print }
    /^## Commands/ && value != "" { print "- Test paths: " value }
  ' CLAUDE.md > CLAUDE.md.tmp && mv CLAUDE.md.tmp CLAUDE.md
}

# skill_field SKILL KEY VALUE: sets a frontmatter field in a skill.
skill_field() {
  f=.claude/skills/$1/SKILL.md
  awk -v key="$2" -v value="$3" '
    index($0, key ":") == 1 { next }
    { print }
    /^name:/ { print key ": " value }
  ' "$f" > "$f.tmp" && mv "$f.tmp" "$f"
}

# feature SPEC PLAN TASKS [CRITERIA...]: writes a feature folder with these
# statuses, criteria AC1 and AC2, and one task per CRITERIA argument.
feature() {
  d=specs/999-fixture
  mkdir -p "$d" || return 1
  cat > "$d/spec.md" <<EOF
# 999: Fixture

Status: $1

## Behavior
Mentioning AC7 here doesn't add a criterion.

## Acceptance criteria
- AC1: Given one word, when counted, then the result is 1.
  - Examples: "a" gives 1; " a " gives 1
- AC2: Given no words, when counted, then the result is 0.
EOF
  printf '# 999: plan\n\nStatus: %s\n' "$2" > "$d/plan.md"
  printf '# 999: tasks\n\nStatus: %s\n' "$3" > "$d/tasks.md"
  shift 3
  n=0
  for criteria; do
    n=$((n + 1))
    printf '\n## T%s: Fixture task\n- Criteria: %s\n- Test commit: none\n- Done: no\n' \
      "$n" "$criteria" >> "$d/tasks.md"
  done
}

# Reporting.

started=''
section() {
  section_name=$1
  case "$section_name" in *"$case_filter"*) ;; *) return 0 ;; esac
  if [ -n "$started" ]; then echo; fi
  started=1
  printf '%s%s%s\n' "$bold" "$1" "$reset"
}

selected() {
  if [ "$case_driver" = yes ]; then
    printf '%s\0%s\0' "$section_name" "$1" >&3 || exit 2
    IFS= read -r decision <&4 || exit 2
    case $decision in run) return 0 ;; skip) return 1 ;; *) exit 2 ;; esac
  fi
  case "$section_name" in *"$case_filter"*) return 0 ;; esac
  case "$1" in *"$case_filter"*) return 0 ;; *) return 1 ;; esac
}

pass_case() {
  passed=$((passed + 1))
  printf '  %sPASS%s  %s\n' "$green" "$reset" "$1"
}

# fail_case NAME EXPECTED ACTUAL [OUTPUT-FILE]
fail_case() {
  failed=$((failed + 1))
  printf '  %sFAIL%s  %s\n' "$red" "$reset" "$1"
  printf '        expected: %s\n' "$2"
  printf '        actual:   %s\n' "$3"
  if [ -n "${4:-}" ]; then sed 's/^/                    /' "$4"; fi
}

# run_case NAME EXPECTED CHANGE: applies CHANGE to a fresh copy and runs the
# checker. EXPECTED is "pass", or text the checker's failure output must contain.
run_case() {
  selected "$1" || return 0
  name=$1 expected=$2 change=$3
  fresh || { echo "ERROR cannot copy the starter"; exit 2; }
  if ! (cd "$copy" && eval "$change") > "$tmp/change.out" 2>&1; then
    fail_case "$name" "this case's change to the copy works" "it failed:" \
      "$tmp/change.out"
    return
  fi
  "$copy/scripts/check-starter.sh" > "$tmp/check.out" 2>&1
  code=$?
  if [ "$expected" = pass ]; then
    if [ "$code" -eq 0 ]; then
      pass_case "$name"
    else
      fail_case "$name" "checker passes" "checker failed:" "$tmp/check.out"
    fi
  elif [ "$code" -eq 0 ]; then
    fail_case "$name" "checker fails with \"$expected\"" "checker passed"
  elif grep -Fq -- "$expected" "$tmp/check.out"; then
    pass_case "$name"
  else
    fail_case "$name" "checker fails with \"$expected\"" \
      "checker failed for other reasons:" "$tmp/check.out"
  fi
}

section "Existing checks"
run_case "the unchanged starter" pass ':'
run_case "a required file is missing" "missing file: docs/workflow.md" \
  'rm docs/workflow.md'
run_case "the permissions guide is missing" "missing file: docs/permissions.md" \
  'rm -f docs/permissions.md'
run_case "settings.json is not JSON" "settings parse:" \
  'printf "{" > .claude/settings.json'
run_case "a skill has no description" "anchor/SKILL.md has no description" \
  'edit .claude/skills/anchor/SKILL.md "/^description:/d"'
run_case "something is pre-approved" "allow list is not empty" \
  'settings add allow "Bash(ls *)"'
run_case "secret files can be read" "missing deny Read(.env)" \
  'settings drop "Read(.env)"'
run_case "Claude can read ideas/" "missing deny Read(/ideas/**)" \
  'settings drop "Read(/ideas/**)"'
run_case "pushing doesn't ask" "missing ask Bash(git push *)" \
  'settings drop "Bash(git push *)"'
run_case "Claude can merge a pull request" "missing deny Bash(gh pr merge *)" \
  'settings drop "Bash(gh pr merge *)"'
run_case "Claude can merge through the GitHub API" \
  "missing deny Bash(gh api *pulls/*/merge*)" \
  'settings drop "Bash(gh api *pulls/*/merge*)"'
for rule in 'Bash(gh pr create)' 'Bash(gh pr create *)'; do
  run_case "creating a PR asks ($rule)" "missing ask $rule" "settings drop '$rule'"
done
run_case "publishing a release doesn't ask" \
  "missing ask Bash(gh release create *)" \
  'settings drop "Bash(gh release create *)"'
run_case "CLAUDE.md is too long" "line limit:" \
  'yes "" | head -n 60 >> CLAUDE.md'

run_case "the interview guide is missing" "missing file: docs/interviews.md" \
  'rm -f docs/interviews.md'

section "Risk policy"
run_case "an older project without risk policy" pass 'rm -rf .anchor'
run_case "invalid risk policy" "risk policy:" \
  'mkdir -p .anchor && echo "{}" > .anchor/risk-policy.json'
run_case "risk policy edits need permission" "Edit(/.anchor/**)" \
  'mkdir -p .anchor && settings drop "Edit(/.anchor/**)"'
run_case "risk reporter edits need permission" "Edit(/scripts/check-risk.sh)" \
  'settings drop "Edit(/scripts/check-risk.sh)"'

section "Git hook"
run_case "the hook is missing" "missing file: .githooks/pre-commit" \
  'rm -rf .githooks'
run_case "the hook is not executable" "not executable: .githooks/pre-commit" \
  'mkdir -p .githooks && printf "#!/bin/sh\n" > .githooks/pre-commit && chmod -x .githooks/pre-commit'
run_case "the hook is off in this clone" "git hook: off" \
  'git init -q . && git config core.hooksPath other'
run_case "the hook is on in this clone" pass \
  'git init -q . && git config core.hooksPath .githooks'
run_case "skipping the hook doesn't ask" "missing ask Bash(git *--no-verify*)" \
  'settings drop "Bash(git *--no-verify*)"'
run_case "nothing protects the hook" "Edit(/.githooks/**) has no ask or deny rule" \
  'settings drop "Edit(/.githooks/**)"'

# hook_case NAME EXPECTED BRANCH: commits on BRANCH in a new repo with the hook
# on. EXPECTED is "allowed" or "blocked".
hook_case() {
  selected "$1" || return 0
  fresh || { echo "ERROR cannot copy the starter"; exit 2; }
  if ! (cd "$copy" && git init -q . && git symbolic-ref HEAD "refs/heads/$3" &&
    git config core.hooksPath .githooks && git config user.name Test &&
    git config user.email test@example.com && git config commit.gpgsign false &&
    git add README.md) > "$tmp/change.out" 2>&1; then
    fail_case "$1" "the test repo is set up" "it failed:" "$tmp/change.out"
    return
  fi
  if (cd "$copy" && git commit -qm test) > "$tmp/check.out" 2>&1; then
    actual=allowed
  elif grep -q '^Blocked:' "$tmp/check.out"; then
    actual=blocked
  else
    actual="failed for another reason:"
  fi
  if [ "$actual" = "$2" ]; then
    pass_case "$1"
  else
    fail_case "$1" "$2" "$actual" "$tmp/check.out"
  fi
}
hook_case "a commit on main" blocked main
hook_case "a commit on a branch" allowed feature
hook_case "a commit on a branch that only starts with main" allowed main-menu

section "Local review"
run_case "the local review worker is missing" "missing file: scripts/anchor_worker.py" \
  'rm -f scripts/anchor_worker.py'
run_case "the local review instructions are missing" "local review: missing mode guidance" \
  'edit .claude/skills/anchor/help.md "/Local final reviews/d"'
run_case "the local review suite is omitted" "local review: missing controller tests" \
  'edit scripts/run-checks.sh "/test_anchor_local.py/d" && chmod +x scripts/run-checks.sh'
run_case "the local review controller is unprotected" "protected path: Edit(/scripts/anchor_local.py)" \
  'settings drop "Edit(/scripts/anchor_local.py)"'

section "Check script"
run_case "run-checks.sh is missing" "missing file: scripts/run-checks.sh" \
  'rm -f scripts/run-checks.sh'
run_case "run-checks.sh is not executable" \
  "not executable: scripts/run-checks.sh" \
  'printf "#!/bin/sh\n" > scripts/run-checks.sh && chmod -x scripts/run-checks.sh'

section "Finished setup"
# filled_in STATUS: fills in every placeholder and sets SPEC.md's status.
filled_in() {
  for f in CLAUDE.md SPEC.md REVIEW.md scripts/run-checks.sh; do
    sed 's/{{[A-Z_]*}}/filled in/g' "$f" > "$f.new" && cat "$f.new" > "$f" &&
      rm "$f.new" || return 1
  done
  edit SPEC.md "s/^Status:.*/Status: $1/"
}
run_case "an approved project with everything filled in" pass \
  'filled_in approved'
for f in CLAUDE.md SPEC.md REVIEW.md scripts/run-checks.sh; do
  run_case "an approved project with a placeholder in $f" \
    "placeholder: $f" "filled_in approved && echo '# {{LEFT_OVER}}' >> $f"
done
run_case "a draft project with a placeholder" pass \
  'filled_in draft && echo "# {{LEFT_OVER}}" >> SPEC.md'
# starter_workflow: adds the workflow that tests the template itself.
starter_workflow() {
  mkdir -p .github/workflows &&
    echo 'name: Starter checks' > .github/workflows/starter-checks.yml
}
run_case "an approved project with the starter's own workflow" \
  "starter workflow:" 'filled_in approved && starter_workflow'
run_case "the starter with its own workflow" pass 'starter_workflow'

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
# Render the same rules file that adoption supplies to the companion.
render_known_failures() {
  python3 -I - "$1" <<'PY'
from pathlib import Path
import sys

rules = Path(".claude/skills/anchor/adopted-repo.md").read_text()
failures = [f"- Test {n} fails on main" for n in range(1, int(sys.argv[1]) + 1)]
answers = {
    "CODE_REPO": "../team", "DEFAULT_BRANCH": "main", "BRANCH_NAMES": "feat/*",
    "COMMIT_MESSAGES": "Imperative", "TEST_NAMES": "Behavior", "AI_POLICY": "Allowed",
    "KNOWN_FAILURES": "\n".join(failures) or "None",
}
for key, value in answers.items():
    rules = rules.replace("{{" + key + "}}", value)
path = Path("docs/adopted-repo.md")
path.write_text(rules)
rendered = path.read_text()
records = rendered.split("## Known failures\n")[1].split("\n## Rules")[0].strip().splitlines()
assert records == (failures or ["None"])
assert "@docs/adopted-repo.md" in Path("CLAUDE.md").read_text().splitlines()
assert "pair each team worktree with its own companion copy" in rendered
assert "Save progress once on companion main" in rendered
PY
}

run_case "known failures from none to two" pass \
  'companion && render_known_failures 0 && scripts/check-starter.sh && render_known_failures 2'
run_case "known failures from one to three" pass \
  'companion && render_known_failures 1 && scripts/check-starter.sh && render_known_failures 3'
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
# full_test_path PATH: makes PATH the only test path, with a matching ask rule.
full_test_path() { test_paths "$1" && settings add ask "Edit($1)"; }
run_case "a full test path" pass \
  'companion && full_test_path "/$(git -C ../team rev-parse --show-toplevel)/e2e/**"'
run_case "a full test path, and the repo's path has a space" pass \
  'companion "../team repo" && full_test_path "/$(git -C "../team repo" rev-parse --show-toplevel)/e2e/**"'
run_case "both folders moved, so a test path is out of date" \
  "stale path: //old/team/e2e/**" \
  'companion && full_test_path "//old/team/e2e/**"'
run_case "a full test path with one slash" "stale path: /" \
  'companion && full_test_path "$(git -C ../team rev-parse --show-toplevel)/e2e/**"'
run_case "a test path in a folder whose name only starts the same" "stale path: //" \
  'companion && full_test_path "/$(git -C ../team rev-parse --show-toplevel)-old/e2e/**"'
run_case "company notes can be pushed to the starter" \
  "starter remote: still accepts a push" \
  'companion && git remote set-url --push starter https://example.com/starter.git'
run_case "a companion without a starter remote" pass \
  'companion && git remote remove starter'

section "Portable validation"
# Exercise the real runner in a disposable project. A diagnostic failure also
# exits nonzero, so check that the project command never started.
unreadable_blocks_project() {
  file=$1
  edit scripts/run-checks.sh 's/{{TEST_COMMAND}}/touch project-ran/; /{{[A-Z_]*}}/d' &&
    chmod +x scripts/run-checks.sh && filled_in approved && chmod 000 "$file" || return 1
  if [ -r "$file" ]; then
    echo "Run this case as a user who cannot read a mode 000 file" >&2
    return 1
  fi
  result=0
  scripts/run-checks.sh > "$tmp/project.out" 2>&1 || result=$?
  chmod u+r "$file" || return 1
  if [ "$result" -ne 1 ] || [ -e project-ran ] ||
      ! grep -Fq "unreadable file: $file" "$tmp/project.out" ||
      ! grep -Fqx '== workflow exit code: 1' "$tmp/project.out"; then
    cat "$tmp/project.out"
    return 1
  fi
  scripts/run-checks.sh && [ -f project-ran ]
}

run_case "unreadable feature tasks block project checks" pass \
  'feature approved approved approved AC1 AC2 && unreadable_blocks_project "$d/tasks.md"'
run_case "unreadable handoff blocks project checks" pass \
  'unreadable_blocks_project docs/handoff.md'
# A record in a folder that cannot be listed or searched is not absent.
unreachable_folder_blocks_project() {
  folder=$1 mode=$2
  edit scripts/run-checks.sh 's/{{TEST_COMMAND}}/touch project-ran/; /{{[A-Z_]*}}/d' &&
    chmod +x scripts/run-checks.sh && filled_in approved && chmod "$mode" "$folder" || return 1
  if [ -r "$folder" ] && [ -x "$folder" ]; then
    echo "Run this case as a user who is denied by a mode $mode folder" >&2
    return 1
  fi
  result=0
  scripts/run-checks.sh > "$tmp/project.out" 2>&1 || result=$?
  chmod 755 "$folder" || return 1
  if [ "$result" -ne 1 ] || [ -e project-ran ] ||
      ! grep -Fq "unreadable folder: $folder" "$tmp/project.out" ||
      ! grep -Fqx '== workflow exit code: 1' "$tmp/project.out"; then
    cat "$tmp/project.out"
    return 1
  fi
  scripts/run-checks.sh && [ -f project-ran ]
}
run_case "feature folder without access blocks project checks" pass \
  'feature approved approved approved AC1 AC2 && unreachable_folder_blocks_project "$d" 000'
run_case "feature folder without search access blocks project checks" pass \
  'feature approved approved approved AC1 AC2 && unreachable_folder_blocks_project "$d" 600'
run_case "unlisted specs folder blocks project checks" pass \
  'feature approved approved approved AC1 AC2 && unreachable_folder_blocks_project specs 311'
# The checker also looks for optional records in these folders.
for folder in .anchor .agents .github .github/workflows; do
  run_case "optional folder $folder without access blocks project checks" pass \
    "mkdir -p .agents/skills .github/workflows && unreachable_folder_blocks_project $folder 000"
done
# A link that cannot be followed is not an absent record. The retry needs
# a link that can be followed again, or no link.
unresolved_link_blocks_project() {
  path=$1 cause=$2
  edit scripts/run-checks.sh 's/{{TEST_COMMAND}}/touch project-ran/; /{{[A-Z_]*}}/d' &&
    chmod +x scripts/run-checks.sh && filled_in approved &&
    mkdir -p "$(dirname "$path")" || return 1
  name=$(basename "$path")
  if [ "$cause" = denied ]; then
    mkdir "$path.hidden" && mv "$path" "$path.hidden/kept" &&
      ln -s "$name.hidden/kept" "$path" && chmod 000 "$path.hidden" || return 1
    if [ -e "$path" ]; then
      echo "Run this case as a user who is denied by a mode 000 folder" >&2
      return 1
    fi
  else
    if [ -e "$path" ]; then mv "$path" "$path.kept" || return 1; fi
    ln -s "$name.missing" "$path" || return 1
  fi
  result=0
  scripts/run-checks.sh > "$tmp/project.out" 2>&1 || result=$?
  if [ "$cause" = denied ]; then
    chmod 755 "$path.hidden" || return 1
  else
    rm "$path" || return 1
    if [ -e "$path.kept" ]; then ln -s "$name.kept" "$path" || return 1; fi
  fi
  if [ "$result" -ne 1 ] || [ -e project-ran ] ||
      ! grep -Fq "unreadable link: $path" "$tmp/project.out" ||
      ! grep -Fqx '== workflow exit code: 1' "$tmp/project.out"; then
    cat "$tmp/project.out"
    return 1
  fi
  scripts/run-checks.sh && [ -f project-ran ]
}
for path in .anchor .anchor/risk-policy.json .agents .agents/skills .github .github/workflows \
  .github/workflows/starter-checks.yml docs/adopted-repo.md specs/998-linked \
  specs/999-fixture specs/999-fixture/tasks.md .claude/skills/extra .claude/skills/extra/SKILL.md; do
  run_case "link $path that cannot be followed blocks project checks" pass \
    "feature approved approved approved AC1 AC2 && unresolved_link_blocks_project $path missing"
done
run_case "link .anchor into a folder without access blocks project checks" pass \
  'unresolved_link_blocks_project .anchor denied'
# The checks read every folder in the skill trees.
for folder in .claude/skills/extra .claude/skills/extra/deep .agents/skills/other; do
  run_case "skill folder $folder without search access blocks project checks" pass \
    "mkdir -p .claude/skills/extra/deep .agents/skills/other && unreachable_folder_blocks_project $folder 600"
done
# A linked folder hides its records in the same way as a real folder.
for mode in 600 000; do
  run_case "linked skill folder without access blocks project checks at mode $mode" pass \
    "mkdir -p held/extra && ln -s ../../held/extra .claude/skills/extra &&
     unreachable_folder_blocks_project .claude/skills/extra $mode"
  run_case "linked feature folder without access blocks project checks at mode $mode" pass \
    "feature approved approved approved AC1 AC2 && mv specs/999-fixture held-feature &&
     ln -s ../held-feature specs/999-fixture && unreachable_folder_blocks_project specs/999-fixture $mode"
done
run_case "skill folder without any access blocks project checks" pass \
  'mkdir -p .claude/skills/extra && unreachable_folder_blocks_project .claude/skills/extra 000'

# Run inside a fresh case. The normal checker then verifies the clone result.
portable_result() {
  result=0
  scripts/check-starter.sh --portable > "$tmp/portable.out" 2>&1 || result=$?
  if [ "$result" != "$1" ] ||
      { [ "$#" -gt 1 ] && ! grep -Fq "$2" "$tmp/portable.out"; }; then
    printf 'Expected portable exit %s (%s), got %s\n' "$1" "${2-}" "$result"
    cat "$tmp/portable.out"
    return 1
  fi
}

run_case "portable validation in a fresh clone" pass \
  'git init -q . && git config core.hooksPath other && portable_result 0 &&
   mv .githooks/pre-commit saved-hook && portable_result 1 "missing file: .githooks/pre-commit" &&
   mv saved-hook .githooks/pre-commit && portable_result 0 &&
   mv scripts/test_anchor_local.py saved-suite && portable_result 0 &&
   mv saved-suite scripts/test_anchor_local.py && git config core.hooksPath .githooks'
run_case "portable validation in a relocated companion" "stale path: //old/team" \
  'companion && full_test_path "//old/team/e2e/**" &&
   git remote set-url --push starter https://example.com/starter.git &&
   portable_result 0 && grep -Fq "//old/team/e2e/**" CLAUDE.md &&
   settings drop "Edit(//old/team/e2e/**)" && portable_result 1 "protected path:" &&
   settings add ask "Edit(//old/team/e2e/**)" && portable_result 0 &&
   mv ../team ../elsewhere && portable_result 1 "not a Git repo" &&
   mv ../elsewhere ../team && portable_result 0'
run_case "portable diagnostic status" pass \
  'cp docs/handoff.md original && yes line | head -n 41 > docs/handoff.md &&
   portable_result 3 "line limit: docs/handoff.md" &&
   settings drop "Edit(/.githooks/**)" && portable_result 1 "protected path:" &&
   settings add ask "Edit(/.githooks/**)" && portable_result 3 &&
   feature draft approved draft AC1 && portable_result 1 "approval order:" &&
   feature approved approved approved AC1 && portable_result 1 "criteria coverage:" &&
   feature approved approved approved AC1 AC2 && portable_result 3 &&
   mv original docs/handoff.md && portable_result 0'

section "The /anchor command"
# typed_commands: prints the name of every command this repo lets a user type.
typed_commands() {
  for f in .claude/skills/*/SKILL.md .claude/commands/*.md; do
    if [ -f "$f" ] && ! grep -q '^user-invocable: false$' "$f"; then
      sed -n 's/^name: *//p' "$f"
    fi
  done
}
typed_case="/anchor is the only command a user can type"
if selected "$typed_case"; then
  typed=$(typed_commands)
  if [ "$typed" = anchor ]; then
    pass_case "$typed_case"
  else
    fail_case "$typed_case" anchor "$(echo "$typed" | tr '\n' ' ')"
  fi
fi
for pair in setup/kickoff spec-feature/brief plan-feature/chart build-feature/build \
  test-feature/test spec-review/review security-review/security \
  diagnose/investigate feedback/triage-feedback explain/explain-me lesson-learned/log retro/debrief handoff/relay \
  open-pr/pr create-release/release upgrade/upgrade-starter help/-h; do
  action=${pair%/*} alias=${pair#*/}
  run_case "$pair isn't in the menu" "anchor menu: no line for $action / $alias" \
    "edit .claude/skills/anchor/SKILL.md '/^    $action  *\/ /d'"
  run_case "$pair has no detailed help" "anchor help: no section for $action / $alias" \
    "edit .claude/skills/anchor/help.md '/^## $action \/ /d'"
done
for handler in setup brief chart build test review security diagnose feedback explain log retro handoff pr release upgrade; do
  run_case "$handler has no instructions" "anchor action: no instructions" \
    "rm -f .claude/skills/anchor/actions/$handler.md"
done
run_case "two files could handle open-pr" "anchor action: ambiguous instructions for open-pr / pr" \
  'touch .claude/skills/anchor/actions/open-pr.md'
run_case "the detailed help is missing" "missing file: .claude/skills/anchor/help.md" \
  'rm -f .claude/skills/anchor/help.md'
run_case "the diagram rules are missing" "missing file: .claude/skills/anchor/diagrams.md" \
  'rm -f .claude/skills/anchor/diagrams.md'
run_case "the steps for an existing repo are missing" \
  "missing file: .claude/skills/anchor/actions/adopt.md" \
  'rm -f .claude/skills/anchor/actions/adopt.md'
run_case "the rules template is missing" \
  "missing file: .claude/skills/anchor/adopted-repo.md" \
  'rm -f .claude/skills/anchor/adopted-repo.md'
run_case "Claude can start /anchor" "anchor/SKILL.md lacks disable-model-invocation" \
  'edit .claude/skills/anchor/SKILL.md "/^disable-model-invocation:/d"'
run_case "the reviewer is a second command" "spec-review/SKILL.md lacks user-invocable: false" \
  'edit .claude/skills/spec-review/SKILL.md "/^user-invocable:/d"'
run_case "/anchor can't start the reviewer" \
  "spec-review/SKILL.md has disable-model-invocation" \
  'skill_field spec-review disable-model-invocation true'

section "Protected paths"
for path in /.claude/settings.json /scripts/check-starter.sh \
  /scripts/run-checks.sh /scripts/test-check-starter.sh; do
  run_case "nothing protects $path" "Edit($path) has no ask or deny rule" \
    "settings drop 'Edit($path)'"
done
run_case "every Edit rule is removed" "has no ask or deny rule" \
  'settings drop-edits'
run_case "CLAUDE.md has no Test paths line" "CLAUDE.md has no Test paths line" \
  'test_paths ""'
run_case "a test path has no rule" "Edit(e2e/**) has no ask or deny rule" \
  'test_paths "tests/**, e2e/**"'
run_case "several test paths, all protected" pass \
  'test_paths "tests/**, *.test.*, package.json"'
run_case "a test path is denied, not asked" pass \
  'test_paths "tests/**"; settings drop "Edit(tests/**)"; settings add deny "Edit(tests/**)"'

section "Skill grants"
run_case "/anchor pre-approves more than starting the reviewer" \
  "anchor/SKILL.md may pre-approve only Skill(spec-review)" \
  'skill_field anchor allowed-tools "Skill(spec-review), Bash(*)"'
run_case "/anchor pre-approves tools in a list" \
  "anchor/SKILL.md may pre-approve only Skill(spec-review)" \
  'skill_field anchor allowed-tools "\n  - Bash(*)"'
run_case "the reviewer may run more than the checks" \
  "spec-review/SKILL.md may pre-approve only Bash(scripts/run-checks.sh)" \
  'skill_field spec-review allowed-tools "Bash(*)"'
run_case "the reviewer may run the checks" pass \
  'skill_field spec-review allowed-tools "Bash(scripts/run-checks.sh)"'

section "Skill headers"
run_case "a header value has a colon and no quotes" \
  "skill header: .claude/skills/spec-review/SKILL.md: description" \
  'skill_field spec-review description "Review the work: spec, bugs and tests"'
run_case "a header value ends with a colon" "spec-review/SKILL.md: description" \
  'skill_field spec-review description "Review the work:"'
run_case "a colon is on the second line of a value" "spec-review/SKILL.md: description" \
  'skill_field spec-review description "Review\n  the work: all of it"'
run_case "a header value has text after its quotes" "spec-review/SKILL.md: argument-hint" \
  'skill_field spec-review argument-hint "\"[spec folder]\" or none"'
run_case "a header value has text after its brackets" "spec-review/SKILL.md: argument-hint" \
  'skill_field spec-review argument-hint "[spec] [task]"'
run_case "a header value has no closing quote" "spec-review/SKILL.md: description" \
  'skill_field spec-review description "\"Review the work"'
run_case "a header value starts with a reserved character" "spec-review/SKILL.md: description" \
  'skill_field spec-review description "@me reviews the work"'
run_case "a header line has no space after its key" "spec-review/SKILL.md: model:opus" \
  'edit .claude/skills/spec-review/SKILL.md "s/^context:/model:opus\\
context:/"'
run_case "a project's own skill has an invalid header" "own/SKILL.md: description" \
  'mkdir .claude/skills/own && printf -- "---\nname: own\ndescription: Do this: now\n---\n" > .claude/skills/own/SKILL.md'
run_case "colons that are valid" pass \
  'skill_field spec-review description "Review at 10:30, see https://example.com" &&
   skill_field spec-review argument-hint "\"a: \\\\\"b\\\\\"\" # note: fine"'
run_case "other valid header values" pass \
  'mkdir .claude/skills/own && cat > .claude/skills/own/SKILL.md <<EOF
---
# note: a comment
name: '"'own'"'
description: >-
  Do this: now.

  Then: that.
argument-hint: [file]
when_to_use: "Use it
  for this: that"
allowed-tools:
  - Read
  - Bash(ls *)
paths:
- src/**
---
EOF'

section "Skill arguments"
run_case "a workflow skill has text that Claude Code replaces" \
  "skill argument: .claude/skills/anchor/SKILL.md" \
  'echo "Run dirname \$0." >> .claude/skills/anchor/SKILL.md'
run_case "a project's own skill uses an argument" pass \
  'mkdir .claude/skills/own && printf -- "---\nname: own\ndescription: x\n---\nOpen \$0.\n" > .claude/skills/own/SKILL.md'

section "Review guide"
run_case "the review guide is missing" "missing file: REVIEW.md" \
  'rm -f REVIEW.md'
run_case "the review guide is too long" "line limit: REVIEW.md" \
  'yes "" | head -n 41 >> REVIEW.md'
run_case "the reviewer doesn't read the guide" \
  "review guide: /anchor review doesn't read REVIEW.md" \
  'edit .claude/skills/spec-review/SKILL.md "/REVIEW.md/d"'

section "Review policy"
run_case "second severity scale fails" \
  "severity scale: .claude/skills/anchor/actions/feedback.md" \
  'scale=$(sed -n "/^| Severity | Name |/,/^$/p" .claude/skills/spec-review/SKILL.md) &&
   [ -n "$scale" ] &&
   printf "\n%s\n" "$scale" >> .claude/skills/anchor/actions/feedback.md'
run_case "labeled severity rows fail" \
  "severity scale: .claude/skills/anchor/actions/feedback.md" \
  'for n in 0 1 2 3 4; do
     printf "| Severity **P%s** | Level %s | Consequence |\n" "$n" "$n"
   done >> .claude/skills/anchor/actions/feedback.md'
run_case "severity in a later column fails" \
  "severity scale: .agents/skills/other/policy.md" \
  'mkdir -p .agents/skills/other &&
   for n in 0 1 2 3 4; do
     printf "| Level %s | P%s | Consequence |\n" "$n" "$n"
   done > .agents/skills/other/policy.md'
run_case "individual severity examples and references pass" pass \
  'printf "\n| Severity P0 | Critical |\n| Major | P1 |\nSee P0, P1, P2, P3 and P4.\n" >> .claude/skills/anchor/actions/feedback.md'
for dir in .claude/skills .agents/skills; do
  run_case "combined severity definitions fail in $dir" "severity scale: $dir/other/levels.md" \
    "mkdir -p $dir/other && cat > $dir/other/levels.md <<'EOF'
| Level | Effect |
| --- | --- |
| **P0 (Critical)** | Severe loss |
| P1 (Major) | Failure |
| P2 (Moderate) | Workaround |
| P3 (Minor) | Optional |
| P4 (Noise) | Style |
EOF"
done
run_case "mixed severity presentations form one scale" \
  "severity scale: .claude/skills/anchor/actions/feedback.md" \
  'cat >> .claude/skills/anchor/actions/feedback.md <<EOF

### Critical (P0)
Loss of data.
1. **Major** — P1 — unavailable
- [P2](guide.md) **Moderate**
> P3 — Minor
<em>P4</em> Noise
EOF'
run_case "references alone do not define a scale" pass \
  'for n in 0 1 2 3 4; do
     printf "See the policy for P%s.\\n" "$n"
   done >> .claude/skills/anchor/actions/feedback.md'

for dir in .claude/skills .agents/skills; do
  run_case "transposed severity definitions fail in $dir" "severity scale: $dir/other/scale.md" \
    "mkdir -p $dir/other && cat > $dir/other/scale.md <<'EOF'
| Severity | P3 | **P0** | P4 | P1 | P2 |
| --- | --- | --- | --- | --- | --- |
| Name | Minor | Critical | Noise | Major | Moderate |
| Impact | Optional | Loss | Style | Failure | Workaround |
EOF"
  run_case "level-first references pass in $dir" pass \
    "mkdir -p $dir/other && cat > $dir/other/links.md <<'EOF'
- [P0](guide.md) — see the shared policy
- [P1](guide.md) — see the shared policy
- [P2](guide.md) — see the shared policy
- [P3](guide.md) — see the shared policy
- [P4](guide.md) — see the shared policy
EOF"
done

section "Feature approvals"
run_case "a fully approved feature" pass \
  'feature approved approved approved "AC1, AC2"'
run_case "a feature in progress" pass \
  'feature approved draft draft AC1'
run_case "plan approved before spec" "plan.md is approved but spec.md is not" \
  'feature draft approved draft "AC1, AC2"'
run_case "tasks approved before plan" "tasks.md is approved but plan.md is not" \
  'feature approved draft approved "AC1, AC2"'
run_case "a criterion has no task" "AC2 is in no task" \
  'feature approved approved approved AC1'
run_case "a task names a missing criterion" "AC3 is not in spec.md" \
  'feature approved approved approved "AC1, AC2" AC3'
run_case "AC12 doesn't count as AC1" "AC1 is in no task" \
  'feature approved approved approved AC12 AC2'

section "Handoff"
run_case "the handoff note is missing" "missing file: docs/handoff.md" \
  'rm -f docs/handoff.md'
run_case "CLAUDE.md doesn't load the note" \
  "handoff: CLAUDE.md doesn't load docs/handoff.md" \
  'edit CLAUDE.md "/^@docs\/handoff.md$/d"'
run_case "the handoff note is too long" "line limit: docs/handoff.md" \
  'yes "" | head -n 41 >> docs/handoff.md'

section "Merge check"
run_case "the merge check script is missing" \
  "missing file: scripts/merge_check.py" \
  'rm -f scripts/merge_check.py'
run_case "review doesn't run the merge check" \
  "merge check: .claude/skills/anchor/actions/review.md doesn't run scripts/merge_check.py" \
  'edit .claude/skills/anchor/actions/review.md "/merge_check\.py/d"'
run_case "open-pr doesn't run the merge check" \
  "merge check: .claude/skills/anchor/actions/pr.md doesn't run scripts/merge_check.py" \
  'edit .claude/skills/anchor/actions/pr.md "/merge_check\.py/d"'
run_case "the workflow has no merge check section" \
  "merge check: docs/workflow.md has no section \"Checking the merge before the final review\"" \
  'edit docs/workflow.md "/^## Checking the merge before the final review$/d"'

section "Feature spec interview"
run_case "the brief parts are missing or out of order" \
  "brief parts: .claude/skills/anchor/actions/brief.md doesn't list Goal, Reasoning, Constraints, Acceptance criteria, Review and approve, in that order" \
  'edit .claude/skills/anchor/actions/brief.md "s/| 2 | Reasoning |/| 2 | Constraints |/;s/| 3 | Constraints |/| 3 | Reasoning |/"'
run_case "two brief parts have the same number" \
  "brief parts:" \
  'edit .claude/skills/anchor/actions/brief.md "s/| 2 | Reasoning |/| 3 | Reasoning |/"'
run_case "the brief part number and name have extra padding" pass \
  'edit .claude/skills/anchor/actions/brief.md "s/| 2 | Reasoning |/|  2  |  Reasoning  |/" &&
   grep -Fq "|  2  |  Reasoning  |" .claude/skills/anchor/actions/brief.md'

# The brief choice belongs to a single feature, above the first section.
select_brief() {
  edit "$1" "s/^Status:.*/&\\
Brief path: $2/"
}
run_case "the template opts new features into the Accelerated path" "brief path: specs/_template/spec.md" \
  'select_brief specs/_template/spec.md Accelerated'
run_case "one feature selects the Accelerated path" pass \
  'feature approved approved approved "AC1, AC2" &&
   select_brief "$d/spec.md" Accelerated &&
   grep -qx "Brief path: Accelerated" "$d/spec.md"'
run_case "the brief has two selections" "brief path: specs/999-fixture/spec.md" \
  'feature draft draft draft && select_brief "$d/spec.md" Accelerated &&
   select_brief "$d/spec.md" Accelerated'
run_case "the brief names an unknown path" "brief path: specs/999-fixture/spec.md" \
  'feature draft draft draft && select_brief "$d/spec.md" Fast'
run_case "a return to the current path keeps a quoted example" pass \
  'feature draft draft draft && select_brief "$d/spec.md" Accelerated &&
   edit "$d/spec.md" "/^Brief path:/d" &&
   echo "Brief path: Accelerated" >> "$d/spec.md"'

section "Review hosts"
run_case "Claude Code lost the forked skill" "review host: Claude Code" \
  'edit .claude/skills/anchor/actions/review.md "/^- Claude Code:/d"'
run_case "Codex inherits the parent conversation" "review host: Codex" \
  'edit .claude/skills/anchor/actions/review.md "s/fork_turns=none/fork_turns=all/g"'
run_case "Antigravity lost its fresh reviewer" "review host: Antigravity" \
  'edit .claude/skills/anchor/actions/review.md "/^- Antigravity:/d"'
run_case "a project names a model for Antigravity" pass \
  'edit .claude/skills/anchor/actions/review.md "s/agy -p/agy --model chosen -p/"'
run_case "the starter names no model for Antigravity" pass \
  '! sed -n "/^- Antigravity:/,/^\$/p" .claude/skills/anchor/actions/review.md | grep -q -e "--model"'
run_case "review lacks the stop on host failure" "review host: failure" \
  'edit .claude/skills/anchor/actions/review.md "/without trying another host or model/d"'

section "Scope approval"
# Each case builds Git history in the copy and runs the checker at each step.
# The quoted changes of the cases read these.
# shellcheck disable=SC2034
fs=specs/999-fixture/spec.md fp=specs/999-fixture/plan.md \
  rule='rule user-guide, policy 0123456789abcdef0123456789abcdef01234567' \
  not_verified='Structure valid. Workflow evidence NOT VERIFIED: no Git history' \
  limit='cannot authenticate the human decision'
approved='Approve the fixture spec

Approval: user'
identity() {
  git -C "$1" config user.name Test && git -C "$1" config user.email test@example.com &&
    git -C "$1" config commit.gpgsign false
}
commit_all() { git add -A && git commit -qm "$1"; }
# base_here [REPO]: the default branch of the remote is at this commit.
base_here() { git -C "${1:-.}" update-ref refs/remotes/origin/main HEAD; }
# project: an approved standalone project with one commit on a feature branch.
project() {
  filled_in approved && git init -q . && git symbolic-ref HEAD refs/heads/work &&
    git config core.hooksPath .githooks && identity . && commit_all "Set up the project" &&
    base_here
}
# approval FILE VALUE: sets the Approval line under Status. An empty VALUE removes it.
approval() {
  awk -v value="$2" '
    /^Approval:/ { next }
    { print }
    /^Status:/ && value != "" { print "Approval: " value }
  ' "$1" > "$1.tmp" && mv "$1.tmp" "$1"
}
# approved_feature: a spec with a recorded human approval in its own commit.
approved_feature() {
  feature approved draft draft AC1 && approval "$fs" user && commit_all "$approved"
}
# check_copy CODE TEXT...: the checker exits with CODE and prints each TEXT.
check_copy() {
  want=$1 code=0
  shift
  scripts/check-starter.sh > "$tmp/check.out" 2>&1 || code=$?
  if [ "$code" -ne "$want" ]; then
    echo "expected exit $want, got $code"
    cat "$tmp/check.out"
    return 1
  fi
  for text; do
    grep -Fq -- "$text" "$tmp/check.out" && continue
    echo "missing: $text"
    cat "$tmp/check.out"
    return 1
  done
}
verified() { check_copy 0 "Workflow evidence verified" "$@"; }
# refused WHAT: a refusal says what failed, why it matters, the correction
# and the next safe action.
refused() { check_copy 1 "FAIL $1" "  Why: " "  Correct: " "  Next: "; }
# older_project KIND: two features were approved by a rule before the checker
# with the evidence rule arrived. KIND is squash, merge or companion.
older_project() {
  if [ "$1" = companion ]; then
    companion && identity . && identity ../team && git symbolic-ref HEAD refs/heads/work
  else
    filled_in approved && git init -q . && git symbolic-ref HEAD refs/heads/work &&
      git config core.hooksPath .githooks && identity .
  fi || return 1
  rm -rf ../upstream ../new-checker && mv scripts/check-starter.sh ../new-checker &&
    feature approved draft draft AC1 && approval "$fs" "$rule" &&
    cp -R specs/999-fixture specs/998-other && commit_all "Older work" || return 1
  case $1 in
    squash)
      cp -p ../new-checker scripts/check-starter.sh && commit_all "Upgrade the starter" ;;
    merge)
      git checkout -q -b upgrade && cp -p ../new-checker scripts/check-starter.sh &&
        commit_all "Upgrade the starter" && git checkout -q work &&
        cp -R specs/999-fixture specs/997-late && commit_all "Later older work" &&
        git merge -q --no-ff -m "Merge the upgrade" upgrade ;;
    companion)
      git init -q ../upstream && identity ../upstream && mkdir ../upstream/scripts &&
        cp -p ../new-checker ../upstream/scripts/check-starter.sh &&
        (cd ../upstream && commit_all "Starter release") &&
        cp -R specs/999-fixture specs/997-late && commit_all "Later older work" &&
        git fetch -q ../upstream HEAD &&
        git merge -q --no-ff --allow-unrelated-histories -m "Upgrade the starter" FETCH_HEAD ;;
  esac && base_here
}

run_case "approved spec with a user approval commit" pass \
  'project && approved_feature && verified'
run_case "approved status with pending approval" pass \
  'project && approved_feature && verified &&
   approval "$fs" pending && commit_all "Edit the spec" &&
   refused "scope approval: $fs has Status: approved with Approval: pending" &&
   approval "$fs" user && commit_all "$approved" && verified'
run_case "approved spec with no Approval line" pass \
  'project && approved_feature && verified &&
   approval "$fs" "" && commit_all "$approved" &&
   refused "scope approval: $fs is approved but has no Approval line" &&
   approval "$fs" user && commit_all "$approved" && verified'
run_case "approved spec with no approval commit" pass \
  'project && approved_feature && verified &&
   git commit -q --amend -m "Add the fixture spec" &&
   refused "scope approval: $fs has no approval commit" &&
   git commit -q --amend -m "$approved" && verified'
run_case "approval commit that leaves the spec unchanged" pass \
  'project && approved_feature && verified &&
   git commit -q --amend -m "Add the fixture spec" &&
   git commit -q --allow-empty -m "$approved" &&
   refused "scope approval: $fs has no approval commit" &&
   git reset -q --soft HEAD~2 && commit_all "$approved" && verified'
run_case "new spec approved only by a rule" pass \
  'project && approved_feature && verified &&
   approval "$fs" "$rule" && commit_all "$approved" &&
   refused "scope approval: $fs is approved only by a rule" &&
   approval "$fs" user && commit_all "$approved" && verified'
run_case "spec changed after its approval commit" pass \
  'project && approved_feature && verified &&
   echo "- AC3: Given two words, when counted, then the result is 2." >> "$fs" &&
   commit_all "Add a criterion" &&
   refused "scope approval: $fs differs from its approval commit" &&
   git commit -q --amend -m "$approved" && verified'
run_case "approved plan with pending approval" pass \
  'project && feature approved approved draft AC1 && approval "$fs" user &&
   approval "$fp" user && commit_all "$approved" && verified &&
   approval "$fp" pending && commit_all "Edit the plan" &&
   refused "scope approval: $fp has Status: approved with Approval: pending" &&
   approval "$fp" user && commit_all "Approve the plan" && verified'
run_case "plan approved by a rule" pass \
  'project && feature approved approved draft AC1 && approval "$fs" user &&
   approval "$fp" "$rule" && commit_all "$approved" && verified'
run_case "companion approval commit in the companion" pass \
  'companion && identity . && identity ../team && git symbolic-ref HEAD refs/heads/work &&
   (cd ../team && echo app > app && commit_all "Add the app") && base_here ../team &&
   commit_all "Set up the companion" && approved_feature && verified &&
   ! git -C ../team log --format=%B | grep -q "^Approval:" &&
   git commit -q --amend -m "Add the fixture spec" &&
   refused "scope approval: $fs has no approval commit" &&
   git commit -q --amend -m "$approved" && verified'
for kind in squash merge companion; do
  count=3
  [ "$kind" != squash ] || count=2
  run_case "older rule approval before the cutoff ($kind)" pass \
    "older_project $kind && verified 'NOTICE older work: $count feature(s)' &&
     [ \"\$(grep -c 'NOTICE older work' \"\$tmp/check.out\")\" -eq 1 ] &&
     ! grep -q 'NOTICE.*verified' \"\$tmp/check.out\""
done
run_case "changed criterion in an older spec" pass \
  'older_project squash && verified "NOTICE older work: 2 feature(s)" &&
   echo "- AC3: Given two words, when counted, then the result is 2." >> "$fs" &&
   commit_all "Change a criterion" &&
   refused "scope approval: $fs is approved only by a rule" &&
   approval "$fs" user && commit_all "$approved" &&
   verified "NOTICE older work: 1 feature(s)"'
run_case "plain copy is not verified" pass \
  'filled_in approved && feature approved approved approved "AC1, AC2" &&
   check_copy 0 "$not_verified" && ! grep -Fq "Workflow evidence verified" "$tmp/check.out" &&
   portable_result 0 "$not_verified" &&
   ! grep -Fq "Workflow evidence verified" "$tmp/portable.out"'
run_case "the report states the authentication limit" pass \
  'filled_in approved && check_copy 0 "$not_verified" "$limit" &&
   project && approved_feature && verified "$limit" &&
   approval "$fs" pending && commit_all "Edit the spec" && check_copy 1 "$limit" &&
   approval "$fs" user && commit_all "$approved"'

section "Commit coverage"
# The quoted changes of the cases read these.
# shellcheck disable=SC2034
ft=specs/999-fixture/tasks.md \
  red_line='Red 999 T1: Criterion: AC1 | Test: test_count | Command: python3 tests/test_count.py | Revision: working tree | Expected: the count is missing | Observed: 1 failure' \
  green_line='Green 999 T1: Test: test_count | Command: python3 tests/test_count.py | Result: pass'
short() { git -C "${1:-.}" rev-parse --short "${2:-HEAD}"; }
# template_repo: the unconfigured template with one commit on a feature branch.
template_repo() {
  git init -q . && git symbolic-ref HEAD refs/heads/work &&
    git config core.hooksPath .githooks && identity . && commit_all "Add the template"
}
# planned_feature: an approved spec, plan and task list with one open task.
planned_feature() {
  feature approved approved approved "AC1, AC2" && approval "$fs" user &&
    approval "$fp" user && approval "$ft" user && commit_all "$approved"
}
# change PATH: commits one changed file.
change() { mkdir -p "$(dirname "$1")" && echo change >> "$1" && commit_all "Change $1"; }
# red: commits the failing test alone with its Red line.
red() {
  mkdir -p tests && echo "def test_count(): assert count" >> tests/test_count.py &&
    commit_all "Test the word count

$red_line"
}
# green: commits the implementation with its Green line and closes the task.
green() {
  test_commit=$(git log -1 --format=%H --grep="^Red 999 T1:") && mkdir -p src &&
    echo count >> src/count.py &&
    edit "$ft" "s/^- Test commit: none/- Test commit: $test_commit/
s/^- Done: no/- Done: yes/" &&
    commit_all "Count the words

$green_line"
}
in_progress() {
  check_copy 0 "Workflow evidence IN PROGRESS, not verified" "$@" &&
    ! grep -Fxq "Workflow evidence verified" "$tmp/check.out"
}
structure_only() {
  check_copy 0 "All checks passed" && ! grep -q "Workflow evidence" "$tmp/check.out"
}
# shallow_copy: a clone of the copy that holds only the last commit.
shallow_copy() {
  rm -rf ../shallow && git clone -q --depth 1 "file://$PWD" ../shallow &&
    git -C ../shallow config core.hooksPath .githooks &&
    [ "$(git -C ../shallow rev-parse --is-shallow-repository)" = true ]
}
# advanced_main: the default branch got a commit that the feature branch lacks.
# shellcheck disable=SC2034
advanced_main() {
  git checkout -q -b upstream && change src/upstream.txt && upstream=$(short) &&
    base_here && git checkout -q work && git branch -qD upstream
}
# upgrade PATH...: an upgrade commit that also changes each PATH.
upgrade() {
  mkdir -p .anchor && echo '{"baseline": "new"}' > .anchor/starter.json &&
    echo '# upgraded' >> scripts/check-starter.sh || return 1
  for p; do mkdir -p "$(dirname "$p")" && echo change >> "$p" || return 1; done
  commit_all "Upgrade the starter"
}
team_setup() {
  companion && identity . && identity ../team && git symbolic-ref HEAD refs/heads/work &&
    (cd ../team && echo app > app && commit_all "Add the app") && base_here ../team &&
    commit_all "Set up the companion"
}

run_case "direct change with no feature folder" pass \
  'project && verified && change src/app.txt &&
   refused "commit coverage: $(short) is uncovered: src/app.txt" &&
   git reset -q --hard HEAD~1 && verified'
run_case "shallow active project with no feature" pass \
  'project && git commit -q --allow-empty -m "Second commit" && base_here && verified &&
   shallow_copy && (cd ../shallow && refused "workflow evidence: this clone is shallow") &&
   planned_feature && verified &&
   shallow_copy && (cd ../shallow && refused "workflow evidence: this clone is shallow") &&
   git -C ../shallow fetch -q --unshallow && (cd ../shallow && verified)'
run_case "shallow template" pass \
  'template_repo && git commit -q --allow-empty -m "Second commit" && structure_only &&
   shallow_copy && (cd ../shallow && structure_only)'
run_case "fresh setup" pass \
  'template_repo && base_here && change src/app.txt && structure_only'
run_case "setup pull request" pass \
  'template_repo && base_here && filled_in approved && mkdir -p src && echo app > src/app.txt &&
   commit_all "Set up the project" && verified'
run_case "behavior change after the SPEC approval" pass \
  'template_repo && base_here && filled_in approved && commit_all "Set up the project" &&
   verified && change src/later.txt &&
   refused "commit coverage: $(short) is uncovered: src/later.txt" &&
   git reset -q --hard HEAD~1 && verified'
run_case "open task commits are in progress" pass \
  'project && planned_feature && verified && red && change src/count.py &&
   in_progress "$(short): in progress, not verified" \
     "$(short . HEAD~1): in progress, not verified" &&
   git reset -q --hard HEAD~1 && green && verified'
run_case "unrelated commit between red and green" pass \
  'project && planned_feature && red && change src/other.txt && other=$(short) && green &&
   refused "commit coverage: $other is uncovered: src/other.txt" &&
   git reset -q --hard HEAD~2 && green && verified'
run_case "commit before the test commit" pass \
  'project && planned_feature && change src/early.txt && early=$(short) && red &&
   refused "commit coverage: $early is uncovered: src/early.txt" &&
   git reset -q --hard HEAD~2 && red && in_progress'
run_case "upgrade commit with application code" pass \
  'project && verified && upgrade src/app.txt docs/workflow.md &&
   refused "commit coverage: $(short) is uncovered: src/app.txt" &&
   git reset -q --hard HEAD~1 && upgrade docs/workflow.md && verified'
run_case "upgrade commit with starter paths only" pass \
  'project && upgrade docs/workflow.md .claude/skills/anchor/help.md specs/_template/spec.md &&
   verified'
run_case "upgrade commit with every distributed script" pass \
  'project && upgrade scripts/run-checks.sh scripts/check-risk.sh scripts/test-check-starter.sh \
     scripts/anchor_git.py scripts/anchor_local.py scripts/anchor_parallel.py scripts/anchor_worker.py \
     scripts/pr_candidate.py scripts/merge_check.py scripts/setup_status.py scripts/test_anchor_local.py \
     scripts/test_parallel.py scripts/test_pr_candidate.py scripts/test_risk.py scripts/test_merge_check.py \
     scripts/test_setup_status.py && verified && git reset -q --hard HEAD~1 &&
   upgrade scripts/setup_status_local.py &&
   refused "commit coverage: $(short) is uncovered: scripts/setup_status_local.py" &&
   git reset -q --hard HEAD~1 && verified'
run_case "default branch advanced" pass \
  'project && advanced_main && verified && change src/app.txt &&
   refused "commit coverage: $(short) is uncovered: src/app.txt" &&
   ! grep -Fq "$upstream" "$tmp/check.out" && git reset -q --hard HEAD~1 && verified'
run_case "default branch merged" pass \
  'project && advanced_main && change docs/handoff.md &&
   git merge -q --no-ff -m "Merge the default branch" refs/remotes/origin/main && verified &&
   change src/app.txt && refused "commit coverage: $(short) is uncovered: src/app.txt" &&
   ! grep -Fq "$upstream" "$tmp/check.out" && git reset -q --hard HEAD~1 && verified'
run_case "unresolved base" pass \
  'project && verified && git update-ref -d refs/remotes/origin/main &&
   refused "commit coverage: the tip of the default branch is not resolved" &&
   base_here && verified'
run_case "snapshot base ref" pass \
  'project && setup=$(git rev-parse HEAD) && change src/app.txt && base_here && verified &&
   git update-ref refs/anchor/base "$setup" &&
   refused "commit coverage: $(short) is uncovered: src/app.txt" &&
   git update-ref refs/anchor/base HEAD && verified'
run_case "in progress fails in a snapshot" pass \
  'project && planned_feature && red && change src/count.py && in_progress &&
   git update-ref refs/anchor/base refs/remotes/origin/main &&
   refused "commit coverage: $(short) is in progress, not verified: src/count.py" &&
   git update-ref -d refs/anchor/base && in_progress'
run_case "open task in another feature" pass \
  'project && planned_feature && cp -R specs/999-fixture specs/998-other &&
   git add -A && git commit -q --amend -m "$approved" && red &&
   change src/other-feature.txt && in_progress &&
   git update-ref refs/anchor/base refs/remotes/origin/main &&
   refused "commit coverage: $(short) is in progress, not verified: src/other-feature.txt" &&
   git update-ref -d refs/anchor/base && in_progress'
run_case "workflow records only" pass \
  'project && planned_feature && echo note >> docs/handoff.md && echo note >> "$fp" &&
   edit CLAUDE.md "s/^- Task: .*/- Task: T1/" && commit_all "Record progress" && verified &&
   edit CLAUDE.md "s/^## Commands/& /" && commit_all "Change the rules" &&
   refused "commit coverage: $(short) is uncovered: CLAUDE.md" &&
   git reset -q --hard HEAD~1 && verified'
run_case "companion reads the team repo" pass \
  'team_setup && planned_feature && verified &&
   (cd ../team && mkdir tests && echo "def test_count(): assert count" > tests/test_count.py &&
    commit_all "Test the word count") &&
   edit "$ft" "s/^- Test commit: none/- Test commit: $(git -C ../team rev-parse HEAD)/" &&
   commit_all "Record the failing test

$red_line" &&
   in_progress "$(short ../team): in progress, not verified" &&
   (cd ../team && echo count > count.py && commit_all "Count the words") &&
   edit "$ft" "s/^- Done: no/- Done: yes/" &&
   commit_all "Record the passing test

Green 999 T1: Test: test_count | Command: python3 tests/test_count.py | Implementation: $(git -C ../team rev-parse HEAD) | Result: pass" &&
   verified && (cd ../team && echo extra > extra.txt && commit_all "Add a file") &&
   refused "commit coverage: $(short ../team) is uncovered: extra.txt" &&
   ! git -C ../team log --format=%B | grep -Eq "^(Red|Green|Proof|Recovered|Approval)" &&
   git -C ../team reset -q --hard HEAD~1 && verified'

section "Test-first evidence"
# shellcheck disable=SC2034
tf='test-first evidence: 999 T1'
# team_red: the team gets the test commit. The companion records it with the Red line.
team_red() {
  (cd ../team && mkdir -p tests && echo "def test_count(): assert count" >> tests/test_count.py &&
    commit_all "Test the word count") &&
    edit "$ft" "s/^- Test commit: none/- Test commit: $(git -C ../team rev-parse HEAD)/" &&
    commit_all "Record the failing test

$red_line"
}
# team_green [REVISION]: the team gets the implementation. The companion
# records REVISION, or that commit, with the Green line.
team_green() {
  (cd ../team && echo count >> count.py && commit_all "Count the words") &&
    edit "$ft" "s/^- Done: no/- Done: yes/" &&
    commit_all "Record the passing test

Green 999 T1: Test: test_count | Command: python3 tests/test_count.py | Implementation: ${1:-$(git -C ../team rev-parse HEAD)} | Result: pass"
}
# team_undo: removes the last team commit and the last companion commit.
team_undo() { git reset -q --hard HEAD~1 && git -C ../team reset -q --hard HEAD~1; }
# plain_test: commits the test with no Red line.
plain_test() {
  mkdir -p tests && echo "def test_count(): assert count" >> tests/test_count.py &&
    commit_all "Test the word count"
}
# close_task MESSAGE: commits the implementation with MESSAGE and closes the task.
close_task() {
  mkdir -p src && echo count >> src/count.py && edit "$ft" "s/^- Done: no/- Done: yes/" &&
    commit_all "$1"
}
# batch_message [EVIDENCE]: prints the progress message of a parallel batch
# for the last two team commits.
batch_message() {
  python3 -I - "$(git -C ../team rev-parse HEAD~1)" "$(git -C ../team rev-parse HEAD)" "${1-}" "${2-}" <<'PY'
import json, sys
test, tip, evidence, callers = sys.argv[1:]
check = dict(command="python3 tests/test_count.py", revision=tip, count=1, status=0)
checks = [check]
if callers: checks.insert(0, dict(check,command="check callers"))
proof = dict(task="T1", kind="build", revision=tip, test=test, decisions=["Approved"], checks=checks)
if evidence:
    proof["evidence"] = dict(Criterion="AC1", Test="test_count", Command=check["command"],
                             Revision="working tree", Expected="the count is missing",
                             Observed="1 failure")
task = dict(changes=["count.py", "tests/test_count.py"], commits=[tip, test], proof=proof)
print("Record integrated task progress\n\n" + json.dumps(
    dict(revision=tip, tasks=dict(T1=task), checks=checks), sort_keys=True))
PY
}

run_case "red then green with valid ancestry" pass \
  'project && planned_feature && red && green && verified "COVERED $(short) by 999 T1"'
run_case "task before its test stage" pass \
  'project && planned_feature && verified && ! grep -q "test-first evidence" "$tmp/check.out"'
run_case "done task with no record" pass \
  'project && planned_feature && verified && plain_test && close_task "Count the words" &&
   refused "$tf is done but has no record" &&
   git reset -q --hard HEAD~2 && red && green && verified'
run_case "green without red" pass \
  'project && planned_feature && plain_test && close_task "Count the words

$green_line" &&
   refused "$tf has a Green record without a Red record" &&
   git reset -q --hard HEAD~2 && red && green && verified'
run_case "red and green name different tasks" pass \
  'project && planned_feature && red && close_task "Count the words

Green 999 T2: Test: test_count | Command: python3 tests/test_count.py | Result: pass" &&
   refused "$tf has a Red record without a Green record" &&
   git reset -q --hard HEAD~1 && green && verified'
run_case "red commit not an ancestor of the green commit" pass \
  'project && planned_feature && plain_test && close_task "Count the words

$red_line
$green_line" &&
   refused "$tf has a Red commit that is not a strict ancestor of its Green commit" &&
   git reset -q --hard HEAD~2 && red && green && verified'
run_case "red and green name different tests" pass \
  'project && planned_feature && red && close_task "Count the words

Green 999 T1: Test: test_other | Command: python3 tests/test_count.py | Result: pass" &&
   refused "$tf names different tests in its Red and Green records" &&
   git reset -q --hard HEAD~1 && green && verified'
run_case "red with a missing field" pass \
  'project && planned_feature && plain_test &&
   git commit -q --amend -m "Test the word count

Red 999 T1: Criterion: AC1 | Test: test_count | Command: python3 tests/test_count.py | Revision: working tree | Expected: the count is missing" &&
   green && refused "$tf has a record with a missing field: Red:Observed" &&
   git reset -q --hard HEAD~2 && red && green && verified'
run_case "green with a missing field" pass \
  'project && planned_feature && red && close_task "Count the words

Green 999 T1: Test: test_count | Result: pass" &&
   refused "$tf has a record with a missing field: Green:Command" &&
   git reset -q --hard HEAD~1 && green && verified'
run_case "test commit without the red line" pass \
  'project && planned_feature && plain_test && plain=$(git rev-parse HEAD) &&
   git commit -q --allow-empty -m "Record the failing test

$red_line" && green && edit "$ft" "s/^- Test commit: .*/- Test commit: $plain/" &&
   git add -A && git commit -q --amend --no-edit &&
   refused "$tf records a test commit that does not hold the Red line" &&
   git reset -q --hard HEAD~3 && red && green && verified'
run_case "test name not in the test commit" pass \
  'project && planned_feature && plain_test &&
   git commit -q --amend -m "Test the word count

Red 999 T1: Criterion: AC1 | Test: test_total | Command: python3 tests/test_count.py | Revision: working tree | Expected: the count is missing | Observed: 1 failure" &&
   close_task "Count the words

Green 999 T1: Test: test_total | Command: python3 tests/test_count.py | Result: pass" &&
   refused "$tf names the test test_total, which is in no file of its test commit" &&
   git reset -q --hard HEAD~2 && red && green && verified'
run_case "unlisted change to test paths" pass \
  'project && planned_feature && red && change tests/test_count.py && fix=$(git rev-parse HEAD) &&
   green && refused "$tf has an unlisted change to a test path in $(short . "$fix"): tests/test_count.py" &&
   echo "- Test fixes: $fix corrects the test" >> "$ft" &&
   git add -A && git commit -q --amend --no-edit && verified'
walkthrough_steps() {
  printf '\n### T1: Stop\n\nWalkthrough steps\n\n1. Request a change.\n2. Check the stop before edits.\n' >> "$fp"
}
run_case "walkthrough record" pass \
  'project && planned_feature && walkthrough_steps &&
   commit_all "Record the missing behavior

Approval: user
Red 999 T1: Criterion: AC1 | Test: walkthrough plan.md T1 | Command: fresh session | Revision: working tree | Expected: no stop | Observed: no stop" &&
   echo rule >> .claude/skills/anchor/help.md && edit "$ft" "s/^- Done: no/- Done: yes/" &&
   commit_all "Stop before the edit

Green 999 T1: Test: walkthrough plan.md T1 | Command: fresh session | Result: pass | Observed: stopped before edits" &&
   verified'
run_case "test reference resolves in the team repo" pass \
  'team_setup && planned_feature && team_red && team_green && verified &&
   ! git -C ../team log --format=%B | grep -Eq "^(Red|Green|Proof|Recovered|Approval)"'
run_case "test commit absent" pass \
  'team_setup && planned_feature && team_red && team_green && verified &&
   edit "$ft" "s/^- Test commit: .*/- Test commit: 1111111111/" && commit_all "Edit the record" &&
   refused "$tf names a test commit that is absent from the code repo" &&
   git reset -q --hard HEAD~1 && verified'
run_case "test commit equal to the implementation revision" pass \
  'team_setup && planned_feature && team_red &&
   team_green "$(git -C ../team rev-parse HEAD)" &&
   refused "$tf has a test commit that is not a strict ancestor of the implementation revision" &&
   team_undo && team_green && verified'
run_case "test commit not an ancestor of the implementation revision" pass \
  'team_setup && planned_feature && team_red &&
   team_green "$(git -C ../team rev-parse HEAD~1)" &&
   refused "$tf has a test commit that is not a strict ancestor of the implementation revision" &&
   team_undo && team_green && verified'
run_case "implementation revision outside the history of HEAD" pass \
  'team_setup && planned_feature && team_red &&
   (cd ../team && git checkout -q -b side && change side.py && git checkout -q -) &&
   team_green "$(git -C ../team rev-parse side)" &&
   refused "$tf names an implementation revision outside the history of HEAD" &&
   team_undo && team_green && verified'
run_case "parallel progress message as the record" pass \
  'team_setup && planned_feature &&
   (cd ../team && mkdir tests && echo "def test_count(): assert count" > tests/test_count.py &&
    commit_all "Test the word count" && echo count > count.py && commit_all "Count the words") &&
   edit "$ft" "s/^- Test commit: none/- Test commit: $(git -C ../team rev-parse HEAD~1)/
s/^- Done: no/- Done: yes/" &&
   commit_all "$(batch_message)" && refused "$tf has a Green record without a Red record" &&
   git commit -q --amend -m "$(batch_message evidence)" && verified'

section "Recovered verification"
# shellcheck disable=SC2034
rv='recovered verification: 999 T1' \
  rv_notice='NOTICE 999 T1: recovered verification, not test-first: independent review required'
# combined: one commit holds the test, the implementation and the closed task.
combined() {
  mkdir -p tests src && echo "def test_count(): assert count" >> tests/test_count.py &&
    echo count >> src/count.py && edit "$ft" "s/^- Done: no/- Done: yes/" &&
    commit_all "Count the words"
}
# recovered [DROP [EARLIER LATER]]: records a recovered verification for the
# last commit. DROP names a field to leave out.
recovered() {
  line="Test: test_count | Command: python3 tests/test_count.py | Earlier: ${2:-$(git rev-parse HEAD~1)} | Failure: 1 failure | Later: ${3:-$(git rev-parse HEAD)} | Result: pass | Decision: accepted, because the work was published"
  if [ -n "${1-}" ]; then
    line=$(printf '%s\n' "$line" | sed "s/$1: [^|]*| //; s/ | $1: [^|]*$//")
  fi
  echo note >> "$fp" && commit_all "Record the recovered verification

Recovered 999 T1: $line"
}

run_case "test commit with a file outside test paths" pass \
  'project && planned_feature && mkdir -p src && echo early >> src/count.py && red && green &&
   refused "$tf has a combined commit: the test commit $(short . HEAD~1) changes a file outside the test paths: src/count.py" &&
   git reset -q --hard HEAD~2 && red && green && verified'
run_case "complete recovered record" pass \
  'project && planned_feature && combined && refused "$tf is done but has no record" &&
   recovered && verified "$rv_notice" "by 999 T1 (recovered verification, not test-first)"'
run_case "recovered record without the failing result" pass \
  'project && planned_feature && combined && recovered Failure &&
   refused "$rv is incomplete: Failure" &&
   git reset -q --hard HEAD~1 && recovered && verified "$rv_notice"'
run_case "recovered record without the passing result" pass \
  'project && planned_feature && combined && recovered Result &&
   refused "$rv is incomplete: Result" &&
   git reset -q --hard HEAD~1 && recovered && verified "$rv_notice"'
run_case "recovered record without a decision" pass \
  'project && planned_feature && combined && recovered Decision &&
   refused "$rv is incomplete: Decision" &&
   git reset -q --hard HEAD~1 && recovered && verified "$rv_notice"'
run_case "recorded exception with no corrective verification" pass \
  'project && planned_feature && combined && echo note >> "$fp" &&
   commit_all "Record the exception

Recovered 999 T1: Decision: accepted by the developer" &&
   refused "$rv is incomplete: Test Command Earlier Failure Later Result" &&
   git reset -q --hard HEAD~1 && recovered && verified "$rv_notice"'
run_case "recovered revisions out of order" pass \
  'project && planned_feature && combined &&
   recovered "" "$(git rev-parse HEAD)" "$(git rev-parse HEAD~1)" &&
   refused "$rv has an earlier revision that is not a strict ancestor of the later revision" &&
   git reset -q --hard HEAD~1 && recovered && verified "$rv_notice"'

section "Exception proof"
# shellcheck disable=SC2034
ep='exception proof: 999 T1' \
  setup_proof='setup | Check: scripts/check-format.sh | Before: accepts bad code | After: rejects bad code | Result: pass' \
  doc_proof='documentation | Location: docs/guide.md | Old: missing | Correction: add the guide | Verified: read in context | Diff: no behavior change | Checks: none available'
# kind_feature CRITERIA: T1 has CRITERIA. An open T2 lists AC1 and AC2.
kind_feature() {
  feature approved approved approved "$1" "AC1, AC2" &&
    if [ -z "$1" ]; then
      awk '{print} /^- Criteria: $/ {print "- Tests: scripts/check-format.sh"}' "$ft" > "$ft.tmp" &&
        mv "$ft.tmp" "$ft"
    fi &&
    approval "$fs" user &&
    approval "$fp" user && approval "$ft" user && commit_all "$approved"
}
# first_task LINE: replaces the first line that starts like LINE.
first_task() {
  awk -v line="$1" '!d && index($0, substr(line, 1, index(line, ":"))) == 1 { print line; d = 1; next }
    { print }' "$ft" > "$ft.tmp" && mv "$ft.tmp" "$ft"
}
# proof LINE [DROP]: closes T1 and commits LINE as its proof. DROP names a field to leave out.
proof() {
  line=$1
  if [ -n "${2-}" ]; then line=$(printf '%s\n' "$line" | sed "s/ | $2: [^|]*|/ |/; s/ | $2: [^|]*\$//"); fi
  first_task "- Done: yes" && commit_all "Record the proof

Proof 999 T1: $line"
}
# reproof LINE: makes LINE the proof in the last commit.
reproof() { git commit -q --amend -m "Record the proof

Proof 999 T1: $1"; }
tests_proof() {
  printf 'tests-only | Behavior: the word count | Test: test_count | Command: python3 tests/test_count.py | Revision: %s | Unchanged: pass | Defect: count returns 0 in a disposable copy | Failure: 1 failure' \
    "$(git rev-parse HEAD)"
}
ver_proof() {
  printf 'verification-only | Command: scripts/run-checks.sh | Revision: %s | Result: pass' "$(git rev-parse HEAD)"
}
# refactor_proof BEFORE AFTER
refactor_proof() {
  printf 'refactoring | Tests: test_count | Command: python3 tests/test_count.py | Before: %s | After: %s | Result: pass | Covered: the word count | Commits: %s' \
    "$1" "$2" "$2"
}
# tests_task: commits a test alone and records it as the test commit of T1.
tests_task() { plain_test && first_task "- Test commit: $(git rev-parse HEAD)"; }
# counted: a project whose code and test exist before the base.
counted() {
  project && mkdir -p src tests && echo count > src/count.py &&
    echo "def test_count(): pass" > tests/test_count.py && commit_all "Add the count" && base_here
}
# older_done: a task was done with no record before the evidence rule arrived.
older_done() {
  filled_in approved && git init -q . && git symbolic-ref HEAD refs/heads/work &&
    git config core.hooksPath .githooks && identity . && rm -f ../new-checker &&
    mv scripts/check-starter.sh ../new-checker &&
    feature approved approved approved "AC1, AC2" && approval "$fs" "$rule" && first_task "- Done: yes" &&
    mkdir -p src && echo old > src/old.py && commit_all "Older work" &&
    cp -p ../new-checker scripts/check-starter.sh && commit_all "Upgrade the starter" && base_here
}

run_case "setup with its proof" pass \
  'project && kind_feature "" && echo "#!/bin/sh" > scripts/check-format.sh && proof "$setup_proof" &&
   verified'
run_case "setup without its proof" pass \
  'project && kind_feature "" && echo "#!/bin/sh" > scripts/check-format.sh &&
   proof "$setup_proof" After && refused "$ep setup is missing: After" &&
   reproof "$setup_proof" && verified &&
   first_task "- Criteria: AC1" && git add -A && git commit -q --amend --no-edit &&
   refused "$ep setup names criteria" &&
   first_task "- Criteria: " && git add -A && git commit -q --amend --no-edit && verified'
run_case "documentation with its proof" pass \
  'project && kind_feature AC1 && echo guide > docs/guide.md && proof "$doc_proof" &&
   verified "REVIEW recorded text: 999 T1: read Old, Correction, Verified, Diff." && [ "$(grep -c "^REVIEW" "$tmp/check.out")" -eq 1 ]'
run_case "documentation without its proof" pass \
  'project && kind_feature AC1 && echo guide > docs/guide.md && proof "$doc_proof" Diff &&
   refused "$ep documentation is missing: Diff" && reproof "$doc_proof" && verified'
run_case "documentation task that changes an instruction file is listed" pass \
  'project && kind_feature AC1 && echo rule >> .claude/skills/anchor/help.md && proof "$doc_proof" &&
   verified "REVIEW 999 T1: documentation commit $(short) changes an instruction file: .claude/skills/anchor/help.md"'
run_case "tests-only with its proof" pass \
  'project && kind_feature AC1 && tests_task && proof "$(tests_proof)" && verified'
run_case "tests-only without its proof" pass \
  'project && kind_feature AC1 && tests_task && valid=$(tests_proof) && proof "$valid" Defect &&
   refused "$ep tests-only is missing: Defect" && reproof "$valid" && verified'
run_case "tests-only task with another code commit" pass \
  'project && kind_feature AC1 && change src/count.py && other=$(git rev-parse HEAD) && tests_task &&
   proof "$(tests_proof) | Commits: $other" &&
   refused "$ep tests-only claims a code commit: $(short . "$other")" &&
   git reset -q --hard HEAD~3 && tests_task && proof "$(tests_proof)" && verified'
run_case "verification-only with its proof" pass \
  'project && kind_feature AC1 && proof "$(ver_proof)" && verified'
run_case "verification-only without its proof" pass \
  'project && kind_feature AC1 && valid=$(ver_proof) && proof "$valid" Result &&
   refused "$ep verification-only is missing: Result" && reproof "$valid" && verified'
run_case "refactoring with its proof" pass \
  'counted && kind_feature AC1 && before=$(git rev-parse HEAD) && echo "# simpler" >> src/count.py &&
   commit_all "Simplify the count" && proof "$(refactor_proof "$before" "$(git rev-parse HEAD)")" &&
   verified'
run_case "refactoring without its proof" pass \
  'counted && kind_feature AC1 && before=$(git rev-parse HEAD) && echo "# simpler" >> src/count.py &&
   commit_all "Simplify the count" && after=$(git rev-parse HEAD) &&
   proof "$(refactor_proof "$before" "$after")" Covered &&
   refused "$ep refactoring is missing: Covered" &&
   reproof "$(refactor_proof "$after" "$before")" &&
   refused "$ep refactoring has a Before revision that is not a strict ancestor of its After revision" &&
   reproof "$(refactor_proof "$before" "$after")" && verified'
run_case "refactoring that changes a test path" pass \
  'counted && kind_feature AC1 && before=$(git rev-parse HEAD) && echo "# simpler" >> src/count.py &&
   echo "# renamed" >> tests/test_count.py && commit_all "Simplify the count" &&
   refactored=$(short) && proof "$(refactor_proof "$before" "$(git rev-parse HEAD)")" &&
   refused "$ep refactoring has a commit that changes a test path: $refactored tests/test_count.py" &&
   git reset -q --hard HEAD~2 && echo "# simpler" >> src/count.py && commit_all "Simplify the count" &&
   proof "$(refactor_proof "$before" "$(git rev-parse HEAD)")" && verified'
run_case "unknown kind" pass \
  'project && kind_feature AC1 && valid=$(ver_proof) && proof "cleanup | Command: none" &&
   refused "$ep has an unknown kind: cleanup" &&
   reproof "verification-only extra | Command: scripts/run-checks.sh | Revision: $(git rev-parse HEAD) | Result: pass" &&
   refused "$ep has an unknown kind: verification-only extra" && reproof "$valid" && verified'
run_case "walkthrough without the before result" pass \
  'project && kind_feature AC1 && walk="Test: walkthrough plan.md T1 | Command: fresh session" &&
   walkthrough_steps && commit_all "Record the missing behavior

Approval: user
Red 999 T1: Criterion: AC1 | $walk | Revision: working tree | Expected: no stop" &&
   echo rule >> .claude/skills/anchor/help.md && first_task "- Done: yes" && commit_all "Stop before the edit

Green 999 T1: $walk | Result: pass | Observed: stopped before edits" &&
   refused "$tf has a record with a missing field: Red:Observed" &&
   git reset -q --hard HEAD~2 && walkthrough_steps && commit_all "Record the missing behavior

Approval: user
Red 999 T1: Criterion: AC1 | $walk | Revision: working tree | Expected: no stop | Observed: no stop" &&
   echo rule >> .claude/skills/anchor/help.md && first_task "- Done: yes" && commit_all "Stop before the edit

Green 999 T1: $walk | Result: pass | Observed: stopped before edits" && verified'
run_case "older task with no record" pass \
  'older_done && verified "NOTICE older tasks: 1 task(s)" &&
   [ "$(grep -c "NOTICE older tasks" "$tmp/check.out")" -eq 1 ] &&
   ! grep -q "NOTICE.*verified" "$tmp/check.out" &&
   echo note >> docs/handoff.md && commit_all "Record a note" && verified "NOTICE older tasks: 1 task(s)"'
run_case "new task in an older feature" pass \
  'older_done && printf "\n## T2: Later task\n- Criteria: AC1\n- Test commit: none\n- Done: yes\n" >> "$ft" &&
   commit_all "Add a task" && refused "test-first evidence: 999 T2 is done but has no record" &&
   git commit -q --amend -m "Verify the task

Proof 999 T2: verification-only | Command: scripts/run-checks.sh | Revision: $(git rev-parse HEAD~1) | Result: pass" &&
   verified'

section "Eligible task coverage"
# Exercise the same committed inputs with the tracking ref and the protected ref.
both_bases() {
  "$@" && git -C "$code_repo" update-ref refs/anchor/base refs/remotes/origin/main &&
    "$@" && git -C "$code_repo" update-ref -d refs/anchor/base
}
covered() {
  verified "COVERED $1 by 999 T1: " &&
    grep -F "COVERED $1 by 999 T1: " "$tmp/check.out" | grep -Fq "$2"
}
uncovered() {
  refused "commit coverage: $1 is uncovered: $2" &&
    ! grep -Fq "COVERED $1 " "$tmp/check.out"
}
# Select a separate approved feature. Only the other folder claims the change.
claimed_change() {
  if [ "$layout" = companion ]; then
    team_setup && code_repo=../team
  else
    project && code_repo=.
  fi || return 1
  completion=
  if [ "$layout" = companion ]; then completion=" | Completion: $(git -C "$code_repo" rev-parse HEAD)"; fi
  planned_feature && cp -R specs/999-fixture specs/998-selected &&
    edit CLAUDE.md "s|^- Spec: .*|- Spec: specs/998-selected|" &&
    edit specs/998-selected/tasks.md "s/^- Done: no/- Done: yes/" &&
    commit_all "$approved

Proof 998 T1: verification-only | Command: check | Revision: $(git -C "$code_repo" rev-parse HEAD) | Result: pass$completion" || return 1
  if [ "$layout" = companion ]; then
    team_red && team_green && app=count.py
  else
    red && green && app=src/count.py
  fi && tip=$(short "$code_repo")
}
scope_claim() {
  claimed_change || return 1
  for part in spec plan tasks; do
    case $part in
      spec) edit "$fp" "s/^Status: approved/Status: draft/" || return 1 ;;
    esac
    edit "$ft" "s/^Status: approved/Status: draft/" &&
      file=specs/999-fixture/$part.md &&
      edit "$file" "s/^Status: approved/Status: draft/" &&
      commit_all "Return the feature to draft" && in_progress "$tip: in progress, not verified" &&
      git -C "$code_repo" update-ref refs/anchor/base refs/remotes/origin/main &&
      refused "commit coverage: $tip is in progress, not verified: $app" &&
      git -C "$code_repo" update-ref -d refs/anchor/base &&
      git rm -q "$file" && git commit -qm "Remove the draft" &&
      both_bases uncovered "$tip" "$app" && git reset -q --hard HEAD~2 &&
      both_bases covered "$tip" "$app" || return 1
  done
  mkdir specs/997-draft && echo "Status: draft" > specs/997-draft/spec.md &&
    commit_all "Start an unrelated draft" && both_bases covered "$tip" "$app"
}
for layout in standalone companion; do
  run_case "a draft or missing document cannot authorize a $layout change" pass 'scope_claim'
  run_case "a $layout record needs an unambiguous feature and task" pass \
    'claimed_change && cp -R specs/999-fixture specs/999-other &&
     commit_all "$approved" && both_bases refused "task identity: duplicate feature 999" &&
     git reset -q --hard HEAD~1 && both_bases covered "$tip" "$app" &&
     printf "\n## T1: Duplicate\n- Done: no\n" >> "$ft" && commit_all "Duplicate the task" &&
     both_bases refused "task identity: duplicate task 999 T1" &&
     git reset -q --hard HEAD~1 && both_bases covered "$tip" "$app"'
done
code_repo=.
run_case "the failing test must name a criterion of its own task" pass \
  'project && planned_feature && red && green && tip=$(short) &&
   first_task "- Criteria: AC2" && printf "\n## T2: Other\n- Criteria: AC1\n- Done: no\n" >> "$ft" &&
   commit_all "Move the criterion" &&
   both_bases refused "$tf names a criterion outside its task" &&
   ! grep -Fq "COVERED $tip " "$tmp/check.out" &&
   git reset -q --hard HEAD~1 && both_bases covered "$tip" src/count.py'

run_case "a later quote cannot transfer coverage to a different commit" pass \
  'project && planned_feature && red && green && original=$(short) &&
   echo extra > extra.py && commit_all "Quote the passing result

$green_line" && both_bases uncovered "$(short)" extra.py &&
   git reset -q --hard HEAD~1 && both_bases covered "$original" src/count.py'

run_case "only the current companion record supplies the implementation" pass \
  'team_setup && code_repo=../team && planned_feature && team_red &&
   (cd ../team && change extra.py) && other=$(short ../team) &&
   git commit -q --allow-empty -m "Earlier result

$green_line | Implementation: $(git -C ../team rev-parse HEAD)" && team_green &&
   both_bases uncovered "$other" extra.py &&
   git reset -q --hard HEAD~2 && git -C ../team reset -q --hard HEAD~2 && team_green &&
   both_bases verified "COVERED $(short ../team) by 999 T1: count.py"'

run_case "a test correction cannot include application code" pass \
  'project && planned_feature && echo "raise NotImplementedError" > stub.py && commit_all "Add a stub" &&
   stub=$(short) && red_line="$red_line | Stub: $(git rev-parse HEAD)
Approval: user" && red &&
   change src/extra.py && extra=$(short) && echo "- Test fixes: $extra correction" >> "$ft" && green &&
   both_bases uncovered "$extra" src/extra.py &&
   git reset -q --hard HEAD~2 && change tests/test_count.py && correction=$(short) &&
   echo "- Test fixes: $correction correction" >> "$ft" && green &&
   both_bases verified "COVERED $stub by 999 T1: stub.py" "COVERED $correction by 999 T1: tests/test_count.py"'

run_case "a verification record cannot claim implementation work" pass \
  'project && kind_feature AC1 && change extra.py && extra=$(short) &&
   proof "$(ver_proof) | Implementation: $(git rev-parse HEAD)" &&
   both_bases uncovered "$extra" extra.py && git reset -q --hard HEAD~2 &&
   proof "$(ver_proof)" && both_bases verified'

run_case "a rejected exception gives no coverage to its holder" pass \
  'project && kind_feature AC1 && echo guide > docs/guide.md && proof "$doc_proof" Verified &&
   both_bases uncovered "$(short)" docs/guide.md && reproof "$doc_proof" &&
   both_bases verified "COVERED $(short) by 999 T1: docs/guide.md"'

run_case "historical tasks cannot authorize later records or test fixes" pass \
  'older_done && echo extra > extra.py && commit_all "Use an older task

$green_line" && both_bases uncovered "$(short)" extra.py &&
   git reset -q --hard HEAD~1 && change tests/new.py && new=$(short) &&
   echo "- Test fixes: $new correction" >> "$ft" && commit_all "Claim the correction" &&
   both_bases uncovered "$new" tests/new.py &&
   git reset -q --hard HEAD~2 && both_bases verified "NOTICE older tasks: 1 task" &&
   printf "\n## T2: New\n- Criteria: AC1\n- Done: no\n" >> "$ft" &&
   commit_all "Plan the new task" && red_line=$(echo "$red_line" | sed "s/ T1:/ T2:/") &&
   green_line=$(echo "$green_line" | sed "s/ T1:/ T2:/") && red &&
   echo new > new.py && edit "$ft" "s/^- Done: no/- Done: yes/" && commit_all "Implement the new task

$green_line" && both_bases verified "NOTICE older tasks: 1 task" "COVERED $(short) by 999 T2: new.py"'

run_case "a historical companion task cannot claim a new team commit" pass \
  'older_done && companion && identity ../team && code_repo=../team &&
   (cd ../team && change app) && base_here ../team && commit_all "Set up the companion" &&
   (cd ../team && change extra.py) && git commit -q --allow-empty -m "Record the result

$green_line | Implementation: $(git -C ../team rev-parse HEAD)" &&
   both_bases uncovered "$(short ../team)" extra.py &&
   team_undo && both_bases verified "NOTICE older tasks: 1 task"'

run_case "an ineligible open task cannot excuse work in progress" pass \
  'project && planned_feature && red && change src/count.py && tip=$(short) &&
   edit "$ft" "s/^Status: approved/Status: draft/" && commit_all "Withdraw the task list" &&
   both_bases uncovered "$tip" src/count.py && git reset -q --hard HEAD~1 &&
   in_progress "$tip: in progress, not verified" &&
   git update-ref refs/anchor/base refs/remotes/origin/main &&
   refused "commit coverage: $tip is in progress" &&
   git reset -q --hard HEAD~1 && green && covered "$(short)" src/count.py'

# A failed Git read is different from an empty result.
break_history_read() {
  real_git=$(command -v git) && export real_git && mkdir bin &&
    cat > bin/git <<'EOF'
#!/bin/sh
case " $* " in
  *" $broken "*) echo "$broken" > "$observed"; exit 1 ;;
esac
exec "$real_git" "$@"
EOF
  chmod +x bin/git && PATH="$PWD/bin:$PATH" && observed="$tmp/observed" && export PATH observed broken
}
run_case "incomplete history never produces a verified result" pass \
  'project && planned_feature && red && green && tip=$(short) && break_history_read &&
   for broken in "rev-list" "log -E" "log -1 -m"; do
     : > "$observed" && both_bases refused "workflow evidence: cannot read" &&
       grep -Fxq "$broken" "$observed" && ! grep -q "Workflow evidence verified" "$tmp/check.out" &&
       broken=disabled && both_bases covered "$tip" src/count.py || exit 1
   done'

section "Exact evidence records"
for ref in HEAD HEAD~0; do
  run_case "a proof cannot follow $ref" pass \
    'project && kind_feature AC1 && rev=$(short) &&
     proof "verification-only | Command: check | Revision: $ref | Result: pass" &&
     refused "$ep verification-only" && reproof "verification-only | Command: check | Revision: $rev | Result: pass" &&
     change docs/handoff.md && verified'
done
for extra in "Batch: yes" "Observed: another" "Implementation: HEAD"; do
  run_case "a direct failure rejects $extra" pass \
    'project && planned_feature && original=$red_line && red_line="$original | $extra" &&
     red && green && refused "workflow evidence: cannot read" &&
     git reset -q --hard HEAD~2 && red_line=$original && red && green && verified'
done
run_case "a walkthrough cannot use a batch flag to backdate its failure" pass \
  'project && planned_feature && first_task "- Done: yes" &&
   walk="Test: walkthrough plan.md T1 | Command: fresh session" &&
   git add -A && git commit -qm "Both results

Red 999 T1: Criterion: AC1 | $walk | Revision: working tree | Expected: missing | Observed: missing | Batch: yes
Green 999 T1: $walk | Result: pass" && refused "workflow evidence: cannot read" &&
   git reset -q --hard HEAD~1 && red && green && verified'
bad_batch() {
  python3 -I - "$1" "$2" <<'PY'
import json, sys
key, message = sys.argv[1:]
title, body = message.split("\n\n")
data = json.loads(body)
item = data["tasks"]["T1"]
p = item["proof"]
if key == "task": p["task"] = "T2"
if key == "test": p["test"] = p["revision"]
if key == "fixes": p["fixes"] = [p["test"]]
if key == "commits": item["commits"].pop()
if key == "checks": p["checks"] = []
if key == "count": p["checks"][0]["count"] = 0
if key == "revision": p["checks"][0]["revision"] = p["test"]
if key == "fields": p["evidence"]["Observed"] = "failure | Batch: yes"
print(title + "\n\n" + json.dumps(data, sort_keys=True))
PY
}
run_case "a batch binds the task, commits, fixes and passing checks" pass \
  'team_setup && planned_feature && (cd ../team && plain_test) &&
   first_task "- Test commit: $(git -C ../team rev-parse HEAD)" &&
   (cd ../team && change count.py) && first_task "- Done: yes" &&
   message=$(batch_message evidence) && commit_all "$message" &&
   for edit_json in task test fixes commits checks count revision fields; do
     changed=$(bad_batch "$edit_json" "$message") && git commit -q --amend -m "$changed" &&
       refused "workflow evidence: cannot read" && ! grep -q "^COVERED " "$tmp/check.out" &&
       git commit -q --amend -m "$message" && verified || exit 1
   done'

section "Default merge contents"
check_merge_repair() {
  project && advanced_main && change docs/handoff.md || return 1
  if [ "$side" = first ]; then
    git switch -q --detach refs/remotes/origin/main && git merge -q --no-ff -m Integrate work
  else
    git merge -q --no-ff -m Integrate refs/remotes/origin/main
  fi || return 1
  good=$(git rev-parse HEAD) || return 1
  for operation in extra test delete mode; do
    case $operation in
      extra) echo extra > new.py ;;
      test) echo change >> tests/README.md ;;
      delete) git rm -q src/upstream.txt ;;
      mode) chmod +x src/upstream.txt ;;
    esac &&
      git add -A && git commit -q --amend --no-edit &&
      both_bases refused "commit coverage: $(short) is uncovered" &&
      git reset -q --hard "$good" && both_bases verified || return 1
  done
  git checkout -qb later refs/remotes/origin/main && change src/later.txt &&
    base_here && git checkout -q --detach "$good" && both_bases verified
}
for side in first second; do
  run_case "verify the exact merge with the base $side" pass 'check_merge_repair'
done
run_case "an extra parent cannot exempt a merge" pass \
  'project && advanced_main && point=$(git rev-parse HEAD) && change docs/handoff.md &&
   git merge -q --no-ff -m Integrate refs/remotes/origin/main && good=$(git rev-parse HEAD) &&
   bad=$(git commit-tree "HEAD^{tree}" -p HEAD^1 -p HEAD^2 -p "$point" -m Integrate) &&
   git reset -q --hard "$bad" && both_bases refused "commit coverage: $(short) is uncovered" &&
   git reset -q --hard "$good" && both_bases verified'

section "Companion test path mapping"
# An isolated clone has a different root from the registered team checkout.
relocated() {
  team_setup && full_test_path "//original/team/tests/**" && planned_feature &&
    git -C ../team update-ref refs/anchor/base HEAD &&
    ANCHOR_TEAM_TEST_PATHS="tests/**" && export ANCHOR_TEAM_TEST_PATHS
}
restore_team_paths() {
  unset ANCHOR_TEAM_TEST_PATHS
  full_test_path "/$(git -C ../team rev-parse --show-toplevel)/tests/**" && verified
}
run_case "relocated test paths keep valid tests and approved corrections" pass \
  'relocated && team_red && team_green &&
   portable_result 0 "Workflow evidence verified" && team_undo &&
   (cd ../team && change tests/test_count.py) && fix=$(short ../team) && team_green &&
   portable_result 1 "unlisted change to a test path" &&
   echo "- Test fixes: $fix correction" >> "$ft" && commit_all "Approve the correction" &&
   portable_result 0 "Workflow evidence verified" && restore_team_paths'
run_case "relocation rejects combined commits and missing mappings" pass \
  'relocated && echo extra > ../team/app && team_red && team_green &&
   portable_result 1 "combined commit" &&
   git -C ../team reset -q --hard HEAD~2 && git reset -q --hard HEAD~2 && team_red && team_green &&
   unset ANCHOR_TEAM_TEST_PATHS && portable_result 1 "test path mapping" &&
   export ANCHOR_TEAM_TEST_PATHS="tests/**" && portable_result 0 "Workflow evidence verified" && restore_team_paths'
for kind in documentation refactoring; do
  run_case "relocated tests cannot be claimed as $kind" pass \
    'relocated && (cd ../team && change tests/example) &&
     old=$(git -C ../team rev-parse HEAD~1) && tip=$(git -C ../team rev-parse HEAD) &&
     case $kind in
       documentation) proof "$doc_proof | Commits: $tip" ;;
       refactoring) proof "$(refactor_proof "$old" "$tip")" ;;
     esac && portable_result 1 "changes a test path" &&
     team_undo && (cd ../team && change guide.md) && tip=$(git -C ../team rev-parse HEAD) &&
     case $kind in
       documentation) proof "$doc_proof | Commits: $tip" ;;
       refactoring) proof "$(refactor_proof "$old" "$tip")" ;;
     esac && portable_result 0 "Workflow evidence verified" && restore_team_paths'
done

section "Upgrade coverage boundary"
for extra in .github/workflows/custom.yml .githooks/other scripts/anchor_application.py .claude/skills/local/SKILL.md; do
  run_case "an upgrade does not distribute $extra" pass \
    'project &&
     if [ "$extra" = .claude/skills/local/SKILL.md ]; then
       mkdir -p .claude/skills/local &&
         printf "%s\n" "---" "name: local" "description: Local instructions" "---" > "$extra"
     fi && upgrade "$extra" && refused "commit coverage: $(short) is uncovered" &&
     grep -Fq "$extra" "$tmp/check.out" && git reset -q --hard HEAD~1 &&
     upgrade docs/workflow.md && verified'
done
run_case "the marker alone does not define an upgrade" pass \
  'project && echo "{\"baseline\":\"new\"}" > .anchor/starter.json &&
   commit_all "Marker alone" && refused "commit coverage: $(short) is uncovered" &&
   echo "# update" >> docs/workflow.md && git add -A && git commit -q --amend --no-edit && verified &&
   base_here && echo "{\"baseline\":\"new\",\"note\":1}" > .anchor/starter.json &&
   echo "# unrelated" >> docs/workflow.md && commit_all "Keep the baseline" &&
   refused "commit coverage: $(short) is uncovered" &&
   echo "{\"baseline\":\"next\"}" > .anchor/starter.json &&
   git add -A && git commit -q --amend --no-edit && verified'
run_case "an upgrade cannot conceal the source of a rename" pass \
  'project && change app.py && base_here && git mv app.py .githooks/custom &&
   upgrade docs/workflow.md && refused "commit coverage: $(short) is uncovered" &&
   grep -Fq app.py "$tmp/check.out" && git reset -q --hard HEAD~1 &&
   upgrade docs/workflow.md && verified'

section "Task merge coverage"
merge_fixture() {
  if [ "$1" = companion ]; then team_setup; else project; fi || return 1
  planned_feature || return 1
  python3 -I - "$1" "$2" <<'PY'
from pathlib import Path
import json, subprocess, sys
paired = sys.argv[1] == "companion"
count = int(sys.argv[2])
code = Path("../team" if paired else ".")
def git(*args, root=code):
    return subprocess.check_output(["git", "-C", root, *args], text=True).strip()
def save(message, root=code):
    git("add", "-A", root=root)
    git("commit", "-q", "--allow-empty", "-m", message, root=root)
    return git("rev-parse", "HEAD", root=root)
def checks(commands, revision):
    return [dict(command=c, revision=revision, count=1, status=0) for c in commands]
def verify(ok, revision):
    result = subprocess.run(["scripts/check-starter.sh"], capture_output=True, text=True)
    short = git("rev-parse", "--short", revision)
    assert result.returncode == (0 if ok else 1), result.stdout + result.stderr
    if ok:
        assert "COVERED " + short + " by integration" in result.stdout, result.stdout
    else:
        for word in (short, "uncovered", "Why:", "Correct:", "Next:"):
            assert word in result.stdout, result.stdout
task_file = Path("specs/999-fixture/tasks.md")
tasks = ["T" + str(i+1) for i in range(count)]
initial = "Status: approved\nApproval: user\n\n" + "".join(
    f"## {t}: Item\n- Criteria: AC1, AC2\n- Test commit: none\n- Done: no\n\n" for t in tasks)
task_file.write_text(initial)
save("Plan workers", Path("."))
start = git("rev-parse", "HEAD")
project = git("rev-parse", "HEAD", root=Path("."))
def build(fault):
    git("reset", "-q", "--hard", project, root=Path("."))
    items, commands, tips = {}, ["caller", "lint"], []
    culprit = None
    for i,t in enumerate(tasks):
        git("reset", "-q", "--hard", start)
        if fault == "ancestor" + str(i):
            (code/"unrelated").write_text("outside")
            culprit = save("Unrelated")
        name = "test_" + str(i)
        (code/"tests").mkdir(exist_ok=True)
        (code/"tests"/name).write_text(name)
        fields = dict(Criterion="AC1", Test=name, Command=name, Revision="tree", Expected="missing", Observed="1 failure")
        red = "Red 999 " + t + ": " + " | ".join(k + ": " + v for k,v in fields.items())
        test = save("Test" if paired else "Test\n\n" + red)
        (code/("work" + str(i))).write_text("ready")
        green = f"Green 999 {t}: Test: {name} | Command: {name} | Result: pass"
        tip = save("Implement" if paired else "Implement\n\n" + green)
        tips.append(tip)
        proof = dict(task=t, kind="build", revision=tip, test=test, checks=checks([name,"caller","lint"],tip))
        if paired: proof["evidence"]=fields
        items[t] = dict(commits=[tip,test], proof=proof)
    git("reset", "-q", "--hard", tips[0])
    steps = []
    for i,tip in enumerate(tips[1:],1):
        git("merge", "-q", "--no-ff", "-m", "Integrate", tip)
        if i == 1 and fault in ("extra", "work0", "tests/test_0", "delete", "mode"):
            if fault == "delete": (code/"work0").unlink()
            elif fault == "mode": (code/"work0").chmod(0o755)
            else: (code/fault).write_text("altered")
            git("add", "-A")
            git("commit", "-q", "--amend", "--no-edit")
        revision = git("rev-parse", "HEAD")
        steps.append(dict(revision=revision, checks=checks(commands+["test_"+str(k) for k in range(i+1)],revision)))
    data = dict(steps[-1], tasks=items)
    if count>2 and fault != "missing": data["intermediate"]=steps[:-1]
    if fault == "partial": data["checks"].pop()
    if fault == "failed": data["checks"][0]["status"]=1
    if fault == "copied": data["checks"][0]["revision"]=tips[0]
    if fault == "unrelated": data["revision"]=start
    current = initial
    for item in items.values():
        current=current.replace("Test commit: none","Test commit: "+item["proof"]["test"],1)
    task_file.write_text(current.replace("Done: no","Done: yes"))
    save("Progress" if fault == "absent" else "Record integrated task progress\n\n"+json.dumps(data),Path("."))
    verify(not fault, culprit or (steps[0]["revision"] if fault=="missing" else revision))

build(None)
for case in (["missing"] if count>2 else ["absent","extra","work0","tests/test_0","delete","mode",
                                        "ancestor0","ancestor1","partial","failed","copied","unrelated"]):
    build(case)
    build(None)
PY
}
for layout in standalone companion; do
  run_case "validate a single $layout task merge" pass 'merge_fixture "$layout" 2'
  run_case "require each intermediate $layout task merge" pass 'merge_fixture "$layout" 3'
done

section "Committed feature inputs"
# The checker must refuse before reading a linked document. Use a distinct
# approval on the link so the failure cannot be a missing approval message.
reject_input() {
  refused "feature input: $1" &&
    ! grep -Eq '^COVERED |^Workflow evidence verified' "$tmp/check.out" &&
    portable_result 1 "feature input: $1" &&
    ! grep -Eq '^COVERED |^Workflow evidence verified' "$tmp/portable.out"
}
linked_input() {
  claimed_change && original=$(git rev-parse HEAD) || return 1
  target=$tmp/held-$layout-$part
  path=specs/999-fixture
  [ "$part" = folder ] || path=$path/$part.md
  mv "$path" "$target" && ln -s "$target" "$path" &&
    commit_all "$approved" || return 1
  if [ "$part" = spec ]; then
    echo "Changed requirement after approval" >> "$target"
  fi
  reject_input "$path" && git reset -q --hard "$original" &&
    both_bases covered "$tip" "$app"
}
for layout in standalone companion; do
  for part in spec plan tasks folder; do
    run_case "a linked $part cannot supply $layout coverage" pass 'linked_input'
  done
done

run_case "an earlier link cannot approve a replacement file" pass \
  'project && planned_feature && red && green &&
   mv "$fs" ../prior-spec && ln -s ../../../prior-spec "$fs" && commit_all "$approved" &&
   rm "$fs" && mv ../prior-spec "$fs" && commit_all "Replace link with a file" &&
   reject_input "$fs" && git commit -q --amend -m "$approved" && verified'

for part in spec plan tasks; do
  run_case "reject staged and working changes to approved $part" pass \
    'project && planned_feature && red && green && file=specs/999-fixture/$part.md &&
     echo changed >> "$file" && git add "$file" && git show "HEAD:$file" > "$file" &&
     reject_input "$file" && git restore --staged "$file" && verified &&
     git update-index --assume-unchanged "$file" && echo changed >> "$file" &&
     reject_input "$file" && git update-index --no-assume-unchanged "$file" &&
     git restore "$file" && verified &&
     feature_dir=specs/997-new && mkdir "$feature_dir" &&
     echo "Status: draft" > "$feature_dir/spec.md" && verified'
done
run_case "a previously approved file cannot be hidden by a working link" pass \
  'project && planned_feature && red && green &&
   mv "$ft" ../held-tasks && ln -s ../../../held-tasks "$ft" &&
   reject_input "$ft" && rm "$ft" && mv ../held-tasks "$ft" && verified'

section "Approved test paths"
run_case "a broadened pattern cannot turn implementation into tests" pass \
  'project && planned_feature && git update-ref refs/anchor/base refs/remotes/origin/main &&
   mkdir -p src && echo early > src/early.py && red &&
   test_paths "tests/**, src/early.py" && settings add ask "Edit(src/early.py)" && green &&
   refused "test path approval" && git reset -q --hard HEAD~2 && red && green && verified'
run_case "removing and restoring a test rule needs approval" pass \
  'project && planned_feature && test_paths "other/**" && settings add ask "Edit(other/**)" &&
   commit_all "Move test paths" && git restore --source HEAD~1 CLAUDE.md .claude/settings.json &&
   commit_all "Restore paths" && refused "test path approval" && git reset -q --hard HEAD~2 && verified'
run_case "permission removal cannot hide behind an unchanged declaration" pass \
  'project && planned_feature && settings drop "Edit(tests/**)" && commit_all "Remove protection" &&
   git restore --source HEAD~1 .claude/settings.json && commit_all "Restore protection" &&
   portable_result 1 "test path approval" && git reset -q --hard HEAD~2 && verified'
run_case "an approved new test path does not cover earlier production edits" pass \
  'project && planned_feature && mkdir -p extra && echo code > extra/new.py && red &&
   test_paths "tests/**, extra/**" && settings add ask "Edit(extra/**)" && green &&
   export ANCHOR_PATH_HISTORY="$(git rev-parse HEAD) tests/**,extra/**" &&
   refused "$tf has a combined commit" && git reset -q --hard HEAD~2 &&
   red && test_paths "tests/**, extra/**" && settings add ask "Edit(extra/**)" && green &&
   export ANCHOR_PATH_HISTORY="$(git rev-parse HEAD) tests/**,extra/**" && verified &&
   base_here && unset ANCHOR_PATH_HISTORY && verified'

section "Matched passing results"
run_case "a passing command must run the original test" pass \
  'project && planned_feature && red && original=$green_line &&
   green_line="Green 999 T1: Test: test_count | Command: lint | Result: pass" && green &&
   refused "$tf has no matching passing command" &&
   git reset -q --hard HEAD~1 && green_line=$original && green && verified'
run_case "a batch cannot omit the same required caller at both levels" pass \
  'team_setup && planned_feature && (cd ../team && plain_test) &&
   first_task "- Test commit: $(git -C ../team rev-parse HEAD)" &&
   (cd ../team && change count.py) && first_task "- Done: yes" &&
   export ANCHOR_CHECK_PLAN="{\"999 T1\":{\"test\":\"test_count\",\"command\":\"python3 tests/test_count.py\",\"also\":[\"check callers\"],\"primary\":{\"test\":\"test_count\",\"command\":\"python3 tests/test_count.py\",\"revision\":\"$(git -C ../team rev-parse HEAD)\",\"status\":0,\"count\":1}}}" &&
   commit_all "$(batch_message evidence)" && refused "workflow evidence: cannot read" &&
   git commit -q --amend -m "$(batch_message evidence callers)" && verified'

section "Setup approval boundary"
for prior in branch base; do
  run_case "removing project approval on $prior cannot reopen setup" pass \
    'template_repo && base_here && filled_in approved && commit_all "Approve project" &&
     if [ "$prior" = base ]; then base_here; fi &&
     filled_in draft && commit_all "Remove approval" && change src/later.txt &&
     refused "project approval" && portable_result 1 "project approval" &&
     git reset -q --hard HEAD~2 && verified && portable_result 0 "Workflow evidence verified"'
done
run_case "a draft remains structural until approval" pass \
  'template_repo && base_here && base=$(git rev-parse HEAD) &&
   git update-ref refs/anchor/base "$base" &&
   for stage in empty code; do
     if [ "$stage" = code ]; then change src/new.txt; fi &&
     structure_only && portable_result 0 && ! grep -q "Workflow evidence verified" "$tmp/portable.out" &&
     ! scripts/check-starter.sh --protected-evidence "$base" . > "$tmp/check.out" &&
     grep -Fq "FAIL project approval" "$tmp/check.out" &&
     ! grep -Fq "Workflow evidence verified" "$tmp/check.out" || exit 1
   done &&
   filled_in approved && commit_all "Approve setup" &&
   scripts/check-starter.sh --protected-evidence "$base" . > "$tmp/check.out" &&
   grep -Fxq "Workflow evidence verified" "$tmp/check.out"'

section "Test path ancestry"
companion_boundary() {
  ANCHOR_PATH_HISTORY=$(printf '[{"workflow":"%s","code":"%s","paths":["tests/**"]}]' "$1" "$2")
  export ANCHOR_PATH_HISTORY
}
run_case "late approval cannot cover the test or its own boundary" pass \
  'team_setup && workflow=$(git rev-parse HEAD) && base=$(git -C ../team rev-parse HEAD) &&
   planned_feature && team_red && test_tip=$(git -C ../team rev-parse HEAD) && team_green &&
   companion_boundary "$workflow" "$(git -C ../team rev-parse HEAD)" && refused "test path approval" &&
   companion_boundary "$workflow" "$test_tip" && portable_result 1 "test path approval" &&
   companion_boundary "$workflow" "$base" && verified'
run_case "an exception cannot use a later path decision" pass \
  'team_setup && workflow=$(git rev-parse HEAD) && base=$(git -C ../team rev-parse HEAD) &&
   planned_feature && (cd ../team && change guide.md) && tip=$(git -C ../team rev-parse HEAD) &&
   proof "$doc_proof | Commits: $tip" && companion_boundary "$workflow" "$tip" &&
   refused "test path approval" && companion_boundary "$workflow" "$base" && verified'
path_read_error() {
  real_git=$(command -v git) && export real_git edge && mkdir bin &&
    cat > bin/git <<'EOF'
#!/bin/sh
case " $* " in
  *" merge-base --is-ancestor $edge "*) exit 128 ;;
esac
exec "$real_git" "$@"
EOF
  chmod +x bin/git && PATH="$PWD/bin:$PATH" && export PATH
}
run_case "a Git ancestry error cannot select an older pattern" pass \
  'project && planned_feature && decision=$(git rev-parse HEAD) &&
   export ANCHOR_PATH_HISTORY="$decision tests/**" &&
   red && edge="$decision $(git rev-parse HEAD)" && green &&
   path_read_error && refused "test path approval" && edge=disabled && verified'
for stage in correction "intervening change"; do
  run_case "a path history error stops classification of the $stage" pass \
    'project && planned_feature && decision=$(git rev-parse HEAD) &&
     export ANCHOR_PATH_HISTORY="$decision tests/**" && red &&
     change tests/test_count.py && fix=$(git rev-parse HEAD) &&
     change docs/handoff.md && intervening=$(git rev-parse HEAD) &&
     echo "- Test fixes: $fix correction" >> "$ft" && green &&
     if [ "$stage" = correction ]; then edge="$decision $fix"; else edge="$decision $intervening"; fi &&
     path_read_error && refused "test path approval" && edge=disabled && verified'
done
run_case "a side branch needs an earlier decision before a merge" pass \
  'team_setup && workflow=$(git rev-parse HEAD) && base=$(git -C ../team rev-parse HEAD) &&
   planned_feature && (cd ../team && git checkout -qb side && change guide.md) &&
   side=$(git -C ../team rev-parse HEAD) &&
   (cd ../team && git checkout -q - && change other.md && base_here &&
    git merge -q --no-ff -m "Merge guide" side) &&
   proof "$doc_proof | Commits: $side" &&
   companion_boundary "$workflow" "$(git -C ../team rev-parse HEAD^1)" &&
   refused "test path approval" && companion_boundary "$workflow" "$base" &&
   verified "COVERED $(short ../team "$side") by 999 T1: guide.md"'

section "Approved stub coverage"
stub_plan() {
  ANCHOR_CHECK_PLAN=$(python3 - "$1" "$2" "$(git -C "$repo" rev-parse HEAD)" <<'PYTHON'
import json, sys
stub = dict(task="999 T1", revision=sys.argv[1], paths=[sys.argv[2]])
primary = dict(test="test_count", command="python3 tests/test_count.py", revision=sys.argv[3], count=1, status=0)
print(json.dumps({"999 T1":dict(test=primary["test"], command=primary["command"], also=[], stub=stub, primary=primary)}))
PYTHON
  ) || return 1
  export ANCHOR_CHECK_PLAN
}
for layout in standalone companion; do
  run_case "$layout rejects unapproved stubs before and after completion" pass \
    'if [ "$layout" = companion ]; then team_setup && repo=../team; else project && repo=.; fi &&
     planned_feature && (cd "$repo" && echo "raise NotImplementedError" > stub.py && commit_all "Declare count") &&
     oid=$(git -C "$repo" rev-parse HEAD) && red_line="$red_line | Stub: $oid" &&
     original=$(git rev-parse HEAD) &&
     if [ "$repo" = . ]; then red; else team_red; fi &&
     refused "stub approval" &&
     if [ "$repo" = . ]; then green; else team_green; fi &&
     refused "stub approval" && git reset -q --hard "$original" &&
     red_line="$red_line
Approval: user" &&
     if [ "$repo" = . ]; then red && green; else git -C ../team reset -q --hard "$oid" && team_red && team_green; fi &&
     stub_plan "$(git -C "$repo" rev-parse HEAD)" stub.py && refused "stub approval" &&
     stub_plan "$oid" other.py && refused "stub approval" &&
     stub_plan "$oid" stub.py && code_repo=$repo && both_bases verified "REVIEW stub" "$oid"'
done
run_case "an approved stub cannot also change tests" "stub approval" \
  'project && planned_feature && mkdir -p tests && echo test > tests/early.py &&
   echo "raise NotImplementedError" > stub.py && commit_all "Mix stub and test" &&
   red_line="$red_line | Stub: $(git rev-parse HEAD)
Approval: user" && red && green'

section "Required caller results"
caller_plan() {
  ANCHOR_CHECK_PLAN=$(python3 - "$1" "$2" <<'PYTHON'
import json, sys
revision, fault = sys.argv[1:]
also = ["caller", "lint"]
checks = [dict(command=c, revision=revision, status=0, count=1) for c in reversed(also)]
if fault in also:
    checks = [c for c in checks if c["command"] != fault]
elif fault == "failed":
    checks[0]["status"] = 1
elif fault == "empty":
    checks[0]["count"] = 0
elif fault == "stale":
    checks[0]["revision"] = "0"*40
elif fault == "contradiction":
    checks.append(dict(checks[0], status=1))
elif fault == "primary":
    also, checks = [], []
entry = dict(test="test_count", command="python3 tests/test_count.py", also=also)
entry["primary"] = dict(test="test_count", command="suite" if fault == "suite" else entry["command"],
                        revision=revision, count=1, status=0)
if fault != "absent":
    entry["results"] = checks
if fault == "suite":
    entry["observed"] = dict(test="test_count", command="suite", revision=revision)
print(json.dumps({"999 T1":entry}))
PYTHON
  ) || return 1
  export ANCHOR_CHECK_PLAN
}
for layout in standalone companion; do
  run_case "$layout requires each successful caller result at the implementation" pass \
    'if [ "$layout" = companion ]; then
       team_setup && planned_feature && team_red && team_green && tip=$(git -C ../team rev-parse HEAD)
     else
       project && planned_feature && red && green && tip=$(git rev-parse HEAD)
     fi &&
     for fault in absent caller lint failed empty stale contradiction; do
       caller_plan "$tip" "$fault" && refused "$tf has no matching passing command" || exit 1
     done &&
     caller_plan "$tip" valid && verified && caller_plan "$tip" primary && verified'
done
run_case "an equivalent suite still needs caller results" "$tf has no matching passing command" \
  'project && planned_feature && red &&
   green_line="Green 999 T1: Test: test_count | Command: suite | Result: pass" && green &&
   tip=$(git rev-parse HEAD) && caller_plan "$tip" suite && full=$ANCHOR_CHECK_PLAN &&
   ANCHOR_CHECK_PLAN=$(echo "$full" | python3 -c "import json,sys; d=json.load(sys.stdin); next(iter(d.values()))[\"results\"].pop(); print(json.dumps(d))") &&
   refused "$tf has no matching passing command" && ANCHOR_CHECK_PLAN=$full && verified'

section "Exception outcomes"
for outcome in failed skipped "pass and fail"; do
  run_case "verification refuses $outcome" pass \
    'project && kind_feature AC1 && valid=$(ver_proof) &&
     proof "$(echo "$valid" | sed "s/Result: pass/Result: $outcome/")" &&
     refused "$ep verification-only" && reproof "$valid" && verified'
done
run_case "verification must belong to the current history" pass \
  'project && kind_feature AC1 && valid=$(ver_proof) &&
   other=$(git commit-tree "HEAD^{tree}" -m "Unrelated") &&
   proof "verification-only | Command: check | Revision: $other | Result: pass" &&
   refused "$ep verification-only" && reproof "$valid" && verified'
run_case "refactoring checks must pass on the claimed change" pass \
  'counted && kind_feature AC1 && first=$(git rev-parse HEAD) && change src/count.py &&
   last=$(git rev-parse HEAD) && valid=$(refactor_proof "$first" "$last") &&
   proof "$(echo "$valid" | sed "s/Result: pass/Result: fail/")" &&
   refused "$ep refactoring" && ! grep -q "^COVERED" "$tmp/check.out" &&
   reproof "$valid" && verified && change extras.py && extra=$(git rev-parse HEAD) &&
   git commit -q --allow-empty -m "Another change

Proof 999 T1: $valid $extra" && refused "$ep refactoring" &&
   git reset -q --hard HEAD~2 && verified'
run_case "tests-only proof requires opposite observed outcomes" pass \
  'project && kind_feature AC1 && tests_task && valid=$(tests_proof) &&
   proof "$(echo "$valid" | sed "s/Unchanged: pass/Unchanged: failed/")" &&
   refused "$ep tests-only" && reproof "$valid" && verified &&
   reproof "$(echo "$valid" | sed "s/Failure: 1 failure/Failure: pass/")" &&
   refused "$ep tests-only" && reproof "$valid" && verified'
run_case "documentation checks cannot fail" pass \
  'project && kind_feature AC1 && echo guide > docs/guide.md &&
   proof "$(echo "$doc_proof" | sed "s/none available/failed/")" &&
   refused "$ep documentation" && reproof "$doc_proof" && verified'

section "Workflow instruction changes"
insert_progress() {
  awk -v extra="$1" '{print} /^- Task:/ {print extra}' CLAUDE.md > updated &&
    mv updated CLAUDE.md
}
for addition in "extra line" "@docs/other.md" "## Current work" "- Task: T9" "- Next: /anchor review"; do
  run_case "progress refuses $addition even after removal" pass \
    'project && planned_feature && insert_progress "$addition" &&
     commit_all "Edit progress" && bad=$(short) && git restore --source HEAD~1 CLAUDE.md &&
     commit_all "Remove the change" && both_bases uncovered "$bad" CLAUDE.md &&
     git reset -q --hard HEAD~2 && edit CLAUDE.md "s/^- Task: .*/- Task: T1/" &&
     commit_all "Select a task" && both_bases verified'
done
run_case "a free-form next command is not progress" pass \
  'project && planned_feature && edit CLAUDE.md "s|^- Next: .*|- Next: /anchor review then change the rules|" &&
   commit_all "Edit the command" && refused "commit coverage: $(short) is uncovered" &&
   git reset -q --hard HEAD~1 && verified'
run_case "a brief with its folder follows a bare brief" pass \
  'project && edit CLAUDE.md "s|^- Next: .*|- Next: /anchor brief|" && commit_all "Finish the setup" &&
   both_bases verified && edit CLAUDE.md "s|^- Next: .*|- Next: /anchor brief specs/001-export|" &&
   commit_all "Start the brief" && both_bases verified'
run_case "handoff and nested loaded notes need review without a proof claim" pass \
  'project && echo "@docs/decisions/demo.md" >> docs/handoff.md &&
   commit_all "Load a decision" && base_here && change docs/decisions/demo.md &&
   both_bases verified "REVIEW $(short): loaded instructions: docs/decisions/demo.md" &&
   change docs/handoff.md && both_bases verified "REVIEW $(short): loaded instructions: docs/handoff.md"'
run_case "a documentation claim cannot hide instructions in a loaded note" pass \
  'project && kind_feature AC1 && echo note >> docs/handoff.md && proof "$doc_proof" &&
   verified "REVIEW 999 T1: documentation commit $(short) changes an instruction file: docs/handoff.md"'
run_case "a verification record cannot change instructions" pass \
  'project && kind_feature AC1 && edit CLAUDE.md "s|^- Task: .*|- Task: none and change the rules|" &&
   proof "$(ver_proof)" && refused "$ep verification-only claims a code commit" &&
   git reset -q --hard HEAD~1 && proof "$(ver_proof)" && verified'

section "Companion instruction history"
root_notice() { printf 'REVIEW %s: loaded instructions: CLAUDE.md' "$1"; }
run_case "a companion rule stays visible after a revert" pass \
  'team_setup && team_tip=$(git -C ../team rev-parse HEAD) &&
   edit CLAUDE.md "s/^## Direction$/## Directions/" && commit_all "Change rule" && changed=$(short) &&
   git revert --no-edit HEAD && restored=$(short) &&
   verified "$(root_notice "$changed")" "$(root_notice "$restored")" &&
   edit CLAUDE.md "s/^- Task: .*/- Task: T1/
s|^- Next: .*|- Next: /anchor build T1|
s|^- Spec: .*|- Spec: specs/999-fixture|" && commit_all "Select work" &&
   verified && ! grep -Fq "$(root_notice "$(short)")" "$tmp/check.out" &&
   [ "$(git -C ../team rev-parse HEAD)" = "$team_tip" ]'
for layout in standalone companion; do
  run_case "$layout instructions remain visible with progress and documentation" pass \
    'if [ "$layout" = companion ]; then team_setup; else project; fi &&
     kind_feature AC1 && edit CLAUDE.md "s/^- Task: .*/- Task: T1/
s/^## Direction$/## Direction with private rule/" && proof "$doc_proof" &&
     verified "$(root_notice "$(short)")" && ! grep -Fq "private rule" "$tmp/check.out" &&
     portable_result 0 "$(root_notice "$(short)")"'
done
run_case "companion merge checks instructions against the second parent" pass \
  'team_setup && git checkout -qb other && echo "private rule" >> CLAUDE.md &&
   commit_all "Change rule" && git checkout -q - &&
   git merge -q --no-ff -s ours -m "Keep first parent" other &&
   verified "$(root_notice "$(short)")" && ! grep -Fq "private rule" "$tmp/check.out"'

section "Trusted legacy cutoff"
run_case "a late marker cannot conceal new work before an upgrade" pass \
  'filled_in approved && git init -q . && git symbolic-ref HEAD refs/heads/work && identity . &&
   git config core.hooksPath .githooks &&
   mv scripts/check-starter.sh ../held-checker && commit_all "Before adoption" && base_here &&
   change src/early.py && early=$(short) && mv ../held-checker scripts/check-starter.sh &&
   upgrade README.md && uncovered "$early" src/early.py &&
   base_here && verified'
run_case "marker removal and restoration cannot grant a legacy approval" pass \
  'older_project squash && git update-ref refs/remotes/origin/main HEAD~1 &&
   git rm -q scripts/check-starter.sh && commit_all "Remove" &&
   git restore --source HEAD~1 scripts/check-starter.sh && commit_all "Restore" &&
   refused "scope approval:" && base_here && verified "NOTICE older work"'

section "Scope approval order"
run_case "late approval cannot cover existing implementation" pass \
  'project && planned_feature && red && green && changed=$(git rev-parse HEAD) &&
   edit "$fs" "s/^- AC1:.*/- AC1: New scope/" && commit_all "$approved" &&
   refused "changed criterion: specs/999-fixture AC1" && git reset -q --hard "$changed" && verified'
run_case "same commit cannot approve its own implementation" pass \
  'project && planned_feature && red && prior=$(git rev-parse HEAD) &&
   edit "$fs" "s/^- AC1:.*/- AC1: New scope/" && green &&
   git commit -q --amend -m "$approved

$green_line" && refused "changed criterion: specs/999-fixture AC1" &&
   git reset -q --hard "$prior" && edit "$fs" "s/^- AC1:.*/- AC1: New scope/" &&
   commit_all "$approved" && green && verified'
run_case "recovery does not supply prior scope" pass \
  'project && planned_feature && combined && earlier=$(git rev-parse HEAD~1) && later=$(git rev-parse HEAD) &&
   edit "$fs" "s/^- AC1:.*/- AC1: New scope/" && commit_all "$approved" &&
   recovered "" "$earlier" "$later" && refused "changed criterion: specs/999-fixture AC1" &&
   git reset -q --hard "$later" && recovered && verified "$rv_notice"'
run_case "a companion needs the earlier team revision at approval" pass \
  'team_setup && base=$(git -C ../team rev-parse HEAD) && planned_feature &&
   workflow=$(git rev-parse HEAD) && team_red && team_green && tip=$(git -C ../team rev-parse HEAD) &&
   caller_plan "$tip" primary && selection=$ANCHOR_CHECK_PLAN &&
   for boundary in "$tip" "$base"; do
     ANCHOR_CHECK_PLAN=$(python3 -c "import json,sys; d=json.loads(sys.argv[1]); next(iter(d.values())).update(scope=dict(workflow=sys.argv[2], code=sys.argv[3], implementation=sys.argv[4])); print(json.dumps(d))" "$selection" "$workflow" "$boundary" "$tip") &&
     if [ "$boundary" = "$tip" ]; then refused "scope order:"; else verified; fi || exit 1
   done'

section "Observed primary result"
for fault in absent status count revision test command; do
  run_case "matching primary command still needs proof of $fault" pass \
    'project && planned_feature && red && green && caller_plan "$(git rev-parse HEAD)" primary &&
     valid=$ANCHOR_CHECK_PLAN &&
     ANCHOR_CHECK_PLAN=$(python3 - "$valid" "$fault" <<"PYTHON"
import json,sys
data=json.loads(sys.argv[1])
entry=data["999 T1"]
fault=sys.argv[2]
if fault=="absent":
    del entry["primary"]
else:
    entry["primary"][fault]={"status":1,"count":0,"revision":"0"*40,"test":"other","command":"lint"}[fault]
print(json.dumps(data))
PYTHON
     ) && refused "$tf has no matching passing command" &&
     ANCHOR_CHECK_PLAN=$valid && verified'
done

section "Setup result proof"
for after in "failed with details" "skipped for now" "unknown" "pass and fail"; do
  run_case "setup reads the result field beside $after" pass \
    'project && kind_feature "" && echo check > scripts/check-format.sh &&
     proof "setup | Check: scripts/check-format.sh | Before: accepts bad code | After: $after" &&
     refused "$ep setup" && ! grep -q "^COVERED" "$tmp/check.out" &&
     reproof "$(echo "$setup_proof" | sed "s/rejects bad code/$after/")" && verified &&
     reproof "$(echo "$setup_proof" | sed "s/rejects bad code/$after/; s/Result: pass/Result: fail/")" &&
     refused "$ep setup" && reproof "$setup_proof" && verified'
done
run_case "setup cannot substitute the command after approval" pass \
  'project && kind_feature "" && echo check > scripts/check-format.sh &&
   proof "setup | Check: other | Before: accepts bad code | After: rejects bad code" &&
   refused "$ep setup" && reproof "$(echo "$setup_proof" | sed "s/check-format/other/")" &&
   refused "$ep setup" && reproof "$setup_proof" && verified'

section "Recovery decision and outcome"
for failure in "pass" "0 failures" "skipped" "syntax error"; do
  run_case "recovery cannot use $failure as a demonstrated failure" pass \
    'project && planned_feature && combined && recovered && good=$(git log -1 --format=%B) &&
     git commit -q --amend -m "$(echo "$good" | sed "s/Failure: 1 failure/Failure: $failure/")" &&
     refused "$rv" && ! grep -q "^COVERED" "$tmp/check.out" &&
     git commit -q --amend -m "$good" && verified "$rv_notice"'
done
run_case "recovery accepts any reason after accepted, declined" pass \
  'project && planned_feature && combined && recovered &&
   git commit -q --amend -m "$(git log -1 --format=%B | sed "s/Decision: .*/Decision: accepted, declined/")" &&
   verified "$rv_notice"'
for decision in "declined, shared" "pending" "accepted" "I think this is fine"; do
  run_case "recovery requires an affirmative decision instead of $decision" pass \
    'project && planned_feature && combined && recovered && good=$(git log -1 --format=%B) &&
     git commit -q --amend -m "$(echo "$good" | sed "s/Decision: .*/Decision: $decision/")" &&
     refused "$rv" && ! grep -q "recovered verification, not test-first" "$tmp/check.out" &&
     git commit -q --amend -m "$good" && verified "$rv_notice"'
done
run_case "protected recovery needs an independent demonstration and decision" pass \
  'project && base=$(git rev-parse HEAD) && git update-ref refs/anchor/base "$base" &&
   planned_feature && prior=$(git rev-parse HEAD) && combined && tip=$(git rev-parse HEAD) && recovered &&
   ! scripts/check-starter.sh --protected-evidence "$base" . > "$tmp/check.out" &&
   grep -F "FAIL $rv" "$tmp/check.out" &&
   ANCHOR_CHECK_PLAN=$(python3 - "$prior" "$tip" <<"PYTHON"
import json,sys
test,command="test_count","python3 tests/test_count.py"
before=dict(test=test,command=command,revision=sys.argv[1],status=1,count=1,failure="missing count")
after=dict(test=test,command=command,revision=sys.argv[2],status=0,count=1)
decision=dict(task="999 T1",revision=sys.argv[2],accepted=True,reason="because the work was published")
proof=dict(before=before,after=after,expected="missing count",decision=decision)
print(json.dumps({"999 T1":dict(test=test,command=command,recovery=proof)}))
PYTHON
   ) && export ANCHOR_CHECK_PLAN &&
   scripts/check-starter.sh --protected-evidence "$base" . > "$tmp/check.out" &&
   grep -F "$rv_notice" "$tmp/check.out" && grep -Fx "Workflow evidence verified" "$tmp/check.out"'

section "Setup record identity"
setup_batch() {
  python3 - "$1" <<'PYTHON'
import json,sys
tip = sys.argv[1]
check = dict(command="scripts/check-format.sh", status=0, count=1, revision=tip)
fields = dict(Check=check["command"], Before="accepts bad code", After="rejects bad code", Result="pass")
proof = dict(revision=tip, kind="setup", task="T1", checks=[check], evidence=fields)
print("Record integrated task progress\n\n" + json.dumps(dict(
    revision=tip, checks=[check], tasks={"T1":dict(commits=[tip], proof=proof)})))
PYTHON
}
for order in direct-first batch-first; do
  run_case "mixed setup sources cannot transfer credit $order" pass \
    'team_setup && kind_feature "" && original=$(git rev-parse HEAD) &&
     (cd ../team && change format.sh && base_here && change extra.py) &&
     tip=$(git -C ../team rev-parse HEAD^) && other=$(git -C ../team rev-parse HEAD) &&
     first_task "- Done: yes" && batch=$(setup_batch "$tip") &&
     direct="Record setup

Proof 999 T1: $setup_proof | Commits: $other" &&
     if [ "$order" = direct-first ]; then first=$direct second=$batch; else first=$batch second=$direct; fi &&
     commit_all "$first" && echo note >> "$ft" && commit_all "$second" &&
     refused "setup record:" && ! grep -q "^COVERED" "$tmp/check.out" &&
     git reset -q --hard "$original" && first_task "- Done: yes" && commit_all "$batch" &&
     uncovered "$(short ../team)" extra.py &&
     git -C ../team reset -q --hard "$tip" && verified &&
     echo retry >> "$ft" && commit_all "$batch" && verified'
done

section "Companion setup approval order"
setup_pair() {
  ANCHOR_CHECK_PLAN=$(python3 - "$@" <<'PYTHON'
import json, sys
approval, base, prior, tip, fault = sys.argv[1:]
command = "scripts/check-format.sh"
before = dict(command=command, revision=prior, count=1, status=0, observation="accepts bad code")
after = dict(before, revision=tip, observation="rejects bad code")
item = dict(approval=approval, command=command, before=before, after=after)
if fault != "missing":
    boundary = dict(workflow=approval, code=base, task="999 T1", command=command)
    if fault == "late": boundary["code"] = tip
    if fault == "other": boundary["task"] = "999 T2"
    item["boundary"] = boundary
print(json.dumps({"999 T1":dict(setup=item)}))
PYTHON
  ) && export ANCHOR_CHECK_PLAN
}
for fault in missing late other; do
  run_case "setup refuses $fault companion decision" pass \
    'team_setup && base=$(git -C ../team rev-parse HEAD) && kind_feature "" &&
     approval=$(git rev-parse HEAD) && (cd ../team && change format.sh) &&
     tip=$(git -C ../team rev-parse HEAD) && proof "$setup_proof | Commits: $tip" &&
     setup_pair "$approval" "$base" "$base" "$tip" "$fault" &&
     refused "$ep setup" && ! grep -q "^COVERED" "$tmp/check.out" &&
     setup_pair "$approval" "$base" "$base" "$tip" valid && verified'
done

section "Verification-only completion"
for event in revert merge ordinary; do
  run_case "verification expires after a standalone $event" pass \
    'project && kind_feature AC1 && old=$(ver_proof) &&
     if [ "$event" != revert ]; then git checkout -qb side; fi &&
     change src/other.py &&
     case "$event" in
       revert) git revert --no-edit HEAD ;;
       merge) git checkout -q work && git merge -q --no-ff -s ours -m "Keep first parent" side ;;
       ordinary) git checkout -q work && git merge -q --no-ff -m "Merge" side ;;
     esac && base_here && proof "$old" && refused "$ep verification-only has changed code" &&
     git reset -q --hard HEAD~1 && proof "$(ver_proof)" && verified'
done
run_case "an ancestor alone cannot prove companion completion" pass \
  'team_setup && kind_feature AC1 && prior=$(git -C ../team rev-parse HEAD) &&
   (cd ../team && change app && base_here) && current=$(git -C ../team rev-parse HEAD) &&
   proof "verification-only | Command: check | Revision: $prior | Result: pass" &&
   refused "$ep verification-only" && reproof "verification-only | Command: check | Revision: $current | Result: pass" &&
   verified'
run_case "a reverted instruction still invalidates the run" pass \
  'project && kind_feature AC1 && old=$(ver_proof) && echo "rule" >> CLAUDE.md && commit_all "Rule" &&
   git revert --no-edit HEAD && base_here && proof "$old" &&
   refused "$ep verification-only has changed code" &&
   git reset -q --hard HEAD~1 && edit CLAUDE.md "s/^- Task: .*/- Task: T1/" &&
   commit_all "Select" && proof "$(ver_proof)" && verified'

section "Literal Git paths"
for layout in standalone companion; do
  run_case "$layout checks literal test edits and approved corrections" pass \
    'if [ "$layout" = companion ]; then team_setup && repo=../team; else project && repo=.; fi &&
     planned_feature &&
     if [ "$repo" = . ]; then red; else team_red; fi &&
     file="tests/é test \"case\".py" && echo change > "$repo/$file" &&
     if [ "$repo" = . ]; then green; else team_green; fi &&
     for quoting in true false; do
       git -C "$repo" config core.quotePath "$quoting" &&
       refused "$tf has an unlisted change" || exit 1
     done &&
     if [ "$repo" = . ]; then git reset -q --hard HEAD~1; else team_undo; fi &&
     (cd "$repo" && change "$file") && fix=$(short "$repo") &&
     echo "- Test fixes: $fix correction" >> "$ft" &&
     if [ "$repo" = . ]; then green; else team_green; fi && verified'
done
run_case "a literal test name survives Git display quoting" pass \
  'project && planned_feature && red &&
   git mv tests/test_count.py "tests/é \\count.py" && git commit -q --amend --no-edit &&
   green && verified'
run_case "a renamed test cannot become documentation" pass \
  'project && kind_feature AC1 && mkdir -p tests && echo test > "tests/é.py" &&
   commit_all "Test" && base_here && git mv "tests/é.py" guide.md &&
   proof "$doc_proof" && refused "$ep documentation has a commit that changes a test path" &&
   git reset -q --hard HEAD~1 && echo guide > guide.md && proof "$doc_proof" && verified'
for escape in "\\t" "\\n"; do
  run_case "a control character in a path refuses coverage ($escape)" pass \
    'project && kind_feature AC1 && file=$(printf "tests/one%btwo.py" "$escape") &&
     mkdir -p tests && echo changed > "$file" && proof "$doc_proof" &&
     refused "workflow evidence: cannot read" && ! grep -q "^COVERED " "$tmp/check.out" &&
     git reset -q --hard HEAD~1 && echo guide > guide.md && proof "$doc_proof" && verified'
done

section "Evidence capability"
run_case "protected evidence reports version two only after verification" pass \
  'project && base=$(git rev-parse HEAD) && git update-ref refs/anchor/base "$base" &&
   scripts/check-starter.sh --protected-evidence "$base" . > "$tmp/check.out" &&
   grep -Fx "anchor-evidence-v2" "$tmp/check.out" &&
   change src/uncovered && ! scripts/check-starter.sh --protected-evidence "$base" . > "$tmp/check.out" &&
   ! grep -Fxq "anchor-evidence-v2" "$tmp/check.out" &&
   git reset -q --hard "$base" && verified'

section "Executable Red outcomes"
for layout in standalone companion; do
  run_case "$layout rejects unsuccessful Red evidence and allows a valid retry" pass \
    'if [ "$layout" = standalone ]; then project; else team_setup; fi &&
     planned_feature && good=$red_line &&
     for outcome in pass "0 failures" skipped "syntax error" "broken environment" "missing dependency" "1 failure: other test"; do
       red_line="${good%1 failure}$outcome" &&
       if [ "$layout" = standalone ]; then red && green; else team_red && team_green; fi &&
       refused "$tf has no expected failure" && ! grep -q "^COVERED" "$tmp/check.out" &&
       if [ "$layout" = standalone ]; then git reset -q --hard HEAD~2; else team_undo && team_undo; fi || exit 1
     done &&
     red_line=$good &&
     if [ "$layout" = standalone ]; then red && green; else team_red && team_green; fi && verified'
done
run_case "open work cannot resume with an earlier pass" pass \
  'project && planned_feature && good=$red_line && red_line="${good%1 failure}pass" &&
   red && refused "$tf has no expected failure" && git reset -q --hard HEAD~1 &&
   red_line=$good && red && in_progress'
run_case "a batch cannot convert a skipped run into Red" pass \
  'team_setup && planned_feature && (cd ../team && plain_test) &&
   first_task "- Test commit: $(git -C ../team rev-parse HEAD)" &&
   (cd ../team && change count.py) && first_task "- Done: yes" && good=$(batch_message evidence) &&
   commit_all "$(echo "$good" | sed "s/1 failure/skipped/")" &&
   refused "$tf has no expected failure" && git commit -q --amend -m "$good" && verified'

section "Effective test references"
for selector in ";" "test_count;" "test_count;;test_count" "test_count::" "test_count."; do
  run_case "invalid test selector $selector" pass \
    'project && planned_feature && old=$red_line && success=$green_line &&
     red_line=$(echo "$old" | sed "s/Test: test_count/Test: $selector/") &&
     green_line=$(echo "$success" | sed "s/Test: test_count/Test: $selector/") &&
     red && green && refused "$tf names the test" && git reset -q --hard HEAD~2 &&
     red_line=$old && green_line=$success && red && green && verified'
done
for layout in standalone companion; do
  run_case "$layout checks the corrected test tree" pass \
    'if [ "$layout" = standalone ]; then project && repo=.; else team_setup && repo=../team; fi &&
     planned_feature && if [ "$repo" = . ]; then red; else team_red; fi &&
     (cd "$repo" && echo "def test_count_extra(): pass" > tests/test_count.py && commit_all "Replace test") &&
     fix=$(short "$repo") && echo "- Test fixes: $fix replace" >> "$ft" &&
     if [ "$repo" = . ]; then green; else team_green; fi &&
     refused "$tf names the test test_count" &&
     if [ "$repo" = . ]; then git reset -q --hard HEAD~1; else team_undo; fi &&
     (cd "$repo" && git mv tests/test_count.py tests/renamed.py &&
      echo "def test_count(): pass" >> tests/renamed.py && commit_all "Restore in renamed file") &&
     echo "- Test fixes: $fix replace, $(short "$repo") restore" >> "$ft" &&
     if [ "$repo" = . ]; then green; else team_green; fi && verified'
done
run_case "tests-only proof must use the final correction" pass \
  'project && kind_feature AC1 && tests_task && old=$(tests_proof) &&
   echo correction >> tests/test_count.py && git commit -qm "Correct" -- tests/test_count.py &&
   awk -v fix="$(short)" "{print} /^## T1:/ {print \"- Test fixes: \" fix \" correction\"}" "$ft" > tmp-tasks &&
   mv tmp-tasks "$ft" && valid=$(tests_proof) && proof "$old" && refused "$ep tests-only" &&
   reproof "$(echo "$valid" | sed "s/Test: test_count/Test: test_total/")" && refused "$ep tests-only" &&
   reproof "$valid" && verified'

section "Walkthrough evidence"
walkthrough_pair() {
  location=$1 result=$2
  if [ "$3" = empty ]; then echo "### T1: Empty" >> "$fp"; else walkthrough_steps; fi &&
  commit_all "Approve steps

Approval: user
Red 999 T1: Criterion: AC1 | Test: walkthrough $location | Command: fresh session | Revision: working tree | Expected: no stop | Observed: no stop" &&
  if [ "$3" = changed ]; then
    echo "3. Different step" >> "$fp" && commit_all "Alter procedure" &&
    git restore --source HEAD~1 "$fp" && commit_all "Restore procedure"
  fi &&
  if [ "$layout" = companion ]; then
    (cd ../team && change rule.md) && implementation=" | Implementation: $(git -C ../team rev-parse HEAD)"
  else
    echo rule >> .claude/skills/anchor/help.md && implementation=
  fi &&
  first_task "- Done: yes" && commit_all "Record the outcome

Green 999 T1: Test: walkthrough $location | Command: fresh session | Result: pass$implementation$result"
}
for layout in standalone companion; do
  run_case "$layout requires a real procedure and the after observation" pass \
    'if [ "$layout" = companion ]; then team_setup; else project; fi &&
     planned_feature && base=$(git rev-parse HEAD) && after=" | Observed: stopped before edits" &&
     walkthrough_pair "plan.md T1" "" valid && refused "$tf has incomplete walkthrough evidence" &&
     for fault in missing wrong empty outside changed; do
       git reset -q --hard "$base" &&
       if [ "$layout" = companion ]; then git -C ../team reset -q --hard HEAD~1; fi &&
       case $fault in
         missing) ref="missing.md T1" ;;
         wrong) ref="plan.md T99" ;;
         outside) ref="../other/plan.md T1" ;;
         *) ref="plan.md T1" ;;
       esac &&
       walkthrough_pair "$ref" "$after" "$fault" &&
       if [ "$fault" = changed ]; then
         verified "REVIEW 999 T1: the walkthrough steps changed after their approval."
       else
         refused "$tf has incomplete walkthrough evidence" && ! grep -q "^COVERED" "$tmp/check.out"
       fi || exit 1
     done &&
     git reset -q --hard "$base" &&
     if [ "$layout" = companion ]; then git -C ../team reset -q --hard HEAD~1; fi &&
     walkthrough_pair "plan.md T1" "$after" valid && verified'
done

section "Verification batch records"
verification_message() {
  python3 - "$@" <<'PYTHON'
import json,sys
tip, kind, fault = sys.argv[1:]
check = dict(command="verify", revision=tip, count=1, status=0)
fields = dict(Command="verify", Revision=tip, Result="pass")
proof = dict(task="T1", kind=kind, revision=tip, checks=[check], evidence=fields)
item = dict(proof=proof, commits=[])
combined = dict(check)
if fault == "claim": item["commits"] = [tip]
if fault == "wrong": combined["command"] = "other"
if fault == "stale": fields["Revision"] = "0"*40
print("Record integrated task progress\n\n" + json.dumps(dict(
    revision=tip, tasks={"T1":item}, checks=[combined])))
PYTHON
}
run_case "worker verification yields a verified record without code credit" pass \
  'project && planned_feature && tip=$(git rev-parse HEAD) && first_task "- Done: yes" &&
   commit_all "$(verification_message "$tip" verification valid)" &&
   verified && ! grep -q "^COVERED" "$tmp/check.out" &&
   for fault in stale claim wrong; do
     git commit -q --amend -m "$(verification_message "$tip" verification "$fault")" &&
     refused "workflow evidence: cannot read" || exit 1
   done &&
   git commit -q --amend -m "$(verification_message "$tip" verification-only valid)" && verified'

section "Changed scope after finished work"
# started LAYOUT: an approved feature. finished LAYOUT: its first task is done.
started() {
  layout=$1
  if [ "$1" = standalone ]; then project && code_repo=.; else team_setup && code_repo=../team; fi &&
    planned_feature
}
finished() {
  started "$1" &&
    if [ "$1" = standalone ]; then red && green; else team_red && team_green; fi &&
    first=$(short "$code_repo") && both_bases verified "COVERED $first by 999 T1: "
}
# plan_second CRITERIA: approves an open T2 together with any change to the spec.
plan_second() {
  printf '\n## T2: More\n- Criteria: %s\n- Test commit: none\n- Done: no\n' "$1" >> "$ft" &&
    commit_all "$approved"
}
# build_task FEATURE TASK CRITERIA NAME [STAGE]: builds an open task test-first
# with its own test. STAGE runs between the failing test and the implementation.
build_task() {
  list=$(ls specs/"$1"-*/tasks.md) || return 1
  record="Test: test_$4 | Command: python3 tests/test_$4.py"
  failing="Red $1 $2: Criterion: $3 | $record | Revision: working tree | Expected: no $4 | Observed: 1 failure"
  mkdir -p "$code_repo/tests" && echo "def test_$4(): assert $4" > "$code_repo/tests/test_$4.py" || return 1
  if [ "$layout" = standalone ]; then
    commit_all "Test $4

$failing"
  else
    (cd ../team && commit_all "Test $4")
  fi && added=$(git -C "$code_repo" rev-parse HEAD) && task_line "$2" "- Test commit: $added" || return 1
  if [ "$layout" = companion ]; then
    commit_all "Record the failing test

$failing" || return 1
  fi
  ${5-:} && echo "$4" >> "$code_repo/$4.py" || return 1
  if [ "$layout" = companion ]; then
    (cd ../team && commit_all "Add $4") || return 1
    record="$record | Implementation: $(git -C ../team rev-parse HEAD)"
  fi
  task_line "$2" "- Done: yes" && commit_all "Finish $4

Green $1 $2: $record | Result: pass"
}
# task_line TASK LINE: replaces the line of TASK in $list that starts like LINE.
task_line() {
  awk -v task="## $1:" -v line="$2" '/^## /{n = index($0, task) == 1}
    n && index($0, substr(line, 1, index(line, ":"))) == 1 {$0 = line} {print}' "$list" > "$list.tmp" && mv "$list.tmp" "$list"
}
# second CRITERIA: builds T2 of the fixture.
second() { build_task 999 T2 "$1" more; }
for layout in standalone companion; do
  run_case "$layout keeps finished work after a new criterion" pass \
    'finished $layout && echo "- AC3: Given two words, when counted, then the result is 2." >> "$fs" &&
     plan_second AC3 && both_bases verified "COVERED $first by 999 T1: " && second AC3 &&
     both_bases verified "COVERED $first by 999 T1: " "COVERED $(short "$code_repo") by 999 T2: "'
  for part in text example; do
    run_case "$layout needs new work for a changed criterion $part" pass \
      'finished $layout && kept=$(grep -A3 "^## T1:" "$ft") &&
       if [ $part = text ]; then edit "$fs" "s/then the result is 1/then the result is one/"
       else edit "$fs" "s/\"a\" gives 1/\"b\" gives 1/"; fi && commit_all "$approved" &&
       both_bases refused "changed criterion: specs/999-fixture AC1" && ! grep -q "criterion: .*AC2" "$tmp/check.out" &&
       plan_second AC1 && in_progress "999 AC1: " &&
       git -C "$code_repo" update-ref refs/anchor/base refs/remotes/origin/main &&
       refused "changed criterion: specs/999-fixture AC1" && git -C "$code_repo" update-ref -d refs/anchor/base &&
       second AC1 && both_bases verified "COVERED $first by 999 T1: " "COVERED $(short "$code_repo") by 999 T2: " &&
       [ "$(grep -A3 "^## T1:" "$ft")" = "$kept" ]'
  done
  run_case "$layout ignores white space in a criterion" pass \
    'finished $layout && edit "$fs" "s/Given one word, when/Given  one word,  when/" &&
     ! git diff --quiet && commit_all "$approved" && both_bases verified "COVERED $first by 999 T1: "'
  run_case "$layout refuses work before the first approval" "scope order:" \
    'started $layout && git reset -q --soft HEAD~1 && git commit -qm "Draft the fixture" &&
     if [ $layout = standalone ]; then red && green; else team_red && team_green; fi &&
     echo "Approved later." >> "$fs" && commit_all "$approved" && both_bases refused "scope order:"'
  run_case "$layout refuses a first approval that arrives with the finished task" "scope order:" \
    'started $layout && git reset -q --soft HEAD~1 && git commit -qm "Draft the fixture" &&
     if [ $layout = standalone ]; then red && green; else team_red && team_green; fi &&
     echo "Approved now." >> "$fs" && git add -A &&
     git commit -q --amend -m "$(git log -1 --format=%B)" -m "Approval: user" && both_bases refused "scope order:"'
done
# host_scope APPROVAL: the private plan names this approval for the finished task.
host_scope() {
  caller_plan "$(git -C ../team rev-parse HEAD)" primary &&
    ANCHOR_CHECK_PLAN=$(python3 -c "import json,sys; d=json.loads(sys.argv[1]); d['999 T1']['scope']=dict(workflow=sys.argv[2], code=sys.argv[3], implementation=sys.argv[4]); print(json.dumps(d))" \
      "$ANCHOR_CHECK_PLAN" "$1" "$(git -C ../team rev-parse HEAD~2)" "$(git -C ../team rev-parse HEAD)")
}
run_case "a later approval keeps the approval that the host recorded" pass \
  'started companion && launch=$(git rev-parse HEAD) && team_red &&
   echo "- AC3: Given two words, when counted, then the result is 2." >> "$fs" && plan_second AC3 &&
   later=$(git rev-parse HEAD) && team_green && edit "$ft" "/^## T2:/,\$ s/^- Done: yes/- Done: no/" &&
   git add -A && git commit -q --amend --no-edit &&
   for named in "$launch" "$later"; do host_scope "$named" && verified || exit 1; done &&
   host_scope "$(git rev-parse "$launch^")" && refused "scope order:" && ANCHOR_CHECK_PLAN='
run_case "a new criterion cannot arrive with the finished task that claims it" "changed criterion: specs/999-fixture AC3" \
  'project && planned_feature && red && echo "- AC3: Late" >> "$fs" && first_task "- Criteria: AC1, AC2, AC3" && green &&
   git commit -q --amend -m "$approved

$green_line" && both_bases refused "changed criterion: specs/999-fixture AC3"'

section "Draft revisions"
# drafted DOCUMENT: returns this document and the later ones to draft.
drafted() {
  case $1 in spec) later="spec plan tasks" ;; plan) later="plan tasks" ;; *) later=tasks ;; esac
  for f in $later; do edit "specs/999-fixture/$f.md" "s/^Status: approved/Status: draft/" || return 1; done
}
# protected_run COMMAND...: the same checkout with the base of a protected review.
protected_run() {
  git -C "$code_repo" update-ref refs/anchor/base refs/remotes/origin/main && "$@" &&
    git -C "$code_repo" update-ref -d refs/anchor/base
}
for layout in standalone companion; do
  for part in spec plan tasks; do
    run_case "$layout drafts a revised $part over finished work" pass \
      'finished $layout && approved_at=$(git rev-parse HEAD) && drafted $part &&
       in_progress "999: a revision is in draft, not verified" &&
       printf "\nMore detail.\n" >> "specs/999-fixture/$part.md" && in_progress && commit_all "Draft a revision" &&
       in_progress "$first: in progress, not verified" &&
       protected_run refused "commit coverage: $first is in progress, not verified" &&
       (cd "$code_repo" && change src/other.txt) && other=$(short "$code_repo") &&
       refused "commit coverage: $other is uncovered: src/other.txt" &&
       protected_run refused "commit coverage: $other is uncovered: src/other.txt" &&
       git -C "$code_repo" reset -q --hard HEAD~1 &&
       for f in spec plan tasks; do edit "specs/999-fixture/$f.md" "s/^Status: draft/Status: approved/"; done &&
       commit_all "$approved" && both_bases verified "COVERED $first by 999 T1: "'
  done
  run_case "$layout refuses a changed document that still says approved" pass \
    'finished $layout && for f in "$fs" "$fp" "$ft"; do
       echo "More detail." >> "$f" && refused "feature input: $f differs in the working copy" &&
       git add "$f" && refused "feature input: $f differs in the index" && git reset -q --hard &&
       cp "$f" ../saved && rm "$f" && ln -s "$PWD/../saved" "$f" && refused "feature input: $f is a link" &&
       rm "$f" && git reset -q --hard || exit 1
     done && both_bases verified "COVERED $first by 999 T1: "'
done

section "Delivered tasks"
# deliver HOW: the feature branch of the code repo lands on the default branch.
# A squash replaces its commits. The records squash keeps every message in one.
deliver() {
  (cd "$code_repo" && fork=$(git rev-parse refs/remotes/origin/main) &&
    case $1 in
      squash) landed=$(git commit-tree "HEAD^{tree}" -p "$fork" -m "Add the feature (#1)") ;;
      records) landed=$(git commit-tree "HEAD^{tree}" -p "$fork" -m "Add the feature (#1)

$(git log --reverse --format=%B "$fork..HEAD")") ;;
      merge) landed=$(git commit-tree "HEAD^{tree}" -p "$fork" -p HEAD -m "Merge the feature") ;;
    esac && git update-ref refs/remotes/origin/main "$landed")
}
# next_branch: the next work starts on the default branch.
next_branch() { git -C "$code_repo" reset -q --hard refs/remotes/origin/main; }
# noticed: one notice names the delivered task, which covers no commit.
noticed() {
  verified "NOTICE delivered tasks: 999 T1: " && [ "$(grep -c "^NOTICE delivered" "$tmp/check.out")" -eq 1 ] &&
    ! grep -q "^COVERED .* by 999 T1" "$tmp/check.out"
}
new_work() {
  (cd "$code_repo" && change src/other.txt) && other=$(short "$code_repo") &&
    both_bases uncovered "$other" src/other.txt && git -C "$code_repo" reset -q --hard HEAD~1
}
for layout in standalone companion; do
  for how in squash records merge; do
    run_case "$layout keeps a finished task after a delivery by $how" pass \
      'finished $layout && deliver $how && next_branch && both_bases noticed && new_work &&
       plan_second AC1 && both_bases noticed && second AC1 && both_bases noticed &&
       both_bases verified "COVERED $(short "$code_repo") by 999 T2: " && new_work'
  done
  run_case "$layout keeps the branch from before a squash" pass \
    'finished $layout && deliver squash && both_bases verified "COVERED $first by 999 T1: " &&
     git -C "$code_repo" merge -q --no-ff -m "Merge the default branch" refs/remotes/origin/main &&
     both_bases verified "COVERED $first by 999 T1: "'
  run_case "$layout needs new work for a changed criterion of a delivered task" pass \
    'finished $layout && deliver squash && next_branch && both_bases noticed &&
     edit "$fs" "s/then the result is 1/then the result is one/" && commit_all "$approved" &&
     both_bases refused "changed criterion: specs/999-fixture AC1" && plan_second AC1 &&
     second AC1 && both_bases noticed'
done
for how in squash merge; do
  run_case "a companion batch keeps its tasks after a delivery by $how" pass \
    'started companion && team_red && (cd ../team && echo count >> count.py && commit_all "Count the words") &&
     edit "$ft" "s/^- Done: no/- Done: yes/" && commit_all "$(batch_message evidence)" &&
     both_bases verified "COVERED $(short ../team) by 999 T1: " && deliver $how && next_branch &&
     both_bases noticed && new_work'
done
run_case "a merge gives no approval to a spec that only a rule approved" "is approved only by a rule" \
  'project && code_repo=. && planned_feature && approval "$fs" "$rule" && commit_all "Use the rule" &&
   base_here && refused "scope approval: $fs is approved only by a rule"'
run_case "a private result for a delivered task is ignored" pass \
  'finished companion && deliver squash && next_branch &&
   ANCHOR_CHECK_PLAN="{\"999 T1\": {\"test\": \"other\", \"command\": \"other\", \"also\": \"invalid\"}}" &&
   export ANCHOR_CHECK_PLAN && both_bases noticed'

section "Walkthrough labels"
# labeled LABEL CHANGE [APPROVAL]: an instruction change with its sequence under
# LABEL. CHANGE edits the plan between the two observations.
labeled() {
  # shellcheck disable=SC2034
  if [ "$layout" = companion ]; then team_setup && code_repo=../team; else project && code_repo=.; fi &&
    planned_feature && walkthrough_steps && printf '\n%s\n' "$1" >> "$fp" &&
    commit_all "Record the missing behavior

${3-Approval: user}
Red 999 T1: Criterion: AC1 | Test: walkthrough plan.md T1 | Command: fresh session | Revision: working tree | Expected: no stop${old_view- | Observed: no stop}" &&
    eval "$2" && implementation= &&
    if [ "$layout" = companion ]; then
      (cd ../team && change rule.md) && implementation=" | Implementation: $(git -C ../team rev-parse HEAD)"
    else
      echo rule >> .claude/skills/anchor/help.md
    fi &&
    first_task "- Done: yes" && commit_all "Record the outcome

Green 999 T1: Test: walkthrough plan.md T1 | Command: fresh session | Result: pass$implementation${new_view- | Observed: stopped before edits}"
}
# shellcheck disable=SC2034
steps_changed='REVIEW 999 T1: the walkthrough steps changed after their approval. Compare them.'
for layout in standalone companion; do
  for label in "behavior" "behavior: see \"Sequence\" in spec.md."; do
    run_case "$layout accepts the label $label" pass \
      'labeled "Proposed $label" "edit \"\$fp\" \"s/^Proposed behavior/Implemented behavior/\"" &&
       both_bases verified "by 999 T1: " && ! grep -q "steps changed" "$tmp/check.out"'
  done
  run_case "$layout reports changed walkthrough steps" pass \
    'labeled "Proposed behavior" "edit \"\$fp\" \"s/^2. Check the stop/2. Look for the stop/\"" &&
     both_bases verified "$steps_changed" "by 999 T1: " && [ "$(grep -c "steps changed" "$tmp/check.out")" -eq 1 ]'
  run_case "$layout needs an observation before the change" "$tf has a record with a missing field: Red:Observed" \
    'old_view= && labeled "Proposed behavior" : && both_bases refused "$tf has a record with a missing field: Red:Observed"'
  run_case "$layout needs an observation after the change" "$tf has incomplete walkthrough evidence" \
    'new_view= && labeled "Proposed behavior" : && both_bases refused "$tf has incomplete walkthrough evidence"'
  run_case "$layout needs the steps in the final plan" "$tf has incomplete walkthrough evidence" \
    'labeled "Proposed behavior" "edit \"\$fp\" \"/^[12]\\. /d\"" &&
     both_bases refused "$tf has incomplete walkthrough evidence"'
  run_case "$layout needs an approved plan for the steps" "$tf has incomplete walkthrough evidence" \
    'labeled "Proposed behavior" : "Not approved" && both_bases refused "$tf has incomplete walkthrough evidence"'
done

section "Descriptions in evidence"
# described LAYOUT EXPECTED [OBSERVED]: a finished task with these Red fields.
described() {
  kept_line=$red_line && red_line="${red_line%Expected:*}Expected: $2 | Observed: ${3:-1 failure}" &&
    started "$1" && if [ "$1" = standalone ]; then red && green; else team_red && team_green; fi &&
    red_line=$kept_line
}
# team_combined: the companion form of combined and recovered.
team_combined() {
  (cd ../team && mkdir -p tests && echo "def test_count(): assert count" > tests/test_count.py &&
    echo count > count.py && commit_all "Count the words") && first_task "- Done: yes" &&
    recovered "" "$(git -C ../team rev-parse HEAD~1)" "$(git -C ../team rev-parse HEAD)"
}
# reworded SED: changes the last record.
reworded() { git commit -q --amend -m "$(git log -1 --format=%B | sed "$1")"; }
for layout in standalone companion; do
  for text in "AssertionError: SyntaxError not raised" "the import reports 0 failures and skipped rows"; do
    run_case "$layout accepts the expected failure $text" pass \
      'described $layout "$text" && both_bases verified "by 999 T1: "'
  done
  for count in pass skipped "0 failures"; do
    run_case "$layout refuses $count as the result before the implementation" "$tf has no expected failure" \
      'described $layout "the count is missing" "$count" && both_bases refused "$tf has no expected failure"'
  done
  run_case "$layout setup reads only the result field" pass \
    'if [ $layout = standalone ]; then project && code_repo=.; else team_setup && code_repo=../team; fi &&
     kind_feature "" && claim= &&
     if [ $layout = standalone ]; then echo check > scripts/check-format.sh
     else (cd ../team && change format.sh) && claim=" | Commits: $(git -C ../team rev-parse HEAD)"; fi &&
     proof "$setup_proof$claim" && both_bases verified "by 999 T1: " &&
     reworded "s/After: [^|]* |/After: 12 passed, 0 failed |/" && both_bases verified "by 999 T1: " &&
     for result in fail skipped "0 failures"; do
       reworded "s/Result: [^|]*/Result: $result /" && both_bases refused "$ep setup" || exit 1
     done && reworded "s/Result: [^|]*/Result: pass /; s/ *$//" && verified'
  run_case "$layout recovery accepts any reason after accepted" pass \
    'started $layout && if [ $layout = standalone ]; then combined && recovered; else team_combined; fi &&
     both_bases verified "$rv_notice" &&
     reworded "s/Decision: .*/Decision: accepted, the pending release needs it/" && both_bases verified "$rv_notice" &&
     for decision in "declined, the pending release needs it" "accepted," "accepted"; do
       reworded "s/Decision: .*/Decision: $decision/" && both_bases refused "$rv" || exit 1
     done && reworded "s/Decision: .*/Decision: accepted, shared/" && verified "$rv_notice"'
  run_case "$layout leaves walkthrough observations to the reviewer" pass \
    'new_view=" | Observed: passed" && labeled "Proposed behavior" : && both_bases verified "by 999 T1: "'
done

section "Refusal facts and notices"
# messages: every refusal message in the checker, with its proof problems.
messages() {
  python3 -I - scripts/check-starter.sh <<'PY'
import re, sys
text = open(sys.argv[1]).read()
def show(found):
    found = re.sub(r"\$\(printf[^)]*\)+[^ ]*|\$\(git [^)]*\)|\$\{[^}]*\}", "X", found)
    return re.sub(r"\$\w+", "X", found.replace("$what", "test-first evidence: 999 T1"))
found = [show(m) for m in re.findall(r'(?m)^ *refuse "((?:[^"\\]|\\.|"\$[^"]*")*)"', text)]
calls = len(re.findall(r"(?m)^ *refuse ", text))
problems = [show(m) for m in re.findall(r'problem="([^"]+)"', text)]
inputs = [show(m) for m in re.findall(r'feature_failure "[^"]+" "([^"]+)"', text)]
if calls != len(found) or len(found) < 40 or len(problems) < 15 or len(inputs) < 8:
    sys.exit("unread refusals: " + str((calls, len(found), len(problems), len(inputs))))
# The problems below replace the last words of the shared proof refusal.
print(*(m for m in found if not m.endswith("T1 X X")), sep="\n")
print(*("exception proof: 999 T1 kind " + p for p in problems), sep="\n")
print(*("feature input: file " + i for i in inputs), sep="\n")
PY
}
# plan_recovery: the private results for the recovered task of combined.
plan_recovery() {
  ANCHOR_CHECK_PLAN=$(python3 - "$(git rev-parse HEAD~2)" "$(git rev-parse HEAD~1)" <<'PY'
import json, sys
test, command = "test_count", "python3 tests/test_count.py"
before = dict(test=test, command=command, revision=sys.argv[1], status=1, count=1, failure="missing count")
after = dict(test=test, command=command, revision=sys.argv[2], status=0, count=1)
decision = dict(task="999 T1", revision=sys.argv[2], accepted=True, reason="because the work was published")
print(json.dumps({"999 T1": dict(test=test, command=command, recovery=dict(
    before=before, after=after, expected="missing count", decision=decision))}))
PY
  ) && export ANCHOR_CHECK_PLAN
}
facts='No human approval
Work outside a task
No finished work for a criterion
Missing test
Wrong result
Wrong order
Missing proof
Unreadable or mismatched record'
known_facts() {
  messages > "$tmp/messages" && sed -n '/^fact() {/,/^}/p' scripts/check-starter.sh > "$tmp/fact" || return 1
  # shellcheck disable=SC1091
  . "$tmp/fact" && : > "$tmp/used" || return 1
  while IFS= read -r message; do
    named=$(fact "$message")
    if ! printf '%s\n' "$facts" | grep -Fxq "$named"; then echo "no fact for: $message"; return 1; fi
    echo "$named" >> "$tmp/used"
  done < "$tmp/messages"
  [ "$(sort -u "$tmp/used" | wc -l)" -eq 8 ]
}
run_case "every refusal names one of the eight facts" pass \
  'known_facts && [ "$(fact "an unknown message")" = "none, report this defect" ]'
# fact_line WHAT NAME: the refusal WHAT carries exactly this fact.
fact_line() {
  refused "$1" && grep -F -A1 "FAIL $1" "$tmp/check.out" | grep -Fxq "  Fact: $2" &&
    [ "$(grep -c "^  Fact: " "$tmp/check.out")" -eq "$(grep -c "^  Why: " "$tmp/check.out")" ]
}
run_case "refusals print their fact" pass \
  'project && planned_feature && approval "$fs" pending && commit_all "Edit" &&
   fact_line "scope approval:" "No human approval" && git reset -q --hard HEAD~1 &&
   change src/other.txt && fact_line "commit coverage:" "Work outside a task" && git reset -q --hard HEAD~1 &&
   plain_test && close_task "Count the words" && fact_line "$tf is done" "Missing proof" && git reset -q --hard HEAD~2 &&
   red && green && edit "$fs" "s/then the result is 1/then the result is one/" && commit_all "$approved" &&
   fact_line "changed criterion:" "No finished work for a criterion" && git reset -q --hard HEAD~3 &&
   combined && git commit -q --amend -m "Count the words

$red_line
$green_line" && fact_line "$tf has a Red commit" "Wrong order" && git reset -q --hard HEAD~1 &&
   red && change tests/test_count.py && green && fact_line "$tf has an unlisted" "Missing test" && git reset -q --hard HEAD~3 &&
   red_line="${red_line%1 failure}pass" && red && green && fact_line "$tf has no expected failure" "Wrong result" &&
   git reset -q --hard HEAD~2 && echo x >> "$fp" && fact_line "feature input:" "Unreadable or mismatched record" &&
   git checkout -q "$fp" && verified'
# formatted WHAT: the refusal WHAT shows how to write a failed and a passed run.
formatted() { refused "$1" && grep -Fq '  Format: write a failed run as "1 failure" or "2 failures" and a passed run as "pass".' "$tmp/check.out"; }
run_case "a wrong result shows the format: Red and Green" pass \
  'project && planned_feature && kept_line=$red_line && red_line="${red_line%Observed:*}Observed: the test failed" && red && green &&
   formatted "$tf has no expected failure" && git reset -q --hard HEAD~2 && red_line=$kept_line &&
   kept_line=$green_line && green_line="${green_line%pass}passed" && red && green &&
   formatted "$tf has a Green record without a passing result" && git reset -q --hard HEAD~1 && green_line=$kept_line &&
   green && verified && ! grep -q "  Format:" "$tmp/check.out" &&
   change src/other.txt && refused "commit coverage:" && ! grep -q "  Format:" "$tmp/check.out" &&
   git reset -q --hard HEAD~1 && verified'
run_case "a wrong result shows the format: Recovered" pass \
  'project && planned_feature && combined && recovered && good=$(git log -1 --format=%B) &&
   git commit -q --amend -m "$(printf "%s\n" "$good" | sed "s/Failure: 1 failure/Failure: it failed/")" &&
   formatted "$rv lacks matching failure" &&
   git commit -q --amend -m "$(printf "%s\n" "$good" | sed "s/Result: pass/Result: passed/")" &&
   formatted "$rv is incomplete: Result" && git commit -q --amend -m "$good" && verified "$rv_notice"'
run_case "a wrong result shows the format: tests-only" pass \
  'project && kind_feature AC1 && tests_task && valid=$(tests_proof) &&
   proof "$(printf "%s" "$valid" | sed "s/Unchanged: pass/Unchanged: ok/")" && formatted "$ep tests-only requires a pass" &&
   reproof "$(printf "%s" "$valid" | sed "s/Failure: 1 failure/Failure: broken/")" &&
   formatted "$ep tests-only requires a pass" && reproof "$valid" && verified'
run_case "a wrong result shows the format: verification-only" pass \
  'project && kind_feature AC1 && valid=$(ver_proof) && proof "${valid%pass}ok" &&
   formatted "$ep verification-only requires a passing run" && reproof "$valid" && verified'
run_case "a wrong result shows the format: setup" pass \
  'project && kind_feature "" && echo "#!/bin/sh" > scripts/check-format.sh && proof "${setup_proof%pass}ok" &&
   formatted "$ep setup requires the approved command" && reproof "$setup_proof" && verified'
run_case "a wrong result shows the format: refactoring" pass \
  'counted && kind_feature AC1 && before=$(git rev-parse HEAD) && echo "# simpler" >> src/count.py &&
   commit_all "Simplify the count" && valid=$(refactor_proof "$before" "$(git rev-parse HEAD)") &&
   proof "$(printf "%s" "$valid" | sed "s/Result: pass/Result: ok/")" &&
   formatted "$ep refactoring requires passing regression results" && reproof "$valid" && verified'
for layout in standalone companion; do
  run_case "$layout lists the recorded text for the reviewer" pass \
    'finished $layout && tip=$(git -C "$code_repo" rev-parse HEAD) &&
     both_bases verified "REVIEW recorded text: 999 T1: read Expected, Observed" &&
     [ "$(grep -c "^REVIEW recorded text" "$tmp/check.out")" -eq 1 ] &&
     ! grep "^REVIEW" "$tmp/check.out" | grep -i verified &&
     deliver squash && next_branch && verified && ! grep -q "^REVIEW recorded text" "$tmp/check.out"'
done
run_case "the protected check returns the recorded text to the reviewer" pass \
  'project && base=$(git rev-parse HEAD) && git update-ref refs/anchor/base "$base" && planned_feature && combined &&
   recovered && plan_recovery && scripts/check-starter.sh --protected-evidence "$base" . > "$tmp/check.out" &&
   grep "^REVIEW recorded text: 999 T1: " "$tmp/check.out" && grep -Fx "Workflow evidence verified" "$tmp/check.out"'

section "Uncommitted progress"
# shellcheck disable=SC2034
progress_open='specs/999-fixture: progress is not committed, not verified'
# protected_input FILE: the protected check refuses the uncommitted change.
protected_input() {
  base=$(git -C "$code_repo" rev-parse refs/remotes/origin/main) && git -C "$code_repo" update-ref refs/anchor/base "$base" &&
    ! scripts/check-starter.sh --protected-evidence "$base" "$code_repo" > "$tmp/check.out" 2>&1 &&
    grep -Fq "FAIL feature input: $1 differs in the " "$tmp/check.out" &&
    git -C "$code_repo" update-ref -d refs/anchor/base
}
for layout in standalone companion; do
  run_case "$layout continues a build with uncommitted progress" pass \
    'started $layout && printf "\n## Task sequences\n\n### T1: Count\n\nProposed behavior\n" >> "$fp" &&
     commit_all "Plan the sequence" && if [ $layout = standalone ]; then red; else team_red; fi && in_progress &&
     for change in commit fixes done; do
       case $change in
         commit) first_task "- Test commit: 1234567" ;;
         fixes) echo "- Test fixes: 1234567 corrects a typing error" >> "$ft" ;;
         done) first_task "- Done: yes" ;;
       esac && in_progress "$progress_open" && git add "$ft" && in_progress "$progress_open" &&
       ! grep -q "^COVERED" "$tmp/check.out" && git reset -q --hard || exit 1
     done &&
     edit "$fp" "s/^Proposed behavior/Implemented behavior/" && echo "More steps." >> "$fp" &&
     in_progress "$progress_open" && protected_input "$fp" && git checkout -q "$fp" &&
     if [ $layout = standalone ]; then green; else team_green; fi && both_bases verified "by 999 T1: "'
  run_case "$layout refuses other changes beside uncommitted progress" pass \
    'finished $layout && first_task "- Done: no" && in_progress "$progress_open" && protected_input "$ft" &&
     first_task "- Criteria: AC1" && refused "feature input: $ft differs in the working copy" && git reset -q --hard &&
     printf "\n## Task sequences\n" >> "$fp" && commit_all "Add the sequences" &&
     edit "$fp" "s/^# 999: plan/# 999: other plan/" && echo "More steps." >> "$fp" &&
     refused "feature input: $fp differs in the working copy" && git reset -q --hard &&
     first_task "- Criteria: AC1" && git add "$ft" && git show "HEAD:$ft" > "$ft" && first_task "- Done: no" &&
     refused "feature input: $ft differs in the index" && git reset -q --hard && both_bases verified "by 999 T1: "'
done

section "Workflows that must pass"
# next_feature: approves a new feature with one open task.
next_feature() {
  mkdir specs/998-next && for f in spec plan tasks; do
    git show "HEAD:specs/999-fixture/$f.md" | sed "s/^# 999/# 998/; s/^- Done: yes/- Done: no/
s/^- Test commit: .*/- Test commit: none/; s/^- Test fixes: .*/- Test fixes: none/" > "specs/998-next/$f.md" || return 1
  done
  commit_all "$approved"
}
# exception KIND: completes T1 with the proof of KIND in this layout.
exception() {
  if [ "$1" = setup ]; then kind_feature ""; else kind_feature AC1; fi && prior=$(git -C "$code_repo" rev-parse HEAD) &&
    case $1 in
      tests-only) (cd "$code_repo" && plain_test) ;;
      documentation) (cd "$code_repo" && mkdir -p docs && echo guide > docs/guide.md) ;;
      setup) (cd "$code_repo" && mkdir -p scripts && echo check > scripts/check-format.sh) ;;
      refactoring) (cd "$code_repo" && mkdir -p src && change src/count.py) ;;
    esac && claim= || return 1
  if [ "$layout" = companion ]; then
    case $1 in documentation | setup) (cd ../team && commit_all "Change the $1") || return 1 ;; esac
    claim=" | Commits: $(git -C ../team rev-parse HEAD)"
  fi
  tip=$(git -C "$code_repo" rev-parse HEAD)
  case $1 in
    setup) proof "$setup_proof$claim" ;;
    documentation) proof "$doc_proof$claim" ;;
    tests-only)
      first_task "- Test commit: $tip" && proof "$(tests_proof | sed "s/Revision: [0-9a-f]*/Revision: $tip/")$claim" ;;
    verification-only)
      if [ "$layout" = companion ]; then claim=" | Completion: $tip"; fi
      proof "$(ver_proof | sed "s/Revision: [0-9a-f]*/Revision: $tip/")$claim" ;;
    refactoring) proof "$(refactor_proof "$prior" "$tip")" ;;
  esac
}
# stubbed: a test-first task whose approved stub comes before the test.
stubbed() {
  planned_feature && (cd "$code_repo" && echo "raise NotImplementedError" > stub.py && commit_all "Add a stub") &&
    kept_line=$red_line && red_line="$red_line | Stub: $(git -C "$code_repo" rev-parse HEAD)
Approval: user" && if [ "$layout" = standalone ]; then red && green; else team_red && team_green; fi && red_line=$kept_line
}
# layout_project: an approved project of this layout without a feature.
layout_project() {
  if [ "$layout" = standalone ]; then project && code_repo=.; else team_setup && code_repo=../team; fi
}
for layout in standalone companion; do
  run_case "W1 $layout: build a task test-first up to the final review" pass \
    'started $layout && both_bases verified &&
     if [ $layout = standalone ]; then red; else team_red; fi && in_progress &&
     if [ $layout = standalone ]; then green; else team_green; fi && both_bases verified "by 999 T1: "'
  run_case "W2 $layout: stop after the test commit and continue in a new session" pass \
    'started $layout && if [ $layout = standalone ]; then red; else team_red; fi && in_progress &&
     (cd "$code_repo" && mkdir -p src && echo draft >> src/count.py) && in_progress && (cd "$code_repo" && git add src) &&
     in_progress && if [ $layout = standalone ]; then green; else team_green; fi && both_bases verified "by 999 T1: "'
  run_case "W3 $layout: correct a refusal and run the same check again" pass \
    'finished $layout && saved=$(git log -1 --format=%B) && reworded "s/ | Result: pass//" &&
     refused "$tf has a record with a missing field: Green:Result" && git commit -q --amend -m "$saved" &&
     both_bases verified "by 999 T1: "'
  run_case "W4 $layout: approve a new criterion after finished work and build it" pass \
    'finished $layout && drafted spec && in_progress && echo "- AC3: Given two words, then the result is 2." >> "$fs" &&
     in_progress && commit_all "Draft a new criterion" && in_progress &&
     for f in "$fs" "$fp" "$ft"; do edit "$f" "s/^Status: draft/Status: approved/"; done && plan_second AC3 &&
     both_bases verified && build_task 999 T2 AC3 more in_progress && both_bases verified "by 999 T1: " "by 999 T2: "'
  run_case "W5 $layout: deliver a feature and start another" pass \
    'finished $layout && start=$(git rev-parse HEAD) && tip=$(git -C "$code_repo" rev-parse HEAD) &&
     trunk=$(git -C "$code_repo" rev-parse refs/remotes/origin/main) && for how in merge squash records; do
       git -C "$code_repo" update-ref refs/remotes/origin/main "$trunk" && git reset -q --hard "$start" &&
       git -C "$code_repo" reset -q --hard "$tip" && deliver $how && verified && next_branch && both_bases noticed &&
       next_feature && both_bases noticed && build_task 998 T1 AC1 other in_progress &&
       both_bases verified "NOTICE delivered tasks: 999 T1: " "by 998 T1: " || exit 1
     done'
  run_case "W6 $layout: complete an instruction change with each sequence label" pass \
    'layout_project && start=$(git rev-parse HEAD) && tip=$(git -C "$code_repo" rev-parse HEAD) &&
     layout_project() { git reset -q --hard "$start" && git -C "$code_repo" reset -q --hard "$tip"; } &&
     for label in "behavior" "behavior: see \"Sequence\" in spec.md"; do
       layout_project && planned_feature && walkthrough_steps && printf "\nProposed %s\n" "$label" >> "$fp" &&
       commit_all "Record the missing behavior

Approval: user
Red 999 T1: Criterion: AC1 | Test: walkthrough plan.md T1 | Command: fresh session | Revision: working tree | Expected: no stop | Observed: no stop" &&
       check_copy 0 && edit "$fp" "s/^Proposed behavior/Implemented behavior/" && implementation= &&
       if [ $layout = companion ]; then
         (cd ../team && change rule.md) && implementation=" | Implementation: $(git -C ../team rev-parse HEAD)"
       else echo rule >> .claude/skills/anchor/help.md; fi && first_task "- Done: yes" && commit_all "Record the outcome

Green 999 T1: Test: walkthrough plan.md T1 | Command: fresh session | Result: pass$implementation | Observed: stopped" &&
       both_bases verified "by 999 T1: " && ! grep -q "steps changed" "$tmp/check.out" || exit 1
     done'
  run_case "W7 $layout: complete each exception kind" pass \
    'layout_project && start=$(git rev-parse HEAD) && base=$(git -C "$code_repo" rev-parse HEAD) &&
     for kind in setup documentation tests-only verification-only refactoring stub; do
       git reset -q --hard "$start" && git -C "$code_repo" reset -q --hard "$base" &&
       if [ $kind = stub ]; then stubbed; else exception $kind; fi && both_bases verified || { echo "kind: $kind"; exit 1; }
     done'
  run_case "W9 $layout: upgrade a project with older finished work and build a new task" pass \
    'older_done && code_repo=. && if [ $layout = companion ]; then
       companion && identity ../team && code_repo=../team && (cd ../team && change app) && base_here ../team &&
       commit_all "Set up the companion"
     fi && both_bases verified "NOTICE older tasks: 1 task" &&
     echo "- AC3: Given two words, then the result is 2." >> "$fs" && approval "$fs" user && plan_second AC3 &&
     both_bases verified && build_task 999 T2 AC3 more in_progress &&
     both_bases verified "NOTICE older tasks: 1 task" "by 999 T2: "'
  run_case "W10 $layout: recover a task that was published in one commit" pass \
    'started $layout && if [ $layout = standalone ]; then combined && recovered; else team_combined; fi &&
     both_bases verified "$rv_notice"'
done

section "Older work in real setups"
# older_companion: an upgraded companion with older finished work. It has only
# the starter remote, as after "git clone -o starter".
older_companion() {
  older_done && companion && identity ../team && code_repo=../team && layout=companion &&
    (cd ../team && change app) && base_here ../team && commit_all "Set up the companion" &&
    git update-ref -d refs/remotes/origin/main && git update-ref refs/remotes/starter/main HEAD &&
    [ -z "$(git for-each-ref refs/remotes/origin)" ]
}
# snapshot_run COMMAND...: runs in clones without remotes, as in a protected review.
snapshot_run() {
  shots=$(mktemp -d "$tmp/shot.XXXXXX") && git clone -q --no-local . "$shots/copy" &&
    git clone -q --no-local ../team "$shots/team" && (cd "$shots/team" &&
      git fetch -q origin "$(git -C "$copy/../team" rev-parse refs/remotes/origin/main)" &&
      git update-ref refs/anchor/base FETCH_HEAD && git remote remove origin) &&
    (cd "$shots/copy" && git remote remove origin && git config core.hooksPath .githooks && "$@")
}
# shellcheck disable=SC2034
older_notice='NOTICE older tasks: 1 task'
run_case "an upgraded companion keeps older work with only the starter remote" pass \
  'older_companion && verified "$older_notice" && snapshot_run verified "$older_notice" &&
   echo "- AC3: Given two words, then the result is 2." >> "$fs" && approval "$fs" user && plan_second AC3 &&
   verified "$older_notice" && build_task 999 T2 AC3 more in_progress &&
   verified "$older_notice" "by 999 T2: " && snapshot_run verified "$older_notice" "by 999 T2: "'
run_case "an upgraded companion still refuses team work without a task" pass \
  'older_companion && (cd ../team && change src/extra.py) && extra=$(short ../team) &&
   refused "commit coverage: $extra is uncovered" && snapshot_run refused "commit coverage: $extra is uncovered" &&
   git -C ../team reset -q --hard HEAD~1 && verified'
# upgrade_branch: a standalone project upgrades on a branch. Its older spec was approved by a rule.
upgrade_branch() {
  older_done && code_repo=. && git update-ref refs/remotes/origin/main HEAD~1 && mkdir -p .anchor &&
    echo "{\"baseline\": \"new\"}" > .anchor/starter.json && git add -A && git commit -q --amend --no-edit
}
run_case "an upgrade branch keeps older work before its merge" pass \
  'upgrade_branch && verified "NOTICE older work: 1" "$older_notice" &&
   change src/later.py && uncovered "$(short)" src/later.py && git reset -q --hard HEAD~1 && verified'
run_case "an upgrade branch cannot hide its earlier work" pass \
  'upgrade_branch && tip=$(git rev-parse HEAD) && git reset -q --hard HEAD~1 && change src/early.py && early=$(short) &&
   git cherry-pick "$tip" && uncovered "$early" src/early.py && git reset -q --hard "$tip" && verified'

section "Advanced default branch"
# advance [FILE]: another change to FILE lands on the default branch and is fetched.
advance() {
  (cd "$code_repo" && at=$(git rev-parse refs/remotes/origin/main) && file=${1-unrelated.txt} &&
    blob=$( { git show "$at:$file" 2> /dev/null; echo "Another line."; } | git hash-object -w --stdin) &&
    export GIT_INDEX_FILE="$tmp/advance.index" && git read-tree "$at" &&
    git update-index --add --cacheinfo "100644,$blob,$file" && tree=$(git write-tree) && unset GIT_INDEX_FILE &&
    git update-ref refs/remotes/origin/main "$(git commit-tree "$tree" -p "$at" -m "Another change (#2)

Approval: user")")
}
for layout in standalone companion; do
  for how in merge squash records; do
    run_case "$layout keeps work delivered by $how while the default branch advances" pass \
      'finished $layout && deliver $how && next_branch && next_feature && advance && both_bases noticed &&
       build_task 998 T1 AC1 other in_progress && both_bases verified "by 998 T1: " && advance &&
       both_bases verified "by 998 T1: " && new_work &&
       git -C "$code_repo" merge -q --no-ff -m "Merge the default branch" refs/remotes/origin/main &&
       both_bases verified "by 998 T1: "'
    run_case "$layout keeps the old branch after a delivery by $how" pass \
      'finished $layout && deliver $how && advance && both_bases verified &&
       git -C "$code_repo" merge -q --no-ff -m "Merge the default branch" refs/remotes/origin/main && both_bases verified'
  done
done
run_case "a delivered spec that changes on the default branch does not fail an earlier branch" pass \
  'finished standalone && deliver squash && next_branch && next_feature && advance "$fs" && both_bases noticed && new_work'
run_case "an advanced default branch gives no approval to a rule" "is approved only by a rule" \
  'project && code_repo=. && planned_feature && approval "$fs" "$rule" && commit_all "Use the rule" &&
   base_here && next_feature && advance && refused "scope approval: $fs is approved only by a rule"'

section "Corrected records after a delivery"
# wrong SED: SED breaks the last record, and the check refuses it. The commit is published.
# shellcheck disable=SC2034
wrong() {
  line=$(git log -1 --format=%B | grep -E "^(Green|Proof|Recovered) ") && reworded "$1" &&
    published=$(git rev-parse HEAD) && check_copy 1 "  Fact: "
}
# corrected LINE: a new commit holds the complete corrected record.
corrected() { echo note >> "$fp" && commit_all "Correct the record

$1"; }
# after_each_delivery: the check passes now and after each delivery with new work.
after_each_delivery() {
  both_bases verified || return 1
  for how in records squash merge; do
    here=$(git rev-parse HEAD) tip=$(git -C "$code_repo" rev-parse HEAD) trunk=$(git -C "$code_repo" rev-parse refs/remotes/origin/main)
    deliver $how && next_branch && advance && both_bases verified && new_work &&
      git -C "$code_repo" update-ref refs/remotes/origin/main "$trunk" &&
      git -C "$code_repo" reset -q --hard "$tip" && git reset -q --hard "$here" || return 1
  done
}
for layout in standalone companion; do
  for kind in documentation tests-only verification-only refactoring; do
    # shellcheck disable=SC2034
    case $kind in
      documentation) fault="s/ | Verified: [^|]*|/ |/" ;;
      tests-only) fault="s/ | Defect: [^|]*|/ |/" ;;
      verification-only) fault="s/ | Result: pass//" ;;
      refactoring) fault="s/ | Covered: [^|]*|/ |/" ;;
    esac
    run_case "$layout keeps a corrected $kind record after a delivery" pass \
      'layout_project && exception $kind && wrong "$fault" &&
       if [ $layout:$kind = standalone:documentation ]; then line="$line | Commits: $published"; fi &&
       corrected "$line" && after_each_delivery'
  done
  run_case "$layout refuses two records of one kind in a candidate commit" "workflow evidence: cannot read the records" \
    'finished $layout && git commit -q --amend -m "$(git log -1 --format=%B)
$(git log -1 --format=%B | grep "^Green" | sed "s/test_count.py/other.py/")"'
done

section "Corrections of published records"
for layout in standalone companion; do
  for fault in "s/ | Before: [^|]*|/ |/" "s/Result: pass/Result: fail/"; do
    run_case "$layout corrects a published setup record ($fault)" pass \
      'layout_project && exception setup && wrong "$fault" &&
       if [ $layout = standalone ]; then line="$line | Commits: $published"; fi && corrected "$line" &&
       both_bases verified "by 999 T1: " && after_each_delivery'
  done
  run_case "$layout corrects a published recovery" pass \
    'started $layout && if [ $layout = standalone ]; then combined && recovered; else team_combined; fi &&
     wrong "s/ | Decision: .*//" && corrected "$line" && both_bases verified "$rv_notice" && after_each_delivery'
  run_case "$layout recovers a separate test commit without its failing record" pass \
    'started $layout && (cd "$code_repo" && plain_test) && tested=$(git -C "$code_repo" rev-parse HEAD) &&
     (cd "$code_repo" && change count.py) && built=$(git -C "$code_repo" rev-parse HEAD) &&
     first_task "- Test commit: $tested" && first_task "- Done: yes" && recovered "" "$tested" "$built" &&
     both_bases verified "$rv_notice" "COVERED $(short "$code_repo" "$tested") by 999 T1" && after_each_delivery'
  run_case "$layout recovery does not cover a test commit with other code" pass \
    'started $layout && (cd "$code_repo" && mkdir -p tests && echo "def test_count(): assert count" > tests/test_count.py &&
       echo x > app.py && commit_all "Mixed") && tested=$(git -C "$code_repo" rev-parse HEAD) &&
     (cd "$code_repo" && change count.py) && first_task "- Test commit: $tested" && first_task "- Done: yes" &&
     recovered "" "$tested" "$(git -C "$code_repo" rev-parse HEAD)" &&
     both_bases refused "commit coverage: $(short "$code_repo" "$tested") is uncovered" &&
     first_task "- Done: no" && commit_all "Open the task" && in_progress'
done
run_case "a published Green record is corrected by a recovery" pass \
  'finished standalone && layout=standalone && wrong "s/ | Result: pass//" &&
   corrected "Recovered 999 T1: Test: test_count | Command: python3 tests/test_count.py | Earlier: $(git rev-parse HEAD~1) | Failure: 1 failure | Later: $published | Result: pass | Decision: accepted, because the work was published" &&
   both_bases verified "$rv_notice" && after_each_delivery'
run_case "a companion Green record is corrected in a new commit" pass \
  'finished companion && layout=companion && wrong "s/ | Result: pass//" && corrected "$line" &&
   both_bases verified "by 999 T1: " && after_each_delivery'
run_case "an unpublished record is corrected by an amend" pass \
  'finished standalone && whole=$(git log -1 --format=%B) && wrong "s/ | Result: pass//" &&
   git commit -q --amend -m "$whole" && both_bases verified "by 999 T1: "'
run_case "a setup correction cannot claim a change from before the approval" "exception proof: 999 T1 setup" \
  'project && mkdir -p scripts && echo check > scripts/check-format.sh && commit_all "Early" && early=$(git rev-parse HEAD) &&
   kind_feature "" && proof "$setup_proof | Commits: $early" && refused "$ep setup"'

section "Recorded text by kind"
# text_notice FIELDS: one notice names T1 with exactly these fields.
text_notice() {
  both_bases verified "REVIEW recorded text: 999 T1: read $1. The check did not judge them." &&
    [ "$(grep -c "^REVIEW recorded text" "$tmp/check.out")" -eq 1 ] &&
    ! grep "^REVIEW" "$tmp/check.out" | grep -i "verified evidence\|is verified"
}
for layout in standalone companion; do
  run_case "$layout names the text of a test-first task" pass 'finished $layout && text_notice "Expected, Observed"'
  run_case "$layout names the text of a recovery" pass \
    'started $layout && if [ $layout = standalone ]; then combined && recovered; else team_combined; fi &&
     text_notice "Failure, Decision"'
  for kind in setup documentation tests-only refactoring; do
    # shellcheck disable=SC2034
    case $kind in
      setup) fields="Before, After" ;;
      documentation) fields="Old, Correction, Verified, Diff" ;;
      tests-only) fields="Behavior, Defect, Failure" ;;
      refactoring) fields=Covered ;;
    esac
    run_case "$layout names the text of a $kind task" pass 'layout_project && exception $kind && text_notice "$fields"'
  done
  run_case "$layout gives no text notice for a verification" pass \
    'layout_project && exception verification-only && both_bases verified && ! grep -q "^REVIEW recorded text" "$tmp/check.out"'
done
run_case "two finished tasks keep their own fields" pass \
  'finished standalone && plan_second AC1 && layout=standalone && second AC1 &&
   both_bases verified "REVIEW recorded text: 999 T1: read Expected, Observed; 999 T2: read Expected, Observed. The check"'

section "Ordinary text in records"
# named_task NAME: a finished test-first task whose test has this name.
named_task() {
  kept_red=$red_line kept_green=$green_line
  red_line=$(printf '%s\n' "$red_line" | sed "s/Test: test_count/Test: $1/")
  green_line=$(printf '%s\n' "$green_line" | sed "s/Test: test_count/Test: $1/")
  started "$layout" && mkdir -p "$code_repo/tests" && echo "$1" > "$code_repo/tests/names.py" &&
    if [ "$layout" = standalone ]; then red && green; else
      team_red && (cd ../team && echo count > count.py && commit_all "Count the words") && first_task "- Done: yes" &&
        commit_all "Record the passing test

$green_line | Implementation: $(git -C ../team rev-parse HEAD)"
    fi && red_line=$kept_red green_line=$kept_green
}
for layout in standalone companion; do
  for kind in setup documentation tests-only verification-only refactoring; do
    run_case "$layout reads the kind beside a test named $kind" pass \
      'named_task "$kind keeps its name" && text_notice "Expected, Observed"'
  done
  run_case "$layout reads the kind beside a text that names another kind" pass \
    'layout_project && exception documentation && reworded "s/Old: [^|]*|/Old: setup steps are absent |/" &&
     text_notice "Old, Correction, Verified, Diff"'
  for kind in verification-only refactoring; do
    run_case "$layout delivers a documentation task whose text names $kind" pass \
      'layout_project && exception documentation && reworded "s/Old: [^|]*|/Old: $kind steps are absent |/" &&
       both_bases verified && for how in squash merge; do
         tip=$(git -C "$code_repo" rev-parse HEAD) trunk=$(git -C "$code_repo" rev-parse refs/remotes/origin/main) here=$(git rev-parse HEAD) &&
         deliver $how && next_branch && both_bases noticed && git -C "$code_repo" update-ref refs/remotes/origin/main "$trunk" &&
         git -C "$code_repo" reset -q --hard "$tip" && git reset -q --hard "$here" || exit 1
       done'
  done
  run_case "$layout keeps a record that ends with the word Repeated" pass \
    'started $layout && if [ $layout = standalone ]; then combined && recovered; else team_combined; fi &&
     reworded "s/Decision: .*/Decision: accepted, the failing import was Repeated/" && both_bases verified "$rv_notice"'
done

section "Tests of a recovery"
# The parts keep this name out of the copied test file.
# shellcheck disable=SC2034
absent_name=$(printf 'test_%s' never_written)
for layout in standalone companion; do
  run_case "$layout refuses an absent test in a recovered combined commit" pass \
    'started $layout && if [ $layout = standalone ]; then combined && recovered; else team_combined; fi &&
     saved=$(git log -1 --format=%B) && reworded "s/Test: test_count/Test: $absent_name/" &&
     both_bases refused "$rv names the test $absent_name" && grep -Fxq "  Fact: Missing test" "$tmp/check.out" &&
     git commit -q --amend -m "$saved" && both_bases verified "$rv_notice"'
  run_case "$layout refuses an absent test beside a separate test commit" pass \
    'started $layout && (cd "$code_repo" && plain_test && change count.py) &&
     tested=$(git -C "$code_repo" rev-parse HEAD~1) && first_task "- Test commit: $tested" && first_task "- Done: yes" &&
     recovered "" "$tested" "$(git -C "$code_repo" rev-parse HEAD)" && saved=$(git log -1 --format=%B) &&
     both_bases verified "$rv_notice" && reworded "s/Test: test_count/Test: test_count; $absent_name/" &&
     both_bases refused "$rv names the test $absent_name" && git commit -q --amend -m "$saved" && verified'
  run_case "$layout accepts an older test and a walkthrough in a recovery" pass \
    'started $layout && (cd "$code_repo" && plain_test && base_here && change count.py) && first_task "- Done: yes" &&
     recovered "" "$(git -C "$code_repo" rev-parse HEAD~1)" "$(git -C "$code_repo" rev-parse HEAD)" &&
     both_bases verified "$rv_notice" && reworded "s/Test: test_count/Test: walkthrough plan.md T1/" &&
     both_bases verified "$rv_notice"'
done

section "Unreadable records"
# four_faults FIELD WRONG: the last record is misspelled, repeated, incomplete and
# wrong in turn. A new commit corrects each one, so all four stay in the history.
four_faults() {
  for fault in "s/ | $1: / | $1x: /" "s/\$/ | $1: again/" "s/ | $1: [^|]*|/ |/; s/ | $1: [^|]*\$//" "$2"; do
    if ! { reworded_record "$fault" && corrected "$line" && both_bases verified "$3"; }; then echo "fault: $fault"; return 1; fi
  done
}
# reworded_record SED: SED changes only the record line. The check refuses it.
reworded_record() {
  line=$(git log -1 --format=%B | grep -E "^(Green|Proof) ") && broken=$(printf '%s\n' "$line" | sed "$1") &&
    [ "$broken" != "$line" ] && git commit -q --amend -m "Record the result

$broken" && check_copy 1 "  Fact: "
}
layout=companion
for kind in setup documentation tests-only verification-only refactoring; do
  # shellcheck disable=SC2034
  case $kind in
    setup) part=Before other="s/Result: pass/Result: fail/" ;;
    documentation) part=Verified other="s/Checks: none available/Checks: failed/" ;;
    tests-only) part=Defect other="s/Unchanged: pass/Unchanged: failed/" ;;
    verification-only) part=Command other="s/Result: pass/Result: fail/" ;;
    refactoring) part=Covered other="s/Result: pass/Result: fail/" ;;
  esac
  run_case "a companion corrects each fault of a $kind record" pass \
    'layout=companion && layout_project && exception $kind && four_faults "$part" "$other" "Workflow evidence" && after_each_delivery'
done
run_case "a companion corrects each fault of a Green record" pass \
  'layout=companion && finished companion && four_faults Result "s/Result: pass/Result: fail/" "by 999 T1: " && after_each_delivery'
run_case "a recovery replaces a misspelled Red record in a companion" pass \
  'layout=companion && finished companion && git reset -q --hard HEAD~1 && reworded "s/ | Observed: / | Observe: /" &&
   check_copy 1 "  Fact: " && first_task "- Done: yes" &&
   recovered "" "$(git -C ../team rev-parse HEAD~1)" "$(git -C ../team rev-parse HEAD)" && both_bases verified "$rv_notice"'
for layout in standalone companion; do
  run_case "$layout corrects a missing and a wrong setup command" pass \
    'layout_project && exception setup && claim= && for fault in "s/ | Check: [^|]*|/ |/" "s/ | Check: [^|]*|/ | Check: other |/"; do
       whole=$(git log -1 --format=%B | grep "^Proof") && wrong "$fault" &&
       if [ $layout = standalone ] && [ -z "$claim" ]; then claim=" | Commits: $published" whole="$whole$claim"; fi &&
       corrected "$whole" && both_bases verified "by 999 T1: " || exit 1
     done && after_each_delivery'
  run_case "$layout recovery covers an approved stub" pass \
    'started $layout && (cd "$code_repo" && echo "raise NotImplementedError" > stub.py && commit_all "Add a stub") &&
     kept_red=$red_line && red_line="$red_line | Stub: $(git -C "$code_repo" rev-parse HEAD)
Approval: user" && if [ $layout = standalone ]; then red && green; else team_red && team_green; fi && red_line=$kept_red &&
     recovered "" "$(git -C "$code_repo" rev-parse HEAD~1)" "$(git -C "$code_repo" rev-parse HEAD)" &&
     both_bases verified "$rv_notice" "COVERED $(short "$code_repo" HEAD~$( [ $layout = standalone ] && echo 3 || echo 2 )) by 999 T1"'
  run_case "$layout refuses an unreadable newest record" "workflow evidence: cannot read the records" \
    'finished $layout && line=$(git log -1 --format=%B | grep "^Green") &&
     corrected "$(printf "%s\n" "$line" | sed "s/Result:/Results:/")" && both_bases refused "workflow evidence: cannot read the records"'
done
run_case "a published unreadable record needs a new branch in a standalone project" pass \
  'finished standalone && layout=standalone && whole=$(git log -1 --format=%B) && wrong "s/ | Result: / | Results: /" &&
   corrected "$line" && refused "workflow evidence: cannot read the records" &&
   git checkout -q -b again "$published^" && git cherry-pick "$published" && git commit -q --amend -m "$whole" &&
   both_bases verified "by 999 T1: " && after_each_delivery'
run_case "an amend corrects an unreadable record before the push" pass \
  'finished standalone && whole=$(git log -1 --format=%B) && wrong "s/ | Result: / | Results: /" &&
   git commit -q --amend -m "$whole" && both_bases verified "by 999 T1: "'

section "Test path patterns"
# test_path PATTERN: the only approved test path, relative to the code repo.
test_path() {
  path=$1
  if [ "$layout" = companion ]; then path="/$(cd ../team && pwd -P)/$1"; fi
  test_paths "\`$path\`" && settings add ask "Edit($path)" && commit_all "Set the test path" && base_here
}
# put FILE TEXT: writes a file with its folders.
put() { mkdir -p "$(dirname "$1")" && printf '%s\n' "$2" > "$1"; }
# test_first FILE [OTHER]: a test commit with FILE, and OTHER if it is given, then the implementation.
test_first() {
  planned_feature && (cd "$code_repo" && put "$1" "test_count: one word gives 1" && { [ -z "${2-}" ] || put "$2" early; }) || return 1
  if [ "$layout" = standalone ]; then
    commit_all "Test the word count

$red_line" && test_commit=$(git rev-parse HEAD) && put code/count.txt count &&
      first_task "- Test commit: $test_commit" && first_task "- Done: yes" && commit_all "Count the words

$green_line"
  else
    (cd ../team && commit_all "Test the word count") && first_task "- Test commit: $(git -C ../team rev-parse HEAD)" &&
      commit_all "Record the failing test

$red_line" && team_green
  fi
}
# like_git PATTERN: one test commit holds every file. The refusal must list
# the files that Git does not ignore with this pattern.
like_git() {
  test_path "$1" && planned_feature && git init -q ../by-git && git -C ../by-git config core.ignoreCase false || return 1
  while IFS= read -r file; do (cd "$code_repo" && put "$file" x) && (cd ../by-git && put "$file" x) || return 1; done <<LIST
tests/count.py
tests/test_count.py
tests/unit/test_count.py
tests/unit/deep/test_count.py
mytests/count.py
my tests/count.py
src/tests/count.py
test_count.py
test_9.py
pkg/a/test_count.py
conftest.py
src/count.test.ts
src/lib/count.test.ts
src/a/b/count.test.ts
src/count.ts
lib/count.test.ts
count.test.ts
Spec/count_spec.rb
__tests__/count.js
src/__tests__/count.js
packages/a/tests/x.ts
packages/a/b/tests/x.ts
packages/a/src/count.test.ts
packages/a/src/lib/count.test.ts
docs/tests.md
LIST
  if [ "$layout" = standalone ]; then red && green; else team_red && team_green; fi || return 1
  mkdir -p ../by-git/tests && touch ../by-git/tests/test_count.py &&
    git -C ../by-git ls-files -o -i -x "$1" > ../ignored || return 1
  outside=$(git -C "$code_repo" show --format= --name-only HEAD~1 | grep -Fxv -f ../ignored | sed 's/^/ /' | tr -d '\n')
  refused "$tf has a combined commit" &&
    [ "$(sed -n 's/^FAIL .*outside the test paths://p' "$tmp/check.out")" = "$outside" ]
}
for layout in standalone companion; do
  for pattern in 'tests/**' 'tests/*' 'my tests/**' 'spec/**' conftest.py 'test_*.py' 'test_[a-z]*.py' \
    'src/*.test.ts' 'src/**/*.test.ts' '**/*.test.ts' '**/__tests__/**' 'packages/*/tests/**' \
    'packages/**/src/**/*.test.ts' tests/ '/tests/**'; do
    case $layout$pattern in companion/* | companion*/) continue ;; esac
    run_case "$layout reads $pattern as Git does" "$tf has a combined commit" 'layout_project && like_git "$pattern"'
  done
  for pair in 'src/**/*.test.ts src/count.test.ts' '**/*_test.go count_test.go'; do
    pattern=${pair% *} file=${pair##* }
    run_case "$layout builds test first with $file in $pattern" pass \
      'layout_project && test_path "$pattern" && test_first "$file" && both_bases verified "by 999 T1: "'
    run_case "$layout refuses other code beside $file in $pattern" "$tf has a combined commit" \
      'layout_project && test_path "$pattern" && test_first "$file" code/early.txt &&
       both_bases refused "$tf has a combined commit" && grep -q "outside the test paths: code/early.txt$" "$tmp/check.out"'
    run_case "$layout accepts a tests-only task with $file in $pattern" pass \
      'layout_project && test_path "$pattern" && kind_feature AC1 && (cd "$code_repo" && put "$file" test_count && commit_all "Test the word count") &&
       tip=$(git -C "$code_repo" rev-parse HEAD) && claim= && if [ $layout = companion ]; then claim=" | Commits: $tip"; fi &&
       first_task "- Test commit: $tip" && proof "$(tests_proof | sed "s/Revision: [0-9a-f]*/Revision: $tip/")$claim" && both_bases verified "by 999 T1: "'
    run_case "$layout covers the separate test commit of a recovery with $file in $pattern" pass \
      'layout_project && test_path "$pattern" && planned_feature &&
       (cd "$code_repo" && put "$file" test_count && commit_all "Test the word count") && early=$(git -C "$code_repo" rev-parse HEAD) &&
       (cd "$code_repo" && put code/count.txt count && commit_all "Count the words") && first_task "- Test commit: $early" && first_task "- Done: yes" &&
       recovered "" "$early" "$(git -C "$code_repo" rev-parse HEAD)" && both_bases verified "$rv_notice"'
    run_case "$layout refuses a refactoring that changes $file in $pattern" "$ep refactoring has a commit that changes a test path" \
      'layout_project && test_path "$pattern" && (cd "$code_repo" && put "$file" test_count && commit_all "Add an older test" && base_here) && kind_feature AC1 &&
       prior=$(git -C "$code_repo" rev-parse HEAD) && (cd "$code_repo" && put "$file" "test_count changed" && commit_all "Simplify the count") &&
       proof "$(refactor_proof "$prior" "$(git -C "$code_repo" rev-parse HEAD)")" && both_bases refused "$ep refactoring has a commit that changes a test path"'
  done
done
run_case "personal Git settings do not decide which files are tests" "$tf has a combined commit" \
  'layout=standalone; layout_project && test_path "*_test.go" && test_first count_test.go other_TEST.go &&
   mkdir -p ../template/info && echo "*" > ../template/info/exclude && echo "*" > ../personal &&
   printf "[init]\n\ttemplateDir = %s\n[core]\n\texcludesFile = %s\n\tignoreCase = true\n" "$PWD/../template" "$PWD/../personal" > ../gitconfig &&
   (export GIT_CONFIG_GLOBAL="$PWD/../gitconfig" && refused "$tf has a combined commit") &&
   grep -q "outside the test paths: other_TEST.go$" "$tmp/check.out"'

section "Hotfix commits"
# hotfix PATH [MESSAGE]: commits one changed file with a hotfix line.
hotfix_message='Repair the reader

Hotfix: it stopped on an empty list'
hotfix() { mkdir -p "$(dirname "$1")" && echo fix >> "$1" && commit_all "${2-$hotfix_message}"; }
# listed PATH [REPO]: the check passes and lists the last commit as a hotfix.
listed() { verified "HOTFIX $(short "${2:-.}"), not verified, review it: $1"; }
unplanned() { refused "commit coverage: $(short) is uncovered: src/app.txt"; }
for layout in standalone companion; do
  run_case "$layout lists a hotfix and refuses unplanned work" pass \
    'finished $layout && (cd "$code_repo" && hotfix src/app.txt) && both_bases listed src/app.txt "$code_repo" && new_work &&
     both_bases verified "COVERED $first by 999 T1: "'
  run_case "$layout accepts a hotfix during a task" pass \
    'started $layout && if [ $layout = standalone ]; then red; else team_red; fi &&
     (cd "$code_repo" && hotfix src/app.txt) && fix=$(short "$code_repo") && check_copy 0 "HOTFIX $fix" &&
     if [ $layout = standalone ]; then green; else team_green; fi && both_bases verified "HOTFIX $fix"'
done
run_case "a hotfix cannot change the test of an unfinished task" pass \
  'project && planned_feature && red && hotfix tests/test_count.py && green &&
   refused "$tf has an unlisted change to a test path" && grep -q "^HOTFIX" "$tmp/check.out" &&
   git reset -q --hard HEAD~2 && green && verified'
run_case "a hotfix line can be the title" pass \
  'project && hotfix src/app.txt "Hotfix: it stopped on an empty list" && listed src/app.txt &&
   git commit -q --amend -m "Hotfix:no space" && listed src/app.txt &&
   git commit -q --amend -m "$(printf "Repair\n\nHotfix: Windows line end\r\n.")" && listed src/app.txt'
for form in 'Hotfix:' 'Hotfix:   ' 'hotfix: small letters' '  Hotfix: indented' 'A hotfix for the reader' 'Repair it with --hotfix'; do
  run_case "no hotfix line: $form" pass \
    'project && hotfix src/app.txt "Repair the reader

$form
." && unplanned && git commit -q --amend -m "Hotfix: it stopped on an empty list" && listed src/app.txt'
done
run_case "a revert needs its own hotfix line" pass \
  'project && hotfix src/app.txt && listed src/app.txt && git revert --no-edit HEAD && unplanned &&
   git commit -q --amend -m "Hotfix: the repair was wrong" && listed src/app.txt'
# both_sides LAYOUT: main adds src/main.txt, and the branch adds src/topic.txt in a hotfix. Both add src/both.txt.
both_sides() {
  if [ "$1" = companion ]; then team_setup && planned_feature && code_repo=../team; else project && code_repo=.; fi &&
    (cd "$code_repo" && mkdir -p src && echo main > src/both.txt && change src/main.txt && base_here &&
      git checkout -q -B topic HEAD~1 && mkdir -p src && echo topic > src/both.txt && hotfix src/topic.txt)
}
# merged [COMMAND]: merges main, keeps src/both.txt of the branch, runs COMMAND and commits with a hotfix line.
merged() {
  (cd "$code_repo" && { git merge -q --no-ff --no-commit refs/remotes/origin/main || true; } &&
    git checkout -q --ours src/both.txt && eval "${1:-:}" && git add -A && git commit -q -m "Hotfix: merge main")
}
# no_merge: the check refuses the last commit, does not list it, and names the new branch. Then the commit goes away.
no_merge() {
  both_bases refused "commit coverage: $(short "$code_repo") is uncovered: missing integration proof" &&
    ! grep "^HOTFIX $(short "$code_repo")" "$tmp/check.out" && grep -q "Make a hotfix again on a new branch" "$tmp/check.out" &&
    git -C "$code_repo" reset -q --hard HEAD~1
}
unlisted() { verified && ! grep "^HOTFIX $(short "$code_repo")" "$tmp/check.out"; }
relabel() { git -C "$code_repo" commit -q --amend -m "$1"; }
# shellcheck disable=SC2034
narrow=$(printf 'src/Screenshot 9.41\342\200\257AM.png')
for layout in standalone companion; do
  run_case "a merge that drops work cannot use a hotfix line ($layout)" pass \
    'both_sides $layout && git -C "$code_repo" merge -q -s ours --no-ff -m "Hotfix: merge main" refs/remotes/origin/main && no_merge &&
     merged "git rm -qf src/topic.txt" && no_merge && merged "git rm -qf src/main.txt" && no_merge'
  run_case "a merge that drops an unusual file name cannot use a hotfix line ($layout)" pass \
    'both_sides $layout && (cd "$code_repo" && git checkout -q -b other refs/remotes/origin/main && change "$narrow" && base_here && git checkout -q topic) &&
     git -C "$code_repo" merge -q -s ours --no-ff -m "Hotfix: merge main" refs/remotes/origin/main && no_merge &&
     merged "git rm -qf \"$narrow\"" && no_merge'
  run_case "a merge with a solved conflict or a new file cannot use a hotfix line ($layout)" pass \
    'both_sides $layout && merged && no_merge && merged "echo new > src/new.txt" && no_merge'
  run_case "a merge of other branches cannot use a hotfix line ($layout)" pass \
    'both_sides $layout && (cd "$code_repo" && for b in one two; do git checkout -q -b $b topic~1 && hotfix src/$b.txt || exit 1; done && git checkout -q topic &&
       git merge -q --no-ff -m "Hotfix: join one" one) && no_merge &&
     git -C "$code_repo" merge -q --no-ff -m "Hotfix: join both" one two && no_merge'
  run_case "a merge of the default branch without a change is not listed ($layout)" pass \
    'both_sides $layout && (cd "$code_repo" && git rm -q src/both.txt && git commit -q --amend -m "Hotfix: one file") &&
     git -C "$code_repo" merge -q --no-ff -m "Merge main" refs/remotes/origin/main && both_bases unlisted &&
     relabel "Hotfix: merge main" && both_bases unlisted'
  run_case "a hotfix with a conflict passes on a new branch ($layout)" pass \
    'both_sides $layout && merged && both_bases refused "commit coverage: $(short "$code_repo") is uncovered" &&
     (cd "$code_repo" && git checkout -q -B topic refs/remotes/origin/main && { git cherry-pick topic@{1}~1 || true; } &&
       git checkout -q --theirs src/both.txt && git add -A && git -c core.editor=true cherry-pick --continue) &&
     both_bases listed "src/both.txt src/topic.txt" "$code_repo"'
done
run_case "an approved rule from a retro uses the hotfix line" pass \
  'project && edit CLAUDE.md "s/^- Never read or print secrets\./& Never log them./" && commit_all "Retro: add a rule" &&
   refused "commit coverage: $(short) is uncovered: CLAUDE.md" &&
   git commit -q --amend -m "Retro: add a rule

Hotfix: rule from the retro of the reader" && listed CLAUDE.md'
run_case "a hotfix line keeps the approved test paths and specs" pass \
  'project && approved_feature && hotfix src/app.txt && listed src/app.txt &&
   echo "- AC9: Given no list, then the result is 0." >> "$fs" && hotfix src/app.txt &&
   refused "scope approval: $fs differs from its approval commit" && git reset -q --hard HEAD~1 &&
   test_paths "\`src/**\`" && hotfix src/app.txt && check_copy 1 "test path" && git reset -q --hard HEAD~1 && listed src/app.txt'
run_case "the protected check lists a hotfix" pass \
  'project && base=$(git rev-parse HEAD) && git update-ref refs/anchor/base "$base" && change src/app.txt &&
   ! scripts/check-starter.sh --protected-evidence "$base" . > "$tmp/check.out" && git commit -q --amend -m "Hotfix: repair" &&
   scripts/check-starter.sh --protected-evidence "$base" . > "$tmp/check.out" &&
   grep "^HOTFIX $(short), not verified, review it: src/app.txt" "$tmp/check.out"'

section "Case selection"
# A rejected selection and this skills-only case should never copy a fixture.
# Fail immediately if the nested runner tries to run an unrelated case.
block_fixture_copy() {
  mkdir bin && printf '#!/bin/sh\nexit 1\n' > bin/cp && chmod +x bin/cp &&
    PATH="$PWD/bin:$PATH" && export PATH
}
run_case "a case selection with no matches reports an error" pass \
  'block_fixture_copy && ! scripts/test-check-starter.sh --match absent-case > result 2>&1 &&
   grep -Fq "No checker cases matched" result'
run_case "one selected case runs without unrelated fixtures" pass \
  'block_fixture_copy && scripts/test-check-starter.sh --match "only command a user can type" > result &&
   grep -Fq "All 1 cases passed" result'
run_case "a failing selected case returns failure" pass \
  'block_fixture_copy && skill_field spec-review user-invocable true &&
   ! scripts/test-check-starter.sh --match "only command a user can type" > result &&
   grep -Fq "1 of 1 cases failed" result &&
   skill_field spec-review user-invocable false'
# The review worker sets these for the code under review. The start of this script clears them.
run_case "no case sees a setting from outside" pass \
  '[ -z "${ANCHOR_TEAM_TEST_PATHS-}${ANCHOR_PATH_HISTORY-}${ANCHOR_UPGRADE_COMMIT-}" ]'
run_case "the settings of the review worker do not reach the cases" pass \
  'export ANCHOR_TEAM_TEST_PATHS=other ANCHOR_PATH_HISTORY=other ANCHOR_UPGRADE_COMMIT=other &&
   scripts/test-check-starter.sh --match "no case sees a setting from outside" > result &&
   grep -Fq "All 1 cases passed" result'

total=$((passed + failed))
if [ "$case_driver" = yes ]; then
  printf '\0' >&3 || exit 2
  [ "$total" -ne 0 ] || exit 3
fi
if [ "$total" -eq 0 ]; then
  printf 'No checker cases matched "%s"\n' "$case_filter" >&2
  exit 2
fi
echo
if [ "$failed" -gt 0 ]; then
  printf '%s%s of %s cases failed%s\n' "$red" "$failed" "$total" "$reset"
  exit 1
fi
printf '%sAll %s cases passed%s\n' "$green" "$total" "$reset"
