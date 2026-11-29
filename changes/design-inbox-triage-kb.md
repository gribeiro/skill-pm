- Board design pass 2, Inbox, Triage and Knowledge: an Inbox row has one
  unread mark, the dot (read out as "Unread"), instead of a dot and a "New"
  word; a merged task in a roll-up is read out as "Unread" too, not "New".
  The "Waiting on you (12)" label is for screen readers only (the line under
  the title already says it), and a row's sentence and time share one line.
  Knowledge list titles are in the text colour, with the accent only on hover
  and focus, and the kind ("Problem", "Page") moves from a badge beside the
  title into the row's meta line. An entry's kind, slug, tags and "Added by
  ..., updated ..." are one meta line. Triage rows' "Found during" link is
  quiet (muted) until hovered or focused (`inbox-rows.js`, `inbox-view.js`,
  `css/310-inbox.css`, `css/320-triage.css`, the kb plugin).
