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
  if [ "$#" -ne 2 ] || [ -z "$2" ]; then
    echo "$1 needs one quoted command" >&2
    exit 2
  fi
  if [ "$1" != controller ]; then project_checks=$((project_checks + 1)); fi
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

cd "$(dirname "$0")/.." || exit 2
# Projects may also copy just this runner to check a library.
if [ -f "$ANCHOR_SCRIPTS/anchor_local.py" ] || [ -f "$ANCHOR_SCRIPTS/check-starter.sh" ]; then
# The child shell expands the exported script directory after adoption changes cwd.
# shellcheck disable=SC2016
check controller 'python3 "$ANCHOR_SCRIPTS/test_anchor_local.py"'
fi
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
