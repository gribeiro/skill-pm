- Atomic claims in the store: `db.write_tx(conn)` runs a read and the writes
  that depend on it in one `BEGIN IMMEDIATE` transaction (nested blocks and
  `with conn:` inside it are savepoints), and `db.update_task(...,
  expect_status=)` changes a task only while its status is still the expected
  one (else `db.Conflict`, nothing written). Two `pm run start` at once on a
  task now give one run and one refusal; sprint start/close, triage
  decisions, rank moves, request updates and closes, prefs, plugin enable and
  a squad lead's exit are written the same way, so a losing racer logs no
  event (`docs/storage.md`, "Making a claim atomic").
