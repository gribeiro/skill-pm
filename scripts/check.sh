#!/usr/bin/env bash
# Repo self-check: compile, changelog, logo, reference, unit tests, CLI smoke test.
# Usage: scripts/check.sh   (CHECK_VERBOSE=1 for verbose test output,
#   CHECK_JOBS=N for N test processes, CHECK_SERIAL=1 for one process,
#   CHECK_QA=1 to also run the QA squad's slow tests/qa suites,
#   CHECK_RETRY=N to rerun a failed test class on its own up to N times,
#   default 1, 0 for none: one that then passes is reported as FLAKY)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

TMPDIR_CHECK="$(mktemp -d "${TMPDIR:-/tmp}/pm-check.XXXXXX")"
trap 'rm -rf "$TMPDIR_CHECK"' EXIT
LOG="$TMPDIR_CHECK/out.log"

# Never touch the real DB, even in steps that shouldn't use it.
export PM_DB="$TMPDIR_CHECK/default.db"
# Lets tests/test_check_script.py skip itself to avoid recursion.
export PM_CHECK_RUNNING=1

run_step() {
  local name="$1"; shift
  local rc=0
  # Subshell outside an `if` so errexit stays active inside the step.
  set +e
  ( set -e; "$@" ) >"$LOG" 2>&1
  rc=$?
  set -e
  if [[ $rc -eq 0 ]]; then
    echo "ok  $name"
    # Tests that only passed on a retry: the banner, so it can't be missed.
    if grep -q '^FLAKY: ' "$LOG"; then
      sed -n '/^!!!!!!!!/,/^!!!!!!!!/p' "$LOG"
    fi
    # The test runner's totals line ("Ran N tests in ...: OK (skipped=M)",
    # with any FLAKY count), so a passing run can be reported with exact
    # counts without printing the whole log.
    { grep -E '^Ran [0-9]+ tests? in ' "$LOG" || true; } | tail -n 1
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
  if [[ -n "${CHECK_JOBS:-}" ]]; then args+=(--jobs "$CHECK_JOBS"); fi
  args+=(--retry-failed "${CHECK_RETRY:-1}")
  python3 scripts/run_tests.py ${args[@]+"${args[@]}"}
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

run_step compile step_compile
run_step changelog step_changelog
run_step logo step_logo
run_step reference step_reference
run_step tests step_tests
run_step smoke step_smoke
