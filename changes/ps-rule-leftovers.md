- `pm test --only NAME` (repeatable) runs only the named test modules,
  classes, tests or files: each name is checked (letters, digits, `_`, `.`
  and `/`, no `..`, no leading `-`) and reaches the project's stored test
  command in `$PM_TEST_ONLY`, never in its text, and only when the project
  says its command reads it (`pm prefs set test.only true`).
  `scripts/check.sh` reads it, checks each name again and runs only those
  after compiling. Every other run of a test command (`pm review`,
  `pm merge`) gets an environment without `$PM_TEST_ONLY`, so an inherited
  value can't narrow it (`pmtool/test_only.py`).
- A message to a squad whose lead's `ps` gives no answer no longer starts
  a wake that refuses and shows as a failed wake: pm asks again a few
  times, and if there is still no answer it stores the message, says
  "its lead's state could not be read", and shows that in the thread
  until a later message or the next look at the thread checks again.
- `scripts/chrome_procs.py` follows the same rule as pm for `ps`: no
  answer never ends an owner or removes a profile a Chrome may still use
  (it is kept for the next sweep); `tests/test_ps_callers.py` now covers
  `scripts/` too.
