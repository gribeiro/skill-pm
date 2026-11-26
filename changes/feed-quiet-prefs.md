- The Activity feed no longer shows preference writes (such as saving display options), inbox read
  state or favourites reordering, and those events no longer make the board refetch; they are still
  in the event log and `pm log`. Modules mark such kinds with `eventKind(k, { quiet: true })`.
- Request events refresh only the Requests panel instead of the whole board (`eventKind(k, { board:
  false })`); tasks a request files still appear through their own `task_add` events.
- `GET /api/events` takes `skip=` (comma-separated kinds to leave out before `limit` applies).
