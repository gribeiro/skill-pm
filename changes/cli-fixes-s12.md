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
