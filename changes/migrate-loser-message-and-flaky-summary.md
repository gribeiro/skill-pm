section: Fixed
- A `pm home migrate` that loses to one already running says "another `pm home migrate` (or `--rollback`) is
  running on PATH (pid N): wait for it to finish, then run this again", and no longer tells you the destination
  is not empty and to pick another folder with `--to` because the running migration's journal temp file
  (`migration.json.tmp-N`) is there. The lock holder writes its pid in `.migration.lock`.
- The error a `FLAKY:` line carries (printed by `pm merge` and filed in triage) keeps the last line of the
  test's exception, not only its first: an assertion whose message is a command's stderr used to show only the
  notice that stderr starts with ("plugins are off ..."). One line, at most 300 characters.
- `scripts/board_shots.py`: `wait_rendered` bounds its wait for `document.fonts.ready`, and each evaluate's
  reply, by its own deadline (a font that never loaded held it until the socket's 30 s timeout), and reads an
  evaluate that reached a document being replaced as not ready yet. New `CDP.navigate(url)` waits for the new
  document's load event before returning; the screenshot scripts and the Chrome tests that navigated with a bare
  `Page.navigate` use it.
- The insights check tests pass in a fresh export of the tree (`git archive`, then `git init`): their seed
  read the files the mock's receipts quote from an old commit, and fell back to today's text (other lines) when
  that commit was not in the history. The changed files are kept in `tests/fixtures/insights_check/pinned/`.
