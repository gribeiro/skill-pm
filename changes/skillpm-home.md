- The SkillPM home: pm's data now lives in `~/.skillpm`. `pmtool/home.py`
  resolves `PM_DB`, `PM_HOME`, `~/.skillpm`, then the older homes
  `~/.servicepm` and `~/.claude/pm` while they still hold the data
  (following `moved.json` pointers to the newest, refusing a loop), then a
  fresh `~/.skillpm`. Nothing moves by itself: data in `~/.servicepm` keeps
  working there until you move it.
- `pm home migrate` moves a `~/.servicepm` home to `~/.skillpm` (and still
  works straight from `~/.claude/pm`), as safely as before: it leaves the
  earlier migration's `migrated.json` behind, makes `~/.skillpm/app` point
  where `~/.servicepm/app` does, rewrites stored paths in top-level `.json`
  files too, and refuses `PM_DB` naming the new database until it has
  finished. `--dry-run` prints a plan you can read: what is copied,
  linked, rewritten and left behind, what happens afterwards and how to
  undo it.
- `pm home status` and Settings > Data name the SkillPM home, the history
  of moves (`~/.claude/pm -> ~/.servicepm -> ~/.skillpm`), what to run
  next, host links still going through `~/.servicepm/app`, and another
  home holding a database pm doesn't use.
- The installed-app guard takes the newest app link (`~/.skillpm/app`, else
  `~/.servicepm/app`) and guards the databases of all three homes, so the
  installed checkout keeps working and a worktree stays refused before,
  during and after a move.
- `install.sh` links `~/.skillpm/app`; the Antigravity plugin is now
  `plugins/skillpm` (plugin id `skillpm`). Run again over an older
  install, it moves every host link to `~/.skillpm/app`, removes the old
  `plugins/servicepm` link and points a left-over `~/.servicepm/app` at
  the same checkout; `--uninstall` removes the old links too. Data is never
  touched.
- The self-restarting board server never hands over while its database is
  being moved.
