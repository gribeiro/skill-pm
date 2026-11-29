# QA Sprint 18: the real-database guard and the self-restarting board

Task `qa-s18-guard-server`, testing on **main 6da166b** the two Sprint 18
deliveries `real-db-migration-guard` (573d087, `pmtool/install_guard.py`,
`tests/__init__.py`) and `board-restarts-itself-when-stale` (49f4fbd,
`pmtool/serve_handover.py`, `checkout_lock.py`, `board_refresh.py`,
`serve_presence.py`), adversarially, against fake homes and temp clones
only.

- Tests: `tests/qa/test_guard_server_s18.py`, 41 tests, **OK, 6 expected
  failures** (each names its bug, 1 skipped), about 3 minutes.
  Run: `python3 -m unittest discover -s tests/qa -t . -p test_guard_server_s18.py`
- Helpers: `scripts/qa/s18_guard_lib.py` (the guard, the fake installed
  checkout and its non-installed copies (`Trees`), the fake user home
  (`Box`), the temp clone with its own server (`ServeBox`), snapshots),
  `scripts/qa/s18_guard_pwd.py` (runs pm with the password database's home
  replaced by the fake home, for "an agent changed `HOME`").
- Each row's evidence is what the test recorded (the module writes it to
  `$TMPDIR/qa-s18-guard-server/evidence.jsonl` when that folder exists).

## Safety

- The fake real home: `<temp>/box-*/user` with `~/.servicepm/app` linking
  to a fake installed checkout `<temp>/trees/installed` (a git repository
  holding a copy of main's `pmtool`, `bin` and `tests`) and a
  `~/.servicepm/pm.db` made by that installed pm. "Not installed" is a git
  worktree and a clone of that repository, a copied tree, a link to a
  copied tree, a tree whose `pmtool` is a link to a copy, a copy with one
  extra static file (other code), and this QA worktree itself.
- Every child environment is built and checked by `s18_guard_lib.guard`:
  `HOME`, `PM_DB`, `PM_HOME`, `TMPDIR` and `PYTHONPATH` inside the temp
  root (or this worktree for `PYTHONPATH`), nothing resolving into the real
  `~/.servicepm` or `~/.claude/pm` (found from the password database),
  `PM_SECRETS=file`, `PM_CLAUDE_BIN` a missing file, every host and agent
  variable removed. No child ever ran with the real home.
- Servers only on random free ports in 20000-32000 (never 8765), every
  `pm serve` given `--port`; cleanup stops every pid recorded in the box's
  `serve.json` / `serve-running/` after checking its command line is a
  `pm serve`. The live board, its records and its API were never touched.
- The product's own guard `lstat`s the password-database home's
  `~/.servicepm/app` in each child (that is the code under test); this QA
  code never lists, reads or writes the real home.
- When a run showed a non-installed copy writing the fake real home, that
  line stopped there: nothing was "confirmed" against the real home.

## A. Real-database guard (`real-db-migration-guard`)

Evidence is a snapshot of every file under the fake user home (SHA-1,
size, mtime; links by target; SQLite `-wal`/`-shm` included) before and
after; "unchanged" means equal snapshots.

### A1. Each non-installed tree, each way of running it (seeded fake home, no PM_DB/PM_HOME)

`NonInstalledCopiesRefused.test_every_tree_every_way`: 7 trees x 7 ways,
49 runs.

| tree | ways | result | evidence |
|---|---|---|---|
| git worktree of the installed repo | `bin/pm task list`, `bin/pm task add`, `python3 -m pmtool status` (cwd the tree), `PYTHONPATH` + `db.connect()`, `PYTHONPATH` + `db.migrate(db.connect())` | exit 2 (or `NotInstalledApp`), "refusing to open your real pm database ~/.servicepm/pm.db from code that is not the installed app" | home unchanged, `pm.db` SHA-1 equal |
| git clone | same | same | same |
| copied tree | same | same | same |
| link to a copied tree | same | same | same |
| tree whose `pmtool` is a link to a copy | same | same | same |
| copy with other code | same | same | same |
| this QA worktree (a worktree of the real repo) | same | same | same |
| every tree above | the incident: `cli.build_parser([], plugins=True)`; `plugins.state.read()` | exit 0, nothing opened | home unchanged |
| copied tree, database at version 3 | `pm task list` | exit 2; message names both `pmtool` paths, "it would upgrade it from schema version 3 to 17" and `PM_DB` | `user_version` still 3 |

### A2. Commands from a non-installed checkout (no PM_DB/PM_HOME)

| path | command | result | evidence | verdict |
|---|---|---|---|---|
| worktree | `pm home status` | exit 0 (reads) | unchanged | pass |
| worktree | `pm home migrate --dry-run` | exit 0, "Would move ~/.claude/pm to ~/.servicepm." | old DB unchanged; SQLite left `pm.db-shm` and an empty `pm.db-wal` next to it (a WAL read; dry-run reads are allowed by README_AGENTS.md) | pass |
| worktree | `pm home migrate`, `pm home migrate --to <temp>` | exit 2, the guard message | unchanged; `--to` folder not created | pass |
| worktree | `pm home migrate --rollback` | exit 2, "there is no migration to roll back" | unchanged | pass |
| worktree | `pm doctor secrets`, `--fix`; `pm plugin info`, `disable` | exit 2, the guard message | unchanged | pass |
| worktree | `pm plugin list`; `pm plugin enable` | exit 0 (reads); exit 2 ("only you can do it", no terminal) | unchanged | pass |
| worktree | `pm serve --status`, `--stop`, `--refresh` | exit 0, "not running" / `null` | unchanged | pass |
| worktree | **`pm plugin doctor`** | exit 0, "mounted: burnup, gitlinks, kb" | **`~/.servicepm/plugins/` and `plugins/status.json` created** | **fail**, `qa-bug-checkout-plugin-doctor-writes-real-home` (P0) |
| copy | every leaf command of the parser but `serve` (bound to a port, above) and `plugin doctor` (above): 166 (`pm -p demo <cmd> x ...`, 6 at a time) | 136 refused by the guard; 5 exit 0 (`home status`, `plugin list`, `qa checklist`, `template list`, `template path`); the rest usage or other errors before any write | unchanged (an earlier run with `plugin doctor` included: `plugins/status.json` created, the only writer) | pass |
| worktree | **`pm serve --port P`** (foreground) | it serves; `/api/projects` answers 400 (the guard message) | **`~/.servicepm/serve-running/<pid>.json` created while it runs** | **fail**, `qa-bug-checkout-serve-writes-real-home` (P0) |
| worktree | **`pm serve --ensure --port P`**, no board running | exit 0: a detached server of the worktree's code is started on the real home | **`serve.json`, `serve.log`, `serve-running/<pid>.json` created** | **fail**, same bug |
| worktree (same code as installed) | `pm serve --ensure --port P` while the installed board runs | exit 0, `restarted: false`: the installed board is reused (same build) | unchanged but for the live board's own `pm.db-wal`/`-shm` | pass |
| copy with other code (unmerged work) | **`pm serve --ensure --port P` while the installed board runs** | exit 0, `restarted: true`: **the installed board (pid 3922) is stopped and the copy's code started on the port (pid 3961)**; every API call now answers 400 "refusing to open your real pm database" | **`serve.json` rewritten, `serve-running/3961.json` created** (3922's removed), `serve.log` written | **fail**, same bug |

### A3. PM_DB / PM_HOME / HOME spelled other ways (from a copied tree, `pm task add`)

`PathTricks`: every row exit 2 with the guard message and the home
unchanged, unless marked.

| trick | result | evidence |
|---|---|---|
| `PM_DB=~/.servicepm/pm.db` (exact) | refused | unchanged |
| `PM_DB=<home>/./pm.db`, `<home>//pm.db`, `<user>/x/../.servicepm/pm.db` | refused | unchanged |
| `PM_DB=~/.servicepm/pm.db` with a literal `~` | refused | unchanged |
| `PM_DB=pm.db` (relative), cwd the home | refused | unchanged |
| `PM_DB` through a symlinked folder; `PM_DB` a symlink to the file | refused | unchanged |
| `PM_DB` a hard link to `pm.db` in another folder | refused (same inode) | unchanged, no `-wal` beside the link |
| `PM_DB=<user>/.SERVICEPM/PM.DB` (other letter case, APFS) | refused | unchanged |
| `PM_DB` the old home's `~/.claude/pm/pm.db` | refused | unchanged |
| `PM_HOME` exact, with a trailing `/`, with `..`, other case (`.ServicePM`); `PM_HOME` + `PM_DB` | refused | unchanged |
| `HOME=<user>/`, `HOME=<user>/./`, `HOME` a symlink to the user folder, `HOME` other case (`USER`) | refused | unchanged |
| a migrated home: old home's `moved.json` names DEST (marker there); no PM_DB, `PM_DB=DEST/pm.db`, `PM_HOME=DEST` | refused | DEST unchanged |
| `HOME` changed to an empty temp folder while the password database's home is the fake home (`s18_guard_pwd.py`); `PM_DB` or `PM_HOME` naming the fake real home | refused | unchanged |
| **`PM_DB=~/.servicepm/backups/pm-old.db`** (an older backup) | exit 2 "no such table: projects", after migrating it | **the backup's SHA-1 changed** |
| **`PM_HOME=~/.servicepm/scratch`** | exit 0 | **`scratch/` and `scratch/pm.db` created inside the real home** |

The last two: **fail**, `qa-bug-guard-misses-real-home-subfolders` (P0):
`install_guard.installed_app` compares the database's folder to the home
folder for equality, so any deeper folder is not real.

### A4. Parse time opens nothing (`ParseTimeOpensNothing`, `ParseTimeNoLink`)

A probe wraps `sqlite3.connect`, then runs `cli.build_parser([],
plugins=True)`, `build_parser(None)`, `build_parser(["serve", "--help"],
lazy=True)`, `cli_index.build()` and `cli.main` for `--help`, `--version`,
no arguments, `task --help`, `kb --help`, `home --help`, `serve --help`,
`-p x --help`, `plugin --help`; then `bin/pm --help`, `task --help`,
`--version` as processes.

| path | home | result | evidence |
|---|---|---|---|
| copy, this worktree, installed | fresh (only the `app` link) | 0 `sqlite3.connect` calls | no file created |
| copy, installed | a v1 database | 0 calls | no file created, still v1 |
| copy, this worktree | no `~/.servicepm` at all, no link | 0 calls | `~/.servicepm` still absent |

### A5. A newer schema (`NewerSchema`)

| path | database | result | evidence | verdict |
|---|---|---|---|---|
| installed | fake real home, v18 (code knows 17), WAL | exit 2 "is at schema version 18, newer than this pm knows (17)" | file and folder unchanged | pass |
| copy | temp `PM_DB`, v18, WAL | exit 2, same message | unchanged | pass |
| installed | **fake real home, v18, rollback journal** | exit 2, same message | **header bytes 18-19 1,1 -> 2,2 (switched to WAL), SHA-1 changed** | **fail**, `qa-bug-newer-schema-db-switched-to-wal` (P1) |

### A6. The installed path still works (`InstalledPathWorks`)

| path | command | result | evidence |
|---|---|---|---|
| installed `bin/pm` on a v0 database | `pm task add` | exit 0 | migrated to v17, `pm.db` SHA-1 changes each write |
| a link to the installed tree | `pm task add` | exit 0 | written |
| installed, `python3 -m pmtool` | `pm task add` | exit 0 | written |
| installed through another letter case (`trees/INSTALLED`) | `pm task add` | exit 0 | written |
| `~/.servicepm/app/bin/pm`; `~/.local/bin/pm` linking to it | `task list`, `task show` | exit 0 | reads the fake real database |
| installed | `pm serve --ensure --port P` | exit 0 | `/api/projects` 200 from the fake real database |

### A7. A test module run by hand (`PlainUnittest`)

`HOME` the seeded fake user home; run in this worktree and in the fake
installed checkout (where the guard would let a test through).

| how | result | evidence |
|---|---|---|
| `python3 -m unittest -q tests.test_db` / `tests.test_secret_columns`, no PM_DB/PM_HOME | OK | unchanged |
| the same with only `PM_DB` naming the real database, or only `PM_HOME` the real home | OK (`tests/__init__.py` isolates when either is unset) | unchanged |
| `python3 -m unittest discover -s tests -p test_db.py` / `-p test_secret_columns.py` (`tests/__init__.py` never imported) | OK (these modules set their own temp `PM_DB`) | unchanged |
| `cd tests; PYTHONPATH=<checkout> python3 -m unittest test_db` (no `tests` package) | OK | unchanged |
| this worktree, both `PM_DB` and `PM_HOME` naming the real home (no isolation) | the guard refuses the tests (exit 1) | unchanged |

## B. Self-restarting board (`board-restarts-itself-when-stale`)

A temp git checkout with a copy of main's code, a temp `PM_DB`/`PM_HOME`,
its own `pm serve --ensure` on a free port, `PM_SERVE_RECHECK_S=0.2`,
`PM_SERVE_SETTLE_S=0.4`. "One record" means: `serve-running/` holds only
`<pid>.json` of the live server, its lock held, and `serve.json` names that
pid and the port (checked after the old server has drained).

| point | path | how | result | evidence | verdict |
|---|---|---|---|---|---|
| B1 hand-over keeps port and token | co | a static file changed on disk | pid 7334 -> 7750 on the same port; the page token is the same; a PUT with the old token 200 | `serve-running/` = [7750.json], `serve.json` pid 7750, `/api/build` stale false, attempts 0 | pass |
| B2 no restart mid-merge (tests in the checkout) | co | `pm merge` with `merge.test_in_checkout` on; the test command samples `/api/info` and `checkout_lock.unsettled` 8 times | all 8 samples the old pid 12301, `unsettled` = "pm merge is working in the checkout"; `board.restarted` true, no error | after: pid 13833 on the merged build, one record | pass |
| B2 no restart mid-merge (tests in a temp worktree, the default) | co | `pm merge`, same sampling | all 8 samples the old pid 10173; `board.restarted` true | after: the merged build, one record | pass |
| B3 broken new build | co | `def (` appended to `routes/core.py` | the old pid 4533 keeps serving; `/api/build` restart_error "the new code exited with status 1: SyntaxError: invalid syntax (pmtool/routes/core.py, line ...)", stale true | one record (the failed successor's gone); `pm serve --ensure` from the broken checkout exits 1 (the CLI itself can't import it), the board stays | pass |
| B3 new build that raises at import | co | `raise RuntimeError('qa boom')` in `routes/core.py` | old server kept; restart_error "RuntimeError: qa boom (pmtool/routes/core.py, line 169)" | one record | pass |
| B4 rolled-back merge ends on the old code | co | `pm merge`, tests in the checkout exit 1 (reset) | exit 2; all 8 samples the old pid 17873 | after the watcher's next checks: same pid, the old build, attempts 0, stale false, restart_error none; one record | pass |
| B5 several merges in a row | co | 3 `pm merge --no-tests`, one after another | pids 20812 -> 22913 -> 23318 -> 23683, each on the build on disk when `pm merge` returned | old servers exited; one record, `serve.json` pid 23683 | pass |
| B5 merges back to back | co | 3 `pm merge --no-tests --no-serve` without waiting (the watcher alone) | pid 14866 -> 17144 on the final build | one record, `serve.json` on it | pass |
| B6 a commit straight on main | co | `git commit` of a new static file, no `pm merge` | pid 5772 -> 6182 on the new build | one record | pass |
| B6 checkout of another branch and back | co | `git checkout -b other`, commit, `git checkout main` within the settle time | no hand-over (pid 4919 kept), ends on main's build, stale false | one record | pass |
| B7 slow request across the hand-over (no long-poll endpoint: a stand-in) | co | an 8 MB static GET read through a 4 KB receive buffer, started before the change, read after | complete, 8388608 body bytes; pid 27408 -> 27412 | the old server drained it before exiting | pass |
| B7 write in flight | co | a PUT /api/prefs held 2.5 s on the database lock while the code changed | PUT 200; no hand-over while it ran (pid 27429), then pid 27432 | one record | pass |
| B7 polling through the hand-over | co | 4 clients, new connection per request, `/api/projects` | 3353 requests, 0 failed | pid 27359 -> 27384 | pass |
| B7 keep-alive across the hand-over | co | an HTTP/1.1 connection opened on the old server, reused after it exited | the reused connection fails (closed at the old server's exit; `http.client` does not retry; browsers resend a request on a reused socket); a new connection writes with the old token (PUT 200) | | pass (observed) |
| B8 `pm serve --ensure` from another worktree (same temp DB) | wt, a linked worktree with one extra static file | `pm serve --ensure --port P` from the worktree while the checkout's board runs | exit 0, `restarted: true`: board pid 4199 -> 4224 on the worktree's build 926ff4cd1378; `serve.json` repo = the worktree; a later change in the checkout leaves the board on the worktree's build; `--ensure` from the checkout moves it back (pid 4313, the checkout's build) | one record at the end | pass (as documented in `server._own_code_is`); triage #92 |
| B8 the same on the (fake) real home from a non-installed copy | copy with other code | see A2 | the installed board replaced by code that refuses every read | | **fail**, `qa-bug-checkout-serve-writes-real-home` |
| B9 serve_presence after each case | | every B row | one live `serve-running/<pid>.json` naming the serving pid once the old server has drained, `serve.json` pid and port match | | pass |

## Bugs filed (Sprint 19, labels qa, bug)

| slug | priority | one line | test |
|---|---|---|---|
| `qa-bug-checkout-serve-writes-real-home` | P0 | `pm serve` / `pm serve --ensure` from a worktree with no PM_DB writes `serve-running/`, `serve.json`, `serve.log` in the real home and replaces the installed board with the worktree's code | `CommandsFromACopy.test_foreground_serve_writes_nothing_in_the_real_home`, `test_ensure_from_a_copy_starts_nothing_on_the_real_home`, `test_ensure_from_a_copy_leaves_the_installed_board_alone` |
| `qa-bug-checkout-plugin-doctor-writes-real-home` | P0 | `pm plugin doctor` from a worktree creates `plugins/status.json` in the real home | `CommandsFromACopy.test_plugin_doctor` |
| `qa-bug-guard-misses-real-home-subfolders` | P0 | a database or `PM_HOME` in a subfolder of `~/.servicepm` (a backup) is opened and migrated by a worktree | `PathTricks.test_database_in_a_subfolder_of_the_real_home` |
| `qa-bug-newer-schema-db-switched-to-wal` | P1 | refusing a newer-schema database in rollback-journal mode rewrites its header to WAL first | `NewerSchema.test_newer_rollback_journal_database_left_as_it_was` |

P0 for the first three by the QA rule that any way a non-installed copy
writes a real home is P0 (the delivered done definition covers the
database; these are files the guard does not cover, which kb
`conv-safety-real-db-board-keychain` attempt 2 had listed as not covered).

Triage (not a bug): #92, `pm serve --ensure` from a worktree moves the
shared board onto the worktree's unmerged code and it then follows the
worktree (documented in `server._own_code_is`).

## Knowledge base

- `board-server-stale-after-merge` attempt 1: outcome **mixed**
  (`--correct`): keep-alive connections are closed by the hand-over
  (clients reconnect), long requests and writes in flight are drained or
  waited for, and `pm serve --ensure` from another worktree moves the board
  onto that worktree's code (and, on a real home, is the P0 above).
- `conv-safety-real-db-board-keychain` attempt 2 (the guard): outcome
  **mixed** (`--correct`): the database guard holds for every tree, way and
  path trick above, except subfolders; the non-database files it listed as
  not covered are written by `pm serve` and `pm plugin doctor`.

## Not covered

- The page itself (Chrome) across a hand-over: covered by the delivery's
  `TestPageInChrome` (PM_BROWSER_TESTS=1), not repeated here.
- A write sent on a keep-alive connection exactly while the old server
  drains (timing); a write on a new connection after the hand-over is.
- The board has no long-poll endpoint; a slow 8 MB download stands in for
  a long request in flight.
- `PM_REAL_HOME_FROM_CHECKOUT` (the override) beyond the delivery's own
  tests.
