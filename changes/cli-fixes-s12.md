- `pm request list` lists every request (it stopped at the newest 50 with no
  note, though the board's Requests panel says it shows them all);
  `--limit N` keeps the newest N and says how many it left out (`more` in
  `--json`).
- `pm request close` always has its own Activity feed row and Inbox item
  ("Request 1 closed as planned"), also when the request already had that
  status (closing as planned a request the assistant planned had no row at
  all): its `request_update` event carries `via: "close"` and the status.
- After `pm request close` nothing says "The PM replied" unless the PM did:
  the close's note ("Closed as planned.") stops the request waiting but is
  not a reply, so the Inbox item no longer ends "The PM replied", `pm_heard`
  is null and `pm_replies` leaves it out (the thread still has it, kind
  `close`).
- README: Settings > Milestones says Move up / Move down reorder them, and
  the JSON API table lists every registered route (it lacked the milestone
  move, `GET /api/build`, `GET`/`PUT /api/plugins`, the task rank route and
  the plugin mount `/api/x/<plugin>/...`); `tests/test_readme_api.py` checks
  the table against `routes.table()` and the built-in plugins' manifests.
- One rule for duplicates in every count: only a duplicate that is done is
  left out, a reopened one counts again (`db.done_duplicate()`, and
  `doneDuplicate()` in `static/sprint.js`). Milestone progress, `pm stats`
  and Insights left a reopened duplicate out while the sprint strip and the
  burn-up counted it; `pm sprint show`/`list` counted a done duplicate as
  done (now left out, with "N duplicates left out" and `duplicates` in
  `--json`).
