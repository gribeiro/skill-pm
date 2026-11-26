// PM local board: fetching tasks, sprints and projects, and the events poll.

import { api, setLive } from "/api.js";
import { ALL, enc, needsProject, state, ui } from "/state.js";

var POLL_MS = 2000;
var PROJECTS_EVERY = 15; // refetch the project list every N quiet polls
var STORE_KEY = "pm-local-board:project";
var pollTimer = null;
var polling = false;

function readStore() {
  try { return window.localStorage.getItem(STORE_KEY); } catch (e) { return null; }
}
function writeStore(v) {
  try { window.localStorage.setItem(STORE_KEY, v); } catch (e) { /* ignore */ }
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
