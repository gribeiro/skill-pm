// PM local board: the Roadmap view's data (roadmap.js, roadmap-list.js,
// roadmap-dialogue.js share it). One roadmap per project, from
// GET /api/roadmap/<project> (docs/roadmap.md, section 3); every write
// returns the whole roadmap again, which replaces what is held here, so
// the page never works out a change by itself. The product owner run's
// state is `roadmap.run` (docs/roadmap.md, section 12, from
// roadmap-owner-run); a roadmap without it reads as idle, and a server
// without the run's route (404 or 405) is remembered so the page doesn't
// ask again.
import { ALL, api, enc, state } from "/core.js";

export var rm = { data: null, project: null, failed: null, loading: null, noRun: false };
var listeners = [];
var seq = 0;

export function onChange(fn) { listeners.push(fn); }
function changed() { listeners.forEach(function (fn) { fn(); }); }

export function hasProject() { return !!state.project && state.project !== ALL; }

function base(project) { return "/api/roadmap/" + enc(project || state.project); }

// The roadmap of the project shown; null while it loads or failed.
export function current() {
  return rm.data && rm.project === state.project ? rm.data : null;
}

export function load() {
  if (!hasProject()) return Promise.resolve(null);
  var p = state.project, my = ++seq;
  rm.loading = p;
  return api("GET", base(p)).then(function (d) {
    if (my !== seq) return d;
    rm.loading = null;
    rm.failed = null;
    take(p, d);
    return d;
  }, function (err) {
    if (my !== seq) return null;
    rm.loading = null;
    rm.failed = err;
    changed();
    return null;
  });
}

function take(project, d) {
  if (!d || !Array.isArray(d.items)) return;
  rm.project = project;
  rm.data = d;
  changed();
}

// A write: method and path under /api/roadmap/<project>; resolves to the
// response (the roadmap is taken from it), rejects with the API's error.
// `before(res)`, if given, runs first: a goal's move puts the board's
// sprints in their new order before the page paints (roadmap-move.js).
export function write(method, suffix, body, before) {
  var p = state.project;
  seq++; // a read already on its way is older than this write
  return api(method, base(p) + suffix, body).then(function (res) {
    if (before && state.project === p) before(res);
    if (state.project === p) take(p, res && res.roadmap ? res.roadmap : res);
    return res;
  });
}

export function items(stateName) {
  var d = current();
  return d ? d.items.filter(function (i) { return i.state === stateName; }) : [];
}

export function findItem(id) {
  var d = current();
  return d ? d.items.filter(function (i) { return i.id === id; })[0] || null : null;
}

// The owner run (docs/roadmap.md, section 12): {state, started, error,
// can_retry, activity, queued, detail}; idle when the API has no `run`.
export function runState() {
  var d = current(), r = d && d.run;
  if (!r || typeof r !== "object") r = {};
  return { state: r.state || "idle", started: r.started || null, error: r.error || "", can_retry: !!r.can_retry,
           activity: r.activity || "", queued: !!r.queued, detail: r.detail || "" };
}

// Start, resume or retry the product owner: POST .../run with {} or with
// your message ({body}) or answers ({answers}), which it records first (and
// queues while a run is going). Without the route (404, 405: a server from
// before roadmap-owner-run) the message or answers go to their own route
// and this resolves to false.
export function startRun(body) {
  body = body || {};
  var plain = function () {
    if (body.body !== undefined) return write("POST", "/messages", { body: body.body });
    if (body.answers !== undefined) return write("POST", "/answers", { answers: body.answers });
    return Promise.resolve(null);
  };
  if (rm.noRun) return plain().then(function () { return false; });
  return write("POST", "/run", body).then(function () { return true; }, function (err) {
    if (err.status !== 404 && err.status !== 405) throw err;
    rm.noRun = true;
    return plain().then(function () { return false; });
  });
}

// "Proposed by the product owner" / "Proposed by you".
export function who(by, lower) {
  var s = by === "owner" ? "the product owner" : by === "pm" ? "the PM" : "you";
  return lower ? s : s.charAt(0).toUpperCase() + s.slice(1);
}
