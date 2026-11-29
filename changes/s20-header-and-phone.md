- Board header: at 1440 px with a mouse the Inbox, Triage and Requests words
  show again with ordinary content (two-digit counts, the default view
  links). The header's give-way order (`static/nav-room.js`) now hides the
  command button with the other labels (Ctrl+K opens the menu) and takes Show
  closed (only while it is off) before the words; the room is measured from
  the roomiest row, so a row already full before the view links fit no longer
  hides squeezed pickers. The header test checks the rule (all three words or
  none; shown from 1440 px with ordinary content; the order) instead of
  fixed widths.
