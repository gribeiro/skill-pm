// PM local board: a closed sprint's carried-over tasks in the sprint strip's
// count (sprint.js), so the strip and the burn-up (pmtool/burnup.py) agree.
// At close the unfinished tasks move on (retro.carried), so the board's
// list for a closed sprint holds only what was done there: the strip said
// "2/2 done" where the burn-up, which keeps carried tasks in the scope at
// the close, says "2 of 16 done". The carried tasks count in the total
// (never as done: they were not done in this sprint) and get their own
// legend key, "carried over". Only tasks the board has loaded count, so a
// squad board counts its squad's (the server filters /api/tasks by squad);
// duplicates are left out as everywhere else (pmtool.relations).
import { state } from "/core.js";

export function carriedOver(sprint) {
  var r = sprint && sprint.status === "closed" && sprint.retro;
  var slugs = r && Array.isArray(r.carried) ? r.carried : [];
  if (!slugs.length) return 0;
  var want = {};
  slugs.forEach(function (s) { want[s] = true; });
  return state.tasks.filter(function (t) {
    return t.project === state.project && want[t.slug] && t.sprint !== sprint.name && !t.duplicate_of;
  }).length;
}
