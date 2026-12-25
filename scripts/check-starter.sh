#!/bin/sh
# Checks the starter's files, safeguards and approvals. Needs jq or python3.
INDEPENDENT_EVIDENCE_PROTOCOL=2
independent=no
if [ "${1-}" = --protected-evidence ]; then
  [ "$#" = 3 ] || exit 2
  independent=yes
  expected_base=$2
  expected_code=$3
  shift 3
else
  cd "$(dirname "$0")/.." || exit 1
fi

portable=no
case "$#:${1-}" in
  0:) ;;
  1:--portable) portable=yes ;;
  *) echo "Usage: scripts/check-starter.sh [--portable]" >&2; exit 2 ;;
esac

MAX_CLAUDE_LINES=59
MAX_HANDOFF_LINES=40
MAX_REVIEW_LINES=40
MAX_ADOPTED_LINES=40
adopted=docs/adopted-repo.md
failures=0
diagnostics=0
fail() {
  printf 'FAIL %s\n' "$1"
  failures=$((failures + 1))
  if [ "${2-}" = diagnostic ]; then diagnostics=$((diagnostics + 1)); fi
}

again='scripts/check-starter.sh again.'
# fact WHAT: names the clear fact behind a refusal. Only these can refuse work.
fact() {
  case $1 in
    scope\ * | stub\ * | project\ approval* | test\ path\ approval*) echo "No human approval" ;;
    *": the tip of"* | workflow\ ev* | feature\ input* | task\ id* | setup\ rec* | test\ path\ map* | *" different tests "* | \
      *" outside the "[ch][aio][ndso]* | *" outside HEAD"* | *"a commit that is absent"* | *" at completion" | *" since the recorded run")
      echo "Unreadable or mismatched record" ;;
    commit\ coverage* | *"changes a test path"* | *" claims a c"* | *" after verification" | *"commit that changes a file"*)
      echo "Work outside a task" ;;
    changed\ crit* | *" criterion"* | *" names criteria"*) echo "No finished work for a criterion" ;;
    *" combined commit"* | *" strict ancestor"* | *" run after the proof") echo "Wrong order" ;;
    *" names the test "* | *" test commit that "* | *" change to a test path"* | *" test correction") echo "Missing test" ;;
    *" no expected failure" | *"passing "* | *" matching failure"* | *" successful final "* | *" requires a pass "* | *" both results "*)
      echo "Wrong result" ;;
    *" no record" | *" without a "* | *" missing"* | *" incomplete"* | *" unknown kind"*) echo "Missing proof" ;;
    *) echo "none, report this defect" ;;
  esac
}
# refuse WHAT WHY CORRECTION NEXT
refuse() {
  fail "$1"
  fact_name=$(fact "$1")
  echo "  Fact: $fact_name"
  case $fact_name in Wrong\ * | Missing\ proof)
    echo '  Format: write a failed run as "1 failure" or "2 failures" and a passed run as "pass".' ;;
  esac
  printf '  Why: %s\n  Correct: %s\n  Next: %s\n' "$2" "$3" "$4"
}
history_failure() {
  refuse "workflow evidence: cannot read $1" \
    "A partial history cannot prove which commits the task covers." \
    "Restore the missing Git history or access to the repository." \
    "Run $again"
  exit 1
}
feature_failure() {
  refuse "feature input: $1 $2" \
    "Only a regular committed document can establish approved scope and evidence." \
    "Restore regular files and reconcile the index and working copy with the approved revision." \
    "Keep drafts separate and run $again"
  exit 1
}
history=no
if [ "$(git rev-parse --show-toplevel 2>/dev/null)" = "$(pwd -P)" ] &&
  workflow_head=$(git rev-parse -q --verify HEAD 2>/dev/null); then
  history=yes
fi
if [ -L specs ]; then feature_failure specs "is a link"; fi

# Block unreadable files and links first. Their records would look absent.
check_link() {
  if [ -L "$1" ] && [ ! -e "$1" ]; then
    fail "unreadable link: $1"
    exit 1
  fi
}
check_readable() {
  check_link "$1"
  if [ -f "$1" ] && [ ! -r "$1" ]; then
    fail "unreadable file: $1"
    exit 1
  fi
  if [ -d "$1" ] && { [ ! -r "$1" ] || [ ! -x "$1" ]; }; then
    fail "unreadable folder: $1"
    exit 1
  fi
}

# Prints each path on CLAUDE.md's "Test paths:" line; fails if there's no line.
listed_test_paths() {
  awk '/^- Test paths:/ {
         sub(/^- Test paths:/, "")
         gsub(/`/, "")
         n = split($0, parts, ",")
         for (i = 1; i <= n; i++) {
           gsub(/^[ \t]+|[ \t]+$/, "", parts[i])
           if (parts[i] != "") print parts[i]
         }
         found = 1
         exit
       }
       END { exit !found }' CLAUDE.md 2>/dev/null
}
if [ "$independent" = no ]; then
# 1. Required files exist, and the check script and the Git hook can be run.
for f in \
  README.md CLAUDE.md SPEC.md REVIEW.md .gitignore \
  specs/_template/spec.md specs/_template/plan.md specs/_template/tasks.md \
  docs/workflow.md docs/permissions.md docs/lessons-learned.md \
  docs/decisions/0000-template.md docs/handoff.md docs/interviews.md \
  .githooks/pre-commit tests/README.md .claude/settings.json scripts/run-checks.sh \
  scripts/anchor_parallel.py scripts/anchor_local.py scripts/anchor_worker.py \
  scripts/anchor_git.py scripts/pr_candidate.py scripts/merge_check.py \
  .claude/skills/anchor/SKILL.md .claude/skills/anchor/help.md \
  .claude/skills/anchor/diagrams.md .claude/skills/anchor/adopted-repo.md \
  .claude/skills/anchor/actions/adopt.md .claude/skills/spec-review/SKILL.md
do
  [ -f "$f" ] || fail "missing file: $f"
  check_readable "$f"
done
check_readable "$adopted"
# An optional record in a folder that denies access must not look absent.
for d in .anchor .agents .github .github/workflows; do
  check_readable "$d"
done
for f in .anchor/risk-policy.json .agents/skills .github/workflows/starter-checks.yml; do
  check_link "$f"
done

# Each /anchor action has instructions, a line in the menu and detailed help.
for pair in setup/kickoff spec-feature/brief plan-feature/chart build-feature/build build-parallel/parallel \
  test-feature/test spec-review/review security-review/security \
  diagnose/investigate feedback/triage-feedback explain/explain-me lesson-learned/log retro/debrief handoff/relay \
  open-pr/pr create-release/release upgrade/upgrade-starter help/-h
do
  action=${pair%/*} alias=${pair#*/}
  grep -q "^    $action  *\/ $alias " .claude/skills/anchor/SKILL.md 2>/dev/null ||
    fail "anchor menu: no line for $action / $alias"
  grep -qx "## $action / $alias" .claude/skills/anchor/help.md 2>/dev/null ||
    fail "anchor help: no section for $action / $alias"
  [ "$action" != help ] || continue
  dir=.claude/skills/anchor/actions
  if [ -f "$dir/$action.md" ] && [ -f "$dir/$alias.md" ]; then
    fail "anchor action: ambiguous instructions for $action / $alias"
  elif [ ! -f "$dir/$action.md" ] && [ ! -f "$dir/$alias.md" ]; then
    fail "anchor action: no instructions for $action / $alias"
  fi
done
for f in scripts/run-checks.sh .githooks/pre-commit; do
  if [ -f "$f" ] && [ ! -x "$f" ]; then fail "not executable: $f"; fi
done
# Git doesn't copy this setting to a new clone. A companion keeps it off, so
# that its commits don't run the hook, which belongs to the starter.
if [ "$portable" = no ] && [ ! -f "$adopted" ] && git rev-parse --git-dir >/dev/null 2>&1 &&
  [ "$(git config core.hooksPath)" != .githooks ]; then
  fail "git hook: off in this clone; run: git config core.hooksPath .githooks"
fi

# An approved project has no placeholders left from the template, and not the
# workflow that tests the template itself.
if grep -q '^Status:[[:space:]]*approved[[:space:]]*$' SPEC.md 2>/dev/null; then
  if [ -f .github/workflows/starter-checks.yml ]; then
    fail "starter workflow: delete .github/workflows/starter-checks.yml, which only tests the template"
  fi
  for f in CLAUDE.md SPEC.md REVIEW.md scripts/run-checks.sh "$adopted"; do
    if grep -q '{{[A-Z_]*}}' "$f" 2>/dev/null; then
      fail "placeholder: $f still has one, but SPEC.md is approved"
    fi
  done
fi

# 2. settings.json is a single JSON object.
settings=.claude/settings.json
if [ ! -f "$settings" ]; then
  fail "settings parse: $settings not found"
elif command -v jq >/dev/null 2>&1; then
  jq -e -s 'length == 1 and (.[0] | type == "object")' "$settings" >/dev/null 2>&1 ||
    fail "settings parse: $settings is not a valid JSON object"
elif command -v python3 >/dev/null 2>&1; then
  python3 -I -c 'import json, sys; sys.exit(not isinstance(json.load(open(sys.argv[1])), dict))' \
    "$settings" >/dev/null 2>&1 ||
    fail "settings parse: $settings is not a valid JSON object"
else
  fail "settings parse: install jq or python3"
fi

# 3. Skill headers are valid. Only the user starts /anchor, and only Anchor
# starts the reviewer. Each pre-approves only what it needs.
frontmatter() {
  awk 'NR == 1 { if ($0 != "---") exit; next }
       $0 == "---" { closed = 1; exit }
       { print }
       END { exit !closed }' "$1"
}
# Prints each frontmatter key whose value isn't valid YAML, such as an unquoted
# one with a colon and a space in it.
# shortcut: it doesn't look inside lists, nested keys or brackets; use a YAML
# parser if a skill needs those checked.
invalid_fields() {
  awk '
    function check() {
      if (key == "" || value ~ /^([|>#]|$)/) return
      if (value ~ /^"/) ok = value ~ /^"([^"\\]|\\.)*"[ \t]*(#.*)?$/
      else if (value ~ /^\047/) ok = value ~ /^\047([^\047]|\047\047)*\047[ \t]*(#.*)?$/
      else {
        sub(/[ \t]#.*$/, "", value)
        sub(/[ \t]+$/, "", value)
        if (value ~ /^\[/) ok = value ~ /^\[[^]]*\]$/
        else if (value ~ /^[{]/) ok = value ~ /[}]$/
        else ok = value !~ /:([ \t]|$)/ && value !~ /^([]},%@`*&!]|[-?][ \t])/
      }
      if (!ok) print key
    }
    { sub(/\r$/, "") }
    /^[ \t]*$/ || /^#/ || /^- / { next }
    /^[ \t]/ { if (value != "") { sub(/^[ \t]+/, " "); value = value $0 }; next }
    { check(); key = value = "" }
    /^[A-Za-z0-9_-]+:([ \t]|$)/ {
      key = value = $0
      sub(/:.*/, "", key)
      sub(/^[^:]*:[ \t]*/, "", value)
      next
    }
    { print }
    END { check() }'
}
# The checks below read every folder in the skill trees.
for dir in .claude/skills .agents/skills; do
  [ -d "$dir" ] || continue
  folders=$(find "$dir" -type d 2>/dev/null)
  while IFS= read -r d; do
    [ -z "$d" ] || check_readable "$d"
  done <<EOF
$folders
EOF
done
for s in .claude/skills/*; do
  check_readable "$s"
  check_link "$s/SKILL.md"
done
skills=0
for f in .claude/skills/*/SKILL.md; do
  [ -f "$f" ] || continue
  skills=$((skills + 1))
  if ! fields=$(frontmatter "$f"); then
    fail "skill frontmatter: $f has no --- block starting on line 1"
    continue
  fi
  for key in name description; do
    printf '%s\n' "$fields" | grep -q "^$key:[[:space:]]*[^[:space:]]" ||
      fail "skill frontmatter: $f has no $key"
  done
  invalid=$(printf '%s\n' "$fields" | invalid_fields)
  while IFS= read -r key; do
    [ -n "$key" ] || continue
    fail "skill header: $f: $key is not valid YAML; write it as key: \"value\""
  done <<EOF
$invalid
EOF
  case $f in
    */skills/anchor/* | */skills/spec-review/*)
      locked=$(printf '%s\n' "$fields" | grep '^disable-model-invocation:[[:space:]]*true[[:space:]]*$')
      case $f in
        */anchor/*)
          only='Skill(spec-review)'
          [ -n "$locked" ] || fail "skill lock: $f lacks disable-model-invocation: true" ;;
        *)
          only='Bash(scripts/run-checks.sh)'
          [ -z "$locked" ] ||
            fail "skill lock: $f has disable-model-invocation, so /anchor review can't start it"
          printf '%s\n' "$fields" | grep -q '^user-invocable:[[:space:]]*false[[:space:]]*$' ||
            fail "skill lock: $f lacks user-invocable: false" ;;
      esac
      # Claude Code replaces $ and a digit with an argument, so the text changes.
      if grep -q '\$[0-9]' "$f"; then
        fail "skill argument: $f has a dollar sign and a digit, which Claude Code replaces; write the text another way"
      fi
      if printf '%s\n' "$fields" | grep -q '^allowed-tools:'; then
        grant=$(printf '%s\n' "$fields" |
          awk '/^allowed-tools:/ { sub(/^allowed-tools:[ \t]*/, ""); sub(/[ \t]+$/, ""); print }')
        [ "$grant" = "$only" ] || fail "skill grant: $f may pre-approve only $only"
      fi ;;
  esac
done
[ "$skills" -gt 0 ] || fail "skill frontmatter: no skills found"

# 4. Key permission rules are present. Protected edits ask first or are denied.
# Prints one "<list> <rule>" line per permission rule.
rules() {
  if command -v jq >/dev/null 2>&1; then
    jq -r '.permissions // {} | to_entries[] | select(.value | type == "array")
           | .key as $list | .value[] | "\($list) \(.)"' "$settings"
  else
    python3 -I -c 'import json, sys
for name, value in json.load(open(sys.argv[1])).get("permissions", {}).items():
    if isinstance(value, list):
        for rule in value:
            print(name, rule)' "$settings"
  fi 2>/dev/null
}
if ! found=$(rules) || [ ! -f "$settings" ]; then
  fail "permission rules: cannot read $settings"
else
  for rule in 'deny Read(.env)' 'deny Read(/ideas/**)' 'ask Bash(git push *)' \
    'ask Bash(git *--no-verify*)' 'deny Bash(gh pr merge *)' \
    'deny Bash(gh api *pulls/*/merge*)' 'ask Bash(gh release create *)' \
    'ask Bash(gh pr create)' 'ask Bash(gh pr create *)'; do
    printf '%s\n' "$found" | grep -Fqx "$rule" || fail "permission rules: missing $rule"
  done
  if printf '%s\n' "$found" | grep -q '^allow '; then
    fail "permission rules: allow list is not empty"
  fi
  # A companion's rules are read from the companion, so a path above it
  # protects nothing.
  if [ -f "$adopted" ]; then
    relative=$(printf '%s\n' "$found" | grep -E '^[^ ]+ (Edit|Read)\(\.\./')
    while IFS= read -r rule; do
      [ -n "$rule" ] || continue
      fail "relative rule: $rule; use a full path, such as //Users/me/repo/tests/**"
    done <<EOF
$relative
EOF
  fi
  if ! paths=$(listed_test_paths); then
    fail "protected path: CLAUDE.md has no Test paths line"
  elif [ -z "$paths" ]; then
    fail "protected path: CLAUDE.md's Test paths line is empty"
  fi
  risk_paths=
  if [ -f scripts/check-risk.sh ] || [ -f .anchor/risk-policy.json ]; then
    risk_paths="/.anchor/**
/scripts/check-risk.sh
/scripts/test_risk.py"
  fi
  while IFS= read -r path; do
    [ -n "$path" ] || continue
    printf '%s\n' "$found" | grep -Fqx -e "ask Edit($path)" -e "deny Edit($path)" ||
      fail "protected path: Edit($path) has no ask or deny rule"
  done <<EOF
/.claude/settings.json
/.githooks/**
/scripts/check-starter.sh
/scripts/anchor_parallel.py
/scripts/test_parallel.py
/scripts/anchor_local.py
/scripts/anchor_worker.py
/scripts/anchor_git.py
/scripts/pr_candidate.py
/scripts/merge_check.py
/scripts/test_anchor_local.py
/scripts/run-checks.sh
/scripts/test-check-starter.sh
$risk_paths
$paths
EOF
fi

if [ -f .anchor/risk-policy.json ]; then
  sh scripts/check-risk.sh --validate .anchor/risk-policy.json ||
    fail "risk policy: validation failed"
fi

# 5. CLAUDE.md stays short.
if [ ! -f CLAUDE.md ]; then
  fail "line limit: CLAUDE.md not found"
else
  lines=$(awk 'END { print NR }' CLAUDE.md)
  [ "$lines" -le "$MAX_CLAUDE_LINES" ] ||
    fail "line limit: CLAUDE.md has $lines lines (max $MAX_CLAUDE_LINES)" diagnostic
fi

# 6. The handoff note stays short.
grep -qx '@docs/handoff.md' CLAUDE.md 2>/dev/null ||
  fail "handoff: CLAUDE.md doesn't load docs/handoff.md"
if [ -f docs/handoff.md ]; then
  lines=$(awk 'END { print NR }' docs/handoff.md)
  [ "$lines" -le "$MAX_HANDOFF_LINES" ] ||
    fail "line limit: docs/handoff.md has $lines lines (max $MAX_HANDOFF_LINES)" diagnostic
fi

# 7. The review guide stays short.
review_policy=.claude/skills/spec-review/SKILL.md
grep -q 'REVIEW\.md' "$review_policy" 2>/dev/null ||
  fail "review guide: /anchor review doesn't read REVIEW.md"
if [ -f REVIEW.md ]; then
  lines=$(awk 'END { print NR }' REVIEW.md)
  [ "$lines" -le "$MAX_REVIEW_LINES" ] ||
    fail "line limit: REVIEW.md has $lines lines (max $MAX_REVIEW_LINES)" diagnostic
fi

# A second scale defines all five levels in one file. Allow individual
# examples and references. Leave the Codex links to the shared skills alone.
for dir in .claude/skills .agents/skills; do
  [ -d "$dir" ] || continue
  scales=$(find "$dir" -type f -name '*.md' ! -path "$review_policy" -exec awk '
    # Reduce Markdown to words. A level and its name can occupy any cells.
    function words(line) {
      gsub(/<[^>]+>|\]\([^)]*\)|[*`_]/, "", line)
      gsub(/[^[:alnum:]]+/, " ", line)
      sub(/^ /, "", line)
      sub(/ $/, "", line)
      return tolower(line)
    }
    function define(level) {
      if (!seen[FILENAME, level]++ && ++levels[FILENAME] == 5) print FILENAME
    }
    FILENAME == ARGV[1] {
      # Read names once from the definition table, not the publication matrix.
      n = split(words($0), tokens, / /)
      if (tokens[1] ~ /^p[0-4]$/ && n >= 2 && !(tokens[1] in names))
        names[tokens[1]] = tokens[2]
      next
    }
    # A linked label alone names another policy. It can still introduce
    # a definition when its own name or consequence follows the link.
    function reference(text) {
      return text ~ /^(see|refer to|as defined in|link to|details in|policy|reference)( |$)/
    }
    function table(row,    width,i,value,level,labels,description) {
      sub(/^[[:space:]]*[|]/, "", row)
      sub(/[|][[:space:]]*$/, "", row)
      width = split(row, cells, /[|]/)
      if (width != previous) {
        for (i in columns) delete columns[i]
        previous = width
      }
      labels = 0
      for (i = 1; i <= width; i++) {
        value = words(cells[i])
        if (value ~ /^(severity )?p[0-4]$/) {
          sub(/^severity /, "", value)
          header[i] = value
          level = value
          labels++
        } else if (value != "" && !reference(value)) {
          description = 1
          if (i in columns && value !~ /^(name|impact|consequence|severity|level)$/)
            define(columns[i])
        }
      }
      if (labels > 1) {
        for (i in columns) delete columns[i]
        for (i in header) columns[i] = header[i]
      } else if (labels == 1 && description) define(level)
      for (i in header) delete header[i]
    }
    FNR == 1 { previous = 0 }
    {
      row = $0
      sub(/^[[:space:]]*[0-9]+[.)][[:space:]]+/, "", row)
      is_table = index(row, "|")
      if (is_table) table(row)
      else previous = 0
      n = split(words(row), tokens, / /)
      count = 0
      for (i = 1; i <= n; i++) {
        level = tokens[i]
        if (level !~ /^p[0-4]$/) continue
        count++
        pos = i
        if (level in names && (tokens[i-1] == names[level] || tokens[i+1] == names[level]))
          define(level)
      }
      if (is_table || count != 1 || n == pos) next
      if (pos != 1 && !(pos == 2 && tokens[1] == "severity")) next
      description = words(row)
      sub(/^(severity )?p[0-4] /, "", description)
      if (!reference(description)) define(tokens[pos])
    }' "$review_policy" {} +) || fail "severity scale: cannot check $dir"
  while IFS= read -r f; do
    [ -z "$f" ] || fail "severity scale: $f must use the scale in $review_policy"
  done <<EOF
$scales
EOF
done

# Review instructions are the entry point on each host.
review_action=.claude/skills/anchor/actions/review.md
grep -q '^- Claude Code:.*forked spec-review skill.*Skill tool' "$review_action" ||
  fail "review host: Claude Code must start the forked skill"
grep -q '^- Codex:.*spawn_agent.*fork_turns=none.*inherits the caller' "$review_action" ||
  fail "review host: Codex must start a fresh reviewer with the current model"
grep -q '^- Antigravity:.*fresh reviewer.*Gemini 4 Carbon' "$review_action" ||
  fail "review host: Antigravity must select Gemini 4 Carbon"
grep -q 'stop without trying another host or model' "$review_action" ||
  fail "review host: failure must stop the review"

grep -q 'Local final reviews' .claude/skills/anchor/help.md 2>/dev/null ||
  fail 'local review: missing mode guidance'
if [ "$portable" = no ]; then
  for f in scripts/test_parallel.py scripts/test_anchor_local.py scripts/test_pr_candidate.py; do
    [ -f "$f" ] || fail "missing file: $f"
  done
  grep -q '^[[:space:]]*check controller .*test_anchor_local.py' scripts/run-checks.sh 2>/dev/null ||
    fail 'local review: missing controller tests'
fi

# The final review and open-pr check the merge with the base branch first,
# as the workflow says, so that the review covers the commit that ships.
for action in .claude/skills/anchor/actions/review.md .claude/skills/anchor/actions/pr.md; do
  grep -q 'scripts/merge_check\.py' "$action" 2>/dev/null ||
    fail "merge check: $action doesn't run scripts/merge_check.py"
done
grep -qx '## Checking the merge before the final review' docs/workflow.md 2>/dev/null ||
  fail 'merge check: docs/workflow.md has no section "Checking the merge before the final review"'

# The feature spec interview asks in the parts of its table, in this order.
brief=.claude/skills/anchor/actions/brief.md
parts=$(awk -F '[[:blank:]]*[|][[:blank:]]*' '
  !in_parts {
    in_parts = ($1 == "" && $2 == "Part" && $3 == "Name")
    next
  }
  !/^[[:blank:]]*[|]/ { exit }
  $2 ~ /^:?-+:?$/ && $3 ~ /^:?-+:?$/ { next }
  { print $2 "|" $3 }
' "$brief" 2>/dev/null)
[ "$parts" = "1|Goal
2|Reasoning
3|Constraints
4|Acceptance criteria
5|Review and approve" ] ||
  fail "brief parts: $brief doesn't list Goal, Reasoning, Constraints, Acceptance criteria, Review and approve, in that order"

fi

# 8. Approvals come in order: spec, plan, tasks. Approved tasks cover every
# criterion, and name only criteria in the spec.
status() {
  [ -f "$1" ] || return 0
  awk '/^Status:/ { sub(/^Status:[ \t]*/, ""); sub(/[ \t\r]+$/, ""); print; exit }' "$1"
}
# Only a feature can select the Accelerated path. Ignore examples in the body.
check_brief_path() {
  [ -f "$1" ] || return 0
  awk '
    /^##[[:space:]]/ { exit }
    /^Brief path:/ {
      sub(/\r$/, "")
      if (FILENAME == "specs/_template/spec.md" || seen || $0 != "Brief path: Accelerated")
        exit 1
      seen = 1
    }
  ' "$1" || fail "brief path: $1: omit the field in the template, or use one Brief path: Accelerated in a feature"
}
[ "$independent" = yes ] || check_brief_path specs/_template/spec.md

# Prints the criteria IDs a spec.md defines, one per line.
defined_criteria() {
  awk '/^- AC[0-9]+:/ { match($0, /AC[0-9]+/); print substr($0, RSTART, RLENGTH) }' \
    "$1" 2>/dev/null | sort -u
}
# Prints the criteria IDs on the "Criteria:" lines of a tasks.md.
listed_criteria() {
  awk '/^- Criteria:/ {
         line = $0
         while (match(line, /AC[0-9]+/)) {
           print substr(line, RSTART, RLENGTH)
           line = substr(line, RSTART + RLENGTH)
         }
       }' "$1" 2>/dev/null | sort -u
}
# Compare the actual working bytes even when Git index flags hide edits.
# Read the evidence from committed copies, never from a link target.
approved_text() { awk '/^## Task sequences/ { exit } !/^- (Test commit|Test fixes|Done):/'; }
inputs=.
if [ "$history" = yes ]; then
  inputs=$(mktemp -d) || history_failure "temporary feature inputs"
  trap 'rm -rf "$inputs"' EXIT
  revising=
  recording=
  entries=$(git ls-tree -r "$workflow_head" -- specs) || history_failure "the committed feature files"
  while read -r mode type oid path; do
    case $path in
      specs/_template/*) continue ;;
      specs/*/spec.md | specs/*/plan.md | specs/*/tasks.md) ;;
      specs/*/*) continue ;;
      specs/*) [ "$mode" != 120000 ] || feature_failure "$path" "is a link"; continue ;;
      *) continue ;;
    esac
    folder=${path%/*}
    case ${folder#specs/} in */*) continue ;; esac
    [ "$mode" = 100644 ] && [ "$type" = blob ] || feature_failure "$path" "is not a regular document"
    [ ! -L "$folder" ] || feature_failure "$folder" "is a link"
    [ ! -L "$path" ] || feature_failure "$path" "is a link"
    mkdir -p "$inputs/$folder" || history_failure "$folder"
    git cat-file blob "$oid" > "$inputs/$path" || history_failure "$path"
    [ "$(status "$inputs/$path")" = approved ] || continue
    # A draft that nobody committed changes no evidence. Read the committed file.
    if [ "$independent" = no ] && [ -f "$path" ] && [ "$(status "$path")" = draft ]; then
      revising="$revising
$folder"
      continue
    fi
    # A build writes its progress before the last commit. That is not approved text.
    want=$(approved_text < "$inputs/$path")
    if [ "$independent" = no ] && [ -f "$path" ] && ! cmp -s "$inputs/$path" "$path" &&
      [ "$(approved_text < "$path")" = "$want" ] && [ "$(git show ":$path" 2>/dev/null | approved_text)" = "$want" ]; then
      recording="$recording
  $folder: progress is not committed, not verified"
      continue
    fi
    staged=$(git --literal-pathspecs ls-files --stage -- "$path") || history_failure "the index for $path"
    [ "$staged" = "$(printf '100644 %s 0\t%s' "$oid" "$path")" ] ||
      feature_failure "$path" "differs in the index"
    if [ ! -f "$path" ] || ! cmp -s "$inputs/$path" "$path"; then
      feature_failure "$path" "differs in the working copy"
    fi
  done <<EOF
$entries
EOF
fi
check_readable specs
for dir in specs/*; do
  if [ "$history" = yes ] && [ -L "$dir" ]; then feature_failure "$dir" "is a link"; fi
  check_link "$dir"
  [ -d "$dir" ] && [ "$dir" != specs/_template ] || continue
  check_readable "$dir"
  [ ! -L "$dir" ] || continue
  for f in "$dir/spec.md" "$dir/plan.md" "$dir/tasks.md"; do
    if [ "$history" = yes ] && [ -L "$f" ]; then feature_failure "$f" "is a link"; fi
    check_readable "$f"
    if [ "$history" = yes ] && [ "$(status "$f")" = approved ] &&
      [ "$(status "$inputs/$f")" != approved ]; then
      feature_failure "$f" "has no committed approval"
    fi
  done
  # A plain copy has no verified evidence. Preserve its link diagnostics
  # without reading through links to parse status or criteria.
  if [ -L "$dir/spec.md" ] || [ -L "$dir/plan.md" ] || [ -L "$dir/tasks.md" ]; then continue; fi
  [ "$independent" = yes ] || check_brief_path "$dir/spec.md"
  spec=$(status "$dir/spec.md")
  plan=$(status "$dir/plan.md")
  tasks=$(status "$dir/tasks.md")
  if [ "$plan" = approved ] && [ "$spec" != approved ]; then
    fail "approval order: $dir/plan.md is approved but spec.md is not"
  fi
  if [ "$tasks" = approved ] && [ "$plan" != approved ]; then
    fail "approval order: $dir/tasks.md is approved but plan.md is not"
  fi
  [ "$tasks" = approved ] || continue
  defined=$(defined_criteria "$dir/spec.md")
  listed=$(listed_criteria "$dir/tasks.md")
  for id in $defined; do
    printf '%s\n' "$listed" | grep -qx "$id" ||
      fail "criteria coverage: $dir: $id is in no task"
  done
  for id in $listed; do
    printf '%s\n' "$defined" | grep -qx "$id" ||
      fail "criteria coverage: $dir: $id is not in spec.md"
  done
done

# 9. A companion's docs/adopted-repo.md stays short. The repo must exist, and
# nothing may push the companion's notes to the starter.
if [ -f "$adopted" ]; then
  grep -qx '@docs/adopted-repo.md' CLAUDE.md 2>/dev/null ||
    fail "adopted repo: CLAUDE.md doesn't load $adopted"
  lines=$(awk 'END { print NR }' "$adopted")
  [ "$lines" -le "$MAX_ADOPTED_LINES" ] ||
    fail "line limit: $adopted has $lines lines (max $MAX_ADOPTED_LINES)" diagnostic
  path=$(awk '/^- Code repo:/ {
                sub(/^- Code repo:/, "")
                gsub(/`/, "")
                gsub(/^[ \t]+|[ \t\r]+$/, "")
                print
                exit
              }' "$adopted")
  if [ -z "$path" ]; then
    fail "adopted repo: no Code repo line in $adopted"
  elif ! repo_top=$(git -C "$path" rev-parse --show-toplevel 2>/dev/null); then
    fail "adopted repo: $path is not a Git repo"
  elif [ "$repo_top" = "$(git rev-parse --show-toplevel 2>/dev/null)" ]; then
    fail "adopted repo: $path is the companion itself"
  elif [ "$portable" = no ] && [ "$independent" = no ]; then
    # A full test path starts with two slashes and the repo's path. Compare it
    # as plain text, not as a pattern.
    while IFS= read -r tp; do
      case $tp in
        /*) case $tp in
              "/$repo_top"/*) ;;
              *) fail "stale path: $tp is not inside $repo_top; run /anchor setup <path to the repo>" ;;
            esac ;;
      esac
    done <<EOF
$paths
EOF
  fi
  # No starter remote is fine.
  if [ "$independent" = no ] && [ "$portable" = no ] && urls=$(git remote get-url --push --all starter 2>/dev/null) &&
    printf '%s\n' "$urls" | grep -qvx DISABLED; then
    fail "starter remote: still accepts a push; run: git remote set-url --push starter DISABLED"
  fi
fi

# 10. Workflow evidence in Git history, for an approved project or a companion.
# An absent document at an earlier revision is normal. A failed read is not.
document_at() {
  entry=$(git ls-tree "$1" -- "$2") || return 1
  case $2 in
    specs/*) case $entry in "100644 blob "*) ;; *) return 0 ;; esac ;;
  esac
  [ -z "$entry" ] || git show "$1:$2"
}
# Prints the Approval value in a file's header.
approval() {
  [ -f "$1" ] || return 0
  awk '/^##[[:space:]]/ { exit }
       /^Approval:/ { sub(/^Approval:[ \t]*/, ""); sub(/[ \t\r]+$/, ""); print; exit }' "$1"
}
approved_status='^Status:[[:space:]]*approved[[:space:]]*$'
# Mask only complete progress fields. Preserve the number, order and all
# imports and surrounding text. An ambiguous section has no exemption.
claude_rules() {
  mode=$(git ls-tree "$1" -- CLAUDE.md) || return 2
  case "$mode" in
    "100644 blob "*) ;;
    *) printf 'unavailable %s\n' "$1"; return ;;
  esac
  contents=$(document_at "$1" CLAUDE.md) || return 2
  printf '%s\n' "$contents" | awk -v revision="$1" '
    /^## / { active = ($0 == "## Current work"); if (active) headings++ }
    active && /^- (Task|Spec|Next):/ {
      if (seen[$2]++) invalid = 1
      if ($0 ~ /^- Task: (none|T[1-9][0-9]*)$/ ||
          $0 ~ /^- Spec: (none|specs\/[0-9][0-9][0-9]-[a-z0-9-]+)$/ ||
          $0 ~ /^- Next: \/anchor (setup|build T[1-9][0-9]*|(review|pr|retro|chart|brief)( specs\/[0-9][0-9][0-9]-[a-z0-9-]+)?)$/) {
        print "field", $2
        next
      }
    }
    { print "text", $0 }
    END { if (invalid || headings > 1) print "ambiguous", revision }'
}
progress_only() {
  family=$(git rev-list --parents -n 1 "$1" --) || return 2
  [ "$family" != "$1" ] || return 1
  current_rules=$(claude_rules "$1") || return 2
  for ancestor in ${family#* }; do
    prior_rules=$(claude_rules "$ancestor") || return 2
    [ "$prior_rules" = "$current_rules" ] || return 1
  done
  return 0
}

# Inspect committed imports on both sides of a change. Never open host
# paths. Review free-form notes even when a commit has no task claim.
loaded_changes() {
  # The companion has its own instruction history outside the code range.
  # Inspect merges even when the result matches one of their parents.
  roots=$(git log --full-history -m --format=%H "$2" ${1:+"^$1"} -- CLAUDE.md) || return 1
  for root_rev in $(printf '%s\n' "$roots" | sort -u); do
    if progress_only "$root_rev"; then continue; else result=$?; fi
    [ "$result" -eq 1 ] || return 1
    short_rev=$(git rev-parse --short "$root_rev") || return 1
    echo "REVIEW $short_rev: loaded instructions: CLAUDE.md"
  done
  python3 -I - "$1" "$2" <<'PY'
import posixpath, re, subprocess, sys
start, head = sys.argv[1:]
def git(*args):
    return subprocess.check_output(["git", "--literal-pathspecs", *args])
scope = start+".."+head if start else head
todo = ["CLAUDE.md", "docs/adopted-repo.md", "docs/handoff.md"]
seen = set()
while todo:
    path = todo.pop()
    if path in seen:
        continue
    seen.add(path)
    revisions = git("log", "--full-history", "-m", "--format=%H", scope, "--", path).decode().split()
    if path != "CLAUDE.md":
        for rev in sorted(set(revisions)):
            print("REVIEW "+git("rev-parse","--short",rev).decode().strip()+": loaded instructions: "+path)
    for rev in set(revisions+[head]+([start] if start else [])):
        if not path.endswith(".md") or not git("ls-tree",rev,"--",path).startswith(b"100644 blob "):
            continue
        data = git("cat-file","blob",rev+":"+path).decode(errors="replace")
        for token in re.findall(r"(?:^|\s)@([^\s]+)", data, re.M):
            for prefix in ("", posixpath.dirname(path)):
                name = posixpath.normpath(posixpath.join(prefix,token))
                if name.startswith(("/", "../", "~", ".git/", "ideas/")) or not name.isprintable():
                    continue
                if name.endswith(".md") and name not in seen and git("ls-tree", rev, "--", name):
                    todo.append(name)
PY
}

# The paths that the starter distributes. An upgrade commit may change them.
starter_path() {
  case $1 in
    README.md | CLAUDE.md | SPEC.md | REVIEW.md | .gitignore | tests/README.md | \
    docs/workflow.md | docs/permissions.md | docs/lessons-learned.md | docs/handoff.md | \
    docs/interviews.md | docs/decisions/0000-template.md | .claude/settings.json | \
    .claude/skills/anchor/SKILL.md | .claude/skills/anchor/adopted-repo.md | \
    .claude/skills/anchor/diagrams.md | .claude/skills/anchor/help.md | \
    .claude/skills/spec-review/SKILL.md | .agents/skills/anchor | .agents/skills/spec-review | \
    .anchor/risk-policy.json | .anchor/starter.json | .githooks/pre-commit | \
    .github/controller_groups.py | .github/pull_request_template.md | .github/test_starter_ci.py | \
    .github/workflows/starter-checks.yml | specs/_template/spec.md | specs/_template/plan.md | \
    specs/_template/tasks.md) return 0 ;;
    scripts/*)
      case ${1#scripts/} in
        run-checks.sh | check-starter.sh | check-risk.sh | test-check-starter.sh | anchor_git.py | \
        anchor_local.py | anchor_parallel.py | anchor_worker.py | pr_candidate.py | merge_check.py | \
        setup_status.py | test_anchor_local.py | test_parallel.py | test_pr_candidate.py | \
        test_risk.py | test_merge_check.py | test_setup_status.py) return 0 ;;
      esac ;;
    .claude/skills/anchor/actions/*)
      case ${1#.claude/skills/anchor/actions/} in
        adopt.md | brief.md | build.md | chart.md | diagnose.md | explain.md | feedback.md | \
        handoff.md | log.md | parallel.md | pr.md | release.md | retro.md | review.md | \
        security.md | setup.md | test.md | upgrade.md) return 0 ;;
      esac ;;

  esac
  return 1
}
# Local checks classify a genuine baseline change. Protected checks
# require the single commit that the verifier matched.
upgrade_change() {
  [ "$protected" = no ] || [ "$1" = "${ANCHOR_UPGRADE_COMMIT-}" ] || return 1
  [ "$paths" != .anchor/starter.json ] || return 1
  printf '%s\n' "$paths" | grep -Fxq .anchor/starter.json || return 1
  python3 -I - "$1" <<'PY'
import json, subprocess, sys
def baseline(commit):
    path = ".anchor/starter.json"
    entry = subprocess.check_output(["git", "ls-tree", commit, "--", path])
    if not entry:
        return None
    if not entry.startswith(b"100644 blob "):
        raise ValueError
    data = json.loads(subprocess.check_output(["git", "show", commit + ":" + path]))
    return data.get("commit", data.get("baseline"))
try:
    current = baseline(sys.argv[1])
    previous = baseline(sys.argv[1] + "^")
    sys.exit(not isinstance(current, str) or not current.strip() or current == previous)
except Exception:
    sys.exit(1)
PY
}
# Prints "<id> <open or done> <criteria or none> <test commit or none> <test fixes>"
# for each task.
# shellcheck disable=SC2016
task_states='
  function flush() {
    if (id != "") print id, state, (criteria == "" ? "none" : criteria), (first == "" ? "none" : first), fixes
  }
  function hashes(line,    found) {
    sub(/^[^:]*:/, "", line)
    while (match(line, /[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]+/)) {
      found = found " " substr(line, RSTART, RLENGTH)
      line = substr(line, RSTART + RLENGTH)
    }
    return found
  }
  /^## / {
    flush()
    id = ""
    if ($2 ~ /^T[0-9]+:$/) { id = substr($2, 1, length($2) - 1); state = "open"; first = fixes = criteria = "" }
  }
  id != "" && /^- Criteria:/ {
    line = $0
    while (match(line, /AC[0-9]+/)) {
      criteria = criteria (criteria == "" ? "" : ",") substr(line, RSTART, RLENGTH)
      line = substr(line, RSTART + RLENGTH)
    }
  }
  id != "" && /^- Done:[ \t]*yes[ \t\r]*$/ { state = "done" }
  id != "" && /^- Test commit:/ { first = $4; if (NF != 4 || first !~ /^[0-9a-f]+$/ && first != "none" && first != "pending") first = "invalid" }
  id != "" && /^- Test fixes:/ { fixes = hashes($0) }
  END { flush() }'
# feature_records DIR NUMBER: prints "<commit> <line>" for each record line of
# a feature, newest first. Its fields are "Key: value" with " | " between them.
feature_records() {
  # A message cannot supply the separator used for the next commit ID.
  separator=$(printf '\001')
  collision=$(git log -1 -F --grep="$separator" --format=%H HEAD ${before:+"^$before"} --) || return 1
  [ -z "$collision" ] || return 1
  direct=$(git log -E --topo-order --grep="^(Red|Green|Proof|Recovered) $2 T[0-9]+:" --format='%x01%H%n%B' HEAD ${before:+"^$before"} --) || return 1
  printf '%s\n' "$direct" |
    awk -v n="$2" -v code="$code" '
      BEGIN {
        keys["Red"] = "Criterion Test Command Revision Expected Observed Stub"
        keys["Green"] = "Test Command Implementation Result Observed"
        keys["Recovered"] = "Test Command Earlier Failure Later Result Decision"
        keys["setup"] = "Check Before After Result Commits"
        keys["documentation"] = "Location Old Correction Verified Diff Checks Commits"
        keys["tests-only"] = "Behavior Test Command Revision Unchanged Defect Failure Commits"
        keys["verification-only"] = "Command Revision Result Commits Completion"
        keys["refactoring"] = "Tests Command Before After Result Covered Commits"
      }
      substr($0, 1, 1) == "\001" {
        holder = substr($0, 2)
        if (holder !~ /^[0-9a-f]+$/ || (length(holder) != 40 && length(holder) != 64)) exit 1
        next
      }
      $0 ~ "^(Red|Green|Proof|Recovered) " n " T[0-9]+:" {
        if (seen[holder,$1,$3]++) print holder, "Repeated"
        bad = 0
        body = $0
        sub(/^[^:]+:[ \t]*/, "", body)
        count = split(body, parts, / [|] /)
        kind = ($1 == "Proof" ? parts[1] : $1)
        for (i = ($1 == "Proof" ? 2 : 1); i <= count; i++) {
          key = parts[i]
          sub(/:.*/, "", key)
          if (kind in keys && (!index(" " keys[kind] " ", " " key " ") ||
              parts[i] !~ /^[A-Za-z]+: / || used[NR,key]++)) bad = 1
        }
        # The newest record comes first. In a companion it replaces an older unreadable one.
        end = ($1 == "Red" ? "Red" : "")
        if (bad && code != "." && (newer[end,$3] || newer["Recovered",$3])) next
        if (bad) exit 1
        newer[end,$3] = newer[$1,$3] = 1
        print holder, $0
      }' > "$inputs/records" || return 1
  # A squash can hold a record and its correction. Only merged work may do so.
  awk 'NF == 2 { print $1 }' "$inputs/records" | while read -r holder _; do
    [ "$code" = . ] && git merge-base --is-ancestor "$holder" "$base" || exit 1
  done || return 1
  grep -v '^[0-9a-f]* Repeated$' "$inputs/records"
  # A parallel batch writes its records as JSON in one progress commit. The
  # helper that writes it needs python3 too.
  batches=$(git log --topo-order --grep='^Record integrated task progress$' --format='%x01%H%n%B' HEAD ${before:+"^$before"} --) || return 1
  [ -n "$batches" ] || return 0
  printf '%s\n' "$batches" |
    python3 -I -c '
import json, os, re, subprocess, sys

def require(condition):
    if not condition:
        raise ValueError("inconsistent batch")

def unique(items):
    require(len(items) == len(dict(items)))
    return dict(items)

def text(value):
    require(isinstance(value, str) and value.strip() and value.isprintable() and " | " not in value)
    return value

def oid(value):
    require(re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", value))
    return value

def passing(checks, revision):
    require(isinstance(checks, list) and checks)
    for check in checks:
        require(check["revision"] == revision and type(check["status"]) is int and check["status"] == 0
                and type(check["count"]) is int and check["count"] > 0)
        text(check["command"])

def git(*args):
    return subprocess.check_output(["git", "-C", sys.argv[2], *args], text=True).strip()

def observed_primary(selection, revision, commands):
    observations = [selection.get("primary"), *selection.get("merges", [])]
    found = [o for o in observations if isinstance(o, dict) and o.get("revision") == revision]
    require(len(found) == 1)
    item = found[0]
    passing(found, revision)
    require(item["test"] == selection["test"] and item["command"] in commands)
    require(item["command"] == selection["command"] or selection.get("observed") ==
            dict(test=item["test"], command=item["command"], revision=revision))

def integration(holder, data, workers, selections):
    revision = data["revision"]
    if revision in workers:
        require(not data.get("intermediate"))
        require(set().union(*workers.values()) <= {c["command"] for c in data["checks"]})
        return
    prior = data.get("destination")
    if prior is not None:
        oid(prior)
    required = set()
    remaining = dict(workers)
    steps = data.get("intermediate", []) + [data]
    for step in steps:
        merge = oid(step["revision"])
        parents = git("show", "-s", "--format=%P", merge).split()
        require(len(parents) == 2)
        left, right = parents
        if prior is None or left != prior:
            # The first fast-forward selects one worker as the destination.
            require(step is steps[0] and left in remaining)
            if prior:
                git("merge-base", "--is-ancestor", prior, left)
            required.update(remaining.pop(left))
        require(right in remaining and right != left)
        required.update(remaining.pop(right))
        passing(step["checks"], merge)
        commands = {c["command"] for c in step["checks"]}
        require(required <= commands)
        for tip, selection in selections.items():
            if tip not in remaining:
                observed_primary(selection, merge, commands)
        prior = merge
    require(not remaining)
    if sys.argv[2] == ".":
        require(git("rev-parse", holder + "^") == revision)
    for step in steps:
        print(holder, "Integration", step["revision"], *workers)

def match_result(selection, fields, commands, revision):
    test = text(selection["test"])
    command = text(selection["command"])
    require(isinstance(selection["also"], list))
    require({text(c) for c in selection["also"]} <= commands)
    if fields:
        require((test, command) == (fields["Test"], fields["Command"]))
    if command in commands:
        return command
    actual = selection.get("observed", {})
    require(actual.get("test") == test and actual.get("revision") == revision
            and actual.get("command") in commands)
    return text(actual["command"])

def batch(holder, data):
    workers = {}
    selections = {}
    integrated = oid(data["revision"])
    def within(tip):
        return subprocess.run(["git", "-C", sys.argv[2], "merge-base", "--is-ancestor", integrated, tip],
                              stderr=subprocess.DEVNULL).returncode == 0
    merged = within(sys.argv[6]) and (integrated != sys.argv[6] or any(i["commits"] for i in data["tasks"].values()))
    if sys.argv[2] != "." and (merged or not within("HEAD")):
        for task in data["tasks"]:
            require(re.fullmatch("T[1-9][0-9]*", task))
            print(holder, "Delivered", sys.argv[1] + " " + task + ":")
        return
    passing(data["checks"], integrated)
    git("merge-base", "--is-ancestor", integrated, "HEAD")
    require(data["tasks"])
    for task, item in data["tasks"].items():
        require(re.fullmatch("T[1-9][0-9]*", task))
        proof = item["proof"]
        require(proof["task"] == task)
        tip = oid(proof["revision"])
        git("merge-base", "--is-ancestor", tip, integrated)
        passing(proof["checks"], tip)
        fields = proof.get("evidence", {})
        kind = text(proof["kind"])
        if kind in ("verification", "verification-only"):
            # The helper records its own name for this kind. The combined run is the completion proof.
            kind = "verification-only"
            require(not item["commits"] and fields.get("Revision") == tip)
            require(fields.get("Completion", integrated) == integrated)
            require(fields.get("Command") in {c["command"] for c in proof["checks"]}
                    & {c["command"] for c in data["checks"]})
            fields = dict(fields, Revision=integrated, Completion=integrated)
        require(not fields.keys() & {"Batch", "Commits", "Implementation", "Earlier", "Later", "Stub"})
        require(all(re.fullmatch("[A-Z][A-Za-z]*", key) for key in fields))
        joined = " | ".join(key + ": " + text(value) for key, value in fields.items())
        commits = [oid(h) for h in item["commits"]]
        require(len(commits) == len(set(commits)))
        for h in commits:
            git("merge-base", "--is-ancestor", h, tip)
        saved = re.search(r"(?ms)^## " + task + r":.*?(?=^## |\Z)", task_text)
        require(saved and "- Done: yes" in saved[0].splitlines())
        if commits:
            require(tip not in workers)
            workers[tip] = {c["command"] for c in proof["checks"]}
        tag = sys.argv[1] + " " + task + ":"
        if kind in ("build", "tests-only"):
            commands = {c["command"] for c in proof["checks"]}
            selection = None if merged else plan.get(sys.argv[1]+" "+task)
            if selection is not None:
                require("stub" not in selection)
                matched = match_result(selection, fields, commands, tip)
                observed_primary(selection, tip, {matched})
                selections[tip] = selection
                # Only the validated batch reader can emit this internal marker.
                print(holder, "Checked", tag, tip)
            else:
                require(sys.argv[5] != "yes" or
                        subprocess.run(["git", "-C", sys.argv[2], "merge-base", "--is-ancestor",
                                        integrated, sys.argv[6]]).returncode == 0)
                matched = fields.get("Command", "")
                if fields:
                    require(text(matched) in commands)
            test = oid(proof["test"])
            fixes = [oid(f["commit"] if isinstance(f, dict) else f) for f in proof.get("fixes", [])]
            require(commits and commits[0] == tip and set(commits) == {tip, test, *fixes})
            require(len(set([test, *fixes])) == len(fixes) + 1)
            ordered = [test, *fixes]
            if kind == "build":
                require(tip not in ordered)
                ordered.append(tip)
            else:
                require(tip == (fixes or [test])[-1])
            require(commits == ordered[::-1])
            names = re.findall(r"(?m)^- Test commit: ([a-f0-9]+)$", saved[0])
            require(len(names) == 1 and git("rev-parse", "--disambiguate=" + names[0]) == test)
            recorded = re.findall(r"(?m)^- Test fixes: (.+)$", saved[0])
            require(len(recorded) <= 1)
            require((json.loads(recorded[0]) if recorded and recorded != ["none"] else []) == proof.get("fixes", []))
        if kind == "setup":
            require(commits == [tip] and fields.get("Check") in {c["command"] for c in proof["checks"]})
            print(holder, "SetupTip", tag, tip)
        if kind == "tests-only":
            require(fields.get("Revision") == tip)
        if kind != "build":
            print(holder, "Proof", tag, kind, "|", joined, "| Commits:", *commits)
        elif sys.argv[2] != ".":
            if joined:
                print(holder, "Red", tag, joined, "| Batch: yes")
            print(holder, "Green", tag, "Test:", fields.get("Test", ""), "| Command:",
                  matched, "| Implementation:", tip, "| Result: pass")

    if workers:
        integration(holder, data, workers, selections)

try:
    plan = json.loads(os.environ.get("ANCHOR_CHECK_PLAN", "{}"))
    with open(sys.argv[4]) as source:
        task_text = source.read()
    for entry in sys.stdin.read().split("\x01")[1:]:
        holder, body = entry.split("\n", 1)
        title, _, body = body.partition("\n")
        if title != "Record integrated task progress":
            continue
        oid(holder)
        folder = sys.argv[3].rsplit("/", 1)[0]
        paths = subprocess.check_output(["git", "diff-tree", "--no-commit-id", "-r", "--no-renames",
                                         "--name-only", "-z", holder]).decode().split("\0")[:-1]
        if sys.argv[3] not in paths:
            pointer = subprocess.check_output(["git", "show", holder + ":CLAUDE.md"]).decode()
            if "- Spec: " + folder not in pointer.splitlines():
                continue
        require(set(paths) <= {sys.argv[3], folder + "/plan.md", "CLAUDE.md"})
        batch(holder, json.loads(body, object_pairs_hook=unique))
except Exception:
    sys.exit(1)
' "$2" "$code" "$1/tasks.md" "$inputs/$1/tasks.md" "$independent" "$base"
}
# A record holds no code. An instruction file tells Claude how to act.
record_path() {
  case $1 in
    specs/_template/*) return 1 ;;
    specs/*/spec.md | specs/*/plan.md | specs/*/tasks.md | docs/handoff.md | \
    docs/lessons-learned.md | docs/decisions/*.md | SPEC.md) return 0 ;;
    CLAUDE.md) [ "$code" = . ] && progress_only "$2"; return ;;
  esac
  return 1
}
instruction_path() {
  case $1 in
    docs/handoff.md | docs/adopted-repo.md | CLAUDE.md | */CLAUDE.md | AGENTS.md | */AGENTS.md | REVIEW.md | .claude/* | .agents/*) return 0 ;;
  esac
  return 1
}
# field LINE KEY: prints the value of one field of a record line.
field() {
  printf '%s\n' "$1" | awk -v key="$2: " '
    {
      sub(/^[^:]+:[ \t]*/, "")
      n = split($0, parts, / [|] /)
      for (i = 1; i <= n; i++) if (index(parts[i], key) == 1) {
        sub(/[ \t]+$/, "", parts[i])
        print substr(parts[i], length(key) + 1)
        exit
      }
    }'
}
# The code repo holds the commits to examine. A companion names it.
code=.
if [ -f "$adopted" ]; then code=${path:-.}; fi
# The base is the tip of the default branch. A protected snapshot holds it in
# one ref. A local run trusts the remote-tracking ref.
base=
protected=no
if [ "$history" = yes ] && git -C "$code" rev-parse -q --verify HEAD >/dev/null 2>&1; then
  if base=$(git -C "$code" rev-parse -q --verify 'refs/anchor/base^{commit}' 2>/dev/null); then
    protected=yes
  else
    if [ -f "$adopted" ]; then
      branch=$(awk '/^- Default branch:/ { v = $4; gsub(/`/, "", v); sub(/[.,]$/, "", v); print v; exit }' "$adopted")
    else
      branch=$(git symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null)
      branch=${branch#origin/}
    fi
    base=$(git -C "$code" rev-parse -q --verify "refs/remotes/origin/${branch:-main}^{commit}" 2>/dev/null)
  fi
fi
if [ "$independent" = yes ]; then
  if [ "$protected" != yes ] || [ "$base" != "$expected_base" ] || ! [ "$code" -ef "$expected_code" ]; then
    history_failure "the registered code repository and protected base"
  fi
fi
evidence=
base_spec=
if [ "$code" = . ] && [ -n "$base" ]; then
  base_spec=$(document_at "$base" SPEC.md) || history_failure "the project spec at the base"
fi
# Draft templates get structural checks. Removing an approval cannot
# turn an active project back into a template or authorize delivery.
if [ "$code" = . ] && [ "$history" = yes ]; then
  tip_spec=$(document_at "$workflow_head" SPEC.md) || history_failure "the project spec at HEAD"
  if ! printf '%s\n' "$tip_spec" | grep -q "$approved_status"; then
    prior=
    if [ -n "$base" ]; then
      prior=$(git log --full-history -m -1 --format=%H -G"$approved_status" "$base..HEAD" -- SPEC.md) ||
        history_failure "the project approval history"
    fi
    if [ "$independent" = yes ] || [ -n "$prior" ] ||
      printf '%s\n' "$base_spec" | grep -q "$approved_status"; then
      refuse "project approval: no approved SPEC.md at the candidate revision" \
        "Structural checks alone cannot verify the changes after setup." \
        "Restore the approved project spec or finish setup and commit the approved SPEC.md." \
        "Run /anchor setup if needed, then retry the checks."
      exit 1
    fi
  fi
fi
if [ "$independent" = yes ] || grep -q "$approved_status" SPEC.md 2>/dev/null || [ -f "$adopted" ] ||
  printf '%s\n' "$base_spec" | grep -q "$approved_status"; then
  evidence=none
  [ "$history" = no ] || evidence=verified
fi
if [ "$evidence" = verified ]; then
  for repo in . "$code"; do
    shallow=$(git -C "$repo" rev-parse --is-shallow-repository) || history_failure "the history depth in $repo"
    [ "$shallow" = true ] || continue
    refuse "workflow evidence: this clone is shallow, so its history is not complete: $repo" \
      "The check reads the approvals and the task records from Git history." \
      "Fetch the full history: git fetch --unshallow. In CI, check out the full history." \
      "Run $again"
    evidence=incomplete
    break
  done
fi
eligible=
before=
if [ "$evidence" = verified ]; then
  # Never let a marker introduced on the feature branch shorten coverage.
  workflow_base=$base
  if [ "$code" != . ]; then
    if [ "$independent" = yes ]; then
      workflow_base=${ANCHOR_WORKFLOW_REVISION-}
    else
      # A companion can lack a remote for its own work. Its boundary covers no
      # team commit, so an upgrade here cannot hide one.
      workflow_base=$workflow_head
    fi
  fi
  if [ -n "$workflow_base" ]; then
    cutoffs=$(git log --first-parent -m --format='%H %P' -S'Workflow evidence NOT VERIFIED' \
      "$workflow_base" -- scripts/check-starter.sh) || history_failure "the first-parent cutoff"
    before=$(printf '%s\n' "$cutoffs" | tail -n 1 | cut -d' ' -f2)
    # Before its merge, an upgrade can grandfather only the history of the base.
    # Work on the branch before the upgrade stays in the examined range.
    if [ -z "$cutoffs" ] && [ "$code" = . ]; then
      upgrade_at=${ANCHOR_UPGRADE_COMMIT-}
      [ "$independent" = yes ] || upgrade_at=$(git log --first-parent -m --format=%H -S'Workflow evidence NOT VERIFIED' \
        "$base..HEAD" -- scripts/check-starter.sh) || history_failure "the upgrade on this branch"
      # A marker that was removed and restored proves no upgrade.
      if [ -n "$upgrade_at" ] && [ "$(printf '%s\n' "$upgrade_at" | wc -l)" -eq 1 ] &&
        git show "$upgrade_at:scripts/check-starter.sh" | grep -Fq 'Workflow evidence NOT VERIFIED'; then
        before=$(git merge-base "$base" "$upgrade_at^") || history_failure "the approved upgrade base"
      fi
    fi
    if [ -n "$before" ] && ! git merge-base --is-ancestor "$before" HEAD; then
      history_failure "the earlier workflow boundary"
    fi
  fi
  # A merged user approval stays valid when a squash removes its commit.
  merged_approval() {
    # The default branch can move on after this branch started from it.
    [ "$code" = . ] && fork=$(git merge-base "$base" "$2") &&
      merged_spec=$(document_at "$fork" "$1") && printf '%s\n' "$merged_spec" | grep -q "$approved_status" &&
      printf '%s\n' "$merged_spec" | grep -qx 'Approval: user' && git diff --quiet "$fork" "$2" -- "$1"
  }
  older=0
  ask='Ask the developer to approve the spec. Then write "Approval: user" under Status and in the commit message.'
  why='A behavior change needs a scope that a human approved. A status field alone does not prove that decision.'
  for committed_dir in "$inputs"/specs/*; do
    [ -d "$committed_dir" ] || continue
    dir=${committed_dir#"$inputs"/}
    spec=$dir/spec.md
    # A removed document is not a draft.
    if [ "$(find "$inputs/$dir" -name '*.md' | wc -l)" -eq 3 ] && grep -q '^Status: draft' "$inputs/$dir"/*.md; then
      revising="$revising
$dir"
    fi
    [ "$(status "$inputs/$spec")" = approved ] || continue
    mark=$failures
    next="Spec drafting, planning and test creation stay possible. Run /anchor spec-feature $dir, then run $again"
    for f in "$dir/plan.md" "$dir/tasks.md"; do
      if [ "$(status "$inputs/$f")" = approved ] && [ "$(approval "$inputs/$f")" = pending ]; then
        refuse "scope approval: $f has Status: approved with Approval: pending" "$why" \
          "Record who approved $f on its Approval line, or set its Status to draft." "$next"
      fi
    done
    legacy=no
    if [ -n "$before" ]; then
      old_spec=$(document_at "$before" "$spec") || history_failure "the earlier $spec"
      if printf '%s\n' "$old_spec" | grep -q "$approved_status" && git diff --quiet "$before" "$workflow_head" -- "$spec"; then
        older=$((older + 1))
        legacy=yes
      fi
    fi
    value=$(approval "$inputs/$spec")
    if [ "$legacy" = no ] && [ -n "$base" ] && merged_approval "$spec" "$workflow_head"; then legacy=yes; fi
    case $legacy:$value in
      yes:*) ;;
      no:user)
        commit=$(git log -1 --format=%H --grep='^Approval: user$' -- "$spec") || history_failure "the approval of $spec"
        if [ -z "$commit" ]; then
          refuse "scope approval: $spec has no approval commit" "$why" \
            "Ask the developer to approve the spec. Commit $spec with the line \"Approval: user\" in the commit message." "$next"
        elif ! git ls-tree "$commit" -- "$spec" | grep -q '^100644 blob '; then
          feature_failure "$spec" "was not a regular file at approval"
        elif ! git diff --quiet "$commit" "$workflow_head" -- "$spec"; then
          refuse "scope approval: $spec differs from its approval commit $commit" \
            "A change to approved requirements needs a new approval." \
            "Restore the approved text, or ask the developer to approve the changed spec in a new commit with the line \"Approval: user\"." "$next"
        fi ;;
      no:)
        refuse "scope approval: $spec is approved but has no Approval line" "$why" \
          "$ask" "$next" ;;
      no:rule*)
        refuse "scope approval: $spec is approved only by a rule ($value)" \
          "Claude cannot approve its own requirements through a risk rule. $why" \
          "$ask" "$next" ;;
      *)
        refuse "scope approval: $spec has Status: approved with Approval: $value" "$why" \
          "$ask" "$next" ;;
    esac
    # A draft can coexist with an approved feature, but supplies no claims.
    [ "$failures" -eq "$mark" ] && [ "$(status "$inputs/$dir/plan.md")" = approved ] &&
      [ "$(status "$inputs/$dir/tasks.md")" = approved ] || continue
    if ! printf '%s\n' "$dir" | awk 'NR != 1 || !/^specs\/[0-9][0-9][0-9]-[a-z0-9-]+$/ { exit 1 }'; then
      refuse "task identity: invalid feature $dir" "$why" "Use a numbered feature folder." "$next"
      continue
    fi
    eligible="$eligible
$dir"
  done
  if [ "$older" -gt 0 ]; then
    echo "NOTICE older work: $older feature(s) approved before this check keep their approval. Their evidence was not checked."
  fi
fi

# Recompute the tree without repository hooks, merge drivers or live writes.
default_merge() {
  python3 -I - "$code" "$base" "$@" <<'PY'
import os, re, subprocess, sys, tempfile

repo, base, commit, pair, *mode = sys.argv[1:]
parents = pair.split()
if len(parents) != 2:
    sys.exit(1)

def git(*args):
    return subprocess.check_output(["git", *args], env=env)

objects = subprocess.check_output(["git", "-C", repo, "rev-parse", "--path-format=absolute",
                                   "--git-path", "objects"]).decode().rstrip("\n")
with tempfile.TemporaryDirectory() as tmp:
    env = dict(PATH=os.environ["PATH"], HOME=tmp, GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_REPLACE_OBJECTS="1")
    os.chdir(tmp)
    git("init", "--bare", "-q", "--template=", "--object-format=" + ("sha1" if len(commit) == 40 else "sha256"))
    env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = objects
    def in_base(parent):
        return git("merge-base", parent, base).strip().decode() == parent

    left, right = parents
    if not mode and not (in_base(left) or in_base(right)):
        sys.exit(1)
    result = subprocess.run(["git", "merge-tree", "--write-tree", "--name-only", "-z", left, right],
                            env=env, capture_output=True)
    tree, *paths = result.stdout.split(b"\0")
    if result.returncode == 0 and tree == git("rev-parse", commit + "^{tree}").strip():
        sys.exit(0)
    # Only the feature-first helper resolves the progress lines.
    if (mode or not in_base(right) or result.returncode not in (0, 1)
            or result.returncode and paths[:2] != [b"CLAUDE.md", b""]):
        sys.exit(1)
    if git("diff-tree", "-r", "--no-renames", "--name-only", "-z", tree, commit) != b"CLAUDE.md\0":
        sys.exit(1)

    def rules(rev):
        entry = git("ls-tree", rev, "--", "CLAUDE.md")
        if not entry.startswith(b"100644 blob "):
            sys.exit(1)
        return git("cat-file", "blob", rev + b":CLAUDE.md")

    def lines(data):
        current = False
        for line in data.splitlines(keepends=True):
            if line.startswith((b"# ", b"## ")):
                current = line.strip() == b"## Current work"
            match = re.match(rb"- (Spec|Task|Next):", line) if current else None
            yield line, match[1] if match else None

    prior = {key: line.rstrip(b"\r\n") for line, key in lines(rules(left.encode())) if key}
    expected = []
    side = None
    conflicts = 0
    for line, key in lines(rules(tree)):
        raw = line.rstrip(b"\r\n")
        if not side and raw == b"<<<<<<< " + left.encode():
            side = "ours"
            conflicts += 1
        elif side == "ours" and raw == b"=======":
            side = "theirs"
        elif side == "theirs" and raw == b">>>>>>> " + right.encode():
            side = None
        elif side and not key:
            sys.exit(1)
        elif side != "theirs":
            expected.append(prior.get(key, raw) + line[len(raw):])
    if side or bool(conflicts) != bool(result.returncode):
        sys.exit(1)
    actual = rules(commit.encode())
    if actual != b"".join(expected):
        for i, (line, key) in enumerate(lines(b"".join(expected))):
            if key == b"Next":
                expected[i] = b"- Next: /anchor review" + line[len(line.rstrip(b"\r\n")):]
                break
    sys.exit(actual != b"".join(expected))
PY
}

# Commit coverage. Each candidate commit needs a record of a done task, unless it
# merges the default branch or changes only workflow records.
if [ "$evidence" != verified ]; then
  :
elif ! git -C "$code" rev-parse -q --verify HEAD >/dev/null 2>&1; then
  # A newly adopted team repo may have no commits yet. Never infer that
  # from a failed HEAD read when the repo has refs or tasks to verify.
  refs=$(git -C "$code" for-each-ref --count=1) || history_failure "the code refs"
  if [ "$code" = . ] || [ -n "$eligible$refs" ] || ! git -C "$code" symbolic-ref -q HEAD >/dev/null; then
    history_failure "the code revision"
  fi
elif [ -z "$base" ]; then
  refuse "commit coverage: the tip of the default branch is not resolved in the code repo" \
    "The check examines each commit that the default branch does not hold. Without that tip it can verify no commit." \
    "Fetch the default branch from the remote named origin. A protected review gets the tip from its merge check." \
    "Run $again"
else
  start=$base
  skip=
  if [ "$code" = . ]; then
    skip=$before
    if ! printf '%s\n' "$base_spec" | grep -q "$approved_status"; then
      # Setup work ends with the commit that approves SPEC.md.
      start=
      setup_commits=$(git rev-list --reverse "$base..HEAD") || history_failure "the setup commits"
      for c in $setup_commits; do
        setup_spec=$(document_at "$c" SPEC.md) || history_failure "the project spec at $c"
        printf '%s\n' "$setup_spec" | grep -q "$approved_status" || continue
        start=$c
        break
      done
      [ -n "$start" ] || history_failure "the project approval boundary"
    fi
  fi
  examined=$(git -C "$code" rev-list "$start..HEAD" ${skip:+"^$skip"} --) || history_failure "the candidate commits"
  workflow_start=$before
  [ "$code" != . ] || workflow_start=$start
  loaded=$(loaded_changes "$workflow_start" "$workflow_head") || history_failure "loaded instructions"
  [ -z "$loaded" ] || printf '%s\n' "$loaded"
  # Collect the commits that each task record names. An open task names the
  # start of work in progress.
  named=
  roots=
  stubs=
  recovered_tasks=
  progress=$recording
  delivered=
  judged=
  integrations=
  older_tasks=0
  # reaches FIRST LAST: LAST holds FIRST in the history of the code repo.
  brief() { git -C "$code" rev-parse --short "$1"; }
  reaches() { git -C "$code" merge-base --is-ancestor "$1" "$2"; }
  resolve() {
    [ "${#1}" -ge 7 ] || return 1
    case $1 in *[!0-9a-f]*) return 1 ;; esac
    # Disambiguate object IDs without Git interpreting tags or revision syntax.
    oid=$(git -C "$code" rev-parse --disambiguate="$1") || return 1
    case $oid in *[!0-9a-f]* | '') return 1 ;; esac
    [ "$(git -C "$code" cat-file -t "$oid")" = commit ] || return 1
    printf '%s\n' "$oid"
  }
  # The "Test paths" patterns, relative to the code repo.
  paths=$(listed_test_paths) || paths=
  if [ "$protected" = yes ] && [ "$code" != . ] && [ -n "${ANCHOR_TEAM_TEST_PATHS-}" ]; then
    paths=$ANCHOR_TEAM_TEST_PATHS
  fi
  if ! test_globs=$(printf '%s\n' "$paths" | awk -v top="/${repo_top-}/" '
    {
      if (top != "//" && index($0, top) == 1) $0 = substr($0, length(top) + 1)
      if (top != "//" && ($0 ~ /^\// || $0 ~ /(^|\/)\.\.?($|\/)/)) exit 1
      print
    }'); then
    refuse "test path mapping: cannot resolve companion tests" \
      "A stale path hides test changes." "Check the registered team root and test paths." \
      "Run $again"
    exit 1
  fi
  # A change takes effect after its approved code boundary. Keep those
  # boundaries with the patterns so later edits cannot relabel earlier work.
  path_versions() {
    python3 -I - "$code" "$start" "$workflow_head" "$base" "$@" <<'PY'
import json, os, re, subprocess, sys
repo, start, head, base, *historical = sys.argv[1:]
def git(*args, root="."):
    return subprocess.check_output(["git", "-C", root, *args], text=True, stderr=subprocess.DEVNULL).strip()
def require(ok):
    if not ok:
        raise ValueError
def read(rev, name):
    require(git("ls-tree", rev, "--", name).startswith("100644 blob "))
    return git("show", rev + ":" + name)
def declared(rev):
    lines = re.findall(r"(?m)^- Test paths:(.*)$", read(rev,"CLAUDE.md"))
    require(len(lines) == 1)
    paths = [p.strip() for p in lines[0].replace("\x60","").split(",")]
    require(all(paths) and len(set(paths)) == len(paths))
    rules = json.loads(read(rev,".claude/settings.json"))["permissions"]
    for p in paths:
        require(any(isinstance(rules.get(key), list) and "Edit("+p+")" in rules[key]
                    for key in ("ask","deny")))
    return paths
def matches(raw, approved):
    return len(raw)==len(approved) and all(
        current == wanted or (repo != "." and current.startswith("//") and current.endswith("/"+wanted))
        for current,wanted in zip(raw,approved))
def ancestor(first, last, root="."):
    git("merge-base","--is-ancestor",first,last,root=root)
try:
    if historical:
        # Once the default branch contains the change, read the trusted
        # parent itself. Its paths can differ from today's default tip.
        change, = historical
        require(repo == "." and start == base)
        ancestor(change, base)
        commit, parent = git("rev-list", "--parents", "-n", "1", change, "--").split()
        require(commit == change)
        paths = declared(parent)
        require(all(p.isprintable() and "," not in p for p in paths))
        print(",".join(paths))
        sys.exit(0)
    raw = os.environ.get("ANCHOR_PATH_HISTORY","")
    if not raw:
        decision = os.environ.get("ANCHOR_TEST_APPROVAL","")
        if decision:
            data = json.loads(decision)
            require(data["roots"] == [os.getcwd(), os.path.realpath(repo)])
            raw = json.dumps(data["versions"])
    versions = json.loads(raw or "[]") if raw.startswith("[") or not raw else [
        dict(workflow=r, code=r, paths=p.split(",")) for r,p in (row.split(" ",1) for row in raw.splitlines())]
    if repo == ".":
        initial = dict(workflow=start, code=start, paths=declared(start))
        if versions and versions[0]["workflow"] == start:
            require(versions[0] == initial)
        else:
            versions.insert(0,initial)
    require(versions)
    first = versions[0]["workflow"]
    prior = None
    for item in versions:
        rev, code, paths = item["workflow"], item["code"], item["paths"]
        require(all(re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", h) for h in (rev,code)))
        require(isinstance(paths, list) and paths and all(
            isinstance(p, str) and p and p.isprintable() and "," not in p for p in paths))
        require(matches(declared(rev),paths))
        if repo == ".":
            require(code == rev)
        if prior:
            require(rev != prior["workflow"])
            ancestor(prior["workflow"],rev)
            ancestor(prior["code"],code,repo)
        prior = item
    if repo != "." or len(versions)>1:
        ancestor(versions[-1]["workflow"],head)
        ancestor(versions[-1]["code"],"HEAD",repo)
    # The base can move past a feature commit. Accept the same mapping only
    # where the shared history already declares it.
    applicable = list(reversed(versions))
    if repo == "." and start == base:
        for row in git("rev-list", "--boundary", start+".."+head, "--").splitlines():
            if row.startswith("-") and row[1:] != start:
                fork = row[1:]
                if declared(fork) == initial["paths"]:
                    applicable.append(dict(workflow=fork, code=fork, paths=initial["paths"]))
    changes = git("log", "--full-history", "--format=%H", first+".."+head, "--",
                  "CLAUDE.md", ".claude/settings.json")
    for rev in set(changes.splitlines()+[head]):
        current = next((item for item in applicable
                        if git("merge-base",item["workflow"],rev)==item["workflow"]), None)
        if current is None:
            # An unchanged feature tip can itself be behind the base.
            require(repo == "." and start == base and rev == head)
            ancestor(head, base)
            declared(head)
        else:
            require(matches(declared(rev), current["paths"]))
    for item in applicable:
        print(item["code"], ",".join(item["paths"]))
except Exception:
    sys.exit(1)
PY
  }
  if [ "$code" = . ] || [ "$independent" = yes ] || [ -n "${ANCHOR_PATH_HISTORY-}${ANCHOR_TEST_APPROVAL-}" ]; then
    if ! versions=$(path_versions); then
      refuse "test path approval: missing or inconsistent test protections" \
        "A candidate cannot decide which changes count as tests." \
        "Restore the approved paths and matching permission rules or confirm the changed mapping." \
        "Run /anchor setup to recover the test path approval, then retry the checks."
      exit 1
    fi
  else
    versions=
  fi
  # Keep refusals on the checker output even when a caller captures
  # the list of non-test files or test corrections in a subshell.
  exec 3>&1
  path_history_failure() {
    refuse "test path approval: $1 for $2" \
      "A later mapping cannot classify an earlier change." \
      "Restore complete history and the test paths approved before this change." \
      "Run /anchor setup to recover the approval, then repeat the checks." >&3
    exit 1
  }
  is_test_path() {
    patterns=$test_globs
    if [ -n "$versions" ]; then
      patterns=
      while read -r boundary entry_patterns; do
        [ "$boundary" != "$2" ] || continue
        if reaches "$boundary" "$2"; then
          patterns=$entry_patterns
          break
        else
          [ "$?" -eq 1 ] || path_history_failure "cannot read ancestry" "$2"
        fi
      done <<EOF
$versions
EOF
      if [ -z "$patterns" ]; then
        if [ "$code" != . ] || ! patterns=$(path_versions "$2"); then
          path_history_failure "no earlier approval" "$2"
        fi
      fi
    fi
    # Git's ignore rules decide, not personal settings.
    rules=$inputs/rules
    if { [ -d "$rules" ] || git init -q --bare --template= "$rules"; } &&
      printf '%s\n' "$patterns" | tr ',' '\n' > "$rules/paths"; then
      git --git-dir="$rules" --work-tree="$rules/refs" -c core.ignoreCase=false \
        -c core.excludesFile="$rules/paths" check-ignore -q --no-index -- "./$1" && return 0
      [ "$?" -ne 1 ] || return 1
    fi
    path_history_failure "cannot read the paths" "$2"
  }
  # Check the workflow approval before treating a stub as open or complete.
  approved_stub() {
    [ "$(resolve "$stub")" = "$stub" ] || return 1
    test_ref=$test_commit
    if [ "$code" = . ]; then test_ref=${red%% *}; fi
    stub_test=$(resolve "$test_ref") || return 1
    [ "$stub" != "$stub_test" ] &&
      reaches "$stub" "$stub_test" &&
      reaches "$stub_test" HEAD || return 1
    stub_paths=$(python3 -I - "$code" "${red%% *}" "$number $id" "$stub" "$independent" <<'PY'
import json, os, subprocess, sys
repo, red, key, revision, protected = sys.argv[1:]
def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args]).decode()
try:
    message = git(".", "show", "-s", "--format=%B", red).splitlines()
    if message.count("Approval: user") != 1 or sum(line.startswith("Red ") for line in message) != 1:
        sys.exit(1)
    parents = git(repo, "rev-list", "--parents", "-n", "1", revision, "--").split()
    if len(parents) != 2 or parents[0] != revision:
        sys.exit(1)
    paths = git(repo, "diff", "--name-only", "--no-renames", "-z",
                parents[1], revision, "--").split("\0")[:-1]
    if not paths or not all(p.isprintable() for p in paths):
        sys.exit(1)
    for path in paths:
        if not git(repo, "--literal-pathspecs", "ls-tree", revision, "--", path).startswith("100644 blob "):
            sys.exit(1)
    raw = os.environ.get("ANCHOR_CHECK_PLAN")
    if protected == "yes" or raw:
        approval = json.loads(raw or "{}")[key]["stub"]
        if (approval["task"] != key or approval["revision"] != revision
                or not isinstance(approval["paths"], list) or sorted(approval["paths"]) != sorted(paths)):
            sys.exit(1)
    print(*paths, sep="\n")
except Exception:
    sys.exit(1)
PY
    ) || return 1
    while IFS= read -r stub_path; do
      if is_test_path "$stub_path" "$stub"; then return 1; fi
    done <<EOF
$stub_paths
EOF
    echo "REVIEW stub $stub: inspect the code repository with git show --no-ext-diff --no-textconv $stub"
  }
  # Print each changed criterion as AC1:open or AC1:none. Compare its text and
  # examples without white space. A row of SCOPES holds the task, its state, its
  # criteria and the revision of its approved scope.
  changed_criteria() {
    python3 -I - "$workflow_head" "$1" "$2" <<'PY'
import re, subprocess, sys
head, path, scopes = sys.argv[1:]
def criteria(rev):
    if not subprocess.check_output(["git", "ls-tree", rev, "--", path]):
        return {}
    text = subprocess.check_output(["git", "show", rev + ":" + path]).decode()
    return {block.split(":")[0][2:]: block.split()
            for block in re.findall(r"(?ms)^- AC\d+:.*?(?=^- AC\d+:|^#|^[ \t]*\n(?=\S)|\Z)", text)}
now, seen, states = criteria(head), {}, {}
for task, state, listed, rev in map(str.split, scopes.strip().splitlines()):
    if state != "open" and rev not in seen:
        seen[rev] = criteria(rev)
    for item in set(listed.split(",")) & set(now):
        result = "open" if state == "open" else "met" if seen[rev].get(item) == now[item] else "old"
        states.setdefault(item, set()).add(result)
for item, found in sorted(states.items(), key=lambda pair: int(pair[0][2:])):
    if "old" in found and "met" not in found:
        print(item + (":open" if "open" in found else ":none"))
PY
  }
  # in_force REVISION: the approved scope behind the finished task.
  in_force() { scopes="$scopes
$id done $criteria $1"; }
  # A companion records approval and implementation in different histories.
  # Compare each revision only within its own repository.
  prior_scope() {
    scope_tip=$(resolve "$1") || return 1
    scope_holder=$2
    [ "$code" != . ] || scope_holder=$scope_tip
    scope_spec=$dir/spec.md
    scope_prior=$(git rev-parse --verify "$scope_holder^") || return 1
    if [ -n "$before" ] && git merge-base --is-ancestor "$before" "$scope_prior" &&
      document_at "$before" "$scope_spec" | grep -q "$approved_status" &&
      git diff --quiet "$before" "$scope_prior" -- "$scope_spec"; then
      scope_at=$before
    elif merged_approval "$scope_spec" "$scope_prior"; then
      scope_at=$fork
    else
      scope_at=$(git log -1 --format=%H --grep='^Approval: user$' "$scope_prior" -- "$scope_spec") || return 1
      [ -n "$scope_at" ] && git diff --quiet "$scope_at" "$scope_prior" -- "$scope_spec" || return 1
    fi
    if [ "$code" != . ]; then scope_at=$(host_scope) || return 1; fi
    in_force "$scope_at"
  }
  # Check only the evidence that can cover a candidate commit. A squash replaces
  # the commits that a record names.
  delivered_task() {
    if [ "$code" = . ]; then
      printf '%s\n' "$delivered_tasks" | grep -Fxq "$id" || return 1
      # The branch from before a squash still holds the original records.
      for h in $(printf '%s\n' "$mine" | awk '$2 ~ /^(Green|Proof|Recovered)$/ { print $1 }'); do
        git merge-base --is-ancestor "$h" "$merged_at" || git merge-base --is-ancestor "$merged_at" "$h" || return 1
      done
      in_force "$merged_at"
      return 0
    fi
    [ -n "$terminal" ] || return 1
    claims="$test_commit $(field "$line" Implementation) $(field "$line" Later) $(field "$line" Commits | tr ',' ' ')"
    # A verification names no commit. Only its recorded pair shows that it ended.
    merged=yes
    case $line in
      "Proof $number $id: verification-only "*)
        claims=$(field "$line" Revision)
        if [ -z "$(field "$line" Completion)" ] || [ "$(resolve "$claims")" = "$base" ]; then merged=no; fi ;;
      "Proof $number $id: refactoring "*) claims="$claims $(field "$line" After)" ;;
    esac
    found=no
    if [ "${line%% *}" = Delivered ]; then claims='' found=yes; fi
    for claim in $claims; do
      case $claim in *[!0-9a-f]*) continue ;; esac
      found=yes
      if full=$(resolve "$claim") && reaches "$full" HEAD; then
        [ "$merged" = yes ] && reaches "$full" "$base" || return 1
      fi
    done
    [ "$found" = yes ] || return 1
    at=${terminal%% *}
    [ "${line%% *}" = Proof ] || at=$at^
    in_force "$at"
  }
  # The host can name the approval at launch. A later one leaves it in force.
  host_scope() {
    python3 -I - "$number $id" "$scope_at" "$scope_tip" "$code" "$base" "$independent" "$scope_prior" "$scope_spec" <<'PY'
import json, os, re, subprocess, sys
key, approval, tip, repo, base, protected, prior, spec = sys.argv[1:]
def ancestor(first, last, root=repo):
    result = subprocess.run(["git", "-C", root, "merge-base", "--is-ancestor", first, last])
    if result.returncode not in (0, 1):
        sys.exit(1)
    return result.returncode == 0
try:
    scope = json.loads(os.environ.get("ANCHOR_CHECK_PLAN", "{}")).get(key, {}).get("scope")
    if scope is None:
        if protected == "yes" and not ancestor(tip, base):
            sys.exit(1)
    else:
        code, named = scope["code"], scope["workflow"]
        if (scope["implementation"] != tip or code == tip
                or not all(re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", h) for h in (code, named))
                or not ancestor(code, tip)):
            sys.exit(1)
        if named != approval and (not ancestor(named, prior, ".") or subprocess.check_output(
                ["git", "log", "-1", "--format=%H", "--grep=^Approval: user$", named, "--", spec], text=True).strip() != named):
            sys.exit(1)
        approval = named
    print(approval)
except Exception:
    sys.exit(1)
PY
  }
  scope_refusal() {
    refuse "scope order: $number $id lacks approval before implementation" \
      "A later decision cannot authorize earlier behavior." \
      "Restore the prior approval and its registered code revision. Keep test preparation separate." \
      "Check the approved scope before resuming /anchor build $id."
  }
  walkthrough_valid() {
    python3 -I - "$dir" "$id" "$red_at" "$green_at" "$test_name" \
      "$(field "$red_line" Observed)" "$(field "$green_line" Observed)" <<'PY'
import re, subprocess, sys
folder, task, red, green, reference, before, after = sys.argv[1:]
def git(*args):
    return subprocess.check_output(["git", "--literal-pathspecs", *args]).decode()
def steps(rev):
    if not git("ls-tree", rev, "--", path).startswith("100644 blob "):
        raise ValueError
    body = git("cat-file", "blob", rev + ":" + path)
    header = re.split(r"(?m)^##+ ", body, 1)[0]
    if header.splitlines().count("Status: approved") != 1:
        raise ValueError
    sections = re.findall(rf"(?ms)^### {task}: [^\n]+\n(.*?)(?=^#{{1,3}} |\Z)", body)
    if len(sections) != 1:
        raise ValueError
    section = re.split(r"(?m)^(?:Proposed|Implemented) behavior(?::.*|\s*)$", sections[0], 1)[0].strip()
    if not (re.search(r"(?m)^\s*1[.)] +\S", section) or
            re.search(r"(?m)^\|[ :|\-]+\|\n\| *[^ |].*\|", section)):
        raise ValueError
    return section
try:
    if reference not in ("walkthrough plan.md " + task, "walkthrough " + folder + "/plan.md " + task):
        sys.exit(1)
    path = folder + "/plan.md"
    if not before.strip() or not after.strip():
        sys.exit(1)
    approval = git("log", "-1", "--format=%H", "--grep=^Approval: user$", red, "--", path).strip()
    if not approval:
        sys.exit(1)
    original = steps(approval).split()
    changes = git("log", "--full-history", "-m", "--format=%H", approval + ".." + green, "--", path)
    if any([steps(revision).split() != original for revision in {*changes.splitlines(), red, green}]):
        print("REVIEW " + folder[6:9] + " " + task + ": the walkthrough steps changed after their approval. Compare them.")
except Exception:
    sys.exit(1)
PY
  }
  expected_failure() {
    red_test=$(field "$red_line" Test)
    case "$red_test" in "walkthrough "?*) return 0 ;; esac
    red_commit=$test_commit
    if [ "$code" = . ]; then red_commit=${red%% *}; fi
    python3 -I - "$number $id" "$red_test" "$(field "$red_line" Command)" \
      "$(field "$red_line" Expected)" "$(field "$red_line" Observed)" "$red_commit" "$independent" "$code" "$base" <<'PY'
import json, os, re, subprocess, sys
key, test, command, expected, observed, commit, protected, repo, base = sys.argv[1:]
if not expected.strip() or not re.fullmatch(r"1 failure|(?:[2-9]|[1-9][0-9]+) failures", observed):
    sys.exit(1)
try:
    data = json.loads(os.environ.get("ANCHOR_CHECK_PLAN", "{}")).get(key, {}).get("red")
    if data is None and protected != "yes":
        sys.exit(0)
    if not re.fullmatch("[0-9a-f]{7,64}", commit):
        sys.exit(1)
    oid = subprocess.check_output(["git", "-C", repo, "rev-parse", "--disambiguate="+commit], text=True).strip()
    if data is None:
        sys.exit(subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", oid, base]).returncode != 0)
    if (data["revision"] != oid or data["test"] != test or data["command"] != command
            or data["expected"] != expected or data["failure"] != expected
            or type(data["status"]) is not int or data["status"] != 1
            or type(data["count"]) is not int or data["count"] != int(observed.split()[0])):
        sys.exit(1)
except Exception:
    sys.exit(1)
PY
  }
  red_refusal() {
    refuse "test-first evidence: $number $id has no expected failure" \
      "A passing, skipped or unrelated run cannot establish test-first work." \
      "Confirm the selected test failed for the expected reason before implementing." \
      "Retry /anchor build $id or use recovery if implementation already exists."
  }
  # A recovery can name an older test, so search all files of its later revision.
  recovered_tests_missing() {
    case $1 in "walkthrough "*) return ;; esac
    printf '%s\n' "$1" | tr ';' '\n' | while read -r name; do
      leaf=${name##*::} leaf=${leaf##*.}
      [ -n "$leaf" ] && git -C "$code" grep -qwF -e "$leaf" "$later" -- ':!specs' ':!*.md' || printf '%s' "${name:-(no name)}"
    done
  }
  recovery_valid() {
    python3 -I - "$number $id" "$earlier" "$later" "$independent" "$(field "$line" Test)" \
      "$(field "$line" Command)" "$(field "$line" Failure)" "$(field "$line" Decision)" <<'PY'
import json, os, re, sys
key, earlier, later, protected, test, command, failure, decision = sys.argv[1:]
match = re.fullmatch(r"accepted, (.+)", decision)
if (not match or not match[1].strip() or not match[1].isprintable()
        or not re.fullmatch(r"fail|1 failure|[1-9][0-9]* failures", failure)):
    sys.exit(1)
try:
    entry = json.loads(os.environ.get("ANCHOR_CHECK_PLAN", "{}")).get(key)
    if protected == "yes" or entry is not None:
        proof = entry["recovery"]
        if (entry["test"] != test or entry["command"] != command
                or not proof["expected"].strip() or proof["before"]["failure"] != proof["expected"]):
            sys.exit(1)
        for item, revision, status in ((proof["before"], earlier, 1), (proof["after"], later, 0)):
            if (item["test"] != test or item["command"] != command or item["revision"] != revision
                    or type(item["status"]) is not int or item["status"] != status
                    or type(item["count"]) is not int or item["count"] < 1):
                sys.exit(1)
        accepted = proof["decision"]
        if (accepted["accepted"] is not True or accepted["reason"] != match[1]
                or accepted["task"] != key or accepted["revision"] != later
                or (failure != "fail" and int(failure.split()[0]) != proof["before"]["count"])):
            sys.exit(1)
except Exception:
    sys.exit(1)
PY
  }
  companion_completion() {
    completion=$(field "$line" Completion)
    if [ -n "$completion" ] && [ "$completion" != "$checked" ]; then return 1; fi
    # A local record describes the original checkout. Only the private host
    # can establish the observed pair for protected delivery.
    python3 -I - "$number $id" "${terminal%% *}" "$checked" "$(field "$line" Command)" \
      "$independent" "$completion" "$code" <<'PY'
import json, os, subprocess, sys
key, holder, checked, command, protected, recorded, repo = sys.argv[1:]
try:
    selection = json.loads(os.environ.get("ANCHOR_CHECK_PLAN", "{}")).get(key)
    if selection is None and protected != "yes":
        current = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"]).decode().strip()
        sys.exit((recorded or current) != checked)
    proof = selection["verification"]
    if (proof["workflow"] != holder or proof["task"] != key or proof["command"] != command
            or proof["code"] != checked or proof["revision"] != checked
            or type(proof["status"]) is not int or proof["status"] != 0
            or type(proof["count"]) is not int or proof["count"] < 1):
        sys.exit(1)
except Exception:
    sys.exit(1)
PY
  }
  setup_proof_valid() {
    setup_holder=${terminal%% *}
    setup_tip=$(printf '%s\n' "$mine" | awk -v holder="$setup_holder" '
      $1 == holder && $2 == "SetupTip" {print $5}') || return 1
    claims=$(field "$line" Commits)
    if [ -n "$setup_tip" ]; then
      [ "$claims" = "$setup_tip" ] || return 1
    else
      if [ "$code" = . ]; then
        # A later commit can hold the corrected record of a published change.
        [ -z "$claims" ] || setup_holder=$(resolve "$claims") || return 1
        setup_tip=$setup_holder
      else
        setup_tip=$(resolve "$claims") || return 1
      fi
    fi
    python3 -I - "$dir/tasks.md" "$number $id" "$setup_holder" "$setup_tip" "$code" "$independent" \
      "$(field "$line" Check)" "$(field "$line" Before)" "$(field "$line" After)" "$(field "$line" Result)" <<'PY'
import json, os, re, subprocess, sys
path, key, holder, tip, repo, protected, command, before, after, result = sys.argv[1:]
def git(*args, root="."):
    return subprocess.check_output(["git", "-C", root, *args]).decode().strip()
try:
    if result != "pass":
        sys.exit(1)
    approval = git("log", "-1", "--format=%H", "--grep=^Approval: user$", holder+"^", "--", path)
    if not approval or not git("ls-tree", approval, "--", path).startswith("100644 blob "):
        sys.exit(1)
    task = key.split()[1]
    body = git("show", approval+":"+path)
    section = re.search(rf"(?ms)^## {task}:.*?(?=^## |\Z)", body)
    if (not section or re.findall(r"(?m)^- Tests: (.+)$", section[0]) != [command]
            or re.search(r"(?m)^- Criteria:.*AC[0-9]", section[0])):
        sys.exit(1)
    selection = json.loads(os.environ.get("ANCHOR_CHECK_PLAN", "{}")).get(key)
    if protected == "yes" or selection is not None:
        setup = selection["setup"]
        if setup["approval"] != approval or setup["command"] != command or setup["after"]["revision"] != tip:
            sys.exit(1)
        for item, observation in ((setup["before"], before), (setup["after"], after)):
            if (item["command"] != command or item["observation"] != observation
                    or type(item["count"]) is not int or item["count"] < 1
                    or type(item["status"]) is not int or item["status"] != 0):
                sys.exit(1)
        prior = setup["before"]["revision"]
        if prior == tip or not re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", prior):
            sys.exit(1)
        git("merge-base", "--is-ancestor", prior, tip, root=repo)
        if repo == ".":
            baseline = approval
        else:
            decision = setup["boundary"]
            baseline = decision["code"]
            if (decision["task"] != key or decision["workflow"] != approval
                    or decision["command"] != command
                    or not re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", baseline)):
                sys.exit(1)
        git("merge-base", "--is-ancestor", baseline, prior, root=repo)
except Exception:
    sys.exit(1)
PY
  }
  # Only the successful validation branch for a task can supply commit IDs.
  credit() {
    case $line in
      Recovered*) unread="Failure, Decision" ;;
      "Proof $number $id: setup "*) unread="Before, After" ;;
      "Proof $number $id: documentation "*) unread="Old, Correction, Verified, Diff" ;;
      "Proof $number $id: tests-only "*) unread="Behavior, Defect, Failure" ;;
      "Proof $number $id: refactoring "*) unread=Covered ;;
      "Proof $number $id: verification-only "*) unread= ;;
      *) unread="Expected, Observed" ;;
    esac
    [ -z "$unread" ] || judged="$judged $number $id: read $unread;"
    revisions=$1
    for revision in $revisions; do
      [ -n "$revision" ] || continue
      named="$named
$revision $number $id"
    done
  }
  # The evidence report can show only printable UTF-8 paths.
  git_paths() {
    python3 -I - "$code" "$@" <<'PY'
import subprocess, sys
try:
    repo, *args = sys.argv[1:]
    op, *options = args
    flags = ["--no-renames", "--name-only", "-z"]
    if op == "log":
        options = [*options[:-1], *flags, options[-1]]
    else:
        options = [*flags, *options]
    data = subprocess.check_output(["git", "-C", repo, op, *options, "--"])
    if data:
        if not data.endswith(b"\0"):
            sys.exit(1)
        names = data[:-1].decode("utf-8").split("\0")
        if any(not name or not name.isprintable() for name in names):
            sys.exit(1)
        sys.stdout.buffer.write("\n".join(dict.fromkeys(names)).encode("utf-8"))
except (OSError, UnicodeError, subprocess.CalledProcessError):
    sys.exit(1)
PY
  }
  display_paths() {
    printf '%s\n' "$1" | python3 -I -c '
import json, sys
def display(name):
    if any(c.isspace() or c in ",\"\\" for c in name):
        return json.dumps(name, ensure_ascii=False)
    return name
print(sys.argv[1].join(display(line.rstrip("\n")) for line in sys.stdin))
' "$2"
  }
  commit_paths() {
    git_paths diff-tree --no-commit-id -r -m --root "$1"
  }
  outside_tests() {
    changes=$(commit_paths "$1") || return 1
    while IFS= read -r file; do
      [ -n "$file" ] && is_test_path "$file" "$1" || printf ' %s' "$file"
    done <<EOF
$changes
EOF
  }
  # Inspect only files touched by the test and its corrections. Always
  # look up their contents at the last verified test revision.
  missing_tests() {
    python3 -I - "$code" "$@" <<'PY'
import re, subprocess, sys
repo, names, *commits = sys.argv[1:]
def git(*args):
    return subprocess.check_output(["git", "-C", repo, "--literal-pathspecs", *args])
try:
    selectors = [name.strip() for name in names.split(";")]
    if any(not name or any(not part.strip() for part in re.split(r"::|\.", name))
           or name.endswith(":") for name in selectors):
        print("<invalid selector>")
        sys.exit(0)
    paths = set()
    for commit in commits:
        data = git("diff-tree", "--no-commit-id", "--name-only", "-z", "--no-renames", "-r", "-m", "--root", commit, "--")
        paths.update(data.split(b"\0")[:-1])
    remaining = dict.fromkeys(selectors)
    for path in sorted(paths):
        entry = git("ls-tree", "-z", commits[-1], "--", path)
        if not entry.startswith((b"100644 blob ", b"100755 blob ")):
            continue
        content = git("cat-file", "blob", entry.split()[2]).decode(errors="replace")
        for name in list(remaining):
            leaf = re.split(r"::|\.", name)[-1]
            if re.search(r"(?<!\w)" + re.escape(leaf) + r"(?!\w)", content):
                del remaining[name]
    if remaining:
        print(*remaining)
except Exception:
    sys.exit(1)
PY
  }
  tests_only_result() {
    python3 -I - "$number $id" "$checked" "$(field "$line" Test)" "$(field "$line" Command)" \
      "$(field "$line" Failure)" "$independent" "$code" "$base" <<'PY'
import json, os, subprocess, sys
key, rev, test, command, failure, protected, repo, base = sys.argv[1:]
try:
    selection = json.loads(os.environ.get("ANCHOR_CHECK_PLAN", "{}")).get(key)
    if selection is None:
        sys.exit(protected == "yes" and subprocess.run(
            ["git","-C",repo,"merge-base","--is-ancestor",rev,base]).returncode != 0)
    if selection["test"] != test or selection["command"] != command:
        sys.exit(1)
    for name, status in (("primary", 0), ("defect", 1)):
        item = selection[name]
        if (item["test"] != test or item["command"] != command or item["revision"] != rev
                or type(item["status"]) is not int or item["status"] != status
                or type(item["count"]) is not int or item["count"] < 1):
            sys.exit(1)
    if (not item["expected"].strip() or item["failure"] != item["expected"]
            or (failure != "fail" and int(failure.split()[0]) != item["count"])):
        sys.exit(1)
except Exception:
    sys.exit(1)
PY
  }
  # Corrections have to be test changes between the test and the result.
  test_fixes() {
    previous=$1
    for fix in $fixes; do
      full=$(resolve "$fix") || return 1
      [ "$previous" != "$full" ] && [ "$full" != "$2" ] &&
        reaches "$previous" "$full" &&
        reaches "$full" "$2" || return 1
      outside=$(outside_tests "$full") && [ -z "$outside" ] || return 1
      printf '%s ' "$full"
      previous=$full
    done
  }
  # Keep one terminal record. A later quote of the same standalone record
  # cannot transfer its ownership from the commit that first recorded it.
  record() {
    printf '%s\n' "$mine" | awk -v want="$1" -v standalone="$code" '
      $2 ~ want {
        line = $0; sub(/^[^ ]+ /, "", line)
        if (!selected) { chosen = line; selected = 1; result = $0 }
        else if (standalone == "." && line == chosen) result = $0
      }
      END { if (selected) print result }'
  }
  while IFS= read -r dir; do
    [ -n "$dir" ] || continue
    number=${dir#specs/}
    number=${number%%-*}
    why="Each record must identify exactly one approved task."
    next="Correct the feature or task number and run $again"
    if [ "$(printf '%s\n' specs/"$number"-*/ | wc -l)" -ne 1 ]; then
      refuse "task identity: duplicate feature $number" "$why" "Give each feature a unique number." "$next"
      continue
    fi
    tasks=$(awk "$task_states" "$inputs/$dir/tasks.md") || history_failure "$dir/tasks.md"
    defined=$(defined_criteria "$inputs/$dir/spec.md") || history_failure "$dir/spec.md"
    duplicate=$(printf '%s\n' "$tasks" | awk 'NF && seen[$1]++ { print $1; exit }')
    if [ -n "$duplicate" ]; then
      refuse "task identity: duplicate task $number $duplicate" "$why" "Give each task a unique number." "$next"
      continue
    fi
    if ! records=$(feature_records "$dir" "$number"); then
      refuse "workflow evidence: cannot read the records for $dir" \
        "Incomplete history, ambiguous fields or inconsistent batch data cannot establish coverage." \
        "Restore access and check record boundaries, field names, revisions and passing checks." \
        "Run $again"
      continue
    fi
    integrations="$integrations
$(printf '%s\n' "$records" | awk -v n="$number" '$2 == "Integration" {print n, substr($0, index($0,$3))}')"
    old_tasks=
    if [ -n "$before" ]; then
      old_text=$(document_at "$before" "$dir/tasks.md") || history_failure "the earlier tasks of $dir"
      old_tasks=$(printf '%s\n' "$old_text" | awk "$task_states" | awk '$2 == "done" { print $1 }')
    fi
    delivered_tasks=
    if [ "$code" = . ]; then
      merged_at=$(git merge-base "$base" HEAD) || merged_at=$base
      merged_text=$(document_at "$merged_at" "$dir/tasks.md") || history_failure "the merged tasks of $dir"
      delivered_tasks=$(printf '%s\n' "$merged_text" | awk "$task_states" | awk '$2 == "done" { print $1 }')
    fi
    scopes=
    while read -r id state criteria test_commit fixes; do
      [ -n "$id" ] || continue
      if [ "$state" != "done" ]; then
        scopes="$scopes
$id open $criteria -"
      fi
      # Historical tasks need no proof and confer no rights on new work.
      if printf '%s\n' "$old_tasks" | grep -Fxq "$id"; then
        older_tasks=$((older_tasks + 1))
        [ "$state" != "done" ] || scopes="$scopes
$id done $criteria $before"
        continue
      fi
      mine=$(printf '%s\n' "$records" | awk -v feature="$number" -v task="$id:" '$3 == feature && $4 == task')
      terminal=$(record '^(Green|Proof|Recovered)$')
      [ -n "$terminal" ] || terminal=$(record '^Delivered$')
      line=${terminal#* }
      if [ "$state" = "done" ] && delivered_task; then
        delivered="$delivered $number $id,"
        continue
      fi
      red=$(record '^Red$')
      red_line=${red#* }
      stub=$(field "$red_line" Stub)
      [ "$test_commit" != none ] || test_commit=
      if [ -n "$stub" ] && ! approved_stub; then
        refuse "stub approval: $number $id has no matching isolated stub" \
          "An earlier commit alone cannot prove an approved declaration." \
          "Check the exact revision, changed files, test ancestry and recorded user approval." \
          "Restore the approved selection and retry /anchor build $id. Use recovery for prior implementation."
        continue
      fi
      if [ "$state" != "done" ]; then
        if [ -n "$red" ] && ! expected_failure; then red_refusal; continue; fi
        [ "$code" = . ] || red=
        for h in $test_commit ${red%% *}; do
          if full=$(resolve "$h"); then roots="$roots $full"; fi
        done
        if [ -n "$stub" ] && full=$(resolve "$stub"); then
          stubs="$stubs
$full"
        fi
        continue
      fi
      # A setup proof cannot borrow the tip of a different progress record.
      # An exact replay from the same source names the same change.
      if ! printf '%s\n' "$mine" | awk '
        $2 == "SetupTip" { batch[$1] = $5 }
        # A record without a passing result cannot compete with its correction.
        $2 == "Proof" && $5 == "setup" && (!(/ Before: / && / After: / && / Result: pass( |$)/) || !($1 in batch) && direct++) { next }
        $2 == "Proof" && $5 == "setup" {
          key = (($1 in batch) ? "batch " batch[$1] : "direct") substr($0, length($1)+1)
          identities[key] = 1
          setup = 1
          next
        }
        $2 ~ /^(Green|Proof|Recovered|Delivered)$/ { other = 1 }
        END { for (key in identities) count++; exit setup && (other || count != 1) }'; then
        refuse "setup record: $number $id has competing evidence" \
          "The verified setup and the credited change must come from one record." \
          "Reconcile the original setup proof and remove conflicting claims." "$next"
        continue
      fi
      # An exception can record its proof together with the approval.
      [ "${line%% *}" != Proof ] || scopes="$scopes
$id done $criteria ${terminal%% *}"
      # A recovered verification is proof made after a process violation. It
      # passes only when it is complete, and it is never test-first evidence.
      if [ "${line%% *}" = Recovered ]; then
        missing=
        for key in Test Command Earlier Failure Later Result Decision; do
          [ -n "$(field "$line" "$key")" ] || missing="$missing $key"
        done
        earlier=$(resolve "$(field "$line" Earlier)")
        later=$(resolve "$(field "$line" Later)")
        why='A recorded exception alone does not satisfy the test-first requirement. The record must show that the test fails without the implementation.'
        next="Corrective work stays possible. Complete the record and run $again Then ask for an independent review with /anchor review."
        if [ -n "$missing" ] || [ "$(field "$line" Result)" != pass ]; then
          refuse "recovered verification: $number $id is incomplete:${missing:- Result}" "$why" \
            "Record the failing result on the earlier revision, the passing result on the later revision, the command and the developer's decision with a reason." "$next"
        elif [ "$criteria" = none ]; then
          refuse "recovered verification: $number $id has no criterion" "$why" \
            "Link the task to its approved criterion." "$next"
        elif [ -n "$later" ] && ! reaches "$later" HEAD; then
          refuse "recovered verification: $number $id names a revision outside HEAD" "$why" \
            "Record the tested implementation of this branch." "$next"
        elif [ -z "$earlier" ] || [ -z "$later" ] || [ "$earlier" = "$later" ] ||
          ! reaches "$earlier" "$later"; then
          refuse "recovered verification: $number $id has an earlier revision that is not a strict ancestor of the later revision" "$why" \
            "Show the failure on a revision before the implementation, in a disposable checkout." "$next"
        elif ! recovery_valid; then
          refuse "recovered verification: $number $id lacks matching failure or acceptance" "$why" \
            "Confirm the expected failure, the later pass and the developer's acceptance with a reason." "$next"
        else
          if ! prior_scope "$later" "${terminal%% *}"; then scope_refusal; continue; fi
          echo "NOTICE $number $id: recovered verification, not test-first: independent review required"
          recovered_tasks="$recovered_tasks $number:$id"
          absent=$(recovered_tests_missing "$(field "$line" Test)")
          if [ -n "$absent" ]; then
            refuse "recovered verification: $number $id names the test $absent, which is in no file of its later revision" "$why" \
              "Record the name of the test that ran." "$next"
            continue
          fi
          # A separate test commit and an approved stub belong to the recovered task too.
          if [ -n "$test_commit" ] && tested=$(resolve "$test_commit") && reaches "$tested" "$later" &&
            [ -z "$(outside_tests "$tested")" ] && listed=$(test_fixes "$tested" "$later"); then
            later="$later $tested $listed"
          fi
          if [ -n "$stub" ] && reaches "$stub" "${later%% *}"; then later="$later $stub"; fi
          credit "$later"
        fi
        continue
      fi
      # An exception replaces the pair only with every field of its kind.
      if [ "${line%% *}" = Proof ]; then
        kind=$(printf '%s\n' "$line" | sed 's/^Proof [0-9]* T[0-9]*:[[:space:]]*//; s/[[:space:]]*|.*$//')
        what="exception proof: $number $id"
        why='An exception replaces test-first evidence only with the proof for its kind.'
        next="Correct the record, then run $again"
        case $kind in
          setup) keys='Check Before After' ;;
          documentation) keys='Location Old Correction Verified Diff Checks' ;;
          tests-only) keys='Behavior Test Command Revision Unchanged Defect Failure' ;;
          verification-only) keys='Command Revision Result' ;;
          refactoring) keys='Tests Command Before After Result Covered' ;;
          *)
            refuse "$what has an unknown kind: ${kind:-none}" "$why" \
              "Use one of these kinds: setup, documentation, tests-only, verification-only, refactoring." "$next"
            continue ;;
        esac
        missing=
        for key in $keys; do
          [ -n "$(field "$line" "$key")" ] || missing="$missing $key"
        done
        if [ -n "$missing" ]; then
          refuse "$what $kind is missing:$missing" "$why" "Write every field of the $kind proof." "$next"
          continue
        fi
        problem=
        allowed=
        case $kind in
          setup)
            if [ "$criteria" != none ]; then
              problem="names criteria. A setup task has none."
            elif ! setup_proof_valid; then
              problem="requires the approved command and a successful final demonstration"
            fi ;;
          documentation)
            case $(field "$line" Checks) in
              pass | "none available") ;;
              *) problem="needs passing documentation checks or none available" ;;
            esac ;;
          verification-only)
            checked=$(resolve "$(field "$line" Revision)")
            if [ -z "$checked" ] || ! reaches "$checked" HEAD; then
              problem="names a revision outside the code history"
            elif [ "$(field "$line" Result)" != pass ]; then
              problem="requires a passing run"
            elif [ "$code" = . ] && ! git merge-base --is-ancestor "$checked" "${terminal%% *}^"; then
              problem="claims a run after the proof"
            elif [ "$code" != . ]; then
              companion_completion || problem="requires the team revision verified at completion"
            else
              history_rows=$(git rev-list --parents "$checked..${terminal%% *}^" --) ||
                history_failure "the verification history"
              while read -r changed_commit parents; do
                [ -n "$changed_commit" ] || continue
                [ -n "$parents" ] || history_failure "the verification parents"
                for parent in $parents; do
                  delta=$(git_paths diff "$parent" "$changed_commit") ||
                    history_failure "the verified inputs"
                  while IFS= read -r file; do
                    [ -z "$file" ] || record_path "$file" "$changed_commit" ||
                      problem="has changed code since the recorded run"
                  done <<EOF
$delta
EOF
                done
              done <<EOF
$history_rows
EOF
            fi ;;
          tests-only)
            if [ -z "$test_commit" ] || ! tested=$(resolve "$test_commit") ||
              ! reaches "$tested" HEAD; then
              problem="names a test commit that is absent from the code repo"
            else
              outside=$(outside_tests "$tested") || history_failure "the test changes at $tested"
              [ -z "$outside" ] || problem="has a test commit that changes a file outside the test paths:$outside"
              if [ "$(field "$line" Unchanged)" != pass ] ||
                ! printf '%s\n' "$(field "$line" Failure)" | grep -Eq '^(fail|[1-9][0-9]* failures?)$'; then
                problem="requires a pass on unchanged code and the expected failure on the broken copy"
              fi
              # A tests-only task can end at the last correction.
              listed=$(test_fixes "$tested" HEAD) || problem="has an invalid test correction"
              allowed="$tested $listed"
              checked=$(resolve "$(field "$line" Revision)")
              effective=$tested
              for correction in $listed; do effective=$correction; done
              if [ -z "$problem" ]; then
                # shellcheck disable=SC2086 # validated full Git object IDs
                absent=$(missing_tests "$(field "$line" Test)" "$tested" $listed) ||
                  history_failure "the tests-only reference paths"
                if [ "$checked" != "$effective" ] || [ -n "$absent" ] || ! tests_only_result; then
                  problem="requires both results for every named test at the final correction"
                fi
              fi
            fi ;;
          refactoring)
            early=$(resolve "$(field "$line" Before)")
            late=$(resolve "$(field "$line" After)")
            if [ -z "$early" ] || [ -z "$late" ] || [ "$early" = "$late" ] ||
              ! reaches "$early" "$late"; then
              problem="has a Before revision that is not a strict ancestor of its After revision"
            elif ! reaches "$late" HEAD ||
              [ "$(field "$line" Result)" != pass ]; then
              problem="requires passing regression results for both revisions in this history"
            fi ;;
        esac
        # Check the commits that the task claims.
        if [ "$kind" = setup ]; then
          here=$setup_tip
        else
          here=$(field "$line" Commits | tr ',' ' ')
          [ "$code" != . ] || here="$here ${terminal%% *}"
        fi
        validated=$allowed
        for h in $here; do
          [ -z "$problem" ] || break
          if ! full=$(resolve "$h") || ! reaches "$full" HEAD; then
            problem="names a commit that is absent from the code repo: $h"
            break
          fi
          case " $allowed " in *" $full "*) continue ;; esac
          short=$(brief "$full") || history_failure "commit $full"
          files=$(commit_paths "$full") ||
            history_failure "the changes at $short"
          if [ "$kind" = refactoring ]; then
            if [ "$code" = . ] && [ "$full" = "${terminal%% *}" ]; then
              while IFS= read -r file; do
                [ -z "$file" ] || record_path "$file" "$full" || problem="changes code after verification"
              done <<EOF
$files
EOF
              continue
            fi
            if [ "$early" = "$full" ] || ! reaches "$early" "$full" ||
              ! reaches "$full" "$late"; then
              problem="claims a change outside its verified revisions"
            fi
          fi
          case $kind in setup | documentation | refactoring) validated="$validated $full" ;; esac
          while IFS= read -r file; do
            [ -n "$file" ] || continue
            case $kind in
              documentation | refactoring)
                if is_test_path "$file" "$full"; then problem="has a commit that changes a test path: $short $file"; fi
                if [ "$kind" = documentation ] && instruction_path "$file"; then
                  # The reviewer decides whether the change alters how Claude acts.
                  printf '%s\n' "REVIEW $number $id: documentation commit $short changes an instruction file: $file"
                fi ;;
              tests-only | verification-only)
                record_path "$file" "$full" || problem="claims a code commit: $short" ;;
            esac
          done <<EOF
$files
EOF
        done
        if [ -n "$problem" ]; then
          refuse "$what $kind $problem" "$why" \
            "Correct the record, or use the kind that fits the change." "$next"
        else
          credit "$validated"
        fi
        continue
      fi
      green=$terminal
      what="test-first evidence: $number $id"
      why='Commit order alone does not show that the test failed before the implementation.'
      next="Planning and test creation stay possible. Correct the record, then run $again If nobody saw the failing result, use the recovery path of /anchor build."
      if [ -z "$red$green" ]; then
        refuse "$what is done but has no record" "$why" \
          "Record the failing result and the passing result of the task's test, or the proof for the kind of the task." "$next"
        continue
      elif [ -z "$red" ]; then
        refuse "$what has a Green record without a Red record" "$why" \
          "Record the expected failure before the implementation. A passing result alone is not test-first evidence." "$next"
        continue
      elif [ -z "$green" ]; then
        refuse "$what has a Red record without a Green record" "$why" \
          "Record the passing result of the same test for this task." "$next"
        continue
      fi
      red_at=${red%% *} green_at=${green%% *} green_line=$line
      missing=
      for key in Criterion Test Command Revision Expected Observed; do
        [ -n "$(field "$red_line" "$key")" ] || missing="$missing Red:$key"
      done
      for key in Test Command Result; do
        [ -n "$(field "$green_line" "$key")" ] || missing="$missing Green:$key"
      done
      if [ "$code" != . ] && [ -z "$(field "$green_line" Implementation)" ]; then
        missing="$missing Green:Implementation"
      fi
      test_name=$(field "$red_line" Test)
      if [ -n "$missing" ]; then
        refuse "$what has a record with a missing field:$missing" "$why" \
          "Write every field of the record." "$next"
        continue
      elif [ "$test_name" != "$(field "$green_line" Test)" ]; then
        refuse "$what names different tests in its Red and Green records" \
          "The test that failed must be the test that passes." \
          "Record the passing result of the test that the Red record names." "$next"
        continue
      elif [ "$(field "$green_line" Result)" != pass ]; then
        refuse "$what has a Green record without a passing result" "$why" \
          "Record the passing result of the test." "$next"
        continue
      fi
      expected_command=$(field "$red_line" Command)
      passed_command=$(field "$green_line" Command)
      implementation=$green_at
      [ "$code" = . ] || implementation=$(field "$green_line" Implementation)
      require_plan=no
      if [ "$independent" = yes ] && full=$(resolve "$implementation") &&
        ! reaches "$full" "$base"; then
        require_plan=yes
        implementation=$full
      fi
      if [ "$require_plan" = yes ] || [ "$expected_command" != "$passed_command" ] || [ -n "${ANCHOR_CHECK_PLAN-}" ]; then
        checked=$(printf '%s\n' "$mine" | awk -v rev="$implementation" '$2 == "Checked" && $5 == rev {print $5}')
        if ! python3 -I - "$number $id" "$test_name" "$expected_command" "$passed_command" "$implementation" "$require_plan" "$checked" <<'PY'
import json, os, sys
key, test, expected, passed, revision, required, checked = sys.argv[1:]
plan = json.loads(os.environ.get("ANCHOR_CHECK_PLAN", "{}")).get(key)
if plan is None:
    sys.exit(required == "yes" or expected != passed)
also = plan.get("also")
if (not isinstance(also, list) or any(not isinstance(c, str) or not c.strip() for c in also)
        or (plan.get("test"), plan.get("command")) != (test, expected)):
    sys.exit(1)
if not test.startswith("walkthrough "):
    primary = plan.get("primary")
    if (not isinstance(primary, dict) or primary.get("revision") != revision
            or primary.get("test") != test or primary.get("command") != passed
            or type(primary.get("count")) is not int or primary["count"] < 1
            or type(primary.get("status")) is not int or primary["status"] != 0):
        sys.exit(1)
if not checked:
    results = plan.get("results", [])
    if not isinstance(results, list) or len(results) != len(set(also)):
        sys.exit(1)
    remaining = set(also)
    for result in results:
        if (not isinstance(result, dict) or result.get("command") not in remaining
                or result.get("revision") != revision
                or type(result.get("status")) is not int or result["status"] != 0
                or type(result.get("count")) is not int or result["count"] < 1):
            sys.exit(1)
        remaining.remove(result["command"])
observed = plan.get("observed", {})
sys.exit(passed != expected and observed != dict(test=test,command=passed,revision=revision))
PY
        then
          refuse "$what has no matching passing command" \
            "Each required command needs a passing result at the implementation revision." \
            "Repeat the required test, callers and lint. Supply the verified results for this revision." "$next"
          continue
        fi
      fi
      if [ "$(field "$red_line" Batch)" != yes ] &&
        { [ "$red_at" = "$green_at" ] || ! git merge-base --is-ancestor "$red_at" "$green_at"; }; then
        refuse "$what has a Red commit that is not a strict ancestor of its Green commit" \
          "A failing result that is first recorded with the implementation is not test-first evidence." \
          "Use the recovery path: show the failure on an earlier revision and record the developer's decision." "$next"
        continue
      fi
      criterion=$(field "$red_line" Criterion)
      if ! printf '%s\n' "$defined" | awk -v ids="$criteria" -v claim="$criterion" '
        { known[$1] = 1 }
        END {
          n = split(ids, assigned, ",")
          for (i = 1; i <= n; i++) allowed[assigned[i]] = 1
          n = split(claim, claimed, /,[ \t]*/)
          for (i = 1; i <= n; i++) if (!known[claimed[i]] || !allowed[claimed[i]]) exit 1
          if (!n) exit 1
        }'; then
        refuse "$what names a criterion outside its task" \
          "An unrelated test cannot prove this task." \
          "Match the Red criterion to the approved task." "$next"
        continue
      fi
      mark=$failures
      tested=
      if [ -n "$test_commit" ]; then tested=$(resolve "$test_commit"); fi
      if [ "$code" = . ]; then
        implemented=$green_at
        [ -n "$test_commit" ] || tested=$red_at
      else
        implemented=$(resolve "$(field "$green_line" Implementation)")
      fi
      case $test_name in
        "walkthrough "?*)
          if ! walkthrough_valid; then
            refuse "$what has incomplete walkthrough evidence" \
              "A passing label alone cannot prove that the approved procedure changed behavior." \
              "Use the same approved plan steps and record both observed outcomes." "$next"
          elif [ -z "$implemented" ] || ! reaches "$implemented" HEAD; then
            refuse "$what names a walkthrough outside the candidate" "$why" \
              "Record the implementation revision for the walkthrough." "$next"
          elif prior_scope "$implemented" "$green_at"; then
            credit "$implemented"
          else
            scope_refusal
          fi
          continue ;;
      esac
      if [ -z "$tested" ]; then
        refuse "$what names a test commit that is absent from the code repo" "$why" \
          "Record the commit that holds the test under \"Test commit\" in $dir/tasks.md." "$next"
      elif [ "$code" = . ] && [ "$tested" != "$red_at" ]; then
        refuse "$what records a test commit that does not hold the Red line" \
          "In a standalone project the test commit records the failing result." \
          "Record the commit with the Red line under \"Test commit\" in $dir/tasks.md." "$next"
      elif [ -z "$implemented" ] || ! reaches "$implemented" HEAD; then
        refuse "$what names an implementation revision outside the history of HEAD" \
          "The record must describe the code that this branch delivers." \
          "Record the implementation commit of this branch." "$next"
      elif [ "$tested" = "$implemented" ] ||
        ! reaches "$tested" "$implemented"; then
        refuse "$what has a test commit that is not a strict ancestor of the implementation revision" \
          "$why" "Commit the test alone before the implementation. For existing commits use the recovery path." "$next"
      else
        if ! expected_failure; then red_refusal; continue; fi
        if ! prior_scope "$implemented" "$green_at"; then scope_refusal; continue; fi
        if ! listed=$(test_fixes "$tested" "$implemented"); then
          refuse "$what has an invalid test correction" "$why" \
            "List only approved test changes between the test and the implementation." "$next"
          continue
        fi
        outside=$(outside_tests "$tested") || history_failure "the test changes at $tested"
        if [ -n "$outside" ]; then
          refuse "$what has a combined commit: the test commit $(brief "$tested") changes a file outside the test paths:$outside" \
            "A test that is committed with other changes does not show that it failed before the implementation." \
            "For unpublished work, split the commit with the developer's approval and show the failure again. For published work, keep the history and record a recovered verification." "$next"
        fi
        # shellcheck disable=SC2086 # validated full Git object IDs
        absent=$(missing_tests "$test_name" "$tested" $listed) || history_failure "the test reference paths"
        if [ -n "$absent" ]; then
          refuse "$what names the test $(printf '%s' "$absent" | tr '\n' ' '), which is in no file of its test commit" \
            "A test reference that names no test proves nothing." \
            "Record the name of the test that the test commit holds." "$next"
        fi
        # No other commit up to the implementation changes a test path.
        intervening=$(git -C "$code" rev-list "$tested..$implemented" --) || history_failure "the test history"
        for h in $intervening; do
          case " $listed " in *" $h "*) continue ;; esac
          changed=$(commit_paths "$h") ||
            history_failure "the changes at $h"
          while IFS= read -r file; do
            [ -n "$file" ] || continue
            is_test_path "$file" "$h" || continue
            refuse "$what has an unlisted change to a test path in $(brief "$h"): $file" \
              "A test that changes after its failing result no longer proves that result." \
              "Ask the developer to approve the correction. Then list the commit under \"Test fixes\" in $dir/tasks.md with the reason." "$next"
          done <<EOF
$changed
EOF
        done
        if [ "$failures" -eq "$mark" ]; then
          credit "$tested $implemented $stub $listed"
        fi
      fi
    done <<EOF
$tasks
EOF
    changed=$(changed_criteria "$dir/spec.md" "$scopes") || history_failure "the criteria of $dir"
    for item in $changed; do
      if [ "${item#*:}" = open ] && [ "$protected" = no ]; then
        progress="$progress
  $number ${item%:*}: changed after its task was finished, not verified"
      else
        refuse "changed criterion: $dir ${item%:*} has no finished task for its current text" \
          "The finished tasks were built for an earlier text of this criterion." \
          "Finish a task for the changed criterion. If the code already meets it, use a verification-only task." \
          "Run /anchor plan-feature $dir, then run $again"
      fi
    done
  done <<EOF
$eligible
EOF
  # Name the finished commits of a revision in draft. They are not verified.
  while IFS= read -r dir; do
    [ -n "$dir" ] || continue
    number=${dir#specs/} number=${number%%-*}
    if printf '%s\n' "$eligible" | grep -Fxq "$dir"; then
      progress="$progress
  $number: a revision is in draft, not verified"
      continue
    fi
    records=$(feature_records "$dir" "$number") || continue
    tasks=$(awk "$task_states" "$inputs/$dir/tasks.md") || history_failure "$dir/tasks.md"
    while read -r id state criteria hashes; do
      [ "$state" = "done" ] || continue
      for h in $hashes $(printf '%s\n' "$records" | awk -v task="$id:" '$4 == task' | grep -Eo '[0-9a-f]{40,64}'); do
        if full=$(resolve "$h"); then stubs="$stubs
$full"; fi
      done
    done <<IN
$tasks
IN
  done <<EOF
$(printf '%s\n' "$revising" | sort -u)
EOF
  exec 3>&-
  if [ -n "$judged" ]; then
    echo "REVIEW recorded text:${judged%;}. The check did not judge them."
  fi
  if [ -n "$delivered" ]; then
    echo "NOTICE delivered tasks:${delivered%,}: no candidate commit belongs to them. Their evidence was not checked again."
  fi
  if [ "$older_tasks" -gt 0 ]; then
    echo "NOTICE older tasks: $older_tasks task(s) were done before this check. Their test-first evidence was not checked."
  fi
  integrated=
  for c in $examined; do
    short=$(brief "$c") || history_failure "commit $c"
    paths=$(git_paths log -1 -m --first-parent --format= "$c") ||
      history_failure "the changes at $short"
    parents=$(git -C "$code" rev-list --parents -n 1 "$c" --) || history_failure "the parents of $short"
    parents=${parents#* }
    case $parents in
      *" "*)
        if default_merge "$c" "$parents"; then continue; fi
        # Only one matching progress record can authorize a task merge.
        if printf '%s\n' "$named" "$integrations" | awk -v c="$c" '
          $1 == c { next }
          $2 ~ /^[0-9][0-9][0-9]$/ { credited[$1,$2] = 1 }
          $2 == c {
            matches++
            for (i = 3; i <= NF; i++) if (!credited[$i,$1]) invalid = 1
          }
          END { exit matches != 1 || invalid }' && default_merge "$c" "$parents" integration; then
          integrated="$integrated $short"
          continue
        fi
        # A resolution can change the tree even if no path differs from
        # the first parent. Do not apply the workflow-only shortcut to it.
        refuse "commit coverage: $short is uncovered: missing integration proof or unexpected merge tree" \
          "A parent on the default branch cannot prove the merged contents." \
          "Verify the merge inputs or cover the resolution with an approved task." \
          "Make a hotfix again on a new branch, or run $again"
        continue ;;
    esac
    # This line does not prove that the developer asked.
    if git -C "$code" log -1 --format=%B "$c" | grep -q '^Hotfix: *[^[:space:]]'; then
      shown=$(display_paths "$paths" " ") || history_failure "the paths at $short"
      echo "HOTFIX $short, not verified, review it: $shown"
      continue
    fi
    owner=$(printf '%s\n' "$named" | awk -v c="$c" '$1 == c { print $2, $3; exit }')
    if [ -n "$owner" ]; then
      # The reviewer judges whether the commit belongs to its task.
      case " $recovered_tasks " in
        *" ${owner% *}:${owner#* } "*) owner="$owner (recovered verification, not test-first)" ;;
      esac
      shown=$(display_paths "$paths" " ") || history_failure "the paths at $short"
      printf '%s\n' "COVERED $short by $owner: $shown"
      continue
    fi
    rest=$paths
    if [ "$code" = . ]; then
      upgrade=no
      if upgrade_change "$c"; then upgrade=yes; fi
      rest=$(printf '%s\n' "$paths" | while IFS= read -r p; do
        [ -n "$p" ] || continue
        # An opening parenthesis keeps each pattern valid inside the substitution.
        case $p in
          (specs/_template/*) ;;
          (specs/*/spec.md | specs/*/plan.md | specs/*/tasks.md | docs/handoff.md | \
          docs/lessons-learned.md | docs/decisions/*.md | SPEC.md) continue ;;
          (CLAUDE.md)
            if progress_only "$c"; then continue; fi ;;
        esac
        if [ "$upgrade" = yes ] && starter_path "$p"; then continue; fi
        printf '%s\n' "$p"
      done) || history_failure "the instructions at $short"
    fi
    [ -n "$rest" ] || continue
    listed=$(display_paths "$rest" ", ") || history_failure "the uncovered paths at $short"
    working=no
    if printf '%s\n' "$stubs" | grep -Fxq "$c"; then working=yes; fi
    for r in $roots; do
      if reaches "$r" "$c" 2>/dev/null; then working=yes; fi
    done
    if [ "$working" = yes ] && [ "$protected" = no ]; then
      progress="$progress
  $short: in progress, not verified"
    elif [ "$working" = yes ]; then
      refuse "commit coverage: $short is in progress, not verified: $listed" \
        "A protected review or a publication needs a record for every candidate commit. An open task does not authorize delivery." \
        "Finish the open task and record its passing result." \
        "Run /anchor build for the open task. Then repeat the review."
    else
      refuse "commit coverage: $short is uncovered: $listed" \
        "No record of an approved, done task names this commit. Nothing shows that the change was agreed and built test-first." \
        "Put the change in an approved task and record its evidence. Use a task of the kind that fits the change." \
        "Spec drafting, planning and test creation stay possible. Run /anchor spec-feature for the change, then run $again"
    fi
  done
  if [ "$failures" -eq 0 ] && [ -z "$progress" ]; then
    for short in $integrated; do echo "COVERED $short by integration"; done
  fi
  if [ -n "$progress" ]; then
    printf 'Commits of an open task:%s\n' "$progress"
    evidence=progress
  fi
fi
if [ -n "$evidence" ]; then
  echo "This check reads the recorded approval. It cannot authenticate the human decision."
fi

if [ "$failures" -gt 0 ]; then
  echo "$failures check(s) failed"
  # Only explicitly marked failures permit independent diagnostic commands.
  if [ "$portable" = yes ] && [ "$diagnostics" -eq "$failures" ]; then exit 3; fi
  exit 1
fi
case $evidence in
  verified)
    if [ "$independent" = yes ]; then echo "anchor-evidence-v$INDEPENDENT_EVIDENCE_PROTOCOL"; fi
    echo "Workflow evidence verified" ;;
  progress) echo "Workflow evidence IN PROGRESS, not verified" ;;
  none) echo "Structure valid. Workflow evidence NOT VERIFIED: no Git history" ;;
esac
if [ "$portable" = yes ]; then
  echo "Portable workflow validation passed"
else
  echo "All checks passed"
fi
