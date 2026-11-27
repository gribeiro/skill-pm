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
