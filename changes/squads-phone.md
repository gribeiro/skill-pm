- The Squads page and a squad's own page on a phone (640 px and under): a row's state action
  (Answer, Resume, Start, See why) grows to the row's free width beside Messages, Stop and Archive,
  as in the design's phone mock, and on a squad's page the actions sit on their own line under the
  title with the state's action growing the same way. "Ask the PM about squads" in the no-squads
  state is 44 px tall on phones and touch screens. On a squad's page, "2 commands refused" in the
  lead panel's facts line is now a button: a tap (or Enter) shows the refused commands' names on a
  line under the facts ("Refused: ..."), which were only in a tooltip, out of reach of a finger;
  above 640 px it looks as before. Nothing else moves above 640 px (`css/876-squads-list.css`,
  `css/877-squad-page-head.css`, `static/squad-page-head.js`).
