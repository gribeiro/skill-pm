- Flaky tests in merge output: a `test_cmd` can report a test that passed
  only on a retry as a `FLAKY: <test id> :: <error>` line
  (`scripts/run_tests.py --retry-failed` now prints one per test inside its
  banner). After a passing run, `pm merge` (single, batch, `--into`) and
  `pm squad integrate` return them as `flaky: [{test, error}]` with a
  `warning: flaky test` line each, and file each in triage (labels `flaky`,
  `test`), bumping a "Seen N times" line instead of filing it twice;
  `--no-triage` skips the filing. `pm test` shows them too
  (`pmtool/flaky.py`).
