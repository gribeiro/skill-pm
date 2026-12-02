// PM local board: display options (the idea of Linear's, Shift+V): group the
// board into swimlane rows by a task field, the order inside a lane, which
// card fields show, the density, and a dense list layout (Ctrl/Cmd+B).
//   - the options are one JSON object (the shape below), stored with the
//     prefs API under the key "board.display": the project's pref, or under
//     "All projects" the global one (which a project without its own also
//     uses). A local copy (prefs.js's readLocal) makes the first render use it;
//   - card fields, density and the list layout are attributes on #board read
//     by css/230-display.css: cards are built the same way, so the chips of
//     other modules keep working. The defaults set no attribute, so #board's
//     DOM is then exactly what board.js renders on its own;
//   - board.js gets #board's children from boardLayout() and a lane's sort
//     from laneOrder() (boardLayout() is in display-groups.js, re-exported
//     here): with no grouping, its five lanes in today's order.
//   - holdDisplay() (views.js): a view's options, shown but not saved;
// display-ui.js has the popover, the commands and the keys; display-move.js
// drags across rows and the arrow keys in rows and in the list.
//
// The shape, version 1 (getDisplay() returns it, setDisplay() takes it; a
// missing or unknown value takes the default):
//   { v: 1,
//     layout: "board" | "list",
//     group: "none" | "priority" | "owner" | "sprint" | "squad" | "label",
//     showEmpty: false,      // also rows for known values with no tasks
//     order: "priority" | "updated" | "created" | "title",
//     dir: "asc" | "desc",   // asc: P0 first, oldest first, A to Z
//     density: "comfortable" | "compact",
//     fields: { slug: false, priority: true, owner: true, sprint: true, labels: true,
//               runs: true, git: true, waits: true, comments: true, time: true } }
import { $, api, boardEl, byPriorityThenUpdated, feature, showNotice, state, ui } from "/core.js";
// The swimlane rows live in display-groups.js; importers keep using this module.
export { boardLayout, groupKeyOf, groupName, groupTasks, toggleRow } from "/display-groups.js";
import { getPref, loadPrefs, readLocal, refreshPrefs, writeLocal } from "/prefs.js";

export var PREF_KEY = "board.display";
export var LAYOUTS = ["board", "list"];
export var GROUPS = ["none", "priority", "owner", "sprint", "squad", "label"];
export var ORDERS = ["priority", "updated", "created", "title"];
export var DIRS = ["asc", "desc"];
export var DENSITIES = ["comfortable", "compact"];
export var FIELDS = ["slug", "priority", "owner", "sprint", "labels", "runs", "git", "waits", "comments", "time"];
export var DEFAULTS = {
  v: 1, layout: "board", group: "none", showEmpty: false, order: "priority", dir: "asc",
  density: "comfortable",
  fields: { slug: false, priority: true, owner: true, sprint: true, labels: true,
            runs: true, git: true, waits: true, comments: true, time: true }
};
// The direction an order starts in when it is picked.
export var NATURAL_DIR = { priority: "asc", updated: "desc", created: "desc", title: "asc" };
var CACHE_KEY = "pm-local-board:display";
var SAVE_MS = 1000; // one write (and one "pref_set" event) per burst of changes

// ------------------------------------------------------------ the shape

export function normalize(raw) {
  var r = raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
  function pick(k, list) { return list.indexOf(r[k]) >= 0 ? r[k] : DEFAULTS[k]; }
  var f = r.fields && typeof r.fields === "object" ? r.fields : {}, fields = {};
  FIELDS.forEach(function (k) { fields[k] = typeof f[k] === "boolean" ? f[k] : DEFAULTS.fields[k]; });
  return { v: 1, layout: pick("layout", LAYOUTS), group: pick("group", GROUPS),
           showEmpty: r.showEmpty === true, order: pick("order", ORDERS), dir: pick("dir", DIRS),
           density: pick("density", DENSITIES), fields: fields };
}

export function sameDisplay(a, b) { return JSON.stringify(normalize(a)) === JSON.stringify(normalize(b)); }

// ------------------------------------------------------------ cache

function readJson(key) {
  var o = readLocal(key);
  return o && typeof o === "object" ? o : {};
}
function writeJson(key, o) { writeLocal(key, o); }
function cached(p) {
  var c = readJson(CACHE_KEY);
  return c.projects && Object.prototype.hasOwnProperty.call(c.projects, p) ? c.projects[p] : null;
}
function cache(p, v) {
  var c = readJson(CACHE_KEY);
  c.projects = c.projects && typeof c.projects === "object" ? c.projects : {};
  c.projects[p] = v;
  c.last = p;
  writeJson(CACHE_KEY, c);
}

// The last project's options, before the first render.
var boot = readJson(CACHE_KEY);
var cur = normalize(boot.projects ? boot.projects[boot.last] : null);
var seq = 0;              // bumps on every local change: a slower fetch is dropped
var loadedFor = null;     // project whose prefs were asked for
var saving = 0, saveTimer = null, saveFor = null, failSaid = false;
var listeners = [];
var held = false;         // holdDisplay(): shown, not saved

export function getDisplay() { return JSON.parse(JSON.stringify(cur)); }
// The live options, not a copy: display-groups.js reads them per task.
export function currentDisplay() { return cur; }

// Replace the options (a saved view, say): missing values take the defaults.
export function setDisplay(obj) { commit(normalize(obj), true); }

// Change some options, keeping the others (the popover, the commands).
export function changeDisplay(part) {
  var next = Object.assign({}, cur, part || {});
  next.fields = Object.assign({}, cur.fields, (part && part.fields) || {});
  next = normalize(next);
  if (!sameDisplay(next, cur)) commit(next, true);
}

// Back to the defaults: the stored pref is cleared, so a project falls back
// to the global options if there are any (the PUT's answer says).
export function resetDisplay() {
  commit(normalize(null), false);
  if (!held) save(null, true);
}

export function onDisplayChange(fn) { listeners.push(fn); }

// Show a view's options; until releaseDisplay() (or a project switch),
// changes aren't saved and storedDisplay() stays the user's own options.
export function holdDisplay(obj) { flush(); held = true; swap(normalize(obj)); }
export function releaseDisplay() { if (held) { var mine = storedDisplay(); held = false; swap(mine); } }
export function storedDisplay() { return normalize(held ? cached(state.project) : cur); }
function swap(next) { if (!sameDisplay(next, cur)) commit(next, false); }

function commit(next, persist) {
  cur = next;
  seq++;
  applyRoot();
  if (!held) cache(state.project, cur);
  listeners.forEach(function (fn) { fn(cur); });
  if (ui.render) ui.render();
  if (persist && !held) schedule();
}

// ------------------------------------------------------------ the prefs API

function scopeBody(p, value) {
  return p ? { scope: "project", project: p, key: PREF_KEY, value: value }
           : { scope: "global", key: PREF_KEY, value: value };
}

function schedule() {
  if (saveTimer && saveFor !== state.project) flush();
  clearTimeout(saveTimer);
  saveFor = state.project;
  saveTimer = setTimeout(flush, SAVE_MS);
}

function flush() {
  if (!saveTimer) return;
  clearTimeout(saveTimer);
  saveTimer = null;
  save(cur, false, saveFor);
}

function save(value, reset, p) {
  if (p === undefined) p = state.project;
  var mine = seq;
  saving++;
  return api("PUT", "/api/prefs", scopeBody(p, value)).then(function (res) {
    saving--;
    // After a reset, the merged pref (the global one) is what applies.
    var v = res && res.prefs ? res.prefs[PREF_KEY] : undefined;
    if (reset && v !== undefined && p === state.project && mine === seq) adopt(p, v);
  }, function (err) {
    saving--;
    if (failSaid) return;
    failSaid = true;
    showNotice((err.network ? err.message : "Couldn't save the display options (" + err.message + ").") +
               " They stay as you set them in this browser.");
  });
}

function adopt(p, v) {
  var next = normalize(v);
  cache(p, next);
  if (held || sameDisplay(next, cur)) return;
  cur = next;
  applyRoot();
  listeners.forEach(function (fn) { fn(cur); });
  ui.render();
}

// The stored options through prefs.js, which asks for a project's prefs
// once for every module (this one asked a second time at start). `fresh`:
// ask the server again (a project switch, a pref_set event), sharing a
// request already on its way. Not answered (offline): the cached options.
function fetchPrefs(p, fresh) {
  var mine = seq;
  (fresh ? refreshPrefs(p) : Promise.resolve()).then(function () { return loadPrefs(p); }).then(function (ok) {
    if (!ok || p !== state.project || mine !== seq || saving || saveTimer) return;
    var v = getPref(PREF_KEY, undefined, p);
    if (v === undefined && p) v = getPref(PREF_KEY, null); // the project's own, else the global one
    adopt(p, v === undefined ? null : v);
  });
}

// On a project switch (and the first render): that project's cached options
// at once, then its stored ones.
export function follow() {
  if (!state.projects.length && !state.ready) return;
  if (loadedFor === state.project) return;
  flush();
  var switched = loadedFor !== null;
  if (switched) held = false; // a view belongs to its project
  loadedFor = state.project;
  var c = cached(state.project);
  if (c && !held && !sameDisplay(c, cur)) {
    cur = normalize(c);
    applyRoot();
    listeners.forEach(function (fn) { fn(cur); });
  }
  fetchPrefs(state.project, switched);
}

function onEvents(events) {
  var other = (events || []).some(function (e) {
    return (e.kind === "pref_set" || e.kind === "pref_unset") && e.data && e.data.key === PREF_KEY;
  });
  if (other && loadedFor !== null) fetchPrefs(state.project, true);
}

// ------------------------------------------------------------ #board attributes

export function setAttr(n, name, v) {
  if (v) { if (n.getAttribute(name) !== v) n.setAttribute(name, v); }
  else if (n.hasAttribute(name)) n.removeAttribute(name);
}

function applyRoot() {
  setAttr(boardEl, "data-layout", cur.layout === "list" ? "list" : "");
  setAttr(boardEl, "data-group", cur.group !== "none" ? cur.group : "");
  setAttr(boardEl, "data-density", cur.density === "compact" ? "compact" : "");
  setAttr(boardEl, "data-hide", FIELDS.filter(function (k) { return DEFAULTS.fields[k] && !cur.fields[k]; }).join(" "));
  setAttr(boardEl, "data-show", FIELDS.filter(function (k) { return !DEFAULTS.fields[k] && cur.fields[k]; }).join(" "));
  if (cur.group === "none") setAttr(boardEl, "data-empty-cols", "");
}
applyRoot();

// ------------------------------------------------------------ order

function byText(k) {
  return function (a, b) { return String(a[k] || "").localeCompare(String(b[k] || "")); };
}
export var COMPARE = { // manual-order.js adds "manual"
  priority: byPriorityThenUpdated,
  updated: byText("updated"),
  created: byText("created"),
  title: function (a, b) {
    return String(a.title || "").localeCompare(String(b.title || ""), undefined, { sensitivity: "base", numeric: true }) ||
           String(a.slug || "").localeCompare(String(b.slug || ""));
  }
};

// The sort for a lane, or null for today's (priority, then newest; Done newest first).
export function laneOrder() {
  if (cur.order === "priority" && cur.dir === "asc") return null;
  var c = COMPARE[cur.order];
  return cur.dir === "desc" ? function (a, b) { return c(b, a); } : c;
}

// Flush a pending write when the tab is hidden or closed.
function bindDisplay() {
  document.addEventListener("visibilitychange", function () { if (document.hidden) flush(); });
  window.addEventListener("pagehide", flush);
  if ($("board")) applyRoot();
}

feature({ name: "display", order: 230, bind: bindDisplay, onEvents: onEvents,
          ui: { getDisplay: getDisplay, setDisplay: setDisplay } });
