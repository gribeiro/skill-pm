- Board header: at 1440 px with a mouse the Inbox, Triage and Requests words
  show again with ordinary content (two-digit counts, the default view
  links). The header's give-way order (`static/nav-room.js`) now hides the
  command button with the other labels (Ctrl+K opens the menu), then takes
  Show closed (only while it is off) and narrows the Project, Squad and
  Sprint pickers to 8rem (a long name ends in an ellipsis, in full in the
  tooltip) before the words; the room is measured from
  the roomiest row, so a row already full before the view links fit no longer
  hides squeezed pickers. The header test checks the rule (all three words or
  none; shown from 1440 px with ordinary content; the order) instead of
  fixed widths.
- Phone: the open Filters disclosure is about one screen (674 px at
  390 x 844, from 1,064): the mark and page links share a wrapping row, the
  pickers go two to a row with their labels above, Views, Display and Simple
  view share a row, the mode switch stays in Settings > Board, and a Close
  filters button sits at its foot (`static/filters-foot.js`,
  `css/880-phone-filters.css`). Esc closes an open Activity drawer first and
  leaves Filters for the next press. With cards selected the selection bar
  is one row (actions scroll sideways, Clear stays in sight) and the floating
  Ask the PM button hides: at 360 x 640 the fixed chrome takes 28 % of the
  screen, down from 50 % (`css/881-phone-selection-bar.css`).
- Board header: the Activity button shows only where the Activity rail can
  open (the Board and a squad's board); on Squads, Roadmap, Insights and
  plugin pages it opened nothing (`static/view-controls.js`, one rule for
  every page, including later ones). The floating Ask the PM button on a
  phone now also shows on Roadmap, Insights and plugin pages, like the Board
  and Squads; Inbox, Triage and Settings still hide it.
