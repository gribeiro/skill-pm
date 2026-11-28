- Only the installed app opens your real database: `db.connect` refuses,
  before opening or creating anything, a real database (`~/.servicepm`,
  the old `~/.claude/pm`) from a `pmtool` other than the one
  `~/.servicepm/app` links to (a worktree, a copy), for reads as well as
  migrations, with a message naming both paths and how to use a temp
  `PM_DB`; `pm home migrate` too. `PM_REAL_HOME_FROM_CHECKOUT=<checkout>`
  lets one checkout through on purpose (refused for agents, logged in
  `checkout-access.log`). A database newer than the running code is
  refused. Building the parser, `pm --help` (which no longer lists plugin
  commands; `pm NAME --help` does), `cli_index` and `import pmtool` open
  no database, and reading plugin state is read-only.
  `tests/__init__.py` gives a test module run by hand a temp `HOME`,
  `PM_HOME` and `PM_DB` (`pmtool/install_guard.py`).
