- `pm task relate B duplicate A` when A is already a duplicate of B now
  says "A is already a duplicate of B, so B can't be a duplicate of A
  (that would be a cycle)" instead of suggesting B be a duplicate of itself.
- Marking a parent with open sub-tasks a duplicate is refused, naming the
  open sub-tasks, unless forced (`pm task relate --force`, or "Mark anyway"
  on the board's 409); forced, those sub-tasks become top-level tasks with
  a `parent_set` event (reason `parent marked duplicate`) instead of
  staying under a done duplicate. Done sub-tasks stay as history.
- `pm serve` no longer prints two chained tracebacks when a browser drops
  a request mid-reply (a navigation while a poll is in flight):
  `BrokenPipeError`/`ConnectionResetError` are a normal disconnect, logged
  at debug level only, with no 500 attempted. Other errors still print.
- The detail sheet no longer asks for a transcript for a task without runs
  (it got a 404, which Chrome logged as a console error each time); it asks
  once the Runs table shows (`static/transcript-board.js`).
- One Activity row per board quick edit: the edit's `update`/`status`
  event and its `board_edit` now share an `edit` id
  (`db.update_task(log_extra=)`), and the feed shows only the "You edited
  ... on the board" row (`static/feed-rows.js`), as the Inbox already did.
  `pm log` and the task sheet still list both events.
- Phones: on a squad page the folded sprint strip shows the sprint name
  again ("Board polish", not "B.."); "in this squad" is read out but not
  shown there, and the opened strip still shows it
  (`css/480-qa-fixes-s9-b.css`).
