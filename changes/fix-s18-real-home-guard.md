- Only the installed app touches your real home, not just its database:
  code from a worktree or copy is refused (exit 2) before it reads or
  writes anything in `~/.servicepm` or `~/.claude/pm` at any depth
  (`backups/`, a `PM_HOME` inside it, `serve.json`, `serve-running/`,
  `plugins/status.json`, ...) and before it stops or replaces the board
  server recorded there. The check sits in the resolver
  (`install_guard.resolve()`, used by `db.db_path()` and `paths.pm_home()`).
  A worktree's `pm serve` and `pm serve --ensure` no longer take over the
  user's board, and `pm plugin doctor` no longer writes there
  (`pmtool/install_guard.py`).
- `pm serve --ensure` from a checkout other than the one the running board
  was started from reuses that board and says so (`other_checkout` in
  `--json`, from `/api/info`'s new `code`), on any database.
- A database at a newer schema is refused before it is switched to WAL, so
  the refusal leaves the file byte for byte as it was.
