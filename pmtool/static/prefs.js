// PM local board: the board's remembered choices, saved in the database with
// the prefs API (GET/PUT /api/prefs, pmtool/prefs.py), so every browser
// shows the board the same way. The one place a board module reaches
// localStorage (with theme.js, which is per device; a test enforces it).
//   getPref(key, fallback, project)  the value now (no project: the global
//       pref; a project: that project's own, "" meaning the global one);
//   setPref(key, value, project)     optimistic: the value applies at once,
//       and one PUT per changed key goes out after SAVE_MS (a burst of
//       changes is one write); null deletes. "plugins." keys are refused;
//   onPref(key, fn)                  fn(value, project) when it changed
//       elsewhere: another tab (the storage event), another browser (the
//       events poll's pref_set/pref_unset; global ones come with a
//       project's poll too, see routes/core.py) or the server's answer;
//   prefsReady(ms)                   resolves once the global prefs arrived
//       (or failed, or after `ms`);
//   refreshPrefs(project)            asks the server for that project's
//       prefs again (its cached layer may be stale); resolves once adopted;
//   loadPrefs(project)               that project's prefs as the server
//       gave them on this page, asking only if nobody did yet (it shares
//       the request on its way); resolves to true once they came, false
//       when they didn't (offline: getPref() then gives the cached ones);
//   seedPref(key, byProject)         one key's value for projects whose
//       prefs weren't asked for on this page ({project: value, null: none},
//       e.g. GET /api/theme-names): cached as if their answer had come, so
//       a switch and the next first paint have it; a loaded one is kept;
//   readLocal / writeLocal           first-paint caches of server data
//       (display.js, views.js): JSON in localStorage, memory when blocked.
// Every value is also cached in localStorage ("pm-prefs"), used only for the
// first paint and offline: modules read getPref() while they load, and every
// module that imports this one runs after it (ES module order), so the first
// render already has the cached values. When the server's answer is the
// same nothing changes on screen; when it differs onPref() listeners run.
// A failed PUT keeps the value for this page (and retries with the next
// write or when the browser is back online) and says so once.
// The values kept in localStorage before this module are moved into prefs
// once (MIGRATE): a value the server lacks is saved, then the old key is
// removed; a value the server already has wins.
import { api, showNotice, writeHeaders } from "/api.js";
import { feature } from "/state.js";

var CACHE_KEY = "pm-prefs";
var SAVE_MS = 400;
var RETRY_MS = 15000; // asking again for prefs the server didn't answer
var KEY_RE = /^[a-z0-9._-]{1,64}$/;

// ------------------------------------------------------------ localStorage

var memory = {}; // when localStorage is blocked
function raw(key) {
  try { return window.localStorage.getItem(key); } catch (e) { return null; }
}
function drop(key) {
  try { window.localStorage.removeItem(key); } catch (e) { /* blocked */ }
}
export function readLocal(key) {
  try {
    var t = window.localStorage.getItem(key);
    return t === null ? null : JSON.parse(t);
  } catch (e) { return has(memory, key) ? memory[key] : null; }
}
export function writeLocal(key, v) {
  memory[key] = v;
  try {
    if (v === null || v === undefined) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, JSON.stringify(v));
  } catch (e) { /* blocked storage: in memory */ }
}

function has(o, k) { return !!o && Object.prototype.hasOwnProperty.call(o, k); }
function same(a, b) { return JSON.stringify(a) === JSON.stringify(b); }
function copy(v) { return v && typeof v === "object" ? JSON.parse(JSON.stringify(v)) : v; }

// ------------------------------------------------------------ layers

// layers[""] holds the global prefs, layers[project] a project's own.
var layers = {}, loaded = {}, loading = {}, answered = {};
(function boot() {
  var c = readLocal(CACHE_KEY);
  if (c && typeof c === "object" && c.layers && typeof c.layers === "object") layers = c.layers;
  if (!layers[""] || typeof layers[""] !== "object") layers[""] = {};
})();
function layer(p) { p = p || ""; if (!layers[p] || typeof layers[p] !== "object") layers[p] = {}; return layers[p]; }
function saveCache() { writeLocal(CACHE_KEY, { v: 1, layers: layers }); }

var listeners = {};
export function onPref(key, fn) {
  (listeners[key] = listeners[key] || []).push(fn);
  return function off() { listeners[key] = listeners[key].filter(function (f) { return f !== fn; }); };
}
function fire(key, value, p) {
  (listeners[key] || []).forEach(function (fn) {
    try { fn(copy(value), p || ""); } catch (e) { window.setTimeout(function () { throw e; }); }
  });
}

export function getPref(key, fallback, project) {
  var p = project || "";
  if (p && !loaded[p]) loadLayer(p);
  var l = layers[p];
  return l && has(l, key) ? copy(l[key]) : fallback;
}

// Store `value` for one layer; true when it changed.
function put(p, key, value) {
  var l = layer(p);
  if (value === null || value === undefined) {
    if (!has(l, key)) return false;
    delete l[key];
    return true;
  }
  if (has(l, key) && same(l[key], value)) return false;
  l[key] = copy(value);
  return true;
}

// ------------------------------------------------------------ writes

var queue = {}, inflight = {}, failed = {}, migrating = {};
var timer = null, failSaid = false;
function slot(p, key) { return (p || "") + "\n" + key; }
function busy(p, key) {
  var s = slot(p, key);
  return has(queue, s) || has(inflight, s) || has(failed, s) || has(migrating, s);
}

export function setPref(key, value, project) {
  if (typeof key !== "string" || !KEY_RE.test(key)) throw new Error("invalid pref key " + key);
  if (key.indexOf("plugins.") === 0) throw new Error(key + " is reserved for pm plugin");
  var p = project || "";
  if (value === undefined) value = null;
  if (put(p, key, value)) saveCache();
  queue[slot(p, key)] = { key: key, value: value, project: p };
  window.clearTimeout(timer);
  timer = window.setTimeout(flush, SAVE_MS);
}

function body(e) {
  return e.project ? { scope: "project", project: e.project, key: e.key, value: e.value }
                   : { scope: "global", key: e.key, value: e.value };
}

// `leaving`: the page is going away; keepalive lets the PUTs finish.
function flush(leaving) {
  window.clearTimeout(timer);
  timer = null;
  Object.keys(failed).forEach(function (s) { if (!has(queue, s)) queue[s] = failed[s]; });
  failed = {};
  var batch = queue;
  queue = {};
  Object.keys(batch).forEach(function (s) { send(s, batch[s], leaving === true); });
}

function send(s, e, leaving) {
  inflight[s] = e;
  var req = leaving ? keepalive(body(e)) : api("PUT", "/api/prefs", body(e));
  return req.then(function (res) {
    if (inflight[s] === e) delete inflight[s];
    done(e);
    // The server's view of that key, unless a newer write is on its way.
    if (res && !busy(e.project, e.key)) {
      var l = e.project ? res.overrides : res.global;
      if (l && put(e.project, e.key, has(l, e.key) ? l[e.key] : null)) { saveCache(); fire(e.key, l[e.key], e.project); }
    }
  }, function (err) {
    if (inflight[s] === e) delete inflight[s];
    var retry = !err.status || err.status >= 500;
    if (retry && !has(queue, s)) failed[s] = e;
    if (!retry) done(e);
    if (failSaid) return;
    failSaid = true;
    // No answer (api.js: err.network): its sentence already says why.
    showNotice((err.network ? "Couldn't reach the board server, so your board preferences aren't saved yet. "
                            : "Couldn't save your board preferences (" + err.message + "). ") +
               (retry ? "They stay as you set them on this page and are saved when the server answers again."
                      : "This page keeps them until you reload."));
  });
}

function keepalive(b) {
  return window.fetch("/api/prefs", { method: "PUT", keepalive: true, cache: "no-store",
    headers: writeHeaders({ "Accept": "application/json", "Content-Type": "application/json" }), body: JSON.stringify(b)
  }).then(function (r) {
    if (!r.ok) { var err = new Error("HTTP " + r.status); err.status = r.status; throw err; }
    return null;
  });
}

// ------------------------------------------------------------ reads

var readyResolve, ready = new Promise(function (r) { readyResolve = r; });
export function prefsReady(ms) {
  if (!ms) return ready;
  return Promise.race([ready, new Promise(function (r) { window.setTimeout(r, ms); })]);
}

// GET a layer (the global one comes with every answer) and adopt it.
function loadLayer(p) {
  p = p || "";
  if (loading[p]) return loading[p];
  loaded[p] = true;
  loading[p] = api("GET", "/api/prefs" + (p ? "?project=" + encodeURIComponent(p) : "")).then(function (res) {
    loading[p] = null;
    answered[p] = answered[""] = true;
    adopt("", res && res.global);
    if (p) adopt(p, res && res.overrides);
  }, function (err) {
    loading[p] = null;
    if (err && err.status === 404) { migrated(p, {}, true); forget(p); return; } // no such project (any more)
    // Offline: keep the cached values and ask again later.
    window.setTimeout(function () { loadLayer(p); }, RETRY_MS);
  }).then(function () { if (!p) readyResolve(); });
  return loading[p];
}

export function loadPrefs(p) {
  p = p || "";
  var req = loading[p] || (loaded[p] ? Promise.resolve() : loadLayer(p));
  return req.then(function () { return !!answered[p]; });
}

export function seedPref(key, byProject) {
  var changed = [];
  Object.keys(byProject || {}).forEach(function (p) {
    var v = byProject[p];
    if (!p || loaded[p] || busy(p, key) || ((v === null || v === undefined) && !layers[p])) return;
    if (put(p, key, v)) changed.push(p);
  });
  if (!changed.length) return;
  saveCache();
  changed.forEach(function (p) { fire(key, has(layers[p], key) ? layers[p][key] : null, p); });
}

export function refreshPrefs(p) {
  p = p || "";
  if (!loading[p]) loaded[p] = false;
  return loadLayer(p);
}

// A project that is gone (removed, or renamed: its prefs moved with it):
// its cached layer goes too, so no first paint uses it again.
function forget(p) {
  var l = layers[p];
  if (!p || !l) return;
  delete layers[p];
  saveCache();
  Object.keys(l).forEach(function (k) { fire(k, null, p); });
}

// The server's values for layer `p`: what differs (and isn't being written
// here) replaces the cached value and tells the listeners.
function adopt(p, server) {
  server = server && typeof server === "object" ? server : {};
  var l = layer(p), changed = [];
  migrated(p, server);
  Object.keys(l).concat(Object.keys(server)).forEach(function (k) {
    if (changed.indexOf(k) >= 0 || busy(p, k)) return;
    if (put(p, k, has(server, k) ? server[k] : null)) changed.push(k);
  });
  if (!changed.length) return;
  saveCache();
  changed.forEach(function (k) { fire(k, layer(p)[k], p); });
}

function onEvents(events) {
  (events || []).forEach(function (e) {
    if (e.kind !== "pref_set" && e.kind !== "pref_unset") return;
    var d = e.data || {}, p = d.scope === "project" ? (e.project || "") : "";
    if (!d.key || (p && !loaded[p]) || busy(p, d.key)) return;
    if (e.kind === "pref_set" && !has(d, "value")) { loadLayer(p); return; } // too big for the event
    if (put(p, d.key, e.kind === "pref_set" ? d.value : null)) { saveCache(); fire(d.key, d.value, p); }
  });
}

// Another tab wrote the cache: take its values.
function onStorage(e) {
  if (e.key !== CACHE_KEY && e.key !== null) return;
  var c = readLocal(CACHE_KEY), other = c && c.layers ? c.layers : {};
  Object.keys(other).forEach(function (p) {
    var l = layer(p), changed = [];
    Object.keys(l).concat(Object.keys(other[p] || {})).forEach(function (k) {
      if (changed.indexOf(k) >= 0 || busy(p, k)) return;
      if (put(p, k, has(other[p], k) ? other[p][k] : null)) changed.push(k);
    });
    changed.forEach(function (k) { fire(k, l[k], p); });
  });
}

// ------------------------------------------------------------ migration

// [old localStorage key, pref key, old text -> value (undefined: nothing)].
function bool(on, off) { return function (s) { return s === on ? true : s === off ? false : undefined; }; }
function list(s) { try { var v = JSON.parse(s); return Array.isArray(v) && v.length ? v : undefined; } catch (e) { return undefined; } }
var MIGRATE = [
  ["pm-local-board:show-closed", "board.show-closed", bool("1")],
  ["pm-local-board:activity-rail", "board.activity-rail", function (s) { return s === "hidden" ? false : undefined; }],
  ["pm-local-board:burnup", "board.burnup-open", bool("open", "closed")],
  ["pm-local-board:project", "board.last-project", function (s) { return s === null ? undefined : s; }],
  ["pm-cmdk-recent", "board.cmdk-recent", list],
  ["pm-local-board:manual-order-hint", "board.hint.manual-order", bool("1")]
];
var COLLAPSED_OLD = "pm-local-board:display-collapsed"; // {"<project>\n<group>": [row keys]}
var oldLeft = {}; // old key -> items still to save

function plan(old, key, value, p) {
  var s = slot(p, key);
  migrating[s] = { key: key, value: value, project: p, old: old };
  oldLeft[old] = (oldLeft[old] || 0) + 1;
  if (!has(layer(p), key)) put(p, key, value); // the first paint uses it already
}

(function planMigration() {
  MIGRATE.forEach(function (m) {
    var t = raw(m[0]);
    if (t === null) return;
    var v = m[2](t);
    if (v === undefined) drop(m[0]);
    else plan(m[0], m[1], v, "");
  });
  var c = readLocal(COLLAPSED_OLD);
  var by = {};
  if (c && typeof c === "object") {
    Object.keys(c).forEach(function (k) {
      var i = k.lastIndexOf("\n");
      if (i < 0 || !Array.isArray(c[k]) || !c[k].length) return;
      var p = k.slice(0, i);
      (by[p] = by[p] || {})[k.slice(i + 1)] = c[k];
    });
  }
  Object.keys(by).forEach(function (p) { plan(COLLAPSED_OLD, "board.collapsed", by[p], p); });
  if (raw(COLLAPSED_OLD) !== null && !oldLeft[COLLAPSED_OLD]) drop(COLLAPSED_OLD);
})();

// Layer `p` answered: save each planned value the server lacks (`gone`:
// the project no longer exists). A value set here since wins.
function migrated(p, server, gone) {
  Object.keys(migrating).forEach(function (s) {
    var m = migrating[s];
    if (m.project !== (p || "")) return;
    delete migrating[s];
    if (gone || has(server, m.key) || busy(p, m.key)) { done(m); return; }
    setPref(m.key, m.value, p);
    queue[s].old = m.old;
  });
}

// A planned value is saved (or not needed): forget its old key once all are.
function done(e) {
  if (!e.old || !oldLeft[e.old]) return;
  if (--oldLeft[e.old] === 0) drop(e.old);
}

// ------------------------------------------------------------ wiring

loadLayer(""); // at once, so the answer is often in before the first render
Object.keys(migrating).forEach(function (s) { if (migrating[s].project) loadLayer(migrating[s].project); });

function bindPrefs() {
  window.addEventListener("storage", onStorage);
  window.addEventListener("online", function () { if (Object.keys(failed).length) flush(); });
  document.addEventListener("visibilitychange", function () { if (document.hidden && timer) flush(true); });
  window.addEventListener("pagehide", function () { if (timer) flush(true); });
}

// Bound first; its onEvents runs after runs.js and the Activity feed.
feature({ name: "prefs", order: 5, bind: bindPrefs, onEvents: onEvents, onEventsOrder: 65 });
