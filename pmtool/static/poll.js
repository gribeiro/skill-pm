// PM local board: fetching tasks, sprints and projects, and the events poll.

import { api, setLive } from "/api.js";
import {
  ALL, SUPERVISOR, enc, eventKindSpec, needsProject, offBoard, squadRow, state, ui
} from "/state.js";

var POLL_MS = 2000;
// A poll whose events all name one of at most PATCH_MAX tasks, with kinds
// that change nothing but that task's row, refetches just those tasks
// (patchTasks). Everything else refetches all tasks (refresh), and so does
// the first poll after timing.fullMs, as a safety net; a test page may
// shorten it. The kinds are those pmtool logs with a task_id: db.py
// (task_add, update, status, task_delete), server.py (board_edit), cli.py
// (note, review, merge, push, push_failed), merge_train.py (merge_prepare),
// runs.py (run_start, run_finish). Project, sprint, squad, gc and other events refetch all.
export var timing = { fullMs: 60000 };
var PATCH_MAX = 20;
var TASK_KINDS = ["task_add", "update", "status", "task_delete", "board_edit", "note",
                  "review", "merge", "push", "push_failed", "run_start", "run_finish",
                  "comment_add", "comment_edit", "comment_delete",
                  "favourite_add", "favourite_move", "favourite_remove",
                  "merge_prepare"];
var lastFull = 0;
var PROJECTS_EVERY = 15; // refetch the project list every N quiet polls
// The project the board opens on: last-project.js keeps it as a pref, so
// every browser opens on it (ui.lastProject / ui.rememberProject).
var pollTimer = null;
var polling = false;
var renamed = {}; // old project name -> current name (GET /api/projects)

function readStore() { return ui.lastProject ? ui.lastProject() : null; }
function writeStore(v) { if (ui.rememberProject) ui.rememberProject(v); }

// ------------------------------------------------------------ fetching

function pickProject(names) {
  var want = state.ready ? state.project : (state.urlProject || readStore());
  if (want === ALL && needsProject()) want = null;
  // `pm project rename` moved it: follow it (project-rename.js tells the user).
  var moved = want && want !== ALL && renamed[want];
  if (moved && names.indexOf(want) < 0 && names.indexOf(moved) >= 0) {
    if (ui.projectRenamed) ui.projectRenamed(want, moved);
    writeStore(moved);
    return moved;
  }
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
    renamed = (data && data.renamed) || {};
    var names = state.projects.map(function (p) { return p.name; });
    var next = pickProject(names);
    if (next !== state.project) switchProject(next, false);
    ui.renderProjectPicker();
  });
}

// Refetch everything. `events`: the poll batch that asked for it; the open
// sheet refetches its events only when one of them names its task (without
// `events`, e.g. after a squad switch, it always does).
export function refresh(events) {
  var gen = state.gen, p = state.project, squad = state.squad;
  var q = p ? "?project=" + enc(p) : "";
  var tq = q + (p && squad !== ALL && state.view === "board" ? "&squad=" + enc(squad) : "");
  var needBaseline = state.latestId === null;
  return Promise.all([
    // The tasks that aren't archived, plus the archived ones from
    // withArchived(): fetched once per scope, then only when they change.
    api("GET", "/api/tasks" + tq + (tq ? "&" : "?") + "archived=0&sig=1").then(function (data) {
      return withArchived(tq, data, gen);
    }).catch(function (err) {
      // Unknown squad in the URL: show that instead of an empty board.
      if (err.status === 404 && tq !== q) return { tasks: [], missing: err.message };
      throw err;
    }),
    // Under All projects, every project's sprints in one call: only to know
    // which tasks are in a closed sprint (closed.js); no Sprint picker there.
    api("GET", "/api/sprints" + q).catch(function () { return { sprints: [] }; }),
    needBaseline ? api("GET", "/api/events?limit=1" + (p ? "&project=" + enc(p) : ""))
                 : Promise.resolve(null),
    p ? api("GET", "/api/squads" + q).catch(function (err) {
      if (err.status === 404) throw err; // project vanished
      return { squads: [] };
    }) : Promise.resolve({ squads: [] })
  ]).then(function (res) {
    if (gen !== state.gen) return;
    lastFull = Date.now();
    applyTasks((res[0] && res[0].tasks) || []);
    state.squadMissing = (res[0] && res[0].missing) || null;
    var sprints = (res[1] && res[1].sprints) || [];
    state.sprints = p ? sprints : [];
    state.allSprints = p ? [] : sprints;
    if (res[2]) state.latestId = res[2].latest_id || 0;
    state.squadRows = (res[3] && res[3].squads) || [];
    state.squadsFor = p;
    ui.renderSprintPicker();
    ui.renderSquadPicker();
    ui.render();
    ui.renderDetail();
    if (state.openId && (!events || targets(events, state.openId))) ui.fetchDetail();
  });
}

// Archived tasks (each has `archived`: true; archive.js keeps them out of
// the lanes, while dependency and relation links, search, the command menu
// and the pickers still find them). A refresh asks /api/tasks for the
// others only (archived=0) with `archived_sig`, a fingerprint of the
// archived ones (pmtool/archive.py signature()); they are fetched with
// archived=only the first time a scope (project, squad) is shown and again
// only when the fingerprint changes, so the history isn't resent every
// refresh. Merged in the server's order (priority, then age).
var archivedCache = { key: null, sig: null, tasks: [] };
var PRI = { P0: 0, P1: 1, P2: 2 };

function serverOrder(a, b) {
  var pa = a.priority in PRI ? PRI[a.priority] : 3, pb = b.priority in PRI ? PRI[b.priority] : 3;
  if (pa !== pb) return pa - pb;
  return a.created < b.created ? -1 : a.created > b.created ? 1 : 0;
}

function merged(tasks, archived) {
  if (!archived.length) return tasks;
  var fresh = {};
  tasks.forEach(function (t) { fresh[t.id] = true; });
  // A task reopened since the archived ones were fetched comes fresh.
  return tasks.concat(archived.filter(function (t) { return !fresh[t.id]; })).sort(serverOrder);
}

export function withArchived(tq, data, gen) {
  var c = archivedCache;
  if (!data.archived_count) {
    archivedCache = { key: tq, sig: data.archived_sig, tasks: [] };
    return data;
  }
  if (c.key === tq && c.sig === data.archived_sig) {
    return Object.assign({}, data, { tasks: merged(data.tasks || [], c.tasks) });
  }
  return api("GET", "/api/tasks" + tq + (tq ? "&" : "?") + "archived=only&sig=1").then(function (arch) {
    if (gen === state.gen) archivedCache = { key: tq, sig: arch.archived_sig, tasks: arch.tasks || [] };
    return Object.assign({}, data, { tasks: merged(data.tasks || [], arch.tasks || []) });
  }, function () {
    // Keep what this scope had; the next refresh asks again.
    return Object.assign({}, data, { tasks: merged(data.tasks || [], c.key === tq ? c.tasks : []) });
  });
}

function targets(events, id) {
  return events.some(function (e) { return e.task_id === id; });
}

// The tasks to refetch for `events` ([{id, project, slug}]), or null when
// they need a full refetch. Only on the board view: /squads shows per-squad
// counts that come with the full refetch.
// TASK_KINDS, or a kind a feature registered with eventKind(k, { task: true }).
function isTaskKind(kind) {
  var spec = eventKindSpec(kind);
  return TASK_KINDS.indexOf(kind) >= 0 || !!(spec && spec.task);
}

// The events that can change the board: not those of kinds registered with
// eventKind(k, { quiet: true }) or { board: false } (state.js offBoard).
export function boardEvents(events) {
  return events.filter(function (e) { return !offBoard(e.kind); });
}

export function patchPlan(events) {
  if (state.view !== "board" || !events.length) return null;
  if (state.squad !== ALL && (state.squadsFor !== state.project || state.squadMissing ||
      (state.squad !== SUPERVISOR && !squadRow(state.squad)))) return null;
  var seen = {}, out = [];
  for (var i = 0; i < events.length; i++) {
    var e = events[i], pre = e.project + "--";
    if (!e.task_id || !e.project || !isTaskKind(e.kind) ||
        e.task_id.indexOf(pre) !== 0 || e.task_id.length === pre.length) return null;
    // The task's last event says whether it is gone (no fetch, no 404).
    if (!seen[e.task_id]) out.push(seen[e.task_id] = { id: e.task_id, project: e.project,
                                                       slug: e.task_id.slice(pre.length) });
    seen[e.task_id].gone = e.kind === "task_delete";
  }
  return out.length <= PATCH_MAX ? out : null;
}

// Whether `t` belongs on a board filtered to state.squad (squads.tasks_in).
function inScope(t) {
  if (state.squad === ALL) return true;
  if (state.squad !== SUPERVISOR) return t.squad === state.squad;
  var row = t.squad ? squadRow(t.squad) : null;
  return !row || !!row.supervisor;
}

// Refetch the tasks of `plan` one by one and patch them into state.tasks:
// a deleted task (or a 404) is removed, a task new to the board is added. Rejects on any
// other failure, and the caller falls back to refresh(). The open sheet's
// task is fetched with the sheet's event limit, so the sheet reuses it.
function patchTasks(plan) {
  var gen = state.gen, open = state.openId;
  var limit = ui.detailLimit ? ui.detailLimit() : 0;
  return Promise.all(plan.map(function (x) {
    if (x.gone) return { x: x, data: null };
    var path = "/api/tasks/" + enc(x.project) + "/" + enc(x.slug) +
               (x.id === open && limit ? "?events=" + limit + (ui.quietSkip ? ui.quietSkip() : "") : "");
    return api("GET", path).then(function (data) { return { x: x, data: data }; }, function (err) {
      if (err.status === 404 && /^no task /.test(err.message)) return { x: x, data: null };
      throw err;
    });
  })).then(function (res) {
    if (gen !== state.gen) return;
    var tasks = state.tasks.slice();
    res.forEach(function (r) {
      var t = r.data && r.data.task && r.data.task.id === r.x.id ? r.data.task : null;
      var at = -1;
      for (var i = 0; i < tasks.length; i++) if (tasks[i].id === r.x.id) { at = i; break; }
      if (!t || !inScope(t)) { if (at >= 0) tasks.splice(at, 1); return; }
      if (state.pending[t.id]) Object.assign(t, state.pending[t.id]);
      if (at >= 0) tasks[at] = t; else tasks.push(t);
      if (ui.taskFetched) ui.taskFetched(t, r.data);
    });
    state.tasks = tasks;
    ui.render();
    ui.renderDetail();
    res.forEach(function (r) {
      if (r.data && r.x.id === open && state.openId === open && ui.applyDetail) ui.applyDetail(open, limit, r.data);
    });
  });
}

export function switchProject(name, persist) {
  state.project = name;
  state.gen++;
  state.latestId = null;
  state.tasks = [];
  state.sprints = [];
  state.allSprints = [];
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
    // A browser that has no copy of the last project waits a moment for it.
    var first = readStore() === null && !state.urlProject && ui.prefsReady ? ui.prefsReady(1500) : Promise.resolve();
    // refresh() rendered before `ready`: render again, as features that show
    // only on a ready board (Inbox, Triage, Requests) would otherwise wait for
    // a later render, which /squads doesn't get from quiet polls.
    return first.then(loadProjects).then(function () { return refresh(); })
      .then(function () { state.ready = true; ui.render(); return false; });
  }
  if (state.latestId === null) return refresh().then(function () { return false; });
  var gen = state.gen;
  var q = "/api/events?since=" + state.latestId +
          (state.project ? "&project=" + enc(state.project) : "");
  return api("GET", q).then(function (data) {
    if (gen !== state.gen) return true;
    var events = (data && data.events) || [];
    if (data.renamed_to) { // the project was renamed: reload under its new name
      renamed[state.project] = data.renamed_to;
      return loadProjects().then(function () { return refresh(); }).then(function () { return false; });
    }
    if (data.latest_id < state.latestId) {
      // The store was reset or replaced: start over.
      state.latestId = data.latest_id;
      return refresh().then(function () { return false; });
    }
    var due = Date.now() - lastFull >= timing.fullMs;
    if (!events.length) {
      if (due) return refresh([]).then(function () { return false; });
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
    var board = boardEvents(events);
    if (!board.length && !due) return !!data.more; // quiet or panel-only kinds
    var plan = due || projectsChanged ? null : patchPlan(board);
    var done = plan ? patchTasks(plan).catch(function () { return refresh(events); })
      : (projectsChanged ? loadProjects() : Promise.resolve())
          .then(function () { return refresh(events); });
    return done.then(function () { return !!data.more; });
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
