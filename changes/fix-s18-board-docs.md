- `PM_ROADMAP` and `PM_INSIGHTS` only ever narrow: they make the product
  owner run or the Insights analyst of a process pm started for that run
  (or of your own terminal); the PM, a worker, the request assistant or a
  sub-agent that sets one only reads (`roadmap.caller`, `insights_store.caller`).
- Header: once a view link gives way, no narrower link after it shows, and
  the current page's link always shows, so the links never jump between
  views (`static/nav-room.js`).
- Text that does not fit ends at a whole word, with the whole text on hover
  and for screen readers: the sprint's name on a phone (which now wraps to
  a second line first), the sprint update line and Triage's task names
  (`static/word-fit.js`, shared with the theme gallery).
- On a phone, the command menu's "Show requests to the PM" opens Ask the PM
  with your requests, instead of doing nothing.
- README, README_AGENTS and CONTRIBUTING match the board after the design
  pass (shortcut groups, where the mode switch is, Settings > Board,
  Needs you).
