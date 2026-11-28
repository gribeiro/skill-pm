- The ServicePM home: one install and one database for every host. pm's
  data now lives in `~/.servicepm` (`pmtool/home.py` resolves it: `PM_DB`,
  `PM_HOME`, `~/.servicepm`, the old `~/.claude/pm`, a fresh
  `~/.servicepm`), and `install.sh` links `~/.servicepm/app` to the
  checkout, with Claude Code, Codex and Antigravity linking to that one
  install; `./install.sh --uninstall` removes only those links.
- `pm home status [--json]` says where the data is and why; `pm home
  migrate [--dry-run] [--to PATH] [--no-backups] [--rollback]` moves
  `~/.claude/pm` there: checks first, copies the database with the backup
  API and verifies it, copies the run files, rewrites stored paths on the
  copy, leaves the old home as it was with a `moved.json` pointer and a
  database that refuses writes, and resumes or rolls back after an
  interruption. While a migration is unfinished other commands refuse.
- Settings > Data (`GET /api/home`) shows where the data lives and, while
  it is still in `~/.claude/pm`, the commands to move it.
- pm warns (once a day, never under `--json`) when its database is on a
  network drive or in iCloud Drive, Dropbox, OneDrive or Google Drive,
  where SQLite's locking is unreliable (`docs/db-spike.md`, follow-up 7).
