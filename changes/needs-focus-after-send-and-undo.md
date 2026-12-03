section: Fixed
- Needs you: the keyboard focus no longer drops to the top of the page after Send answer or Undo. After
  Send it goes to that answer's Undo under the list (to the list's next row when the answer has no Undo,
  such as a squad lead's round), and after Undo to the reopened row once the next poll brings it back;
  the strip's heading holds the focus until then. A receipt rebuilt by a poll keeps the focus on its
  Undo (`static/needs-focus.js`).
