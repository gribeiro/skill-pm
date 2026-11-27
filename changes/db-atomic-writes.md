- Atomic claims in the store: `db.write_tx(conn)` runs a read and the writes
  that depend on it in one `BEGIN IMMEDIATE` transaction (nested blocks and
  `with conn:` inside it are savepoints), and `db.update_task(...,
  expect_status=)` changes a task only while its status is still the expected
  one (else `db.Conflict`, nothing written). Two `pm run start` at once on a
  task now give one run and one refusal; sprint start/close, triage
  decisions, rank moves, request updates and closes, prefs, plugin enable and
  a squad lead's exit are written the same way, so a losing racer logs no
  event (`docs/storage.md`, "Making a claim atomic").
- A write-contention test in the suite (`tests/test_db_contention.py`): 12
  writer processes and a polling reader on a temp database in the shipped
  configuration; it fails on any `database is locked`, a missing or doubled
  event, or a p95 write latency over 500 ms, and shows that it does fail
  with the busy timeout at 0.
- Connection settings made explicit (`docs/storage.md`, "Connection
  settings"): the busy timeout is `db.BUSY_TIMEOUT_S` (10 s), `synchronous`
  is `NORMAL` under WAL, and the board server runs a bounded `PRAGMA
  optimize` on a request's connection once an hour.
