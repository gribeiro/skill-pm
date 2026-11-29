- Board, design pass 2 (the pipeline): the lanes now start in the first screen
  (at 1440 x 900 they start at y = 407, they were at 785). From 641 px the sprint strip is four short rows, with the
  band as its floor: 24 px tall, full width, in the lanes' order, each segment
  showing its count and name where they fit (the name goes first, then the
  figure, by the segment's own width). While the lanes scroll, the strip
  sticks under the header with only the band in sight, and the Activity rail
  sticks under it (`css/020-sprint.css`, `sprint.js`). The "Sprint stats"
  label is for screen readers only, except on a squad's board.
- Board: the burn-up graph is folded until you open it; your choice is kept as
  before (the "Show the burn-up graph" setting, `burnup` plugin).
- Board: the Needs you strip shows 3 rows at every width, then "Show all N"
  (`needs.js`).
- Board: a card in the Review or Blocked lane no longer repeats the lane's
  name as a badge; the list layout, swimlane rows, the Needs you strip and
  the sheet keep it (`css/040-board.css`).
- Board: a project with no tasks shows "No tasks yet" and "Ask the PM for the
  first ones, or write one yourself." with Ask the PM and New task buttons,
  in place of five empty lane stubs (`board-invite.js`,
  `css/380-board-invite.css`).
- Phone: the In progress lane tab says "In progress" (was "Doing"); the tabs
  are as wide as their names (`phone.js`, `css/090-phone.css`).
