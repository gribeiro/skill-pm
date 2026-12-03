// PM local board: the newest events of the project shown, asked for once
// and used twice (the board asked for them twice at start): the events
// poll's starting cursor (the answer's latest_id; poll.js, through
// ui.firstEvents) and the Activity feed's first rows (feed.js). One
// GET /api/events?limit=50 with the feed's quiet kinds skipped (latest_id
// still counts every event, routes/core.py), so neither misses an event:
// the poll asks for everything after that latest_id, and the feed takes
// those from the poll (its onEvents).
//   firstEvents(project)  Promise of that answer: the one on its way or
//       in, while it is for this project shown (state.gen: a switch asks
//       again) and no poll has moved past it; else a new request.
import { api, enc, feature, state, ui } from "/core.js";

export var FIRST_LIMIT = 50;

var cur = null; // { project, gen, req, latest }: the last one asked for

function fresh(c, p) {
  if (!c || c.project !== p || c.gen !== state.gen) return false;
  // Still on its way, the poll has no cursor yet, or the poll's cursor is
  // still this answer's: no event came since, so its rows are the newest.
  return c.latest === undefined || state.latestId === null || state.latestId === c.latest;
}

export function firstEvents(p) {
  p = p || "";
  if (fresh(cur, p)) return cur.req;
  var skip = ui.quietKinds ? ui.quietKinds().join(",") : "";
  var mine = { project: p, gen: state.gen, latest: undefined };
  // All projects: not the events of projects hidden from the board (projects-shown.js).
  mine.req = api("GET", "/api/events?limit=" + FIRST_LIMIT + (p ? "&project=" + enc(p) : "&hidden=0") +
                 (skip ? "&skip=" + enc(skip) : "")).then(function (data) {
    mine.latest = data && typeof data.latest_id === "number" ? data.latest_id : null;
    return data;
  }, function (err) {
    if (cur === mine) cur = null; // asked again next time
    throw err;
  });
  cur = mine;
  return mine.req;
}

feature({ name: "first-events", order: 282, ui: { firstEvents: firstEvents } });
