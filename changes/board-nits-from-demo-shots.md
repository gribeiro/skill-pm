- Phone header: the Triage count no longer floats above its button. Triage
  and the Filters count share one corner-badge layout: the icon and its count
  side by side, centred in the 44 px square, the count raised to the icon's
  top right corner, hiding none of it up to three digits
  (`css/895-board-nits.css`).
- Roadmap: a task closed as a duplicate no longer counts in a planned
  sprint's "N tasks" (the demo's active sprint said 18 where the sprint strip
  said 6/17 done), nor in a goal's `task_count` (`pm roadmap show --json`,
  `GET /api/roadmap/<project>`; `tasks` still lists it). One count for every
  place: `db.count_tasks()` (`pm sprint list` / `show` and the Roadmap) and
  its twin `countTasks()` in `static/sprint.js` (the strip, the band and the
  Roadmap's rows).
- Needs you: a row with no priority (a squad's question, a request) keeps
  the priority column with a quiet marker (the person icon in a
  priority-sized box), so its title lines up with the task rows' titles at
  every width (`static/needs.js`).
- Board cards: a done card says its merge once. A note that says only
  "Merged into main (c161650)" is hidden on the card while it shows the
  "merged c161650" chip; a note that says more stays, and the task sheet
  shows the whole note (`static/merge-note.js`).
- Board header: from 1280 px the Sprint picker is no longer capped at 13rem,
  which cut "Reminders and waitlist (active)" at 1440 px with room to spare;
  it narrows only as one of the header's give-way steps.
- Board header: every view takes the Board's give-way steps and shows the
  Board's view links, so the same items show in the same places on every
  view for the same content and width. The Roadmap (and Insights, Inbox,
  Triage, Settings, plugin pages) had room to spare and showed the mode
  switch, the live word and the command button at 1440 px where the Board
  did not. `static/nav-room.js` measures the row as the Board's (lifting the
  page's hiding of the pickers, Show closed, Needs you and Activity within
  one task, so nothing is painted), then fits the view's own row from there.
- Phone: the floating Ask the PM button steps aside while the Needs you
  strip reaches into its corner of the screen (scrolled there, or pushed
  down by an open Filters), so it no longer covers a row's title or answer
  buttons; it comes back once the strip has scrolled past
  (`static/fab-room.js`).
