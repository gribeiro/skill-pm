// PM local board: shared state, constants and DOM/format helpers.
// Vanilla JS, no dependencies. Every DB value is rendered with textContent.
// The view modules (board.js, detail.js, squads.js) register their render
// functions in `ui` (app.js wires them), so the core modules import none of them.

export var LANES = [["backlog", "Backlog"], ["in_progress", "In progress"],
                    ["review", "Review"], ["blocked", "Blocked"], ["done", "Done"]];
export var LANE_LABEL = {};
LANES.forEach(function (l) { LANE_LABEL[l[0]] = l[1]; });
export var PRIORITIES = ["P0", "P1", "P2"];
export var OWNERS = ["pm", "worker", "you"];
var PRI_ORDER = { P0: 0, P1: 1, P2: 2 };
export var ALL = "", NO_SPRINT = "none", SPRINT_PREFIX = "s:";
export var SUPERVISOR = "(supervisor)"; // the API's name for tasks in no squad
export var STATUS_LABEL = { idle: "Idle", running: "Running", stopped: "Stopped" };

export var state = {
  ready: false,        // projects loaded and a baseline fetched
  projects: [],        // the projects the board shows: hidden ones left out (projects-shown.js)
  allProjects: [],     // every project, hidden ones too (Settings > Projects on the board)
  project: ALL,        // "" = all projects
  tasks: [],
  sprints: [],
  allSprints: [],      // under All projects: every project's sprints (poll.js)
  sprint: ALL,         // "", "none" or "s:<name>"
  sprintFor: null,     // project the sprint default was chosen for
  showClosed: false,   // list closed sprints and their tasks (closed.js)
  needsOnly: false,
  view: "board",       // "board" or "squads" (from the URL path)
  squad: ALL,          // "" = all squads, a squad name, or SUPERVISOR
  squadRows: [],       // /api/squads rows for the selected project
  squadsFor: null,     // project squadRows were fetched for
  squadMissing: null,  // error text when the URL names an unknown squad
  urlProject: null,    // ?project= from the URL, honoured on first load
  latestId: null,
  gen: 0,              // bumps on project switch; stale fetches are dropped
  pending: {},         // task id -> optimistic fields awaiting the server
  pendingSeq: {},
  errors: {},          // task id -> last write error
  openId: null,
  detailEvents: [],
  dragging: null,
  renderQueued: false,
  quietPolls: 0
};

// View hooks, filled in by app.js: render, renderProjectPicker,
// renderSprintPicker, renderSquadPicker, renderDetail, fetchDetail, closeDetail,
// onEvents (runs.js: each poll's new events), detailLimit, applyDetail and
// taskFetched (poll.js's single-task refetches, see patchTasks).
export var ui = {};

// ------------------------------------------------------------ features

// Each view module registers itself here instead of being wired by hand in
// app.js (CONTRIBUTING.md): feature({ name, order, bind, ui, onEvents,
// render, taskFetched }). app.js copies every `ui` object into `ui`, runs
// onEvents / render / taskFetched as chains, then calls each bind(). All of
// them go by `order` (ties by name); onEventsOrder, renderOrder and
// taskFetchedOrder override it for one chain. The server's /modules.js imports
// every module, so a new feature only adds its own file.
var FEATURES = [];

export function feature(spec) {
  if (!spec || !spec.name || typeof spec.order !== "number") {
    throw new Error("feature() needs a name and a numeric order");
  }
  FEATURES.push(spec);
}

// ------------------------------------------------------------ event kinds

// A feature that logs event kinds of its own registers them here, from its
// module, instead of adding to poll.js's TASK_KINDS or feed.js's switch:
//   eventKind("widget_add", { task: true,
//     sentence: function (d, T, ev) { return ["Added a widget to ", T]; } });
// task: true means the event changes nothing but its task's row (poll.js
// refetches just that task); sentence returns the Activity feed's parts as
// feed.js's eventParts does (strings, and T for the task's title link).
// board: false means it changes nothing on the board (no refetch at all; a
// module's onEvents still sees it, e.g. requests.js refreshes its panel).
// quiet: true means board: false and no Activity feed row either (settings
// noise such as preference writes); it stays in the event log and pm log.
// feed: function (d, ev) returning false keeps that one event out of the
// Activity feed (not the task sheet), e.g. the second event of a pair.
// Calls for the same kind merge, so one module can mark another's kind.
var EVENT_KINDS = {};

export function eventKind(kind, spec) {
  EVENT_KINDS[kind] = Object.assign(EVENT_KINDS[kind] || {}, spec || {});
}

// Whether the board skips `kind` when deciding what to refetch.
export function offBoard(kind) {
  var spec = eventKindSpec(kind);
  return !!(spec && (spec.quiet || spec.board === false));
}

// The kinds registered quiet, sorted (feed.js asks the server to skip them).
export function quietKinds() {
  return Object.keys(EVENT_KINDS).filter(function (k) { return EVENT_KINDS[k].quiet; }).sort();
}

// The task route's "&skip=<quiet kinds>" (the sheet lists no quiet events;
// detail.js and poll.js call it as ui.quietSkip, from feed-quiet.js).
export function quietSkip() {
  var q = quietKinds();
  return q.length ? "&skip=" + encodeURIComponent(q.join(",")) : "";
}

export function eventKindSpec(kind) {
  return Object.prototype.hasOwnProperty.call(EVENT_KINDS, kind) ? EVENT_KINDS[kind] : null;
}

export function features(key) {
  var order = key ? key + "Order" : "order";
  function rank(f) { return typeof f[order] === "number" ? f[order] : f.order; }
  return FEATURES.filter(function (f) { return !key || f[key]; }).sort(function (a, b) {
    return rank(a) - rank(b) || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0);
  });
}

export var $ = function (id) { return document.getElementById(id); };
export var boardEl = $("board");

// ------------------------------------------------------------ helpers

export function el(tag, cls, text) {
  var n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}

export function enc(s) { return encodeURIComponent(s); }

export function ago(iso) {
  var t = Date.parse(iso);
  if (!t) return "";
  var m = Math.round((Date.now() - t) / 60000);
  if (m < 1) return "just now";
  if (m < 60) return m + "m ago";
  var h = Math.round(m / 60);
  if (h < 48) return h + "h ago";
  return Math.round(h / 24) + "d ago";
}

export function when(iso) {
  var t = Date.parse(iso);
  return t ? new Date(t).toLocaleString() : (iso || "");
}

// db.needs_you: not done, and owned by you (in review too), or blocked with
// an owner other than pm (that one is an escalation, see isEscalation()). In
// review owned by someone else is theirs to merge.
export function needsYou(t) {
  if (t.status === "done") return false;
  if (t.owner === "you") return true; // in review too: only then "Merge this?"
  return t.status === "blocked" && !isEscalation(t);
}

// db.is_escalation: blocked with owner pm, so it waits on the PM (a squad
// lead's supervisor), not on you.
export function isEscalation(t) {
  return t.status === "blocked" && t.owner === "pm";
}

// The selected sprint's tasks. Under "All sprints" (and under All
// projects, which has no Sprint picker), tasks of a closed sprint only while
// "Show closed" is on (closed.js); the picker doesn't offer a closed sprint
// while it is off, except the one already picked.
export function sprintMatch(t) {
  if (!state.sprints.length || state.sprint === ALL) return state.showClosed || !inClosedSprint(t);
  if (state.sprint === NO_SPRINT) return !t.sprint;
  return t.sprint === state.sprint.slice(SPRINT_PREFIX.length);
}

// The sprints in view: the project's, or under All projects (which has no
// project's sprints) every project's, each with its `project`.
function sprintsInView() { return state.sprints.length ? state.sprints : state.allSprints; }

export function closedSprints() {
  return sprintsInView().filter(function (s) { return s.status === "closed"; });
}

// Whether `t` is in a closed sprint (of its own project).
export function inClosedSprint(t) {
  if (!t.sprint) return false;
  var own = state.sprints.length > 0, list = sprintsInView();
  for (var i = 0; i < list.length; i++) {
    var s = list[i];
    if (s.name === t.sprint && (own || s.project === t.project)) return s.status === "closed";
  }
  return false;
}

export function findTask(id) {
  for (var i = 0; i < state.tasks.length; i++) {
    if (state.tasks[i].id === id) return state.tasks[i];
  }
  return null;
}

export function byPriorityThenUpdated(a, b) {
  var pa = PRI_ORDER[a.priority], pb = PRI_ORDER[b.priority];
  pa = pa === undefined ? 9 : pa;
  pb = pb === undefined ? 9 : pb;
  if (pa !== pb) return pa - pb;
  return String(b.updated || "").localeCompare(String(a.updated || ""));
}

export function squadLabel(name) { return name === SUPERVISOR ? "No squad" : name; }

export function hasSquads() {
  return state.squadRows.some(function (r) { return !r.supervisor; });
}

export function squadRow(name) {
  return state.squadRows.filter(function (r) { return r.name === name; })[0] || null;
}

// A project must be picked on /squads and /squad/<name>.
export function needsProject() { return state.view === "squads" || state.squad !== ALL; }

export function cssEscape(s) {
  return window.CSS && CSS.escape ? CSS.escape(s) : String(s).replace(/["\\]/g, "\\$&");
}
