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
