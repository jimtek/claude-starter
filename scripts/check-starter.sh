#!/bin/sh
# Checks that the starter's files and safeguards are intact and that feature
# approvals are consistent. Needs jq or python3.
cd "$(dirname "$0")/.." || exit 1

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
  echo "FAIL $1"
  failures=$((failures + 1))
  if [ "${2-}" = diagnostic ]; then diagnostics=$((diagnostics + 1)); fi
}

# Keep the existing rules for missing files. Block unreadable files
# before checking approval status or document length. A folder without
# read or search access hides its records, so they would look absent.
# A link that cannot be followed hides its target in the same way.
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

# 3. Every skill has a name and a description in its frontmatter. Only the user
# may start /anchor. Only Anchor starts the reviewer, which is a separate
# skill so that it runs in a fresh context. /anchor may pre-approve only starting
# the reviewer, and the reviewer only the check script.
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

# 4. Key permission rules are present, nothing is pre-approved, and edits to
# the starter's own files and to the test paths ask first or are denied.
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

# 6. CLAUDE.md loads the handoff note into every session, so it stays short.
grep -qx '@docs/handoff.md' CLAUDE.md 2>/dev/null ||
  fail "handoff: CLAUDE.md doesn't load docs/handoff.md"
if [ -f docs/handoff.md ]; then
  lines=$(awk 'END { print NR }' docs/handoff.md)
  [ "$lines" -le "$MAX_HANDOFF_LINES" ] ||
    fail "line limit: docs/handoff.md has $lines lines (max $MAX_HANDOFF_LINES)" diagnostic
fi

# 7. The reviewer reads the review guide, which stays short.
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

# 8. In each feature folder, approvals come in order: spec, plan, tasks. Once
# the tasks are approved, every criterion has a task, and every criterion a
# task lists is in the spec.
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
check_brief_path specs/_template/spec.md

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
check_readable specs
for dir in specs/*; do
  check_link "$dir"
  [ -d "$dir" ] && [ "$dir" != specs/_template ] || continue
  check_readable "$dir"
  for f in "$dir/spec.md" "$dir/plan.md" "$dir/tasks.md"; do
    check_readable "$f"
  done
  check_brief_path "$dir/spec.md"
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

# 9. A companion keeps its rules for an existing repo in docs/adopted-repo.md,
# which CLAUDE.md loads into every session, so it stays short. The repo must
# exist, and nothing may push the companion's notes to the starter.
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
  elif [ "$portable" = no ]; then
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
  if [ "$portable" = no ] && urls=$(git remote get-url --push --all starter 2>/dev/null) &&
    printf '%s\n' "$urls" | grep -qvx DISABLED; then
    fail "starter remote: still accepts a push; run: git remote set-url --push starter DISABLED"
  fi
fi

# 10. Workflow evidence in Git history. An active project has an approved
# SPEC.md or is a companion. The unconfigured template gets only the
# structural checks above. A copy without Git history is never verified.
# refuse WHAT WHY CORRECTION NEXT
refuse() {
  fail "$1"
  printf '  Why: %s\n  Correct: %s\n  Next: %s\n' "$2" "$3" "$4"
}
# Prints the value of the Approval line in a file's header.
approval() {
  [ -f "$1" ] || return 0
  awk '/^##[[:space:]]/ { exit }
       /^Approval:/ { sub(/^Approval:[ \t]*/, ""); sub(/[ \t\r]+$/, ""); print; exit }' "$1"
}
evidence=
if grep -q '^Status:[[:space:]]*approved[[:space:]]*$' SPEC.md 2>/dev/null || [ -f "$adopted" ]; then
  evidence=none
  if [ "$(git rev-parse --show-toplevel 2>/dev/null)" = "$(pwd -P)" ] &&
    git rev-parse -q --verify HEAD >/dev/null 2>&1; then
    evidence=verified
  fi
fi
if [ "$evidence" = verified ]; then
  # Older work was approved before this rule arrived on the first-parent line.
  # shortcut: a checker that was copied with no commit has no cutoff, so all work counts as new.
  cutoff=$(git log --first-parent -m --format=%H -S'Workflow evidence NOT VERIFIED' \
    -- scripts/check-starter.sh 2>/dev/null | tail -n 1)
  before=
  [ -z "$cutoff" ] || before=$(git rev-parse -q --verify "$cutoff^" 2>/dev/null)
  older=0
  why='A behavior change needs a scope that a human approved. A status field alone does not prove that decision.'
  for dir in specs/*; do
    [ -d "$dir" ] && [ "$dir" != specs/_template ] || continue
    spec=$dir/spec.md
    [ "$(status "$spec")" = approved ] || continue
    if [ -n "$before" ] && git diff --quiet "$before" -- "$spec" 2>/dev/null &&
      git show "$before:$spec" 2>/dev/null | grep -q '^Status:[[:space:]]*approved[[:space:]]*$'; then
      older=$((older + 1))
      continue
    fi
    next="Spec drafting, planning and test creation stay possible. Run /anchor spec-feature $dir, then run scripts/check-starter.sh again."
    for f in "$dir/plan.md" "$dir/tasks.md"; do
      if [ "$(status "$f")" = approved ] && [ "$(approval "$f")" = pending ]; then
        refuse "scope approval: $f has Status: approved with Approval: pending" "$why" \
          "Record who approved $f on its Approval line, or set its Status to draft." "$next"
      fi
    done
    value=$(approval "$spec")
    case $value in
      user)
        commit=$(git log -1 --format=%H --grep='^Approval: user$' -- "$spec" 2>/dev/null)
        if [ -z "$commit" ]; then
          refuse "scope approval: $spec has no approval commit" "$why" \
            "Ask the developer to approve the spec. Commit $spec with the line \"Approval: user\" in the commit message." "$next"
        elif ! git diff --quiet "$commit" -- "$spec"; then
          refuse "scope approval: $spec differs from its approval commit $commit" \
            "A change to approved requirements needs a new approval." \
            "Restore the approved text, or ask the developer to approve the changed spec in a new commit with the line \"Approval: user\"." "$next"
        fi ;;
      '')
        refuse "scope approval: $spec is approved but has no Approval line" "$why" \
          "Ask the developer to approve the spec. Then write \"Approval: user\" under Status and in the commit message." "$next" ;;
      rule*)
        refuse "scope approval: $spec is approved only by a rule ($value)" \
          "Claude cannot approve its own requirements through a risk rule. $why" \
          "Ask the developer to approve the spec. Then write \"Approval: user\" under Status and in the commit message." "$next" ;;
      *)
        refuse "scope approval: $spec has Status: approved with Approval: $value" "$why" \
          "Ask the developer to approve the spec. Then write \"Approval: user\" under Status and in the commit message." "$next" ;;
    esac
  done
  if [ "$older" -gt 0 ]; then
    echo "NOTICE older work: $older feature(s) approved before this check keep their approval. Their evidence was not checked."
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
  verified) echo "Workflow evidence verified" ;;
  none) echo "Structure valid. Workflow evidence NOT VERIFIED: no Git history" ;;
esac
if [ "$portable" = yes ]; then
  echo "Portable workflow validation passed"
else
  echo "All checks passed"
fi
