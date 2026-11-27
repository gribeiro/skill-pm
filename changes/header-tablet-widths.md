section: Fixed
- Board header from 641 to 1023 px (tablets, narrow windows): one row with
  no horizontal overflow (it ran up to 300 px past the window on the board).
  The Project, Squad and Sprint pickers, Show closed and the theme switch
  fold into the Filters disclosure, now shown up to 1023 px; below 768 px
  Inbox, Settings and the command button (and Triage without new items)
  fold there too, as on a phone. A long project or squad name in its picker
  ends in an ellipsis (`css/560-header-tablet.css`, `phone.js`;
  docs/design/direction.md has the table of what shows at which width).
