- Board display options: the swimlane rows and the lane order moved from
  `static/display.js` to `static/display-groups.js` (display.js still exports
  every name), so both stay well under the 400-line limit.
- Board keys: one rule for the G keys (G then I Inbox, S Settings, T Triage),
  in `static/go-keys.js`. After G a hint lists the letters for one second; the
  next key always goes to that page, never a card's own key (T transcript,
  S status); Esc or waiting cancels, and any other key works as usual. The
  shortcuts dialog says so.
- Saved views: back and forward re-apply the history entry's view (its
  display options, sprint and the rest), not only its filters.
- Display options: a "Comments" card field hides the comment-count chip.
- Task sheet: opening another task from a dependency link no longer shows the
  previous task's Activity thread while the new one loads.
- Cards: U on a focused sub-task opens its parent, and the card menu has
  "Open parent: <title>" (`static/parent-key.js`); the "Part of" line itself
  stays out of the Tab order so each card keeps one tab stop.
- Archived tasks: "Show" in the Done lane also expands the lane, since
  archived tasks sort last and sat behind its "Show N more" cap; in lanes
  under 340 px the lane's note puts each part on its own line instead of
  ending a line with its separator; and `pm status --all` leaves archived
  done tasks out of its counts like `pm status` (a new "Archived: N done
  tasks left out" line; `--archived` counts them).
- Board edits: a task's change and its `board_edit` event (single edits and
  each task of a batch) are now written in one transaction
  (`db.update_task(..., also_log=(kind, data_fn))`).
