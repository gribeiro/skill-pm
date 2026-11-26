// PM local board: search and quick filters over the lanes and the needs-you
// strip. The state lives in the URL query next to ?project= (?q=, ?pri=P0,P1,
// ?owner=you), so a filtered view can be bookmarked and survives a reload and
// back/forward. board.js applies taskMatches() where it computes the visible
// tasks; app.js calls renderFilters() after every render.
import { $, OWNERS, PRIORITIES, needsYou, sprintMatch, state, ui } from "/core.js";
import { announce } from "/keys.js";

export var FILTER_KEYS = ["q", "pri", "owner"];
var GROUPS = { pri: PRIORITIES, owner: OWNERS };
var DEBOUNCE_MS = 150;
// "Showing X of Y" is shown at once but announced (keys.js's role="status"
// announcer) only after SAY_MS without typing or a change, so typing a word
// doesn't read out a count per keystroke.
var SAY_MS = 1000;
var said = "", sayTimer = null;

export var filters = { q: "", pri: [], owner: [] };
var needle = "";
var timer = null;

// ------------------------------------------------------------ URL state

function oneOf(raw, allowed) {
  var seen = {};
  String(raw || "").split(",").forEach(function (v) { seen[v.trim()] = true; });
  // Canonical order, unknown values dropped.
  return allowed.filter(function (v) { return seen[v]; });
}

// {q, pri, owner} from a location.search string.
export function parseFilters(search) {
  var p = new URLSearchParams(search || "");
  return { q: p.get("q") || "", pri: oneOf(p.get("pri"), PRIORITIES),
           owner: oneOf(p.get("owner"), OWNERS) };
}

// `search` with its filter keys replaced by those of `f`. Other parameters
// (?project=) keep their position and encoding, so core.js's URLs still match.
export function withFilters(search, f) {
  var keep = String(search || "").replace(/^\?/, "").split("&").filter(function (s) {
    if (!s) return false;
    var k = s.split("=")[0];
    try { k = decodeURIComponent(k); } catch (e) { /* keep raw */ }
    return FILTER_KEYS.indexOf(k) < 0;
  });
  if (f.q.trim()) keep.push("q=" + encodeURIComponent(f.q));
  if (f.pri.length) keep.push("pri=" + f.pri.join(","));
  if (f.owner.length) keep.push("owner=" + f.owner.join(","));
  return keep.length ? "?" + keep.join("&") : "";
}

function setFilters(f) {
  filters.q = f.q;
  filters.pri = f.pri.slice();
  filters.owner = f.owner.slice();
  needle = f.q.trim().toLowerCase();
}

export function filtersActive() {
  return !!(needle || filters.pri.length || filters.owner.length);
}

// ------------------------------------------------------------ predicate

function has(v) { return v !== undefined && v !== null && String(v).toLowerCase().indexOf(needle) >= 0; }

// Groups are AND; values inside a group are OR. Text matches title, slug,
// notes or detail, case-insensitive.
export function taskMatches(t) {
  if (filters.pri.length && filters.pri.indexOf(t.priority) < 0) return false;
  if (filters.owner.length && filters.owner.indexOf(t.owner) < 0) return false;
  if (!needle) return true;
  return has(t.title) || has(t.slug) || has(t.notes) || has(t.detail);
}

// ------------------------------------------------------------ controls

var row = $("filter-row"), box = $("filter-q");

function boardView() { return state.view !== "squads"; }

// location.pathname with leading slashes collapsed (as route.js's
// pagePath()): replaceState() rejects a "//..." URL as another origin.
export function cleanPath(path) { return String(path).replace(/^\/{2,}/, "/"); }

function syncUrl() {
  var search = withFilters(window.location.search, boardView() ? filters : { q: "", pri: [], owner: [] });
  var path = cleanPath(window.location.pathname);
  if (search !== window.location.search || path !== window.location.pathname) {
    try { history.replaceState(history.state, "", path + search); } catch (e) { /* ignore */ }
  }
}

function syncControls() {
  if (box.value !== filters.q) box.value = filters.q;
  row.querySelectorAll(".chip").forEach(function (b) {
    var on = filters[b.dataset.group].indexOf(b.dataset.value) >= 0;
    b.setAttribute("aria-pressed", on ? "true" : "false");
  });
}

function apply() {
  if (timer) { clearTimeout(timer); timer = null; }
  setFilters({ q: box.value, pri: filters.pri, owner: filters.owner });
  ui.render();
}

// After every render: the "showing X of Y" text, Clear, the URL.
export function renderFilters() {
  var noProjects = state.ready && !state.projects.length;
  row.hidden = !boardView() || noProjects;
  syncUrl();
  var active = filtersActive() && !row.hidden;
  var count = $("filter-count");
  $("filter-clear").hidden = !active;
  count.hidden = !active;
  if (!active) { count.textContent = ""; said = ""; clearTimeout(sayTimer); return; }
  // Y: what the board would show without these filters (sprint, squad and
  // the needs-you toggle still apply); X: what it shows.
  var base = state.tasks.filter(sprintMatch);
  if (state.needsOnly) base = base.filter(needsYou);
  var shown = base.filter(taskMatches).length;
  var text = "Showing " + shown + " of " + base.length;
  if (count.textContent !== text) { count.textContent = text; sayLater(); }
}

function sayLater() {
  clearTimeout(sayTimer);
  sayTimer = setTimeout(function () {
    var text = $("filter-count").textContent;
    if (text && text !== said) { said = text; announce(text); }
  }, SAY_MS);
}

function typing(t) {
  if (!t || !t.tagName) return false;
  return /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable;
}

export function bindFilter() {
  setFilters(parseFilters(window.location.search));
  // routeUrl() (route.js) builds the nav links' hrefs with this, so a
  // middle-clicked link keeps the filters in-page navigation keeps.
  ui.withFilters = function (search) { return withFilters(search, filters); };
  syncControls();
  // board.js re-renders the lanes on its own too (needs-you toggle, sprint
  // picker): keep the count in step with every render of the lanes.
  if (window.MutationObserver) new MutationObserver(renderFilters).observe($("board"), { childList: true });
  box.addEventListener("input", function () {
    if (sayTimer) sayLater(); // still typing: wait for quiet
    if (timer) clearTimeout(timer);
    timer = setTimeout(apply, DEBOUNCE_MS);
  });
  box.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || !box.value) return;
    e.preventDefault();
    box.value = "";
    apply();
  });
  row.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest(".chip") : null;
    if (!b) return;
    var group = b.dataset.group, v = b.dataset.value;
    var on = filters[group].indexOf(v) < 0;
    filters[group] = GROUPS[group].filter(function (x) {
      return x === v ? on : filters[group].indexOf(x) >= 0;
    });
    syncControls();
    apply();
  });
  $("filter-clear").addEventListener("click", function () {
    setFilters({ q: "", pri: [], owner: [] });
    syncControls();
    apply();
    box.focus();
  });
  // `/` focuses the search box, unless the user is typing or a dialog is open.
  document.addEventListener("keydown", function (e) {
    if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented || e.isComposing) return;
    if (typing(e.target) || typing(document.activeElement)) return;
    if (document.querySelector("dialog[open]") || row.hidden) return;
    e.preventDefault();
    box.focus();
    box.select();
  });
  // Back/forward: the entry's own filters. Registered before app.js's
  // popstate handler, so applyRoute() renders with them.
  window.addEventListener("popstate", function () {
    if (/^\/squads\/?$/.test(cleanPath(window.location.pathname))) return;
    if (timer) { clearTimeout(timer); timer = null; }
    setFilters(parseFilters(window.location.search));
    syncControls();
  });
}
