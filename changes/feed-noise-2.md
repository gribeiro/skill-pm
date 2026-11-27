- Activity feed: one row per thing that happened. A relation logged on both
  tasks shows once; saved views and favourites are quiet like preferences; a
  request to the PM shows its steps (asked, the assistant asked you, filed N
  tasks, answered, failed, the PM replied, closed or reopened) instead of
  "assistant run updated" rows; transcript records, a squad lead's pid and
  running/stopped bookkeeping and empty project saves no longer add rows.
  A kind's `eventKind(k, { feed(d, ev) })` leaves single events out of the
  feed only (`static/feed-rows.js`, `inFeed()` in `feed.js`).
- Task sheet: its Activity thread no longer lists inbox read/snooze or other
  quiet events: `GET /api/tasks/<project>/<slug>` takes `skip=` like
  `/api/events`, and the sheet and the poll pass the quiet kinds.
