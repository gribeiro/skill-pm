#!/usr/bin/env bash
# Repo self-check: compile, changelog, logo, reference, unit tests, CLI smoke test.
# Usage: scripts/check.sh   (CHECK_VERBOSE=1 for verbose test output,
#   CHECK_JOBS=N for N test processes, CHECK_SERIAL=1 for one process,
#   CHECK_QA=1 to also run the QA squad's slow tests/qa suites,
#   CHECK_RETRY=N to rerun a failed test class on its own up to N times,
#   default 1, 0 for none: one that then passes is reported as FLAKY,
#   CHECK_MAX_S=N to stop the whole check after N seconds,
#   PM_TEST_ONLY="NAME ..." to compile and run only those test modules,
#   classes or tests: what `pm test --only NAME` passes, pmtool/test_only.py)
#
# Stopping it: TERM, INT or HUP (and so `timeout N scripts/check.sh`, no
# extra option needed) stops the running step and everything it started
# within seconds, keeps the log and prints its path; the exit code is 128 +
# the signal number. With CHECK_MAX_S it stops itself the same way when the
# deadline passes, exit code 124. If check.sh itself is SIGKILLed, the test
# runner notices that its parent is gone and stops its tests
# (scripts/run_tests.py).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MAX_S="${CHECK_MAX_S:-}"
if [[ -n "$MAX_S" && ! "$MAX_S" =~ ^[0-9]+$ ]]; then
  echo "check.sh: CHECK_MAX_S must be a whole number of seconds, not '$MAX_S'" >&2
  exit 2
fi

MACHINE_START="$(python3 scripts/check_machine.py start)"
TMPDIR_CHECK="$(mktemp -d "${TMPDIR:-/tmp}/pm-check.XXXXXX")"
LOG="$TMPDIR_CHECK/out.log"
KEEP_LOG=""
STEP_PID=""
STEP_NAME=""
MACHINE_REPORTED=""

report_machine() {
  python3 scripts/check_machine.py "$1" "$$" "$MACHINE_START" || true
}

on_exit() {
  [[ -n "$MACHINE_REPORTED" ]] || report_machine check-end
  if [[ -n "$KEEP_LOG" ]]; then
    echo "check.sh: the log is kept: $LOG"
  else
    rm -rf "$TMPDIR_CHECK"
  fi
}
trap on_exit EXIT

# The pids whose parent is $1 (processes this script started, one level).
children_of() {
  ps -A -o pid= -o ppid= 2>/dev/null | awk -v p="$1" '$2 == p { print $1 }'
}

# Stop the running step: TERM to it and its children (the test runner then
# stops every test process it started), KILL to what is left after 8 s.
stop_step() {
  local pid="$STEP_PID" i=0
  [[ -n "$pid" ]] || return 0
  kill -TERM $(children_of "$pid") "$pid" 2>/dev/null || true
  while kill -0 "$pid" 2>/dev/null && [[ $i -lt 40 ]]; do
    sleep 0.2
    i=$((i + 1))
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -KILL $(children_of "$pid") "$pid" 2>/dev/null || true
  fi
  wait "$pid" 2>/dev/null || true
  STEP_PID=""
}

# Stop the run, keep the log and say why (the last lines of the log are
# the runner's own account: what was still running).
stop_run() {
  local rc="$1" why="$2" at="$3"
  trap '' TERM INT HUP   # one stop at a time
  KEEP_LOG=1
  echo "check.sh: stopped during the ${STEP_NAME:-setup} step: $why."
  report_machine "$at"
  MACHINE_REPORTED=1
  stop_step
  if [[ -s "$LOG" ]]; then
    echo "check.sh: the last lines of the log:"
    tail -n 15 "$LOG"
  fi
  exit "$rc"
}
trap 'stop_run 143 "it received SIGTERM" check-stopped' TERM
trap 'stop_run 130 "it received SIGINT" check-stopped' INT
trap 'stop_run 129 "it received SIGHUP" check-stopped' HUP

# Never touch the real DB, even in steps that shouldn't use it.
export PM_DB="$TMPDIR_CHECK/default.db"
# Lets tests/test_check_script.py skip itself to avoid recursion.
export PM_CHECK_RUNNING=1

# `pm test --only NAME` (pmtool/test_only.py): only these tests. Each name
# is checked again here and handed to the test runner as one argument of
# its own; nothing in it is ever run as shell text.
ONLY=()
ONLY_N=0
if [[ -n "${PM_TEST_ONLY:-}" ]]; then
  if [[ "$PM_TEST_ONLY" == *$'\n'* ]]; then
    echo "check.sh: PM_TEST_ONLY must be one line of test names" >&2
    exit 2
  fi
  read -r -a ONLY <<< "$PM_TEST_ONLY"
  for n in ${ONLY[@]+"${ONLY[@]}"}; do
    if [[ ! "$n" =~ ^[A-Za-z0-9_][A-Za-z0-9_./]*$ || "$n" == *..* \
          || "$n" == *//* || ${#n} -gt 200 ]]; then
      echo "check.sh: PM_TEST_ONLY: not a test name: '$n'" >&2
      exit 2
    fi
    ONLY_N=$((ONLY_N + 1))
  done
fi
unset PM_TEST_ONLY

run_step() {
  local name="$1"; shift
  local rc=0
  # Subshell outside an `if` so errexit stays active inside the step; in
  # the background, so a signal's trap runs at once, not when it ends.
  ( set -e; "$@" ) >"$LOG" 2>&1 &
  STEP_PID=$!
  STEP_NAME="$name"
  if [[ -n "$MAX_S" ]]; then
    while kill -0 "$STEP_PID" 2>/dev/null; do
      if [[ $SECONDS -ge $MAX_S ]]; then
        stop_run 124 "it ran for ${SECONDS} s, past CHECK_MAX_S=$MAX_S" timeout
      fi
      sleep 0.5
    done
  fi
  set +e
  wait "$STEP_PID"
  rc=$?
  set -e
  STEP_PID=""
  if [[ $rc -eq 0 ]]; then
    echo "ok  $name"
    # A unit can time out and pass on retry. Print its original snapshot.
    if [[ "$name" == tests ]]; then
      awk '/^\[run_tests\] timed out after / { print; timeout = 1; next }
           timeout && /^(Machine sleep \(timeout\):|  Outside CPU:)/ { print; next }
           { timeout = 0 }' "$LOG"
    fi
    # Tests that only passed on a retry: the banner, so it can't be missed.
    if grep -q '^FLAKY: ' "$LOG"; then
      sed -n '/^!!!!!!!!/,/^!!!!!!!!/p' "$LOG"
    fi
    # The test runner's totals line ("Ran N tests in ...: OK (skipped=M)",
    # with any FLAKY count), so a passing run can be reported with exact
    # counts without printing the whole log.
    { grep -E '^Ran [0-9]+ tests? in ' "$LOG" || true; } | tail -n 1
    # The suite's wall and CPU time and its slowest classes, so a class
    # that grows slow is seen on every run (CONTRIBUTING, fast tests).
    sed -n '/^suite wall time /,/^---/p' "$LOG" | sed '/^---/d'
  else
    echo "FAIL $name"
    cat "$LOG"
    exit "$rc"
  fi
}

step_compile() {
  python3 -m compileall -q pmtool
}

step_changelog() {
  python3 scripts/changelog.py check
}

step_logo() {
  python3 scripts/logo.py --check
}

step_reference() {
  # README_AGENTS.md's generated tables and lists (reference/ fragments).
  python3 scripts/reference.py --check
}

step_tests() {
  # In parallel, one test class per process (scripts/run_tests.py).
  local args=()
  if [[ "${CHECK_VERBOSE:-0}" == "1" ]]; then args+=(-v); fi
  if [[ "${CHECK_SERIAL:-0}" == "1" ]]; then args+=(--serial); fi
  if [[ "${CHECK_QA:-0}" == "1" ]]; then args+=(--qa); fi
  # Not with PM_TEST_ONLY names: the runner used to ignore --jobs for
  # names and now honours it; those stay one process, as before.
  if [[ -n "${CHECK_JOBS:-}" && $ONLY_N -eq 0 ]]; then
    args+=(--jobs "$CHECK_JOBS")
  fi
  args+=(--retry-failed "${CHECK_RETRY:-1}")
  if [[ $ONLY_N -gt 0 ]]; then args+=(-- "${ONLY[@]}"); fi
  # exec: the runner's parent is check.sh itself, so it sees check.sh go.
  export PM_CHECK_MACHINE_START="$MACHINE_START" PM_CHECK_MACHINE_PID="$$"
  exec python3 scripts/run_tests.py ${args[@]+"${args[@]}"}
}

step_smoke() {
  export PM_DB="$TMPDIR_CHECK/smoke.db"
  bin/pm --help
  bin/pm -p smoke status
  bin/pm -p smoke task add a "Smoke"
  bin/pm -p smoke --json next >"$TMPDIR_CHECK/next.json"
  cat "$TMPDIR_CHECK/next.json"
  python3 - "$TMPDIR_CHECK/next.json" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    data = json.load(f)
slugs = [t.get("slug") for t in data.get("tasks", [])]
if "a" not in slugs:
    sys.exit(f"smoke: task 'a' not in next output (got {slugs!r})")
PY
}

if [[ $ONLY_N -gt 0 ]]; then
  echo "check.sh: only ${ONLY[*]} (PM_TEST_ONLY): compile, then those tests"
  run_step compile step_compile
  run_step tests step_tests
  exit 0
fi

run_step compile step_compile
run_step changelog step_changelog
run_step logo step_logo
run_step reference step_reference
run_step tests step_tests
run_step smoke step_smoke
echo "check.sh: all steps passed in ${SECONDS} s"
