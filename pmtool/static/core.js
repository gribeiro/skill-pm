// PM local board, core: state, the JSON API, routing, fetching and polling.
// Vanilla JS, no dependencies. Every DB value is rendered with textContent.
// The view modules (board.js, detail.js, squads.js) register their render
// functions in `ui` (app.js wires them), so this module imports none of them.

export var LANES = [["backlog", "Backlog"], ["in_progress", "In progress"],
                    ["review", "Review"], ["blocked", "Blocked"], ["done", "Done"]];
export var LANE_LABEL = {};
LANES.forEach(function (l) { LANE_LABEL[l[0]] = l[1]; });
export var PRIORITIES = ["P0", "P1", "P2"];
export var OWNERS = ["pm", "worker", "you"];
var PRI_ORDER = { P0: 0, P1: 1, P2: 2 };
var POLL_MS = 2000;
var PROJECTS_EVERY = 15; // refetch the project list every N quiet polls
var STORE_KEY = "pm-local-board:project";
export var ALL = "", NO_SPRINT = "none", SPRINT_PREFIX = "s:";
export var SUPERVISOR = "(supervisor)"; // the API's name for tasks in no squad
export var STATUS_LABEL = { idle: "Idle", running: "Running", stopped: "Stopped" };

export var state = {
  ready: false,        // projects loaded and a baseline fetched
  projects: [],
  project: ALL,        // "" = all projects
  tasks: [],
  sprints: [],
  sprint: ALL,         // "", "none" or "s:<name>"
  sprintFor: null,     // project the sprint default was chosen for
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
var pollTimer = null;
var polling = false;

// View hooks, filled in by app.js: render, renderProjectPicker,
// renderSprintPicker, renderSquadPicker, renderDetail, fetchDetail, closeDetail,
// onEvents (runs.js: each poll's new events).
export var ui = {};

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

function readStore() {
  try { return window.localStorage.getItem(STORE_KEY); } catch (e) { return null; }
}
function writeStore(v) {
  try { window.localStorage.setItem(STORE_KEY, v); } catch (e) { /* ignore */ }
}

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

export function api(method, path, body) {
  var opts = { method: method, cache: "no-store",
               headers: { "Accept": "application/json" } };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  return fetch(path, opts).then(function (r) {
    return r.text().then(function (text) {
      var data = null;
      try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
      if (!r.ok) {
        var err = new Error((data && data.error) || ("HTTP " + r.status));
        err.status = r.status;
        throw err;
      }
      return data;
    });
  });
}

export function needsYou(t) {
  // cli._needs_you: not done, and blocked, in review, or owned by you.
  if (t.status === "done") return false;
  return t.status === "blocked" || t.status === "review" || t.owner === "you";
}

export function sprintMatch(t) {
  if (state.sprint === ALL || !state.sprints.length) return true;
  if (state.sprint === NO_SPRINT) return !t.sprint;
  return t.sprint === state.sprint.slice(SPRINT_PREFIX.length);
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

// ------------------------------------------------------------ routing

export function parseRoute() {
  var path = window.location.pathname;
  if (/^\/squads\/?$/.test(path)) return { view: "squads", squad: ALL };
  var m = /^\/squad\/([^\/]+)\/?$/.exec(path);
  if (m) {
    var name;
    try { name = decodeURIComponent(m[1]); } catch (e) { name = m[1]; }
    return { view: "board", squad: name };
  }
  return { view: "board", squad: ALL };
}

export function routeUrl(view, squad) {
  var path = view === "squads" ? "/squads" : squad !== ALL ? "/squad/" + enc(squad) : "/";
  return path + (state.project ? "?project=" + enc(state.project) : "");
}

export function syncUrl() {
  var url = routeUrl(state.view, state.squad);
  if (url !== window.location.pathname + window.location.search) {
    try { history.replaceState(null, "", url); } catch (e) { /* ignore */ }
  }
}

// Apply the URL's view; refetch when the task set it needs changed.
export function applyRoute() {
  var r = parseRoute();
  var squadChanged = r.squad !== state.squad;
  state.view = r.view;
  state.squad = r.squad;
  state.squadMissing = null;
  var projectChanged = false;
  if (needsProject() && state.project === ALL && state.projects.length) {
    switchProject(state.projects[0].name, false);
    projectChanged = true;
  }
  if (state.ready) ui.renderProjectPicker();
  ui.renderSquadPicker();
  ui.render();
  if (state.ready && (squadChanged || projectChanged)) {
    state.gen++;
    state.tasks = [];
    ui.render();
    refresh().catch(function (err) { showNotice("Couldn't load tasks: " + err.message); });
  }
}

export function go(url) {
  try { history.pushState(null, "", url); } catch (e) { window.location.assign(url); return; }
  applyRoute();
  window.scrollTo(0, 0);
}

// Called once at startup: the view and ?project= from the URL.
export function initRoute() {
  var r = parseRoute();
  state.view = r.view;
  state.squad = r.squad;
  var m = /[?&]project=([^&]*)/.exec(window.location.search);
  if (m) {
    try { state.urlProject = decodeURIComponent(m[1].replace(/\+/g, " ")); } catch (e) { /* ignore */ }
  }
}

// ------------------------------------------------------------ status UI

export function setLive(s) {
  var node = $("live");
  node.dataset.state = s;
  $("live-text").textContent = s;
}

export function showNotice(msg) {
  $("notice-text").textContent = msg;
  $("notice").hidden = false;
}
export function clearNotice() {
  $("notice").hidden = true;
  $("notice-text").textContent = "";
}

// ------------------------------------------------------------ fetching

function pickProject(names) {
  var want = state.ready ? state.project : (state.urlProject || readStore());
  if (want === ALL && needsProject()) want = null;
  if (want !== null && (want === ALL ? names.length !== 1 : names.indexOf(want) >= 0)) {
    return want;
  }
  return names.length ? names[0] : ALL;
}

function applyTasks(tasks) {
  Object.keys(state.pending).forEach(function (id) {
    for (var i = 0; i < tasks.length; i++) {
      if (tasks[i].id === id) Object.assign(tasks[i], state.pending[id]);
    }
  });
  state.tasks = tasks;
}

function loadProjects() {
  return api("GET", "/api/projects").then(function (data) {
    state.projects = (data && data.projects) || [];
    var names = state.projects.map(function (p) { return p.name; });
    var next = pickProject(names);
    if (next !== state.project) switchProject(next, false);
    ui.renderProjectPicker();
  });
}

export function refresh() {
  var gen = state.gen, p = state.project, squad = state.squad;
  var q = p ? "?project=" + enc(p) : "";
  var tq = q + (p && squad !== ALL && state.view === "board" ? "&squad=" + enc(squad) : "");
  var needBaseline = state.latestId === null;
  return Promise.all([
    api("GET", "/api/tasks" + tq).catch(function (err) {
      // Unknown squad in the URL: show that instead of an empty board.
      if (err.status === 404 && tq !== q) return { tasks: [], missing: err.message };
      throw err;
    }),
    p ? api("GET", "/api/sprints" + q).catch(function () { return { sprints: [] }; })
      : Promise.resolve({ sprints: [] }),
    needBaseline ? api("GET", "/api/events?limit=1" + (p ? "&project=" + enc(p) : ""))
                 : Promise.resolve(null),
    p ? api("GET", "/api/squads" + q).catch(function (err) {
      if (err.status === 404) throw err; // project vanished
      return { squads: [] };
    }) : Promise.resolve({ squads: [] })
  ]).then(function (res) {
    if (gen !== state.gen) return;
    applyTasks((res[0] && res[0].tasks) || []);
    state.squadMissing = (res[0] && res[0].missing) || null;
    state.sprints = (res[1] && res[1].sprints) || [];
    if (res[2]) state.latestId = res[2].latest_id || 0;
    state.squadRows = (res[3] && res[3].squads) || [];
    state.squadsFor = p;
    ui.renderSprintPicker();
    ui.renderSquadPicker();
    ui.render();
    ui.renderDetail();
    if (state.openId) ui.fetchDetail();
  });
}

export function switchProject(name, persist) {
  state.project = name;
  state.gen++;
  state.latestId = null;
  state.tasks = [];
  state.sprints = [];
  state.sprintFor = null;
  state.squadRows = [];
  state.squadsFor = null;
  state.squadMissing = null;
  if (persist) writeStore(name);
  ui.closeDetail();
}

// ------------------------------------------------------------ polling

export function schedule(ms) {
  if (pollTimer) clearTimeout(pollTimer);
  pollTimer = setTimeout(tick, ms);
}

function tick() {
  pollTimer = null;
  if (document.hidden) { setLive("paused"); return; }
  if (polling) return;
  polling = true;
  var again = POLL_MS;
  step().then(function (more) {
    setLive("live");
    if (more) again = 0;
  }, function (err) {
    setLive("reconnecting");
    if (err && err.status === 404) state.ready = false; // project vanished
  }).then(function () {
    polling = false;
    if (!document.hidden) schedule(again);
    else setLive("paused");
  });
}

// One poll. Resolves true when more events are waiting.
function step() {
  if (!state.ready) {
    return loadProjects().then(function () { return refresh(); })
      .then(function () { state.ready = true; return false; });
  }
  if (state.latestId === null) return refresh().then(function () { return false; });
  var gen = state.gen;
  var q = "/api/events?since=" + state.latestId +
          (state.project ? "&project=" + enc(state.project) : "");
  return api("GET", q).then(function (data) {
    if (gen !== state.gen) return true;
    var events = (data && data.events) || [];
    if (data.latest_id < state.latestId) {
      // The store was reset or replaced: start over.
      state.latestId = data.latest_id;
      return refresh().then(function () { return false; });
    }
    if (!events.length) {
      if (++state.quietPolls >= PROJECTS_EVERY) {
        state.quietPolls = 0;
        return loadProjects().then(function () { return false; });
      }
      return false;
    }
    state.quietPolls = 0;
    if (ui.onEvents) ui.onEvents(events);
    state.latestId = data.more ? events[events.length - 1].id : data.latest_id;
    var projectsChanged = events.some(function (e) { return /^project/.test(e.kind || ""); });
    return (projectsChanged ? loadProjects() : Promise.resolve())
      .then(function () { return refresh(); })
      .then(function () { return !!data.more; });
  });
}

// Pause polling while the tab is hidden; poll at once when it's back.
export function bindVisibility() {
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) {
      if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
      setLive("paused");
    } else {
      schedule(0);
    }
  });
}
