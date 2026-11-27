// PM local board: saved views (the idea of Linear's custom views). A view is
// the filters (filter.js), the display options (display.js), the sprint
// pick, "Show closed" and the needs-you toggle, saved under a name in the
// database (GET/POST /api/views/<project>, `pm view`), so it follows the
// user across browsers. Built-in views are definitions here, not rows.
//   - applying a view sets all of it at once, then renders once; a view
//     with display options shows them with holdDisplay(), so the user's own
//     stored options are only changed by a save;
//   - the view is "modified" when the live state differs from it;
//   - the URL says which view (?view=<name>) and, once modified, the rest:
//     the filter params as filter.js writes them plus d=<tokens> for what
//     differs from the view (display, sprint, closed, needs, status), so a
//     bookmark brings back exactly what was on screen.
// views-menu.js has the Views menu; favourites.js the stars.
import { ALL, LANES, NO_SPRINT, OWNERS, PRIORITIES, SPRINT_PREFIX, api, enc, eventKind, feature,
  parseRoute, showNotice, state, ui } from "/core.js";
import { fallbackSprint } from "/closed.js";
import { DEFAULTS, FIELDS, getDisplay, holdDisplay, normalize, releaseDisplay,
  storedDisplay } from "/display.js";
import { addTaskFilter, cleanPath, filters, setFilterState } from "/filter.js";
import { announce } from "/keys.js";
import { runKey } from "/runs.js";

var STATUSES = LANES.map(function (l) { return l[0]; });
export var BUILTINS = [
  { id: "b:all", name: "All tasks", builtin: true, definition: {} },
  { id: "b:needs", name: "Needs me", builtin: true, definition: { sprint: "", needs_you: true } },
  { id: "b:running", name: "Running now", builtin: true,
    definition: { sprint: "", status: ["in_progress"], running: true } },
  { id: "b:done", name: "Recently done", builtin: true,
    definition: { sprint: "", status: ["done"], display: { order: "updated", dir: "desc" } } }
];
var ALL_VIEW = BUILTINS[0];
var CACHE_KEY = "pm-local-board:views", CLOSED_KEY = "pm-local-board:show-closed";

var saved = [], savedFor = null, loading = null;
var base = ALL_VIEW.id;              // the view the live state started from
var scope = { status: [], running: false }; // the filters only a view sets
var booted = false, listeners = [];

// Their feed sentences are in feed.js; none of them changes a card.
eventKind("view_add", { board: false });
eventKind("view_update", { board: false });
eventKind("view_delete", { board: false });
eventKind("favourite_add", { board: false });
eventKind("favourite_remove", { board: false });

// ------------------------------------------------------------ the views

export function savedViews() { return saved.slice(); }
export function allViews() { return BUILTINS.concat(saved); }
export function viewById(id) {
  return allViews().filter(function (v) { return String(v.id) === String(id); })[0] || null;
}
function byName(name) {
  var n = String(name || "").trim().toLowerCase();
  return allViews().filter(function (v) { return v.name.toLowerCase() === n; })[0] || null;
}
export function currentView() { return viewById(base) || ALL_VIEW; }
export function onViewsChange(fn) { listeners.push(fn); }
function emit() { listeners.forEach(function (fn) { fn(); }); }
export function canSave() { return state.project !== ALL; }

function cacheAll() {
  try { return JSON.parse(window.localStorage.getItem(CACHE_KEY) || "{}") || {}; } catch (e) { return {}; }
}
function remember(p, list) {
  var c = cacheAll();
  c[p] = list;
  try { window.localStorage.setItem(CACHE_KEY, JSON.stringify(c)); } catch (e) { /* memory only */ }
}

export function loadViews(p) {
  if (p === undefined) p = state.project;
  if (!p) { saved = []; savedFor = p; emit(); return Promise.resolve(); }
  if (savedFor !== p) {
    var c = cacheAll()[p];
    saved = Array.isArray(c) ? c : [];
    savedFor = p;
  }
  var mine = loading = api("GET", "/api/views/" + enc(p)).then(function (res) {
    if (savedFor !== p) return;
    saved = (res && res.views) || [];
    remember(p, saved);
    emit();
    if (state.projects.length && ui.render) ui.render();
  }, function () { /* keep the cached list */ }).then(function () { if (loading === mine) loading = null; });
  return mine;
}

// ------------------------------------------------------------ live state

function storedClosed() {
  try { return window.localStorage.getItem(CLOSED_KEY) === "1"; } catch (e) { return state.showClosed; }
}
function defaultSprint() { return state.sprints.length ? fallbackSprint() : ALL; }
function pick(list, allowed) { return allowed.filter(function (x) { return (list || []).indexOf(x) >= 0; }); }

// What is on screen, in one canonical shape.
export function liveState() {
  return { q: filters.q.trim(), pri: filters.pri.slice(), owner: filters.owner.slice(), label: filters.label || "",
           sprint: state.sprint, closed: !!state.showClosed, needs: !!state.needsOnly,
           status: scope.status.slice(), running: scope.running, display: getDisplay() };
}

// A view's definition in the same shape; left-out keys are the defaults
// (the active sprint, the user's own display options and "Show closed").
export function resolve(v) {
  var d = v.definition || {}, mine = storedDisplay(), disp = mine;
  if (d.display && v.builtin) {
    disp = normalize(Object.assign({}, mine, d.display, { fields: Object.assign({}, mine.fields, d.display.fields || {}) }));
  } else if (d.display) disp = normalize(d.display);
  var sprint = !("sprint" in d) ? defaultSprint() : d.sprint === null ? NO_SPRINT
             : d.sprint === "" ? ALL : SPRINT_PREFIX + d.sprint;
  return { q: String(d.q || "").trim(), pri: pick(d.pri, PRIORITIES), owner: pick(d.owner, OWNERS),
           label: (d.labels || [])[0] || "", sprint: sprint,
           closed: "show_closed" in d ? !!d.show_closed : storedClosed(), needs: !!d.needs_you,
           status: pick(d.status, STATUSES), running: !!d.running, display: disp };
}

function same(a, b) { return JSON.stringify(a) === JSON.stringify(b); }
export function isModified() { return !same(liveState(), resolve(currentView())); }

// The live state as a definition to save.
export function definitionOf(s) {
  var d = {};
  if (s.q) d.q = s.q;
  if (s.pri.length) d.pri = s.pri;
  if (s.owner.length) d.owner = s.owner;
  if (s.label) d.labels = [s.label];
  if (s.sprint !== defaultSprint()) {
    d.sprint = s.sprint === ALL ? "" : s.sprint === NO_SPRINT ? null : s.sprint.slice(SPRINT_PREFIX.length);
  }
  d.show_closed = s.closed;
  if (s.needs) d.needs_you = true;
  if (s.status.length) d.status = s.status;
  if (s.running) d.running = true;
  d.display = s.display;
  return d;
}

// Set everything, then render once. `hold`: show s.display without saving it.
function setLive(s, hold) {
  setFilterState({ q: s.q, pri: s.pri, owner: s.owner, label: s.label });
  scope.status = s.status.slice();
  scope.running = s.running;
  state.showClosed = s.closed;
  state.needsOnly = s.needs;
  state.sprint = s.sprint;
  state.sprintFor = state.project;
  if (ui.renderSprintPicker) ui.renderSprintPicker();
  if (hold) holdDisplay(s.display); else releaseDisplay();
  if (ui.render) ui.render();
}

export function applyView(v, quiet) {
  if (!v) return;
  base = v.id;
  setLive(resolve(v), !!(v.definition && v.definition.display));
  emit();
  if (!quiet) announce("Showing " + v.name);
}

addTaskFilter({
  matches: function (t) {
    if (scope.status.length && scope.status.indexOf(t.status || "backlog") < 0) return false;
    if (scope.running) { var k = runKey(t); if (!k || !k[0]) return false; }
    return true;
  },
  active: function () { return !!(scope.status.length || scope.running); },
  clear: function () { scope.status = []; scope.running = false; }
});

// ------------------------------------------------------------ writes

function saveDisplay(v) { if (v.definition && v.definition.display) holdDisplay(getDisplay()); }

export function saveAs(name) {
  var def = definitionOf(liveState());
  return api("POST", "/api/views/" + enc(state.project), { name: name, definition: def }).then(function (v) {
    saved = saved.filter(function (x) { return x.id !== v.id; }).concat([v]);
    remember(state.project, saved);
    base = v.id;
    saveDisplay(v);
    emit();
    ui.render();
    return v;
  });
}

function put(id, body) {
  return api("PUT", "/api/views/" + enc(state.project) + "/" + enc(id), body).then(function (v) {
    saved = saved.map(function (x) { return x.id === v.id ? v : x; });
    remember(state.project, saved);
    emit();
    ui.render();
    return v;
  });
}

export function updateCurrent() {
  var v = currentView();
  if (v.builtin) return Promise.reject(new Error("A built-in view can't be changed"));
  return put(v.id, { definition: definitionOf(liveState()) }).then(function (nv) { saveDisplay(nv); return nv; });
}

export function renameView(id, name) { return put(id, { name: name }); }

export function deleteView(id) {
  return api("DELETE", "/api/views/" + enc(state.project) + "/" + enc(id)).then(function () {
    saved = saved.filter(function (x) { return x.id !== id; });
    remember(state.project, saved);
    if (String(base) === String(id)) base = ALL_VIEW.id;
    emit();
    ui.render();
  });
}

export function moveView(id, delta) {
  var ids = saved.map(function (v) { return v.id; }), i = ids.indexOf(id), j = i + delta;
  if (i < 0 || j < 0 || j >= ids.length) return Promise.resolve(false);
  ids.splice(j, 0, ids.splice(i, 1)[0]);
  var byId = {};
  saved.forEach(function (v) { byId[v.id] = v; });
  saved = ids.map(function (x) { return byId[x]; }); // at once; the answer confirms
  emit();
  return api("PUT", "/api/views/" + enc(state.project) + "/order", { ids: ids }).then(function (res) {
    saved = (res && res.views) || saved;
    remember(state.project, saved);
    emit();
    return true;
  }, function (err) { loadViews(); throw err; });
}

// Why a name can't be used, or "".
export function nameProblem(name, exceptId) {
  var n = String(name || "").split(/\s+/).filter(Boolean).join(" ");
  if (!n) return "Give the view a name.";
  if (n.length > 64) return "Use at most 64 characters.";
  var other = byName(n);
  if (other && other.builtin) return "“" + other.name + "” is a built-in view. Pick another name.";
  if (other && String(other.id) !== String(exceptId)) return "There is already a view named “" + other.name + "”.";
  return "";
}

// ------------------------------------------------------------ the URL

// d= tokens for what `s` changes from `r` (the view): always "m" first.
function tokens(s, r) {
  var out = ["m"], d = s.display, D = DEFAULTS;
  if (!same(d, r.display)) {
    out.push("disp");
    if (d.layout !== D.layout) out.push(d.layout);
    if (d.group !== D.group) out.push("g:" + d.group);
    if (d.showEmpty) out.push("empty");
    if (d.order !== D.order || d.dir !== D.dir) out.push("o:" + d.order + ":" + d.dir);
    if (d.density !== D.density) out.push(d.density);
    var hide = FIELDS.filter(function (k) { return D.fields[k] && !d.fields[k]; });
    var show = FIELDS.filter(function (k) { return !D.fields[k] && d.fields[k]; });
    if (hide.length) out.push("hide:" + hide.join(":"));
    if (show.length) out.push("show:" + show.join(":"));
  }
  if (s.sprint !== r.sprint) {
    out.push(s.sprint === ALL ? "sp" : s.sprint === NO_SPRINT ? "nosp" : "sp:" + enc(s.sprint.slice(SPRINT_PREFIX.length)));
  }
  if (s.closed !== r.closed) out.push("closed:" + (s.closed ? 1 : 0));
  if (s.needs !== r.needs) out.push("needs:" + (s.needs ? 1 : 0));
  if (!same(s.status, r.status)) out.push("st:" + s.status.join(":"));
  if (s.running !== r.running) out.push("run:" + (s.running ? 1 : 0));
  return out.join(",");
}

// `r` (a resolved view) with the d= tokens applied.
export function untokens(raw, r) {
  var d = null;
  String(raw || "").split(",").forEach(function (tok) {
    var p = tok.split(":"), k = p[0];
    if (k === "disp") d = { fields: {} };
    else if (d && (k === "list" || k === "board")) d.layout = k;
    else if (d && (k === "compact" || k === "comfortable")) d.density = k;
    else if (d && k === "g") d.group = p[1];
    else if (d && k === "empty") d.showEmpty = true;
    else if (d && k === "o") { d.order = p[1]; d.dir = p[2]; }
    else if (d && (k === "hide" || k === "show")) p.slice(1).forEach(function (f) { d.fields[f] = k === "show"; });
    else if (k === "sp" && p.length === 1) r.sprint = ALL;
    else if (k === "sp") { try { r.sprint = SPRINT_PREFIX + decodeURIComponent(p.slice(1).join(":")); } catch (e) { /* keep */ } }
    else if (k === "nosp") r.sprint = NO_SPRINT;
    else if (k === "closed") r.closed = p[1] === "1";
    else if (k === "needs") r.needs = p[1] === "1";
    else if (k === "st") r.status = pick(p.slice(1), STATUSES);
    else if (k === "run") r.running = p[1] === "1";
  });
  if (d) r.display = normalize(d);
  return { state: r, display: !!d };
}

// `search` with view= and d= for the live state (others kept in place).
function mine(s) { return /^(view|d)(=|$)/.test(s); }
export function withView(search) {
  var keep = String(search || "").replace(/^\?/, "").split("&").filter(function (s) { return s && !mine(s); });
  var v = currentView();
  if (!booted) { // not applied yet: keep the URL's own
    keep = keep.concat(window.location.search.replace(/^\?/, "").split("&").filter(mine));
  } else if (state.view === "board") {
    if (v !== ALL_VIEW) keep.push("view=" + enc(v.name));
    var s = liveState(), r = resolve(v);
    if (!same(s, r)) keep.push("d=" + tokens(s, r));
  }
  return keep.length ? "?" + keep.join("&") : "";
}

function syncUrl() {
  var search = withView(window.location.search), path = cleanPath(window.location.pathname);
  if (search !== window.location.search) {
    try { history.replaceState(history.state, "", path + search); } catch (e) { /* ignore */ }
  }
}

// The URL's view, once the project's tasks and sprints are in, and again on
// back/forward (`pop`: then "All tasks" with no d= is applied too).
function boot(pop) {
  var p = new URLSearchParams(window.location.search), name = p.get("view");
  var m = /[?&]d=([^&]*)/.exec(window.location.search), raw = m ? m[1] : null;
  var v = name ? byName(name) : ALL_VIEW;
  if (!v && loading) return false; // the list is on its way
  booted = true;
  if (!v) { showNotice("No view named “" + name + "” in this project. Showing All tasks."); v = ALL_VIEW; }
  base = v.id;
  if (raw === null) {
    if (pop || v !== ALL_VIEW) setLive(resolve(v), !!(v.definition && v.definition.display));
  } else {
    var r = resolve(v), f = liveState();
    r.q = f.q; r.pri = f.pri; r.owner = f.owner; r.label = f.label; // the URL's own filters
    var u = untokens(raw, r);
    setLive(u.state, u.display || !!(v.definition && v.definition.display));
  }
  emit();
  return true;
}

var lastProject = null;
function render() {
  if (!booted) {
    if (!state.projects.length || state.squadsFor !== state.project) return;
    if (savedFor !== state.project) loadViews();
    lastProject = state.project;
    if (!boot()) return;
  }
  if (state.project !== lastProject) {
    lastProject = state.project;
    base = ALL_VIEW.id; // views belong to their project
    loadViews();
  }
  syncUrl();
  emit();
}

function onEvents(events) {
  if ((events || []).some(function (e) { return /^view_/.test(e.kind || "") && e.project === state.project; })) loadViews();
}

function urlProject() {
  var m = /[?&]project=([^&]*)/.exec(window.location.search);
  try { return m ? decodeURIComponent(m[1].replace(/\+/g, " ")) : null; } catch (e) { return null; }
}

function bindViews() {
  // Start on the URL's (or the last) project's list before the first render.
  var p = urlProject();
  try { p = p || window.localStorage.getItem("pm-local-board:project"); } catch (e) { p = null; }
  if (p) loadViews(p);
  var inner = ui.withFilters;
  ui.withFilters = function (search) { return withView(inner ? inner(search) : search); };
  // Back/forward: the entry's view. filter.js (order 70) has set the entry's
  // filters already; app.js's applyRoute() renders after this.
  window.addEventListener("popstate", function () {
    var p = urlProject();
    if (!booted || parseRoute().view !== "board" || (p && p !== state.project)) return;
    boot(true);
  });
}

feature({ name: "views", order: 300, bind: bindViews, render: render, onEvents: onEvents });
