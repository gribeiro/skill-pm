- `pm request list` lists every request (it stopped at the newest 50 with no
  note, though the board's Requests panel says it shows them all);
  `--limit N` keeps the newest N and says how many it left out (`more` in
  `--json`).
- `pm request close` always has its own Activity feed row and Inbox item
  ("Request 1 closed as planned"), also when the request already had that
  status (closing as planned a request the assistant planned had no row at
  all): its `request_update` event carries `via: "close"` and the status.
