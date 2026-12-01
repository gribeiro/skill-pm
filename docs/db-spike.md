# Spike: is SQLite good enough, or should we migrate to Postgres?

**Decision: stay on SQLite.** Look at Postgres again only if one of these
happens: (a) users ask for one board shared between machines, or for a
hosted board; or (b) the contention test in the suite (follow-up 1) shows a
`database is locked` error, or p95 write latency above 500 ms, with 24
writers at one write per second each in the shipped configuration.

Date: 2026-11-27. Task `db-postgres-spike`, Sprint 15. Schema v11. macOS,
Python 3.15.2 with SQLite 3.54.1, and Apple's `/usr/bin/python3` 3.9.6 with
SQLite 3.43.2. Throwaway measurement script: `scripts/spike/db_bench.py`.

## Why

1. **Write contention isn't a problem now, and it won't be one for
   Sprint 17.** The store has used WAL and a 10 s busy timeout since its
   first commit (`4c0ad8c`). In 838 commits, 15 sprints, the QA reports, the
   CLI, the server log and the code, there is no record of a `database is
   locked` error and no retry written to work around one. I measured 2 to 24
   writer processes running real `pmtool.db` writes as fast as they could
   (each write opened its own connection, as a `pm` command does), plus a
   polling board server, on a machine at load average 20 to 31. They made
   about 750 to 1,100 writes per second with **zero busy errors**. p95
   latency was 7 ms with 2 writers, 16 to 70 ms with 6 to 12, and 77 to
   112 ms with 24. The real board's busiest 10 seconds had 40 events
   (4/s), and its busiest minute had 50. Sprint 17 adds host sessions and a
   heartbeat on every command, which roughly doubles the writes. With 24
   such writers (one write per second each, with heartbeats) p95 was
   94 to 103 ms, and 48 writers still had no errors. Postgres buys real
   concurrent writers, but we are about 200 times below the point where
   SQLite's single writer would matter.
2. **The races we do have are in our code, and Postgres wouldn't remove
   them.** Several helpers read, decide and then write in separate
   statements. `db.update_task` reads the task outside the transaction, and
   `runs.start_run` checks for an open run, then inserts. The Python
   `sqlite3` module starts a transaction only at the first write. I ran a
   claim built that way with 6 or 12 processes racing for the same task, 100
   times. It had **more than one winner in 95 and 99 of the 100 rounds**
   (all 12 won in some), with a duplicate `status` event. Sprint 17's
   PM-role claim has to be atomic, and this is the same pattern. A guarded
   claim fixes it: `BEGIN IMMEDIATE` plus `UPDATE ... WHERE status =
   'backlog'`, checking `rowcount`. It gave exactly **one winner in every
   one of 200 rounds** with 6 and 12 racers. Postgres at its default READ
   COMMITTED isolation would have the same bug with the same code. The fix
   is a transaction helper (follow-up 2), on either database.
3. **What will get slow is reading, and Postgres would make it slower.** The
   board's full refresh and `pm status` load every task of the project,
   archived ones included. They also run about 3 SQL statements per task
   (deps, children, relations: an N+1 pattern), and about 6 per task for
   `/api/squads`. Each statement is cheap in-process. In a profile of
   `/api/tasks` on a 3,289-task board, SQLite `execute` + `fetchall` took
   80 ms of 254 ms, about 8 µs per statement. The rest was Python. With a
   server database, each statement becomes a round trip over a socket
   (typically tens of µs on the same machine; not measured here). That
   would add time on top of the 10,000 to 400,000 statements these calls
   make on a large board. The fix is batching the reads and not sending
   archived tasks on every refresh (follow-ups 3 to 5). Both are cheaper
   than a migration, and needed on either database.
4. **Postgres costs us constraints the product was built on.** Today the
   install is one command, needs nothing but Python 3.9+, and runs no
   service ("neutral home only, no always-on service" is the user's stated
   Sprint 17 choice). Postgres needs all of these:
   - A server to install, start, upgrade and keep running.
   - A driver (`psycopg`), which is the first third-party dependency.
   - Credentials, which have to be stored somewhere.
   - `pg_dump` in place of the backup API, which `pm project rename` and
     `pm doctor` use today.
   - A tested migration of every user's existing data.
   - A test suite that needs a live server. Today the suite creates
     hundreds of throwaway files: 233 `db.connect(` calls in 114 test
     files, and up to 8 agents run it at once.
   - Plugins get a raw `sqlite3` connection (`ctx.conn`, `hctx.conn`,
     `req.conn`), so third-party plugin SQL would break.

   No present or planned need requires it. Several machines sharing one
   board is not a stated goal. Sprint 17's "one database, several hosts" is
   several processes on **one machine**, and SQLite handles that case well.
5. **The knowledge base doesn't need Postgres either.** FTS5 is built into
   both SQLite builds checked here: Homebrew's 3.54.1 and Apple's 3.43.2,
   the one under the oldest supported Python. Sprint 16 asks for plain-text
   search, so FTS5 is optional anyway. `json_extract`, `ON CONFLICT` upserts
   and `RETURNING` also work on both builds.

**What would change the answer:**
- Several machines, or users, writing to one board. SQLite over a network
  file system is unsafe, and a shared board needs a server.
- A hosted or multi-tenant ServicePM.
- A need for push notifications across processes (Postgres `LISTEN/NOTIFY`)
  that the 2 s events poll can't meet.
- The contention test crossing the threshold in the decision line.

None of these is on the roadmap in the READMEs, the docs or Sprints 16
and 17.

## Options compared

| Option | Effort | Risk | What it buys | What it rules out |
|---|---|---|---|---|
| Stay as is | none | Races in read-then-write helpers stay. The board slows down as tasks pile up. | nothing new | nothing |
| **Stay and tune (recommended)** | Small: follow-ups 1 to 6, each a day or less | Low. The only migration is one additive index. | Atomic claims for Sprint 17, a contention guard in the suite, a board that stays fast at 10 to 50 times today's size | nothing: a later backend switch gets easier, because reads are batched behind fewer functions |
| Storage interface now, SQLite only | Medium/large: 221 `execute` call sites in 30 modules, 53 `with conn:` blocks, the plugin `conn` API | Medium: a big refactor for no user-visible gain | the option of a second backend | nothing, but it spends a sprint on a need nobody has |
| Optional Postgres backend | Large: everything in the "only if we migrate" list below, plus keeping two backends tested | High: two code paths and twice the test matrix. The dependency is optional, so the Postgres path gets less testing. | shared boards between machines | stdlib-only for the users who choose it, and the one-command install |
| Full migration to Postgres | Largest | High: every user's data moved, and an always-on service | the same, for everyone | stdlib-only, no-service, the per-machine file, the cheap throwaway DBs the tests and workers rely on |

SQLite features a port would have to change (counts in `pmtool/`, from
`grep`):
- The `?` paramstyle in all 221 `execute`/`executemany` calls.
- `rowid` ordering, used as a tiebreak: 23 sites in 11 files.
- `lastrowid`: 9 sites.
- `PRAGMA`: 19 sites (`user_version` drives migrations; `table_info`,
  `foreign_key_list`, `foreign_key_check`, `integrity_check`,
  `defer_foreign_keys`, `wal_checkpoint`, `database_list`).
- `sqlite_master`: 4 sites.
- `json_extract` on event data: 8 sites in 4 files. Postgres has `->>`, but
  `data` is TEXT, so it would need a cast or a `jsonb` column.
- `ON CONFLICT` upserts: 3 sites. The syntax is the same in Postgres.
- `INSERT OR IGNORE`: 2 sites.
- `strftime` in SQL: 8 sites, in migration v7.
- The backup API: 2 sites.
- `executescript` for migrations.
- `sqlite3.Error`, `IntegrityError` and `OperationalError` caught in 3
  modules. The CLI turns any `sqlite3.Error` into exit 2.
- Booleans stored as INTEGER, timestamps as ISO-8601 TEXT compared as
  strings, and `REAL` ranks.

## Follow-up tasks

### Do regardless

1. **`db-contention-test`: a write-contention test in the suite** (P1).
   Add `tests/test_db_contention.py`. It starts 12 processes that each make
   50 writes through `pmtool.db` (notes, status moves, events, new tasks),
   while another process polls `list_events(since=)` and `list_tasks`, all
   on a temp DB. It asserts that there is no `sqlite3.OperationalError` and
   that every write's event is present exactly once. It also records the
   p95 write latency, and fails above 500 ms (the threshold in the decision
   line). `scripts/spike/db_bench.py contend` is the starting point.
   *Done when:* the test passes in `CHECK_JOBS=4 scripts/check.sh`, takes
   under 15 s, and fails when the busy timeout is set to 0 (shown once in
   the report).
2. **`db-atomic-writes`: a write transaction helper and atomic
   check-then-write** (P0, before `host-presence-pm-role`).
   - Add `db.write_tx(conn)`, a context manager that runs `BEGIN
     IMMEDIATE`, commits on success and rolls back on error, so a read and
     the write that depends on it share one transaction.
   - Use it in `runs.start_run`, where the open-run check and the insert
     race today.
   - Give `update_task` an optional `expect_status=`, applied as `WHERE
     status = ?`, which raises when the row has changed.
   - Document `write_tx` in `docs/storage.md` as the only way to write a
     claim, so the Sprint 17 PM-role claim uses it.

   *Done when:* there are tests where 12 racing processes × 100 rounds give
   exactly one winner per round (the `claim --pattern guarded` result
   above); two concurrent `pm run start` calls on one task give one run and
   one refusal; and `scripts/check.sh` passes.
3. **`db-batch-task-reads`: remove the N+1 queries behind the board and
   `pm status`** (P1).
   - Load deps, children and relations for a whole project in one query
     each: `db.list_tasks` / `_task_dict`, `relations.decorate`.
   - Do the same for `archive.mark` and `squads.board_rows`.
   - Keep each function's output the same.

   *Done when:* a test using `set_trace_callback` shows that `list_tasks`
   on 200 tasks runs under 15 statements (it runs about 600 today), and so
   do `GET /api/tasks` and `/api/squads`; on the 10× benchmark board
   (3,289 tasks), `/api/tasks` and `pm status` are at least 3 times faster
   than the numbers in the evidence below, measured with `db_bench.py
   queries`; and the existing tests pass unchanged.
4. **`db-events-kind-index`: an index for event lookups by kind** (P2).
   Migration v12 (or the next free number) adds `CREATE INDEX
   idx_events_kind ON events(project, kind, id)`. Today
   `push_paused`, `status_history`, the `json_extract` lookups in
   requests/comments and the inbox feed scan every event of the project.
   On the 50× board (107k events), "latest push_failed" went from 60 ms to
   under 0.1 ms with this index.
   *Done when:* the migration is in and covered by
   `tests/test_secret_columns.py` and the migration tests; `EXPLAIN QUERY
   PLAN` in a test shows `idx_events_kind` for `push_paused`; and the PM
   backs up the DB before merging.
5. **`board-refresh-without-archived`: don't send archived tasks on every
   refresh** (P2). `poll.js` asks for `/api/tasks?archived=1` on every
   non-task event, so the payload grows with the project's whole history:
   0.6 MB today, 6 MB at 10×, 30 MB at 50×. Fetch archived tasks once, or
   on demand for search, links and the command menu (`archive.js`), and
   keep the lanes on `archived=0`.
   *Done when:* a full refresh on the 10× board sends only non-archived
   tasks; search, links and the command menu still find archived tasks
   (tests); and the board looks the same in the screenshots.
6. **`db-connection-pragmas`: settle the connection settings** (P2).
   - Make `busy_timeout` explicit, as a named constant.
   - Set `synchronous = NORMAL`, which is safe with WAL: a power cut can
     lose the last commits but can't corrupt the file.
   - Run `PRAGMA optimize` when long-lived connections (the server)
     close.
   - Record each setting and its reason in `docs/storage.md`.
   - Don't change the isolation mode globally. `write_tx` (follow-up 2)
     covers the places that need it.

   I couldn't show a throughput gain from `synchronous = NORMAL` on this
   loaded machine (12 writers, current vs NORMAL, 3 runs each:
   1,088/764/791 vs 1,250/776/1,034 writes/s). The change is for tidiness
   and fewer fsyncs, so it is P2.
   *Done when:* `db.connect` sets the pragmas; a test reads them back;
   `db-contention-test` still passes; and `docs/storage.md` explains them.
7. **`home-not-on-network-fs`: refuse a database on a network or synced
   folder** (P2, with `standalone-home`). Sprint 17 moves the database to a
   neutral home the user can relocate (`PM_HOME`, `PM_DB`). SQLite in WAL
   mode isn't safe on network file systems, and cloud-sync folders (iCloud
   Drive, Dropbox) can corrupt a database that is open.
   *Done when:* `pm doctor` (and `pm home status`, if it lands) warns when
   the database is on a network mount or inside a known sync folder, with
   a test that fakes both.
8. **`plugin-conn-contract`: say what `conn` is in the plugin API**
   (P2). Document in `docs/plugins/authoring.md` that `ctx.conn`,
   `hctx.conn` and `req.conn` are `sqlite3` connections. Plugins should
   call `pmtool` functions or `api.*` instead of raw SQL, and should keep
   writes inside `db.write_tx`.
   *Done when:* the authoring guide says so and the hello example plugin
   follows it.

### Only if we migrate

File these only when a "what would change the answer" condition is met.

- **`storage-interface`**: move all SQL behind store functions (the 221
  call sites), and remove `rowid`, `lastrowid`, `PRAGMA` and `sqlite_master`
  uses from module code. *Done when:* no module outside `pmtool/store/`
  calls `execute`.
- **`pg-schema`**: a Postgres schema and migration runner equivalent to
  v1 to v11+:
  - identity keys instead of AUTOINCREMENT;
  - `boolean`, `timestamptz` and `jsonb` for events' `data`;
  - explicit ordering columns instead of `rowid`;
  - a `schema_version` table instead of `user_version`.

  *Done when:* the same unit tests pass against both backends.
- **`pg-driver-optional`**: `psycopg` as an optional extra, a DSN kept in
  the secrets store, and a clear error when it is missing. *Done when:*
  `pip install` without the extra still gives a working SQLite `pm`.
- **`pg-data-migration`**: `pm db migrate --to postgres`, which copies,
  verifies (row counts and table hashes), keeps the SQLite file and can roll
  back. *Done when:* a populated temp DB migrates and gives identical
  `pm status --json` output.
- **`pg-tests`**: run the suite against a throwaway Postgres server, one
  database per test process. *Done when:* CI runs both backends.
- **`pg-backups`**: replace the backup API uses (`pm doctor`, `pm project
  rename`) with `pg_dump`/restore. *Done when:* both commands work on
  either backend.
- **`pg-plugins`**: a backend-neutral plugin data API, and a deprecation
  path for plugins that use the raw `conn`.

## Evidence

### How the database is used today

- `db.connect` (`pmtool/db.py`):
  - `sqlite3.connect(path, timeout=10)`, so the busy timeout is 10 s;
  - `PRAGMA foreign_keys = ON` and `PRAGMA journal_mode = WAL`;
  - `synchronous` left at its default (FULL);
  - the Python default isolation: a deferred `BEGIN` issued just before the
    first INSERT/UPDATE/DELETE.

  Migrations run on every connect: one `PRAGMA user_version` read, and
  each pending step in its own transaction.
- Each write function wraps its writes and an event in `with conn:`, as
  one short transaction. Reads and validation happen before the transaction
  starts. That is what makes read-then-write races possible (see the claim
  test).
- Writers:
  - every `pm` command (the PM, each worker, each squad lead, the request
    assistant's `pm` calls), with one connection per process;
  - the board server (`ThreadingHTTPServer`, one connection per request),
    with the board polling `/api/events?since=` every 2 s per open tab and
    refetching tasks, sprints and squads after non-task events;
  - plugin hooks (`HookContext.conn`, a fresh connection in the hook
    thread);
  - `pm project rename` (one `BEGIN IMMEDIATE` transaction, with a backup
    first);
  - `pm doctor secrets --fix` (backup, then `wal_checkpoint(TRUNCATE)`).
- `pm merge` locks are file locks (`fcntl`, one `merge-<project>-<ref>.lock`
  per ref next to the DB). They serialise git work, not the database.
- On a lock timeout the CLI would print `pm: error: database is locked` and
  exit 2. There is no retry anywhere, and none has been needed.
- History searched:
  - `git log` (838 commits) for locked, busy, sqlite, WAL, race,
    concurrency, retry and atomic: nothing database-related. The only race
    fixes were in test ports, server pids and git lock files (`e5214b3`,
    `ab45136`).
  - `git log -S"database is locked"`: none.
  - `docs/qa/` for Sprints 9 to 13: none.
  - `~/.claude/pm/serve.log`: no `OperationalError`.
  - `docs/squads-spike.md`: concurrent writers by leads "not tested here.
    That is SQLite locking, which `pm` already relies on with parallel
    workers."

### Size and growth

A read-only backup copy of the real store was taken (since deleted). It had
2.09 MB, schema v11 and one project. Rows: 337 tasks, 2,580 events, 148
deps, 62 triage, 56 request messages, 41 comments and 17 sprints. Events
make up 815 KB of the pages and tasks 618 KB. Transcripts are files outside
the database (6 MB in `transcripts/`, 6.7 MB in `requests/`). The database
holds only `run_transcript` events (44).

The board covers 42 hours of very intense use: Sprints 1 to 15. Sprints 9
to 14 averaged about 40 tasks and about 320 events each.

| Pace | Tasks / year | Events / year | DB size / year (measured on a scaled copy) |
|---|---|---|---|
| Today's (about 8 sprints a day) | ~70k | ~540k | ~300 MB (200× copy: 65.6k tasks, 429k events, 296 MB) |
| One sprint a day | ~15k | ~117k | ~75 MB (50× copy: 16.4k tasks, 107k events, 74 MB) |
| One sprint a week | ~2k | ~17k | ~10 to 15 MB (10× copy: 3.3k tasks, 22k events, 15 MB) |

SQLite handles any of these sizes. What grows with them is the cost of
reads that load every task (next section).

Scaled copies: `db_bench.py scale` clones every task, with its deps,
events and comments, K times into the same project. Tasks whose slug
already contains `-x` were not cloned, so 10× has 3,289 tasks, not 3,370.

### Slowest reads (board refresh and `pm status`)

Each call went through HTTP to an in-process `BoardServer`, or through
`cli.main` for the `pm` rows. The times are medians on a machine at load
average 20 to 31 on 10 cores, so they are noisy. An unloaded in-process
`/api/tasks` at 10× took 197 ms, against the 669 ms shown below.

| Call | 1× (337 tasks) | 10× (3.3k) | 50× (16.4k) | 200× (65.6k, 1 run) |
|---|---|---|---|---|
| poll `/api/events?since=` (no news) | 8 ms, 7 stmts | 35 ms | 25 ms | 64 ms |
| `/api/tasks?archived=1` | 68 ms, 1,021 stmts, 0.6 MB | 669 ms, 9,877 stmts, 6 MB | 2.5 s, 49k stmts, 30 MB | 21.5 s, 197k stmts, 122 MB |
| `/api/squads` | 65 ms, 2,045 stmts | 983 ms | 3.2 s | 15.7 s, 396k stmts |
| `/api/inbox` | 69 ms | 526 ms | 1.5 s | 6.3 s |
| `/api/sprints` | 3 ms | 3 ms | 3 ms | 9 ms |
| `pm status` (in-process) | 124 ms, 1,224 stmts | 751 ms | 1.7 s | 5.5 s |
| `pm next` (in-process) | 71 ms | 710 ms | 1.7 s | 5.2 s |

- The poll itself stays cheap at every size. The refresh, `pm status` and
  `pm next` grow with the number of tasks, and the statement counts show
  why: about 3 statements per task for tasks, 6 for squads.
- The slowest single statements at 50× were:
  - the project's tasks with the priority `CASE` sort: 226 ms
    (`idx_tasks_project` + temp B-tree);
  - `status_history` with up to 900 ids `IN (...)`: 147 ms;
  - the events `kind IN (...)` / `MULTI-INDEX OR` lookups: 54 to 78 ms.

  All of them use an index on `project` and then filter by `kind`, or
  json-decode `data`.
- `idx_events_kind (project, kind, id)` took "latest push_failed" from
  60 ms to 0.0 ms on the 50× copy. It didn't help `status_history` (36 →
  45 ms; that query fetches 2k rows either way).
- No query scans a whole table without an index, apart from `sqlite_master`
  existence checks (sub-millisecond).

### Write contention

`db_bench.py contend`: a fresh temp DB with 300 tasks and 3,000 events. N
writer processes ran for 8 to 10 s. Each operation opened a connection,
did one real write and closed the connection. The mix was 50% notes
(`update_task`), 30% `log_event`, 15% status moves and 5% `add_task`. A
poller process ran a `BoardServer` and did the board's poll and refresh
every 0.5 s (2 s for the paced runs). Latency covers connect + write +
close, without Python start-up: a real `pm` command adds about 130 to
250 ms of start-up.

| Variant | Writers | Writes/s | p50 | p95 | p99 | max | Busy errors | Poll p95 / refresh p95 |
|---|---|---|---|---|---|---|---|---|
| current (WAL, 10 s, deferred) | 2 | 736 | 1.5 ms | 7 ms | 24 ms | 142 ms | 0 | 12 / 78 ms |
| current | 6 | 1,048 | 1.6 | 16 | 96 | 582 | 0 | 13 / 107 |
| current | 12 | 765 to 1,088 (4 runs) | 1.3 to 2.4 | 28 to 71 | 176 to 272 | 1.1 to 4.8 s | 0 | 7 to 34 / 113 to 507 |
| current | 24 | 1,105 | 2.3 | 77 | 599 | 5.3 s | 0 | 18 / 111 |
| normal (+ synchronous=NORMAL) | 12 | 759 to 1,250 (4 runs) | 1.7 to 2.6 | 32 to 71 | 155 to 258 | 1.2 to 2.4 s | 0 | 9 to 11 / 140 to 282 |
| normal | 24 | 846 | 3.0 | 104 | 616 | 3.0 s | 0 | 326 / 313 |
| immediate (+ BEGIN IMMEDIATE) | 12 | 752 | 2.5 | 51 | 199 | 2.1 s | 0 | 26 / 467 |
| immediate | 24 | 739 | 2.7 | 112 | 599 | 3.7 s | 0 | 1,099 / 801 |
| delete (rollback journal, no WAL) | 12 | 320 | 4.5 | 157 | 734 | 2.0 s | 0 | 31 / 924 |
| delete | 24 | 304 | 6.9 | 412 | 1,441 | 4.0 s | 0 | 58 / 1,194 |
| t1 (busy timeout 1 s) | 12 | 883 | 2.1 | 56 | 265 | 1.0 s | 0 | 13 / 174 |
| t1 | 24 | 882 | 2.9 | 123 | 491 | 1.1 s | **16** | 9 / 233 |
| t0 (busy timeout 0) | 6 / 12 / 24 | 513 / 526 / 408 | | | | | **7,922 / 18,653 / 33,608** | |
| current, paced 1 write/s + heartbeat | 12 (2 runs) | 12.5 | 4.2 to 4.3 | 50 to 61 | 66 to 76 | 80 ms | 0 | 6 to 30 / 79 to 318 |
| current, paced + heartbeat | 24 (3 runs) | 22 to 25 | 3.5 to 6.1 | 94 to 1,022 | 178 to 2,999 | 3.3 s | 0 | 45 to 68 / 100 to 165 |
| current, paced + heartbeat | 48 | 49 | 3.9 | 198 | 264 | 386 ms | 0 | 9 / 77 |

What these show:
- Writers collide constantly: t0 counts 8k to 34k lock collisions in 8 s.
  The 10 s busy timeout absorbs all of them. A 1 s timeout already lets 16
  through at 24 flat-out writers.
- WAL is worth 2.4 to 3.6 times the throughput and 2 to 5 times lower
  p95 compared with the rollback journal, and it keeps the board's reads off
  the writers' backs.
- `synchronous = NORMAL` and `BEGIN IMMEDIATE` made no difference I can
  separate from the machine's noise.
- The tails (p99, max of seconds) come from processes descheduled on an
  overloaded machine, as well as lock waits. One paced 24-writer run had a
  p95 of 1,022 ms. Its two repeats had 94 and 103 ms, and the 48-writer run
  after it had 198 ms.

### Atomic claims

`db_bench.py claim`: R tasks. For each one, N processes wait at a barrier
and then claim it.

| Pattern | Racers | Rounds | Rounds with >1 winner | Most winners in a round | Rounds with duplicate status events |
|---|---|---|---|---|---|
| read, then `update_task` (today's helpers) | 6 | 100 | 95 | 6 | 89 |
| read, then `update_task` | 12 | 100 | 99 | 12 | 96 |
| `BEGIN IMMEDIATE` + conditional `UPDATE` | 6 | 100 | 0 | 1 | 0 |
| `BEGIN IMMEDIATE` + conditional `UPDATE` | 12 | 100 | 0 | 1 | 0 |

### Planned work (Sprints 15 to 17)

- **Sprint 16, knowledge base** (`kb-design-store`, running): an
  append-only entry and attempt history, plain-text search, standard
  library only, and maybe a v12 migration. That is small, append-mostly
  rows. FTS5 is available if ranking ever needs it.
- **Sprint 17, standalone ServicePM**:
  - `standalone-home`: one database in a neutral home for every host, moved
    with the backup API.
  - `host-presence-pm-role`: a heartbeat row per host session on every
    `pm` command, and a PM-role claim where two fallback claimants race and
    one must win atomically.
  - `task-model-routing`.

  All of this is several local processes on one file, which is the case
  measured above. The claim needs follow-up 2. The heartbeats are an
  upsert per command and fit the paced runs with heartbeats.
- **Themes**: no database impact.

## What I couldn't measure

- **Postgres itself.** Per the brief, nothing was installed. The
  per-statement round-trip cost is an estimate from general knowledge, not
  measured here.
- **Clean numbers.** Up to 8 agents shared the machine (load average 20 to
  31 on 10 cores), so absolute latencies and tails are pessimistic and
  noisy. Compare the variants with each other, not with a target.
- **Other platforms and disks.** Only macOS/APFS was measured. Linux,
  Windows, or a slow or encrypted disk would differ, especially in fsync
  cost and therefore in what `synchronous=NORMAL` buys.
- **The real multi-host mix.** A real Claude Code + Codex + Antigravity
  setup on one board in Sprint 17 can't be measured until it exists. The
  benchmark's writers are synthetic and skip Python start-up.
- **Network and sync folders.** SQLite on a network or cloud-synced folder
  wasn't tried. The documented guidance is not to do it, so follow-up 7
  guards against it instead of testing it.
- **The full write path.** Plugin hooks firing on every event weren't
  included in the contention runs (`PM_NO_PLUGINS=1`). Neither was the
  masking cost on very large texts. `text_mask` runs on every write in the
  benchmark, but on short strings.
- **Growth beyond the projections.** The year projections extrapolate 42
  hours of one very busy project. The scaled copies duplicate today's mix
  of tasks and events rather than modelling how it changes.

## Reproducing

All commands refuse the real store (`~/.skillpm/pm.db`, and the older
`~/.servicepm/pm.db` and `~/.claude/pm/pm.db`). Point them at a copy or a
temp path.

```sh
python3 scripts/spike/db_bench.py stats COPY.db
python3 scripts/spike/db_bench.py scale COPY.db x10.db 10
python3 scripts/spike/db_bench.py queries x10.db --project servicepm
python3 scripts/spike/db_bench.py contend --writers 12 --seconds 8 --variant current --dir /tmp/bench
python3 scripts/spike/db_bench.py contend --writers 24 --think-ms 1000 --heartbeat --poll-ms 2000 --dir /tmp/bench
python3 scripts/spike/db_bench.py claim --racers 12 --rounds 100 --pattern current --dir /tmp/bench
```
