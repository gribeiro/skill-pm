- `pm`'s usage errors (unrecognized arguments, invalid choice, invalid int
  value, ambiguous option; plain and `--json`) no longer repeat a value that
  may be a secret: values the masker masks, values under a flag named like a
  secret (`--password`, `--api-token=`) and random-looking values are shown as
  `[masked]`; flag names, words and slugs stay (`pmtool/usage_mask.py`).
  Other `pm: error:` messages go through the masker too.
- `pm sprint delete NAME [--force]` and `DELETE /api/sprints/<project>/<sprint>`
  delete a planned sprint with no tasks and no updates; a sprint a goal
  request was planned into needs `--force` (`force=1`; the API says 409) and
  the plan then shows it as deleted. The sprint strip offers "Delete sprint"
  for the selected empty planned sprint, asking inline first
  (`pmtool/sprint_delete.py`, `static/sprint-delete.js`).
- Undo of a planned goal request that leaves the sprint made for it empty
  deletes that sprint and says so: "Deleted the empty sprint “NAME” made for
  the plan." (`sprint_deleted` in the undo).
- Inbox: the row of a planned goal request has an "Open sprint" button next to
  Mark read (in the row's Tab stop, 44 px on touch) that shows the sprint on
  the board; the item carries `sprint` while the sprint exists.
- `pm request result` refuses a `goal` while tasks the assistant filed for
  that request are still there, listed in the result or not. The assistant
  runs with `PM_REQUEST=<project>:<id>` and `pm task add` records
  `source: "request:<id>"` in the `task_add` event, which the check reads.
