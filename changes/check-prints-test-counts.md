- `scripts/check.sh` prints the test runner's totals line under `ok  tests`
  on a green run (for example "Ran 4568 tests in 1347.5s (...): OK
  (skipped=404)", with any FLAKY count), so a passing run can be reported
  with exact counts without printing the whole log.
