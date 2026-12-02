section: Fixed
- A `pm home migrate` that loses to one already running says "another `pm home migrate` (or `--rollback`) is
  running on PATH (pid N): wait for it to finish, then run this again", and no longer tells you the destination
  is not empty and to pick another folder with `--to` because the running migration's journal temp file
  (`migration.json.tmp-N`) is there. The lock holder writes its pid in `.migration.lock`.
- The error a `FLAKY:` line carries (printed by `pm merge` and filed in triage) keeps the last line of the
  test's exception, not only its first: an assertion whose message is a command's stderr used to show only the
  notice that stderr starts with ("plugins are off ..."). One line, at most 300 characters.
