#!/bin/sh
# Checks that the starter's structure is intact. Needs jq or python3.
cd "$(dirname "$0")/.." || exit 1

MAX_CLAUDE_LINES=59
failures=0
fail() {
  echo "FAIL $1"
  failures=$((failures + 1))
}

# 1. Required files exist.
for f in \
  README.md CLAUDE.md SPEC.md .gitignore \
  specs/_template/spec.md specs/_template/plan.md specs/_template/tasks.md \
  docs/workflow.md docs/lessons-learned.md docs/decisions/0000-template.md \
  tests/README.md .claude/settings.json \
  .claude/skills/kickoff/SKILL.md .claude/skills/spec/SKILL.md \
  .claude/skills/feature-plan/SKILL.md .claude/skills/test-first/SKILL.md \
  .claude/skills/spec-review/SKILL.md .claude/skills/retro/SKILL.md
do
  [ -f "$f" ] || fail "missing file: $f"
done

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

# 3. Every skill has a name and a description in its frontmatter.
frontmatter() {
  awk 'NR == 1 { if ($0 != "---") exit; next }
       $0 == "---" { closed = 1; exit }
       { print }
       END { exit !closed }' "$1"
}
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
  # The workflow skills may only be started by the user.
  case $f in
    */kickoff/* | */spec/* | */feature-plan/* | */test-first/* | */spec-review/* | */retro/*)
      printf '%s\n' "$fields" | grep -q '^disable-model-invocation:[[:space:]]*true[[:space:]]*$' ||
        fail "skill lock: $f lacks disable-model-invocation: true" ;;
  esac
done
[ "$skills" -gt 0 ] || fail "skill frontmatter: no skills found"

# 4. Key permission rules are present and nothing is pre-approved.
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
  for rule in 'deny Read(.env)' 'ask Bash(git push *)'; do
    printf '%s\n' "$found" | grep -Fqx "$rule" || fail "permission rules: missing $rule"
  done
  if printf '%s\n' "$found" | grep -q '^allow '; then
    fail "permission rules: allow list is not empty"
  fi
fi

# 5. CLAUDE.md stays short.
if [ ! -f CLAUDE.md ]; then
  fail "line limit: CLAUDE.md not found"
else
  lines=$(awk 'END { print NR }' CLAUDE.md)
  [ "$lines" -le "$MAX_CLAUDE_LINES" ] ||
    fail "line limit: CLAUDE.md has $lines lines (max $MAX_CLAUDE_LINES)"
fi

if [ "$failures" -gt 0 ]; then
  echo "$failures check(s) failed"
  exit 1
fi
echo "All checks passed"
