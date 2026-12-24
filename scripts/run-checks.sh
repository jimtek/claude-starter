#!/bin/sh
# Run project checks by default. Use --controller for source maintenance.
# /anchor setup fills in the commands and deletes the line of any check that
# doesn't apply. Run it as is: a pipe can hide its exit code. The last line is the
# result.
ANCHOR_SCRIPTS=$(cd "$(dirname "$0")" && pwd) || exit 2
export ANCHOR_SCRIPTS

failures=0
project_checks=0
check() {
  case "$#:${2-}" in
    2:*[![:space:]]*) ;;
    *) echo "$1 needs one quoted command" >&2; exit 2 ;;
  esac
  # A starter companion can run the team suite directly or through its
  # four-worker helper. Only count those commands from the recorded checkout.
  # Match the literal commands before the child shell expands their paths.
  # shellcheck disable=SC2016
  case " $2 " in
    ' python3 -B scripts/test_anchor_local.py '|\
    ' python3 -B "$ANCHOR_SCRIPTS/../tests/run_controller.py" "$PWD/scripts/test_anchor_local.py" ')
      workflow=$ANCHOR_SCRIPTS/..
      if [ -f "$workflow/docs/adopted-repo.md" ] && [ ! . -ef "$workflow" ] &&
         team=$(awk '/^- Code repo:/ {
           sub(/^- Code repo:[ \t]*/, "")
           gsub(/`/, "")
           sub(/[ \t\r]+$/, "")
           print
         }' "$workflow/docs/adopted-repo.md") &&
         [ . -ef "$workflow/$team" ] && [ -f scripts/test_anchor_local.py ] &&
         [ ! -L scripts ] && [ ! -L scripts/test_anchor_local.py ] &&
         [ ! scripts/test_anchor_local.py -ef "$ANCHOR_SCRIPTS/test_anchor_local.py" ]; then
        project_checks=$((project_checks + 1))
      fi
      ;;
    # Older runners can call the stock suite under any label.
    *[[:space:]/\"\']test_anchor_local.py[[:space:]\"\']*) ;;
    *) project_checks=$((project_checks + 1)) ;;
  esac
  echo "== $1: $2"
  sh -c "$2"
  code=$?
  echo "== $1 exit code: $code"
  [ "$code" -eq 0 ] || failures=$((failures + 1))
}

if [ "$#" -gt 0 ]; then
  if [ "$#" -ne 1 ] || [ "$1" != --controller ]; then
    echo "Usage: scripts/run-checks.sh [--controller]" >&2
    exit 2
  fi
  cd "$ANCHOR_SCRIPTS/.." || exit 2
  check controller 'python3 -B scripts/test_anchor_local.py'
  [ "$failures" -eq 0 ] || exit 1
  echo "Controller suite passed"
  exit 0
fi

# A library may copy the runner alone. An Anchor checkout needs its checker.
if [ -f "$ANCHOR_SCRIPTS/check-starter.sh" ] || [ -f "$ANCHOR_SCRIPTS/anchor_local.py" ] ||
   [ -d "$ANCHOR_SCRIPTS/../.anchor" ] || [ -d "$ANCHOR_SCRIPTS/../.claude/skills/anchor" ]; then
  status=0
  "$ANCHOR_SCRIPTS/check-starter.sh" --portable || status=$?
  echo "== workflow exit code: $status"
  case $status in
    0) ;;
    3) failures=1; echo "Workflow failed. Running independent checks for diagnostics." >&2 ;;
    *) exit "$status" ;;
  esac
fi

cd "$(dirname "$0")/.." || exit 2
# Call tools by name, so the checks also work on GitHub and in the review container.
# If the project has its own tool folder, put it first, such as:
# PATH=$PWD/.venv/bin:$PATH; export PATH
check test '{{TEST_COMMAND}}'
check lint '{{LINT_COMMAND}}'
check build '{{BUILD_COMMAND}}'
check smoke '{{SMOKE_COMMAND}}'

if [ "$project_checks" -eq 0 ]; then
  echo "Verification incomplete. No project commands are configured." >&2
  echo "Add a check such as check test 'your test command' to scripts/run-checks.sh and rerun it." >&2
  exit 1
fi
if [ "$failures" -gt 0 ]; then
  echo "$failures check(s) failed"
  exit 1
fi
echo "All checks passed"
