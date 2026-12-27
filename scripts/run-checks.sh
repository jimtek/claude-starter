#!/bin/sh
# Run project checks by default. Use --controller for source maintenance.
# /anchor setup fills in the commands and deletes the line of any check that
# doesn't apply. Run it as is: a pipe can hide its exit code. The last line is the
# result.
# The private host reads its inputs before invoking the runner.
unset HOST_INPUTS
ANCHOR_SCRIPTS=$(cd "$(dirname "$0")" && pwd) || exit 2
export ANCHOR_SCRIPTS

# anchor-report-v1
status_report=${ANCHOR_STATUS_REPORT-}
unset ANCHOR_STATUS_REPORT
report_level() {
  if [ -n "$status_report" ]; then
    printf '\n%s %s\n' "$status_report" "$1"
  fi
  echo "== project level: $1"
}

# anchor-readiness-v1
level=full
ran_smoke=no
failures=0
project_checks=0
check() {
  if [ "$1" = smoke ] && [ "$#" -eq 2 ]; then
    case $2 in *[![:space:]]*) ;; *) return 0 ;; esac
  fi
  if [ "$level" = readiness ]; then
    [ "$1" = smoke ] || return 0
    if [ "$ran_smoke" = no ]; then
      report_level readiness
      ran_smoke=yes
    fi
  fi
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

if [ "$#" -eq 1 ] && [ "$1" = --readiness ]; then
  level=readiness
elif [ "$#" -gt 0 ]; then
  if [ "$#" -ne 1 ] || [ "$1" != --controller ]; then
    echo "Usage: scripts/run-checks.sh [--controller | --readiness]" >&2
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

# anchor-private-history-v1
# The portable checker consumes this history. Project commands do not need it.
unset ANCHOR_PATH_HISTORY ANCHOR_TEST_APPROVAL

cd "$(dirname "$0")/.." || exit 2
# Call tools by name, so the checks also work on GitHub and in the review container.
# If the project has its own tool folder, put it first, such as:
# PATH=$PWD/.venv/bin:$PATH; export PATH
# Keep the command list in one place for both levels.
project_commands() {
:
check test '{{TEST_COMMAND}}'
check lint '{{LINT_COMMAND}}'
check build '{{BUILD_COMMAND}}'
check smoke '{{SMOKE_COMMAND}}'
}

if [ "$level" = readiness ]; then
  project_commands
fi
if [ "$ran_smoke" = no ]; then
  level=full
  report_level full
  project_commands
fi

if [ "$project_checks" -eq 0 ]; then
  echo "Verification incomplete. No project commands are configured." >&2
  echo "Add a check such as check test 'your test command' to scripts/run-checks.sh and rerun it." >&2
  exit 1
fi
if [ "$failures" -gt 0 ]; then
  echo "$failures check(s) failed"
  exit 1
fi
if [ "$level" = readiness ]; then
  echo "Readiness checks passed"
else
  echo "All checks passed"
fi
